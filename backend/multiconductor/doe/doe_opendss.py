"""OpenDSS equivalent DOE calculator for multiconductor MV networks.

This module converts a multiconductor (3-phase) network to an OpenDSS model
via :func:`opendss.tools.dss_converter.mc_net_to_opendss`, solves it
with DSS-Python, and computes a generator-bus Dynamic Operating Envelope by
probing each DER connection point with a test generator and bisecting the
maximum export/import that keeps every bus voltage within ``[v_min, v_max]``.

The result follows the same ``time_series`` / ``per_bus`` / ``bus_summary``
schema as the pandapower and multiconductor solvers so the benchmark can place
OpenDSS results side by side with the analytic engines. OpenDSS DOE here is
**voltage-constrained** (thermal limits are not enforced) — this is recorded in
the result metadata.
"""
from __future__ import annotations

import logging
import math
from typing import Callable, Dict, List, Optional, Tuple

from doe_service import (
    SYNTHETIC_DAILY_PROFILE,
    SYNTHETIC_PV_PROFILE,
    FLAT_PROFILE,
    get_mc_network,
    get_network_info,
    resample_profile,
)

logger = logging.getLogger(__name__)

_PROBE_PREFIX = "__doe_probe__"

# Per-unit voltage below which a bus is treated as de-energised (an islanded
# fragment or a floating un-served phase of a single-/split-phase device) and
# excluded from the voltage-band feasibility test, rather than counted as a
# violation. Buses at or above this carry meaningful service voltage.
_ENERGIZED_PU = 0.85

def opendss_available() -> bool:
    """Return True when DSS-Python and the MC->DSS converter are importable."""
    try:
        import dss  # noqa: F401
        _converter()
    except Exception:
        return False
    return True


def _converter():
    from opendss.tools.dss_converter import (  # type: ignore
        mc_net_to_opendss,
        _bus_name,
        _bus_vn_kv,
    )
    return mc_net_to_opendss, _bus_name, _bus_vn_kv


def _generator_buses(net) -> Tuple[List[int], Dict[int, float]]:
    """Return generator (sgen) bus indices and aggregate nameplate (MW)."""
    buses: List[int] = []
    nameplates: Dict[int, float] = {}
    for table_name in ("asymmetric_sgen", "sgen"):
        df = getattr(net, table_name, None)
        if df is None or len(df) == 0 or "bus" not in getattr(df, "columns", []):
            continue
        for _, row in df.iterrows():
            try:
                bus = int(row["bus"])
            except (TypeError, ValueError, KeyError):
                continue
            rating = None
            sn = row.get("sn_mva")
            try:
                sn = float(sn)
                if sn == sn and sn > 0:
                    rating = sn
            except (TypeError, ValueError):
                rating = None
            if rating is None:
                try:
                    rating = abs(float(row.get("p_mw", 0.0) or 0.0))
                except (TypeError, ValueError):
                    rating = 0.0
            nameplates[bus] = nameplates.get(bus, 0.0) + max(rating, 0.0)
    buses = sorted(nameplates)
    for bus in buses:
        nameplates[bus] = max(nameplates[bus], 1e-4)
    return buses, nameplates


def _voltage_extremes(circuit) -> Tuple[Optional[float], Optional[float]]:
    # Multiconductor MV feeders contain single-phase laterals and split-phase
    # service transformers. When such a node is declared with three phases, the
    # two unserved phases float to non-physical per-unit values (~0.3–0.7 pu)
    # that have no bearing on the DOE. Scanning every node (the old
    # ``AllBusVmagPu`` behaviour) lets those floating phases pin v_min below the
    # band and v_max above it, so the base point is always "infeasible" and the
    # whole OpenDSS envelope collapses to zero. The faithful measure is each
    # bus's *served* voltage (its strongest energised phase); de-energised
    # fragments below the energisation floor are islanded and excluded, exactly
    # as the pandapower path drops NaN/zero buses.
    served: List[float] = []
    try:
        for bus_name in circuit.AllBusNames:
            circuit.SetActiveBus(bus_name)
            phase_pu = [v for v in circuit.ActiveBus.puVmagAngle[0::2] if v and v > 0.01]
            if not phase_pu:
                continue
            bus_v = max(phase_pu)
            if bus_v >= _ENERGIZED_PU:
                served.append(bus_v)
    except Exception:
        try:
            served = [v for v in circuit.AllBusVmagPu if v and v >= _ENERGIZED_PU]
        except Exception:
            return None, None
    if not served:
        return None, None
    return float(min(served)), float(max(served))


