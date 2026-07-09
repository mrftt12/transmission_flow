"""OPF-based Dynamic Operating Envelope solver.

For each time step we run TWO non-linear AC-OPFs:
  1. EXPORT: a controllable static-generator probe is added at every load bus
     with a `cp1_eur_per_mw = -1` cost — OPF maximises Σ p_sgen subject to
     voltage and thermal constraints.
  2. IMPORT: a controllable load probe is added at every load bus, cost
     `cp1_eur_per_mw = -1` (reward consumption) — OPF maximises Σ p_load.

Each OPF jointly satisfies all bus constraints, so the resulting per-bus
headroom is the Pareto-optimal allocation rather than the conservative
single-bus search of the iterative solver. Inter-bus coupling is fully
modelled.

Output schema matches the iterative / linearized solvers (`meta`,
`time_series`, `per_bus`, `bus_summary`).
"""
from __future__ import annotations

import copy
from typing import Callable, Dict, List, Optional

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


def _resample_profile(profile: List[float], n: int) -> List[float]:
    if n == len(profile):
        return profile[:]
    xs = np.linspace(0, len(profile) - 1, n)
    return list(np.interp(xs, np.arange(len(profile)), np.array(profile)))


def _prepare_opf_network(net, v_min: float, v_max: float,
                        thermal_limit_percent: float = 100.0) -> None:
    """Set voltage/thermal limits and neutralise existing costs in-place."""
    # Voltage band — apply to all buses
    net.bus["min_vm_pu"] = v_min
    net.bus["max_vm_pu"] = v_max
    # Thermal limits
    if len(net.line):
        net.line["max_loading_percent"] = thermal_limit_percent
    if len(net.trafo):
        net.trafo["max_loading_percent"] = thermal_limit_percent
    # Wipe existing costs (they were calibrated for IEEE economic dispatch and
    # would dominate the DOE objective). DOE objective should only weight the
    # probe elements.
    if len(net.poly_cost):
        net.poly_cost["cp0_eur"] = 0.0
        net.poly_cost["cp1_eur_per_mw"] = 0.0
        net.poly_cost["cp2_eur_per_mw2"] = 0.0
        if "cq0_eur" in net.poly_cost.columns:
            net.poly_cost["cq0_eur"] = 0.0
            net.poly_cost["cq1_eur_per_mvar"] = 0.0
            net.poly_cost["cq2_eur_per_mvar2"] = 0.0
    # Existing generators must have reasonable p_min/p_max for OPF; pandapower
    # sample networks already supply these.


def _opf_envelope_step(net, load_buses: List[int], direction: str,
                       p_max_mw: float) -> Dict[int, float]:
    """Run a single OPF with controllable probes at every load bus.

    Returns dict {bus_idx: optimal_probe_mw}. On failure returns all zeros.
    """
    n_local = copy.deepcopy(net)
    probe_map: List[tuple] = []  # (probe_element_index, bus_idx)
    for b in load_buses:
        if direction == "export":
            idx = pp.create_sgen(
                n_local, bus=int(b), p_mw=0.0, controllable=True,
                min_p_mw=0.0, max_p_mw=p_max_mw,
                min_q_mvar=-0.3 * p_max_mw, max_q_mvar=0.3 * p_max_mw,
                name=f"_doe_probe_exp_{b}",
            )
            pp.create_poly_cost(n_local, element=idx, et="sgen",
                                cp1_eur_per_mw=-1.0)
        else:  # import
            idx = pp.create_load(
                n_local, bus=int(b), p_mw=0.0, controllable=True,
                min_p_mw=0.0, max_p_mw=p_max_mw,
                min_q_mvar=0.0, max_q_mvar=0.0,
                name=f"_doe_probe_imp_{b}",
            )
            pp.create_poly_cost(n_local, element=idx, et="load",
                                cp1_eur_per_mw=-1.0)
        probe_map.append((idx, int(b)))

    out: Dict[int, float] = {b: 0.0 for b in load_buses}
    try:
        pp.runopp(n_local, numba=False, verbose=False)
    except Exception:
        return out

    res_table = n_local.res_sgen if direction == "export" else n_local.res_load
    for idx, bus in probe_map:
        try:
            out[bus] = float(res_table.at[idx, "p_mw"])
        except Exception:
            out[bus] = 0.0
    return out


