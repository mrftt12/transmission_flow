"""Linearized power-flow DOE calculator for pandapower networks.

This module implements an alternative to the iterative bisection DOE solver
by building voltage and current sensitivities (S_vp = ∂V/∂P, S_vq = ∂V/∂Q,
S_ip = ∂loading/∂P) via finite differences around the baseline operating
point, then solving for the maximum import/export per bus analytically.

The pandapower test networks are positive-sequence balanced, so the
"per-phase" structure of the reference implementation is collapsed to a
single equivalent phase per bus — values returned are aggregated MW.

Output schema matches the iterative solver (meta, time_series, per_bus,
bus_summary) so the frontend renders both methods identically.
"""
from __future__ import annotations

import copy
import math
from typing import Callable, Dict, List, Optional

import numpy as np
import pandapower as pp

# Re-use shared constants / network factories from the iterative service.
from doe_service import (
    SYNTHETIC_DAILY_PROFILE,
    SYNTHETIC_PV_PROFILE,
    FLAT_PROFILE,
    _NETWORK_FACTORIES,
    get_network_copy,
    _run_pf,
    get_network_info,
    is_known_network,
    generator_buses_and_nameplates,
    mc_generator_nameplates,
)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _resample_profile(profile: List[float], n: int) -> List[float]:
    if n == len(profile):
        return profile[:]
    xs = np.linspace(0, len(profile) - 1, n)
    return list(np.interp(xs, np.arange(len(profile)), np.array(profile)))


def _bounded_linear_limit(
    base: np.ndarray,
    sensitivity: np.ndarray,
    upper: Optional[float],
    lower: Optional[float],
    ceiling_mw: float,
) -> float:
    """Find max p such that base + sensitivity * p stays within [lower, upper]
    for every element, p >= 0, p <= ceiling_mw. Returns 0 if infeasible.
    """
    p_max = float(ceiling_mw)
    for i in range(len(base)):
        s = sensitivity[i]
        if upper is not None and s > 1e-9:
            p_max = min(p_max, (upper - base[i]) / s)
        elif upper is not None and s < -1e-9:
            # base + s*p <= upper with s<0 => p >= (upper - base)/s (negative)
            # No effective upper bound from this row.
            pass
        if lower is not None and s < -1e-9:
            # base + s*p >= lower with s<0 => p <= (lower - base)/s
            p_max = min(p_max, (lower - base[i]) / s)
        # lower with s>0: gives p >= (lower - base)/s ; if base >= lower already,
        # the RHS is <= 0 so no constraint on p>=0.
    return max(0.0, p_max)


def _thermal_linear_limit(
    s_ip: np.ndarray,        # shape (n_branch, n_load_bus)
    base_loading: np.ndarray,  # shape (n_branch,)
    bus_idx: int,
    loading_max: float,
    ceiling_mw: float,
) -> float:
    """Limit |Δloading| <= loading_max - base_loading for all branches when
    injecting/withdrawing at column bus_idx. We use |s| because a sign flip
    just swaps which direction (import/export) the branch loading worsens —
    we apply the same limit to both since DOE solves them symmetrically.
    """
    if s_ip.size == 0:
        return float(ceiling_mw)
    p_max = float(ceiling_mw)
    for k in range(s_ip.shape[0]):
        s = abs(s_ip[k, bus_idx])
        if s > 1e-9:
            slack = loading_max - base_loading[k]
            if slack <= 0:
                return 0.0
            p_max = min(p_max, slack / s)
    return max(0.0, p_max)


def _ceiling_mw(total_load_mw: float) -> float:
    """Auto-pick a generous per-bus ceiling so we don't artificially clip
    headroom. Matches the iterative solver's heuristic."""
    return max(5.0, min(500.0, total_load_mw * 1.0))


