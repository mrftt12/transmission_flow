"""Model-free Dynamic Operating Envelope solver.

Treats the pandapower network as a black-box oracle: the only thing the
algorithm is allowed to do is *inject* a probe element and *observe* the
resulting bus voltages and line/trafo loadings. No Jacobian, no admittance
matrix, no sensitivity inversion, no OPF objective — only measurements.

Algorithm (per bus, per direction, per time step):
  1. Exploration. Draw N quasi-random samples of injection magnitude in the
     range [0, p_ceiling]. For each candidate, simulate the network and
     classify the measurement as feasible / infeasible (voltages within
     [v_min, v_max] and max loading <= 100 %).
  2. Refinement. Around the best feasible sample found in Phase 1, perform
     several rounds of *local* random sampling with a geometrically shrinking
     window, retaining the best feasible value.

The result is purely measurement-driven: it would work identically against a
real (instrumented) feeder where pandapower is replaced by SCADA polls.
"""
from __future__ import annotations

import copy
from typing import Callable, Dict, List, Optional, Tuple

import numpy as np
import pandapower as pp

from doe_service import (
    SYNTHETIC_DAILY_PROFILE,
    FLAT_PROFILE,
    _NETWORK_FACTORIES,
    get_network_copy,
    _run_pf,
    get_network_info,
    is_known_network,
)


# ---------------------------------------------------------------------------
# Black-box oracle
# ---------------------------------------------------------------------------

def _measure(
    net,
    bus_idx: int,
    p_mw: float,
    direction: str,
) -> Optional[Tuple[float, float, float]]:
    """Run the network simulator with a probe injection at `bus_idx`.

    Returns (v_min, v_max, max_loading_percent) — or None if the solver did
    not converge. The probe is removed before returning so the network state
    is unchanged for the caller.
    """
    if direction == "export":
        idx = pp.create_sgen(net, bus=int(bus_idx), p_mw=float(p_mw), q_mvar=0.0)
        table = "sgen"
    else:
        idx = pp.create_load(net, bus=int(bus_idx), p_mw=float(p_mw), q_mvar=0.0)
        table = "load"

    try:
        ok = _run_pf(net)
        if not ok:
            return None
        v_min = float(net.res_bus.vm_pu.min())
        v_max = float(net.res_bus.vm_pu.max())
        load_max = 0.0
        if len(net.line):
            load_max = max(load_max, float(net.res_line.loading_percent.max()))
        if len(net.trafo):
            load_max = max(load_max, float(net.res_trafo.loading_percent.max()))
        return v_min, v_max, load_max
    finally:
        getattr(net, table).drop(idx, inplace=True)


def _is_feasible(
    measurement: Optional[Tuple[float, float, float]],
    v_min: float,
    v_max: float,
    loading_max: float,
) -> bool:
    if measurement is None:
        return False
    vmin, vmax, lmax = measurement
    return (
        vmin >= v_min - 1e-6
        and vmax <= v_max + 1e-6
        and lmax <= loading_max + 1e-6
    )


def _adaptive_random_search(
    net,
    bus_idx: int,
    direction: str,
    v_min: float,
    v_max: float,
    loading_max: float,
    p_ceiling: float,
    rng: np.random.Generator,
    n_explore: int = 6,
    n_refine_rounds: int = 3,
    n_refine_samples: int = 4,
    p_prev: Optional[float] = None,
) -> float:
    """Locate the largest feasible probe magnitude via black-box sampling.

    Uses an optimized bisection search with temporal warm-start and short-circuiting
    to minimize the number of power flow evaluations.
    """
    if p_ceiling <= 0:
        return 0.0

    # Helper to check feasibility of a given active power injection
    def feasible(p: float) -> bool:
        if p <= 1e-6:
            return True
        m = _measure(net, bus_idx, p, direction)
        return _is_feasible(m, v_min, v_max, loading_max)

    # 1. Short-circuit: check if upper bound is feasible
    if feasible(p_ceiling):
        return p_ceiling

    # 2. Choose search range based on previous step's solution (temporal warm-start)
    lo, hi = 0.0, p_ceiling
    max_iter = 6  # 6 iterations reduces interval by 64x

    if p_prev is not None and 0.0 < p_prev < p_ceiling:
        if feasible(p_prev):
            lo = p_prev
        else:
            hi = p_prev
        max_iter = 5  # Reduce iterations because the search interval is smaller

    # 3. Perform bisection search
    for _ in range(max_iter):
        mid = 0.5 * (lo + hi)
        if feasible(mid):
            lo = mid
        else:
            hi = mid

    return lo


# ---------------------------------------------------------------------------
# Public solver
# ---------------------------------------------------------------------------