def calculate_doe_opf(
    network_id: str,
    n_steps: int = 24,
    v_min: float = 0.95,
    v_max: float = 1.05,
    use_synthetic_profile: bool = True,
    p_probe_max_mw: Optional[float] = None,
    thermal_limit_percent: float = 100.0,
    progress_cb: Optional[Callable[[dict], None]] = None,
) -> Dict:
    if not is_known_network(network_id):
        raise ValueError(f"Unknown network: {network_id}")

    base_net = get_network_copy(network_id)
    if not _run_pf(base_net):
        raise RuntimeError("Baseline power flow failed on this network.")

    _prepare_opf_network(base_net, v_min, v_max, thermal_limit_percent)

    base_load_p = base_net.load.p_mw.copy()
    base_load_q = base_net.load.q_mvar.copy()
    load_buses = sorted({int(b) for b in base_net.load.bus.tolist()})
    total_load_mw = float(base_net.load.p_mw.sum())
    if p_probe_max_mw is None:
        p_probe_max_mw = max(50.0, min(2000.0, total_load_mw * 2.0))

    if use_synthetic_profile:
        profile = SYNTHETIC_DAILY_PROFILE[:]
    else:
        profile = FLAT_PROFILE[:]
    profile = _resample_profile(profile, n_steps)

    if progress_cb:
        progress_cb({"phase": "start", "n_steps": n_steps,
                     "n_load_buses": len(load_buses)})

    time_series: List[Dict] = []
    per_bus_rows: List[Dict] = []
    bus_agg: Dict[int, Dict[str, List[float]]] = {
        b: {"import": [], "export": []} for b in load_buses
    }

    net_t = copy.deepcopy(base_net)
    for t, scale in enumerate(profile):
        net_t.load.p_mw = base_load_p * scale
        net_t.load.q_mvar = base_load_q * scale

        # Baseline PF for reporting voltage/loading
        base_feasible = True
        try:
            pp.runpp(net_t, numba=False)
            base_min_v = float(net_t.res_bus.vm_pu.min())
            base_max_v = float(net_t.res_bus.vm_pu.max())
            base_max_loading = 0.0
            if len(net_t.line):
                base_max_loading = max(base_max_loading,
                                       float(net_t.res_line.loading_percent.max()))
            if len(net_t.trafo):
                base_max_loading = max(base_max_loading,
                                       float(net_t.res_trafo.loading_percent.max()))
        except Exception:
            base_feasible = False
            base_min_v = base_max_v = base_max_loading = None

        # Run OPF probes — one per direction; OPF itself enforces v_min/v_max
        # so we do not gate on base_feasible (OPF can shed/scale probes to 0
        # while existing loads remain pinned).
        export_map = _opf_envelope_step(net_t, load_buses, "export", p_probe_max_mw)
        import_map = _opf_envelope_step(net_t, load_buses, "import", p_probe_max_mw)

        total_exp = 0.0
        total_imp = 0.0
        for b in load_buses:
            imp = max(0.0, float(import_map.get(b, 0.0)))
            exp = max(0.0, float(export_map.get(b, 0.0)))
            per_bus_rows.append({
                "bus": int(b), "time_step": t,
                "import_mw": round(imp, 3),
                "export_mw": round(exp, 3),
            })
            bus_agg[b]["import"].append(imp)
            bus_agg[b]["export"].append(exp)
            total_imp += imp
            total_exp += exp

        time_series.append({
            "time_step": t, "hour": t, "scale": round(float(scale), 3),
            "total_import_mw": round(total_imp, 3),
            "total_export_mw": round(total_exp, 3),
            "min_voltage": round(base_min_v, 4) if base_min_v is not None else None,
            "max_voltage": round(base_max_v, 4) if base_max_v is not None else None,
            "max_loading_percent": round(base_max_loading, 2)
                if base_max_loading is not None else None,
            "feasible_base": bool(base_feasible),
        })

        if progress_cb:
            progress_cb({
                "phase": "step", "step": t + 1, "n_steps": n_steps,
                "total_import_mw": round(total_imp, 3),
                "total_export_mw": round(total_exp, 3),
                "min_voltage": round(base_min_v, 4) if base_min_v is not None else None,
                "max_voltage": round(base_max_v, 4) if base_max_v is not None else None,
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
        "method": "opf",
        "thermal_limit_percent": thermal_limit_percent,
    })

    return {
        "meta": meta,
        "time_series": time_series,
        "per_bus": per_bus_rows,
        "bus_summary": bus_summary,
    }