def _build_sensitivities(
    net,
    load_buses: List[int],
    delta_mw: float = 1.0,
) -> Dict[str, np.ndarray]:
    """Finite-difference sensitivities around the *current* operating point
    of `net` (assumes pp.runpp has been called).

    Returns dict with:
      v_base, line_base, trafo_base: baseline arrays
      s_vp: ∂V/∂P shape (n_bus, n_load_bus)
      s_vq: ∂V/∂Q shape (n_bus, n_load_bus)
      s_il_p: ∂line_loading/∂P shape (n_line, n_load_bus)
      s_it_p: ∂trafo_loading/∂P shape (n_trafo, n_load_bus)
    """
    v_base = net.res_bus.vm_pu.values.copy()
    line_base = (
        net.res_line.loading_percent.values.copy() if len(net.line) else np.zeros(0)
    )
    trafo_base = (
        net.res_trafo.loading_percent.values.copy() if len(net.trafo) else np.zeros(0)
    )

    n_bus = len(net.bus)
    n_b = len(load_buses)
    s_vp = np.zeros((n_bus, n_b))
    s_vq = np.zeros((n_bus, n_b))
    s_il_p = np.zeros((len(net.line), n_b))
    s_it_p = np.zeros((len(net.trafo), n_b))

    perturbed = copy.deepcopy(net)
    for j, b in enumerate(load_buses):
        # ∂/∂P perturbation (positive injection = sgen)
        idx = pp.create_sgen(perturbed, bus=int(b), p_mw=delta_mw, q_mvar=0.0)
        try:
            if _run_pf(perturbed):
                s_vp[:, j] = (perturbed.res_bus.vm_pu.values - v_base) / delta_mw
                if len(net.line):
                    s_il_p[:, j] = (
                        perturbed.res_line.loading_percent.values - line_base
                    ) / delta_mw
                if len(net.trafo):
                    s_it_p[:, j] = (
                        perturbed.res_trafo.loading_percent.values - trafo_base
                    ) / delta_mw
        finally:
            perturbed.sgen.drop(idx, inplace=True)

        # ∂/∂Q perturbation
        idx = pp.create_sgen(perturbed, bus=int(b), p_mw=0.0, q_mvar=delta_mw)
        try:
            if _run_pf(perturbed):
                s_vq[:, j] = (perturbed.res_bus.vm_pu.values - v_base) / delta_mw
        finally:
            perturbed.sgen.drop(idx, inplace=True)

    return {
        "v_base": v_base,
        "line_base": line_base,
        "trafo_base": trafo_base,
        "s_vp": s_vp,
        "s_vq": s_vq,
        "s_il_p": s_il_p,
        "s_it_p": s_it_p,
    }


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def calculate_doe_linearized(
    network_id: str,
    n_steps: int = 24,
    v_min: float = 0.95,
    v_max: float = 1.05,
    use_synthetic_profile: bool = True,
    p_probe_max_mw: Optional[float] = None,
    pf_export: float = 1.0,
    pf_import: float = 0.95,
    thermal_limit_percent: float = 100.0,
    progress_cb: Optional[Callable[[dict], None]] = None,
    gen_buses_only: bool = False,
    apply_gen_profile: bool = False,
    use_nameplate_limit: bool = False,
) -> Dict:
    """Compute DOE using linearized power-flow sensitivities.

    When ``gen_buses_only`` is set the sensitivities and limits are evaluated
    only at generator (sgen) buses; ``use_nameplate_limit`` caps each bus at
    its generator nameplate and ``apply_gen_profile`` scales generators by a
    solar PV day curve. Defaults preserve the original load-bus behaviour.
    """
    if not is_known_network(network_id):
        raise ValueError(f"Unknown network: {network_id}")

    base_net = get_network_copy(network_id)
    if not _run_pf(base_net):
        raise RuntimeError("Baseline power flow failed on this network.")

    base_load_p = base_net.load.p_mw.copy()
    base_load_q = base_net.load.q_mvar.copy()
    has_sgen = hasattr(base_net, "sgen") and len(base_net.sgen) > 0
    base_sgen_p = base_net.sgen.p_mw.copy() if has_sgen else None

    nameplates: Dict[int, float] = {}
    if gen_buses_only:
        target_buses, nameplates = generator_buses_and_nameplates(base_net)
        mc_np = mc_generator_nameplates(network_id)
        for bus, rating in mc_np.items():
            if bus in nameplates:
                nameplates[bus] = rating
    else:
        target_buses = sorted({int(b) for b in base_net.load.bus.tolist()})
    total_load_mw = float(base_net.load.p_mw.sum())
    if p_probe_max_mw is None:
        p_probe_max_mw = _ceiling_mw(total_load_mw)

    def _ceiling_for(bus: int) -> float:
        if gen_buses_only and use_nameplate_limit:
            return float(nameplates.get(bus, p_probe_max_mw))
        return float(p_probe_max_mw)

    # ---- Build profile -----------------------------------------------------
    if use_synthetic_profile:
        profile = SYNTHETIC_DAILY_PROFILE[:]
    else:
        profile = FLAT_PROFILE[:]
    profile = _resample_profile(profile, n_steps)
    if apply_gen_profile:
        gen_profile = _resample_profile(
            SYNTHETIC_PV_PROFILE[:] if use_synthetic_profile else FLAT_PROFILE[:],
            n_steps,
        )
    else:
        gen_profile = [1.0] * n_steps

    if progress_cb:
        progress_cb({"phase": "start", "n_steps": n_steps, "n_load_buses": len(target_buses)})

    # ---- Compute sensitivities ONCE at scale=1.0 ---------------------------
    sens_net = copy.deepcopy(base_net)
    _run_pf(sens_net)
    sens = _build_sensitivities(sens_net, target_buses)
    s_vp = sens["s_vp"]
    s_vq = sens["s_vq"]
    s_il_p = sens["s_il_p"]
    s_it_p = sens["s_it_p"]

    # Stack thermal sensitivities and baselines
    has_lines = len(base_net.line) > 0
    has_trafo = len(base_net.trafo) > 0

    # Power-factor → reactive coupling: q = p * tan(phi)
    tan_phi_exp = math.tan(math.acos(max(min(pf_export, 1.0), 1e-6)))
    tan_phi_imp = math.tan(math.acos(max(min(pf_import, 1.0), 1e-6)))

    time_series: List[Dict] = []
    per_bus_rows: List[Dict] = []
    bus_agg: Dict[int, Dict[str, List[float]]] = {
        b: {"import": [], "export": []} for b in target_buses
    }

    net_t = copy.deepcopy(base_net)
    for t, scale in enumerate(profile):
        net_t.load.p_mw = base_load_p * scale
        net_t.load.q_mvar = base_load_q * scale
        if has_sgen and apply_gen_profile:
            net_t.sgen.p_mw = base_sgen_p * gen_profile[t]

        if not _run_pf(net_t):
            time_series.append({
                "time_step": t, "hour": t, "scale": round(float(scale), 3),
                "total_import_mw": 0.0, "total_export_mw": 0.0,
                "min_voltage": None, "max_voltage": None,
                "max_loading_percent": None, "feasible_base": False,
            })
            for b in target_buses:
                per_bus_rows.append({
                    "bus": int(b), "time_step": t,
                    "import_mw": 0.0, "export_mw": 0.0,
                })
                bus_agg[b]["import"].append(0.0)
                bus_agg[b]["export"].append(0.0)
            if progress_cb:
                progress_cb({
                    "phase": "step", "step": t + 1, "n_steps": n_steps,
                    "total_import_mw": 0.0, "total_export_mw": 0.0,
                    "min_voltage": None, "max_voltage": None,
                })
            continue

        v_t = net_t.res_bus.vm_pu.values
        line_t = (
            net_t.res_line.loading_percent.values if has_lines else np.zeros(0)
        )
        trafo_t = (
            net_t.res_trafo.loading_percent.values if has_trafo else np.zeros(0)
        )
        base_min_v = float(np.nanmin(v_t)) if np.isfinite(v_t).any() else 0.0
        base_max_v = float(np.nanmax(v_t)) if np.isfinite(v_t).any() else 0.0
        base_max_loading = 0.0
        if has_lines:
            base_max_loading = max(base_max_loading, float(np.nanmax(line_t)) if np.isfinite(line_t).any() else 0.0)
        if has_trafo:
            base_max_loading = max(base_max_loading, float(np.nanmax(trafo_t)) if np.isfinite(trafo_t).any() else 0.0)
        base_feasible = (
            base_min_v >= v_min - 1e-6 and base_max_v <= v_max + 1e-6
            and base_max_loading <= thermal_limit_percent + 1e-6
        )

        total_imp = 0.0
        total_exp = 0.0
        for j, b in enumerate(target_buses):
            if not base_feasible:
                imp_mw, exp_mw = 0.0, 0.0
            else:
                ceiling = _ceiling_for(b)
                # Export: inject +p MW, q = p*tan_phi_exp (capacitive ≈ 0 if pf=1)
                export_v_sens = s_vp[:, j] + tan_phi_exp * s_vq[:, j]
                exp_v = _bounded_linear_limit(
                    v_t, export_v_sens,
                    upper=v_max, lower=v_min,
                    ceiling_mw=ceiling,
                )
                exp_th = ceiling
                if has_lines:
                    exp_th = min(exp_th, _thermal_linear_limit(
                        s_il_p, line_t, j, thermal_limit_percent, ceiling,
                    ))
                if has_trafo:
                    exp_th = min(exp_th, _thermal_linear_limit(
                        s_it_p, trafo_t, j, thermal_limit_percent, ceiling,
                    ))
                exp_mw = max(0.0, min(exp_v, exp_th))

                # Import: consume +p MW (= inject -p), q = -p*tan_phi_imp
                # Equivalent voltage sensitivity for import = -(s_vp + tan_phi_imp*s_vq)
                import_v_sens = -(s_vp[:, j] + tan_phi_imp * s_vq[:, j])
                imp_v = _bounded_linear_limit(
                    v_t, import_v_sens,
                    upper=v_max, lower=v_min,
                    ceiling_mw=ceiling,
                )
                imp_th = ceiling
                if has_lines:
                    imp_th = min(imp_th, _thermal_linear_limit(
                        s_il_p, line_t, j, thermal_limit_percent, ceiling,
                    ))
                if has_trafo:
                    imp_th = min(imp_th, _thermal_linear_limit(
                        s_it_p, trafo_t, j, thermal_limit_percent, ceiling,
                    ))
                imp_mw = max(0.0, min(imp_v, imp_th))

            per_bus_rows.append({
                "bus": int(b), "time_step": t,
                "import_mw": round(float(imp_mw), 3),
                "export_mw": round(float(exp_mw), 3),
            })
            bus_agg[b]["import"].append(imp_mw)
            bus_agg[b]["export"].append(exp_mw)
            total_imp += imp_mw
            total_exp += exp_mw

        time_series.append({
            "time_step": t, "hour": t, "scale": round(float(scale), 3),
            "total_import_mw": round(total_imp, 3),
            "total_export_mw": round(total_exp, 3),
            "min_voltage": round(base_min_v, 4),
            "max_voltage": round(base_max_v, 4),
            "max_loading_percent": round(base_max_loading, 2),
            "feasible_base": bool(base_feasible),
        })

        if progress_cb:
            progress_cb({
                "phase": "step", "step": t + 1, "n_steps": n_steps,
                "total_import_mw": round(total_imp, 3),
                "total_export_mw": round(total_exp, 3),
                "min_voltage": round(base_min_v, 4),
                "max_voltage": round(base_max_v, 4),
            })

    bus_summary = []
    for b in target_buses:
        imps = bus_agg[b]["import"]
        exps = bus_agg[b]["export"]
        bus_summary.append({
            "bus": int(b),
            "avg_import_mw": round(sum(imps) / max(len(imps), 1), 3),
            "avg_export_mw": round(sum(exps) / max(len(exps), 1), 3),
            "min_import_mw": round(min(imps) if imps else 0.0, 3),
            "min_export_mw": round(min(exps) if exps else 0.0, 3),
            "max_import_mw": round(max(imps) if imps else 0.0, 3),
            "max_export_mw": round(max(exps) if exps else 0.0, 3),
        })

    meta = get_network_info(network_id)
    meta.update({
        "n_steps": n_steps,
        "v_min": v_min,
        "v_max": v_max,
        "profile": "synthetic_residential_24h" if use_synthetic_profile else "flat",
        "p_probe_max_mw": round(float(p_probe_max_mw), 3),
        "method": "linearized",
        "pf_export": pf_export,
        "pf_import": pf_import,
        "thermal_limit_percent": thermal_limit_percent,
        "gen_buses_only": bool(gen_buses_only),
        "target_buses": [int(b) for b in target_buses],
        "n_target_buses": len(target_buses),
    })
    if gen_buses_only:
        meta["nameplate_limit"] = bool(use_nameplate_limit)
        meta["gen_profile"] = "synthetic_pv_24h" if apply_gen_profile else "flat"

    return {
        "meta": meta,
        "time_series": time_series,
        "per_bus": per_bus_rows,
        "bus_summary": bus_summary,
    }