def _resample_profile(profile: List[float], n: int) -> List[float]:
    if n == len(profile):
        return profile[:]
    xs = np.linspace(0, len(profile) - 1, n)
    return list(np.interp(xs, np.arange(len(profile)), np.array(profile)))


def calculate_doe_model_free(
    network_id: str,
    n_steps: int = 24,
    v_min: float = 0.95,
    v_max: float = 1.05,
    use_synthetic_profile: bool = True,
    p_probe_max_mw: Optional[float] = None,
    thermal_limit_percent: float = 100.0,
    seed: int = 1234,
    n_explore: int = 6,
    n_refine_rounds: int = 3,
    n_refine_samples: int = 4,
    progress_cb: Optional[Callable[[dict], None]] = None,
) -> Dict:
    """Model-free DOE: pure black-box adaptive random search."""
    if not is_known_network(network_id):
        raise ValueError(f"Unknown network: {network_id}")

    base_net = get_network_copy(network_id)
    if not _run_pf(base_net):
        raise RuntimeError("Baseline power flow failed on this network.")

    base_load_p = base_net.load.p_mw.copy()
    base_load_q = base_net.load.q_mvar.copy()
    load_buses = sorted({int(b) for b in base_net.load.bus.tolist()})
    total_load_mw = float(base_net.load.p_mw.sum())
    if p_probe_max_mw is None:
        p_probe_max_mw = max(5.0, min(500.0, total_load_mw * 1.0))

    if use_synthetic_profile:
        profile = SYNTHETIC_DAILY_PROFILE[:]
    else:
        profile = FLAT_PROFILE[:]
    profile = _resample_profile(profile, n_steps)

    rng = np.random.default_rng(seed)

    if progress_cb:
        progress_cb({
            "phase": "start", "n_steps": n_steps,
            "n_load_buses": len(load_buses),
        })

    time_series: List[Dict] = []
    per_bus_rows: List[Dict] = []
    bus_agg: Dict[int, Dict[str, List[float]]] = {
        b: {"import": [], "export": []} for b in load_buses
    }

    net_t = copy.deepcopy(base_net)
    for t, scale in enumerate(profile):
        net_t.load.p_mw = base_load_p * scale
        net_t.load.q_mvar = base_load_q * scale

        if not _run_pf(net_t):
            time_series.append({
                "time_step": t, "hour": t, "scale": round(float(scale), 3),
                "total_import_mw": 0.0, "total_export_mw": 0.0,
                "min_voltage": None, "max_voltage": None,
                "max_loading_percent": None, "feasible_base": False,
            })
            for b in load_buses:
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
        line_t = net_t.res_line.loading_percent.values if len(net_t.line) else np.zeros(0)
        trafo_t = net_t.res_trafo.loading_percent.values if len(net_t.trafo) else np.zeros(0)
        base_min_v = float(v_t.min())
        base_max_v = float(v_t.max())
        base_max_loading = 0.0
        if len(net_t.line):
            base_max_loading = max(base_max_loading, float(line_t.max()))
        if len(net_t.trafo):
            base_max_loading = max(base_max_loading, float(trafo_t.max()))
        base_feasible = (
            base_min_v >= v_min - 1e-6 and base_max_v <= v_max + 1e-6
            and base_max_loading <= thermal_limit_percent + 1e-6
        )

        total_imp = 0.0
        total_exp = 0.0
        for b in load_buses:
            if base_feasible:
                prev_exp = bus_agg[b]["export"][-1] if bus_agg[b]["export"] else None
                prev_imp = bus_agg[b]["import"][-1] if bus_agg[b]["import"] else None

                exp_mw = _adaptive_random_search(
                    net_t, b, "export", v_min, v_max,
                    thermal_limit_percent, p_probe_max_mw, rng,
                    n_explore=n_explore,
                    n_refine_rounds=n_refine_rounds,
                    n_refine_samples=n_refine_samples,
                    p_prev=prev_exp,
                )
                imp_mw = _adaptive_random_search(
                    net_t, b, "import", v_min, v_max,
                    thermal_limit_percent, p_probe_max_mw, rng,
                    n_explore=n_explore,
                    n_refine_rounds=n_refine_rounds,
                    n_refine_samples=n_refine_samples,
                    p_prev=prev_imp,
                )
            else:
                imp_mw, exp_mw = 0.0, 0.0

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
    for b in load_buses:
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
        "method": "model_free",
        "thermal_limit_percent": thermal_limit_percent,
        "model_free_params": {
            "seed": seed,
            "n_explore": n_explore,
            "n_refine_rounds": n_refine_rounds,
            "n_refine_samples": n_refine_samples,
        },
    })

    return {
        "meta": meta,
        "time_series": time_series,
        "per_bus": per_bus_rows,
        "bus_summary": bus_summary,
    }