def calculate_doe_opendss(
    network_id: str,
    n_steps: int = 24,
    v_min: float = 0.95,
    v_max: float = 1.05,
    use_synthetic_profile: bool = True,
    apply_gen_profile: bool = True,
    use_nameplate_limit: bool = True,
    p_probe_max_mw: Optional[float] = None,
    max_bisect_iter: int = 9,
    progress_cb: Optional[Callable[[dict], None]] = None,
) -> Dict:
    """Compute a generator-bus DOE on the OpenDSS equivalent of an MV network.

    Loads are scaled with the residential day curve and existing DERs with the
    solar PV curve. Each generator bus is probed with a 3-phase test generator
    and its export/import headroom is found by bisection against the voltage
    band, capped at the generator nameplate when ``use_nameplate_limit`` is set.
    """
    import dss  # local import so a missing engine degrades gracefully

    mc_net_to_opendss, bus_name_fn, bus_kv_fn = _converter()
    base_net = get_mc_network(network_id)
    gen_buses, nameplates = _generator_buses(base_net)

    info: Dict = {}
    try:
        info = get_network_info(network_id)
    except Exception:
        info = {}

    # --- Build and compile the circuit once ---------------------------------
    script = mc_net_to_opendss(base_net)
    engine = dss.DSS
    engine.ClearAll()
    engine.Text.Command = "set DefaultBaseFrequency=%g" % float(getattr(base_net, "f_hz", 60) or 60)
    engine.Text.Command = "Compile [%s]" % _write_temp_script(script)
    circuit = engine.ActiveCircuit
    solution = circuit.Solution
    solution.Mode = 0  # snapshot

    # Capture base kW for loads and existing generators (PV) before adding probes.
    load_base = _element_base_kw(circuit.Loads)
    gen_base = _element_base_kw(circuit.Generators)

    # Map each generator bus to a DSS bus name + nominal kV, and create one
    # disabled probe generator per generator bus.
    probe_for_bus: Dict[int, str] = {}
    for bus_idx in gen_buses:
        try:
            dss_bus = str(bus_name_fn(base_net, bus_idx)).replace(" ", "_").replace(".", "_")
            kv = float(bus_kv_fn(base_net, bus_idx))
        except Exception:
            continue
        if kv <= 0:
            kv = 12.47
        probe_name = f"{_PROBE_PREFIX}{bus_idx}"
        engine.Text.Command = (
            f"New Generator.{probe_name} bus1={dss_bus}.1.2.3 phases=3 "
            f"kV={kv:.6g} kW=0 PF=1 model=1 conn=wye enabled=no"
        )
        probe_for_bus[bus_idx] = probe_name

    # --- Profiles -----------------------------------------------------------
    load_profile = resample_profile(
        SYNTHETIC_DAILY_PROFILE[:] if use_synthetic_profile else FLAT_PROFILE[:],
        n_steps,
    )
    if apply_gen_profile:
        pv_profile = resample_profile(
            SYNTHETIC_PV_PROFILE[:] if use_synthetic_profile else FLAT_PROFILE[:],
            n_steps,
        )
    else:
        pv_profile = [1.0] * n_steps

    def _ceiling_for(bus_idx: int) -> float:
        if use_nameplate_limit:
            return float(nameplates.get(bus_idx, p_probe_max_mw or 1.0))
        return float(p_probe_max_mw or max(nameplates.get(bus_idx, 1.0) * 4.0, 1.0))

    def _solve() -> bool:
        try:
            solution.Solve()
            return bool(solution.Converged)
        except Exception:
            return False

    def _feasible_with_probe(probe_name: str, kw: float) -> bool:
        engine.Text.Command = f"Edit Generator.{probe_name} enabled=yes kW={kw:.6g}"
        if not _solve():
            return False
        vmin, vmax = _voltage_extremes(circuit)
        if vmin is None or vmax is None:
            return False
        return (vmin >= v_min - 1e-6) and (vmax <= v_max + 1e-6)

    def _bisect(probe_name: str, sign: float, ceiling_mw: float) -> float:
        ceiling_kw = ceiling_mw * 1000.0
        if ceiling_kw <= 0:
            return 0.0
        if _feasible_with_probe(probe_name, sign * ceiling_kw):
            return ceiling_mw
        lo, hi = 0.0, ceiling_kw
        for _ in range(max_bisect_iter):
            mid = 0.5 * (lo + hi)
            if _feasible_with_probe(probe_name, sign * mid):
                lo = mid
            else:
                hi = mid
        return lo / 1000.0

    if progress_cb:
        progress_cb({"phase": "start", "n_steps": n_steps, "n_load_buses": len(gen_buses)})

    time_series: List[Dict] = []
    per_bus_rows: List[Dict] = []
    bus_agg: Dict[int, Dict[str, List[float]]] = {b: {"import": [], "export": []} for b in gen_buses}

    for t in range(n_steps):
        # Scale loads and PV generators for this hour.
        _scale_elements(engine, "Load", load_base, load_profile[t])
        _scale_elements(engine, "Generator", gen_base, pv_profile[t])
        # Disable all probes before measuring the base operating point.
        for probe_name in probe_for_bus.values():
            engine.Text.Command = f"Edit Generator.{probe_name} enabled=no kW=0"

        base_ok = _solve()
        vmin, vmax = _voltage_extremes(circuit)
        base_feasible = (
            base_ok and vmin is not None and vmax is not None
            and vmin >= v_min - 1e-6 and vmax <= v_max + 1e-6
        )

        total_imp = 0.0
        total_exp = 0.0
        for bus_idx in gen_buses:
            probe_name = probe_for_bus.get(bus_idx)
            if probe_name is None or not base_feasible:
                imp = exp = 0.0
            else:
                ceiling = _ceiling_for(bus_idx)
                exp = _bisect(probe_name, +1.0, ceiling)
                imp = _bisect(probe_name, -1.0, ceiling)
                engine.Text.Command = f"Edit Generator.{probe_name} enabled=no kW=0"
            per_bus_rows.append({
                "bus": int(bus_idx), "time_step": t,
                "import_mw": round(float(imp), 4),
                "export_mw": round(float(exp), 4),
            })
            bus_agg[bus_idx]["import"].append(imp)
            bus_agg[bus_idx]["export"].append(exp)
            total_imp += imp
            total_exp += exp

        time_series.append({
            "time_step": t, "hour": t, "scale": round(float(load_profile[t]), 3),
            "total_import_mw": round(total_imp, 4),
            "total_export_mw": round(total_exp, 4),
            "min_voltage": round(vmin, 4) if vmin is not None else None,
            "max_voltage": round(vmax, 4) if vmax is not None else None,
            "max_loading_percent": None,
            "feasible_base": bool(base_feasible),
        })

        if progress_cb:
            progress_cb({
                "phase": "step", "step": t + 1, "n_steps": n_steps,
                "total_import_mw": round(total_imp, 4),
                "total_export_mw": round(total_exp, 4),
                "min_voltage": round(vmin, 4) if vmin is not None else None,
                "max_voltage": round(vmax, 4) if vmax is not None else None,
            })

    bus_summary = []
    for bus_idx in gen_buses:
        imps = bus_agg[bus_idx]["import"]
        exps = bus_agg[bus_idx]["export"]
        bus_summary.append({
            "bus": int(bus_idx),
            "avg_import_mw": round(sum(imps) / max(len(imps), 1), 4),
            "avg_export_mw": round(sum(exps) / max(len(exps), 1), 4),
            "min_import_mw": round(min(imps) if imps else 0.0, 4),
            "min_export_mw": round(min(exps) if exps else 0.0, 4),
            "max_import_mw": round(max(imps) if imps else 0.0, 4),
            "max_export_mw": round(max(exps) if exps else 0.0, 4),
        })

    meta = {
        "id": network_id,
        "method": "opendss",
        "engine": "opendss",
        "result_kind": "timeseries",
        "n_bus": info.get("n_bus"),
        "n_line": info.get("n_line"),
        "n_steps": n_steps,
        "v_min": v_min,
        "v_max": v_max,
        "profile": "synthetic_residential_24h" if use_synthetic_profile else "flat",
        "gen_profile": "synthetic_pv_24h" if apply_gen_profile else "flat",
        "gen_buses_only": True,
        "nameplate_limit": bool(use_nameplate_limit),
        "target_buses": [int(b) for b in gen_buses],
        "n_target_buses": len(gen_buses),
        "constraints": "voltage_only",
    }

    return {
        "meta": meta,
        "time_series": time_series,
        "per_bus": per_bus_rows,
        "bus_summary": bus_summary,
        "engine": "opendss",
        "result_kind": "timeseries",
    }


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _write_temp_script(script: str) -> str:
    import tempfile
    import os
    fd, path = tempfile.mkstemp(suffix=".dss", prefix="doe_opendss_")
    with os.fdopen(fd, "w") as fh:
        fh.write(script)
    return path


def _element_base_kw(collection) -> Dict[str, float]:
    """Capture {element_name_lower: base_kW} for a DSS element collection."""
    base: Dict[str, float] = {}
    try:
        idx = collection.First
    except Exception:
        return base
    while idx > 0:
        try:
            name = str(collection.Name)
            kw = float(collection.kW)
            base[name.lower()] = kw
        except Exception:
            pass
        try:
            idx = collection.Next
        except Exception:
            break
    return base


def _scale_elements(engine, element_type: str, base_kw: Dict[str, float], scale: float) -> None:
    """Edit every element of ``element_type`` to ``base_kW * scale``."""
    for name, kw in base_kw.items():
        if name.startswith(_PROBE_PREFIX):
            continue
        engine.Text.Command = f"Edit {element_type}.{name} kW={kw * scale:.6g}"
