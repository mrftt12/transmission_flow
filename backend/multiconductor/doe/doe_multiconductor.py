"""Adapter exposing the 3-phase (multiconductor) DOE engine to the API.

The root-level :mod:`doe_engine` computes per-phase Dynamic Operating Envelopes
on multiconductor networks (and, via its pandapower fallback, on balanced
networks too). This module wraps those four algorithms behind a single
``run_mc_doe`` entry point, loads the requested network through
:mod:`doe_service`, and converts each per-phase calculation into the shared
time-series schema used by the pandapower solvers.
"""
from __future__ import annotations

import copy
import logging
from typing import Callable, Dict, List, Optional, Tuple

from doe_service import (
    FLAT_PROFILE,
    SYNTHETIC_DAILY_PROFILE,
    SYNTHETIC_PV_PROFILE,
    get_mc_network,
    get_network_kind,
    get_network_info,
)

logger = logging.getLogger(__name__)

# Method id -> (doe_engine function name, human label, short description)
MC_ALGORITHMS: Dict[str, Dict[str, str]] = {
    "aimd": {
        "function": "compute_doe",
        "label": "AIMD (decentralised)",
        "sub": "Additive-increase / multiplicative-decrease · per-phase",
        "algorithm": "aimd",
    },
    "linearized_pf": {
        "function": "compute_doe_linearized_power_flow",
        "label": "Linearised PF (3-phase)",
        "sub": "LinDistFlow sensitivities · per-phase",
        "algorithm": "linearized_power_flow",
    },
    "icnn": {
        "function": "compute_doe_icnn",
        "label": "ICNN (convex surrogate)",
        "sub": "Input-convex network feasibility oracle · per-phase",
        "algorithm": "icnn",
    },
    "traditional": {
        "function": "compute_doe_traditional",
        "label": "Traditional OE (proportional)",
        "sub": "Team-Nando OE1-Ideal port · per-phase",
        "algorithm": "traditional",
    },
}


def is_mc_method(method: str) -> bool:
    return method in MC_ALGORITHMS


def _load_doe_engine():
    import doe_engine  # imported lazily so a missing multiconductor pkg degrades gracefully
    return doe_engine


def _resample_profile(profile: List[float], n_steps: int) -> List[float]:
    if n_steps == len(profile):
        return profile[:]
    if n_steps <= 1:
        return [float(profile[0])]

    last = len(profile) - 1
    values: List[float] = []
    for i in range(n_steps):
        x = (i * last) / (n_steps - 1)
        lo = int(x)
        hi = min(lo + 1, last)
        frac = x - lo
        values.append(float(profile[lo] + (profile[hi] - profile[lo]) * frac))
    return values


def _scale_loads(net, scale: float) -> None:
    for table_name in ("load", "asymmetric_load"):
        df = getattr(net, table_name, None)
        if df is None or len(df) == 0:
            continue
        for col in ("p_mw", "q_mvar"):
            if col not in df.columns:
                continue
            df[col] = df[col] * scale


def _scale_sgens(net, scale: float, base: Dict[str, object]) -> None:
    """Scale generator active power by ``scale`` relative to a captured base."""
    for table_name in ("sgen", "asymmetric_sgen"):
        df = getattr(net, table_name, None)
        if df is None or len(df) == 0 or "p_mw" not in getattr(df, "columns", []):
            continue
        original = base.get(table_name)
        if original is None:
            continue
        df["p_mw"] = original * scale


def _capture_sgen_base(net) -> Dict[str, object]:
    base: Dict[str, object] = {}
    for table_name in ("sgen", "asymmetric_sgen"):
        df = getattr(net, table_name, None)
        if df is None or len(df) == 0 or "p_mw" not in getattr(df, "columns", []):
            continue
        base[table_name] = df["p_mw"].copy()
    return base


def _generator_buses_and_nameplates(net) -> Tuple[set, Dict[int, float]]:
    """Return generator (sgen) buses and aggregate nameplate (MW) per bus for a
    multiconductor network. Nameplate uses ``sn_mva`` with ``p_mw`` fallback."""
    buses: set = set()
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
            buses.add(bus)
            rating = None
            sn = row.get("sn_mva")
            try:
                sn = float(sn)
                if sn == sn and sn > 0:  # not NaN, positive
                    rating = sn
            except (TypeError, ValueError):
                rating = None
            if rating is None:
                try:
                    rating = abs(float(row.get("p_mw", 0.0) or 0.0))
                except (TypeError, ValueError):
                    rating = 0.0
            nameplates[bus] = nameplates.get(bus, 0.0) + max(rating, 0.0)
    return buses, nameplates


def _restrict_to_generator_buses(
    bus_results: List[Dict],
    gen_buses: set,
    nameplates: Optional[Dict[int, float]],
) -> List[Dict]:
    """Keep only the per-bus DOE entries at generator buses, optionally capping
    each bus (and its phases) at the generator nameplate rating in MW.

    The per-phase ceiling is the bus nameplate shared across its active phases
    so the aggregated export/import never exceeds the installed capacity.
    """
    restricted: List[Dict] = []
    for bus in bus_results:
        try:
            bus_idx = int(bus.get("busIdx"))
        except (TypeError, ValueError):
            continue
        if bus_idx not in gen_buses:
            continue

        entry = dict(bus)
        if nameplates is not None:
            cap = float(nameplates.get(bus_idx, 0.0))
            phases = entry.get("phases") or []
            phase_cap = cap / max(len(phases), 1) if phases else cap
            new_phases = []
            for ph in phases:
                ph = dict(ph)
                ph["maxExportMw"] = round(min(float(ph.get("maxExportMw", 0.0)), phase_cap), 4)
                ph["maxImportMw"] = round(min(float(ph.get("maxImportMw", 0.0)), phase_cap), 4)
                new_phases.append(ph)
            if new_phases:
                entry["phases"] = new_phases
                entry["totalExportMw"] = round(sum(p["maxExportMw"] for p in new_phases), 4)
                entry["totalImportMw"] = round(sum(p["maxImportMw"] for p in new_phases), 4)
            else:
                entry["totalExportMw"] = round(min(float(entry.get("totalExportMw", 0.0)), cap), 4)
                entry["totalImportMw"] = round(min(float(entry.get("totalImportMw", 0.0)), cap), 4)
        restricted.append(entry)
    return restricted


def _mc_participant_count(net) -> int:
    buses = set()
    for table_name in ("asymmetric_load", "load", "asymmetric_sgen", "sgen"):
        df = getattr(net, table_name, None)
        if df is None or len(df) == 0 or "bus" not in getattr(df, "columns", []):
            continue
        try:
            buses.update(int(b) for b in df["bus"].tolist())
        except (TypeError, ValueError):
            continue
    return len(buses)


def _summary_value(summary: Dict, key: str, default=0.0):
    value = summary.get(key, default)
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _participant_phase_count(net) -> int:
    phases = set()

    def _add(bus_idx: int, phase: Optional[int] = None) -> None:
        if phase is None:
            phases.update((int(bus_idx), ph) for ph in (0, 1, 2))
        else:
            phases.add((int(bus_idx), int(phase)))

    for table_name in ("asymmetric_load", "load", "asymmetric_sgen", "sgen"):
        df = getattr(net, table_name, None)
        if df is None or len(df) == 0 or "bus" not in getattr(df, "columns", []):
            continue
        for raw_idx, row in df.iterrows():
            bus = row.get("bus")
            if bus is None:
                continue
            try:
                bus_idx = int(bus)
            except (TypeError, ValueError):
                continue
            if isinstance(raw_idx, tuple) and len(raw_idx) >= 2:
                try:
                    _add(bus_idx, int(raw_idx[1]))
                except (TypeError, ValueError):
                    _add(bus_idx)
            else:
                _add(bus_idx)

    return len(phases)


def _load_based_bus_ceiling_mw(
    *,
    network_kind: str,
    info: Dict,
    participant_count: int,
    p_probe_max_mw: Optional[float],
) -> float:
    if p_probe_max_mw is not None:
        try:
            return max(float(p_probe_max_mw), 0.0)
        except (TypeError, ValueError):
            pass

    total_load_mw = _summary_value(info, "total_load_mw")
    if network_kind == "pandapower":
        # Match the balanced pandapower DOE probe ceiling so the same network
        # does not differ by orders of magnitude only because it uses the
        # multiconductor engine.
        return max(5.0, min(200.0, total_load_mw * 0.5))

    if total_load_mw <= 0 or participant_count <= 0:
        return 0.014

    avg_load_mw = total_load_mw / participant_count
    return min(
        max(avg_load_mw * 2.0, 0.002),
        max(avg_load_mw * 5.0, 0.01),
    )


def _engine_probe_settings(
    *,
    method: str,
    network_kind: str,
    info: Dict,
    participant_count: int,
    phase_count: int,
    p_probe_max_mw: Optional[float],
) -> Tuple[Dict, Dict]:
    bus_ceiling_mw = _load_based_bus_ceiling_mw(
        network_kind=network_kind,
        info=info,
        participant_count=participant_count,
        p_probe_max_mw=p_probe_max_mw,
    )
    avg_active_phases = max(1.0, min(3.0, phase_count / max(participant_count, 1)))
    phase_ceiling_mw = bus_ceiling_mw / avg_active_phases

    if method == "aimd":
        init_mw = max(phase_ceiling_mw / 20.0, 0.0001)
        engine_kwargs = {
            "init_export_mw": init_mw,
            "init_import_mw": init_mw,
            "alpha_mw": max(phase_ceiling_mw / 100.0, 0.0005),
            "max_iter": 120,
        }
    elif method in ("linearized_pf", "icnn"):
        engine_kwargs = {
            "max_export_mw": phase_ceiling_mw,
            "max_import_mw": phase_ceiling_mw,
        }
    elif method == "traditional":
        engine_kwargs = {
            "max_export_mw": bus_ceiling_mw,
            "max_import_mw": bus_ceiling_mw,
            "step_size_mw": max(bus_ceiling_mw / 200.0, 0.0005),
        }
    else:
        engine_kwargs = {}

    meta = {
        "p_probe_max_mw": round(float(bus_ceiling_mw), 6),
        "phase_probe_max_mw": round(float(phase_ceiling_mw), 6),
        "participant_bus_count": int(participant_count),
        "participant_phase_count": int(phase_count),
    }
    return engine_kwargs, meta


def run_mc_doe(
    method: str,
    network_id: str,
    n_steps: int = 24,
    v_min: float = 0.95,
    v_max: float = 1.05,
    use_synthetic_profile: bool = True,
    p_probe_max_mw: Optional[float] = None,
    thermal_limit_percent: float = 100.0,
    progress_cb: Optional[Callable[[dict], None]] = None,
    gen_buses_only: bool = False,
    apply_gen_profile: bool = False,
    use_nameplate_limit: bool = False,
) -> Dict:
    """Run a multiconductor (per-phase) DOE algorithm on a network.

    Returns the shared ``time_series`` schema. The final successful per-phase
    engine output is retained under ``snapshot`` for the detailed 3-phase table.

    When ``gen_buses_only`` is set, results are restricted to buses hosting a
    distributed generator; ``use_nameplate_limit`` caps each generator bus at
    its nameplate rating and ``apply_gen_profile`` scales generators by a solar
    PV day curve while loads follow the residential curve.
    """
    spec = MC_ALGORITHMS.get(method)
    if spec is None:
        raise ValueError(f"Unknown multiconductor method: {method}")

    try:
        base_net = get_mc_network(network_id)
    except ValueError:
        raise
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("Failed to load multiconductor network %s", network_id)
        raise RuntimeError(f"Failed to load network '{network_id}': {exc}") from exc

    doe_engine = _load_doe_engine()
    fn = getattr(doe_engine, spec["function"])

    try:
        network_kind = get_network_kind(network_id)
    except ValueError:
        network_kind = "multiconductor"

    info = {}
    try:
        info = get_network_info(network_id)
    except Exception:
        info = {}

    profile = SYNTHETIC_DAILY_PROFILE[:] if use_synthetic_profile else FLAT_PROFILE[:]
    profile = _resample_profile(profile, n_steps)
    if apply_gen_profile:
        gen_profile = _resample_profile(
            SYNTHETIC_PV_PROFILE[:] if use_synthetic_profile else FLAT_PROFILE[:],
            n_steps,
        )
    else:
        gen_profile = [1.0] * n_steps
    sgen_base = _capture_sgen_base(base_net)
    gen_buses, gen_nameplates = _generator_buses_and_nameplates(base_net)

    participant_count = _mc_participant_count(base_net)
    phase_count = _participant_phase_count(base_net)
    engine_kwargs, probe_meta = _engine_probe_settings(
        method=method,
        network_kind=network_kind,
        info=info,
        participant_count=participant_count,
        phase_count=phase_count,
        p_probe_max_mw=p_probe_max_mw,
    )

    if progress_cb:
        progress_cb({
            "phase": "start",
            "n_steps": n_steps,
            "n_load_buses": len(gen_buses) if gen_buses_only else participant_count,
        })

    time_series: List[Dict] = []
    per_bus_rows: List[Dict] = []
    bus_agg: Dict[int, Dict[str, List[float]]] = {}
    final_snapshot: Optional[Dict] = None

    for t, scale in enumerate(profile):
        net_t = copy.deepcopy(base_net)
        _scale_loads(net_t, float(scale))
        if apply_gen_profile and sgen_base:
            _scale_sgens(net_t, float(gen_profile[t]), sgen_base)

        step_result = fn(
            net_t,
            v_min=v_min,
            v_max=v_max,
            thermal_limit_percent=thermal_limit_percent,
            **engine_kwargs,
        )
        if not isinstance(step_result, dict):
            raise RuntimeError("Multiconductor DOE engine returned an unexpected result.")

        step_result["networkId"] = network_id
        step_result.setdefault("algorithm", spec["algorithm"])
        summary = (
            step_result.get("summary", {})
            if isinstance(step_result.get("summary"), dict)
            else {}
        )
        buses = (
            step_result.get("busResults", [])
            if isinstance(step_result.get("busResults"), list)
            else []
        )

        # Restrict to generator buses (and optionally cap each generator bus at
        # its nameplate) before aggregating, so the benchmark study only counts
        # headroom at DER connection points.
        if gen_buses_only:
            buses = _restrict_to_generator_buses(
                buses, gen_buses, gen_nameplates if use_nameplate_limit else None
            )
            step_result["busResults"] = buses
            total_import = sum(_summary_value(b, "totalImportMw") for b in buses)
            total_export = sum(_summary_value(b, "totalExportMw") for b in buses)
            summary = dict(summary)
            summary["totalImportMw"] = total_import
            summary["totalExportMw"] = total_export
            summary["derBusCount"] = len(buses)
            step_result["summary"] = summary
        else:
            total_import = _summary_value(summary, "totalImportMw")
            total_export = _summary_value(summary, "totalExportMw")
        min_voltage = summary.get("minVoltPu")
        max_voltage = summary.get("maxVoltPu")
        try:
            min_voltage = round(float(min_voltage), 4)
        except (TypeError, ValueError):
            min_voltage = None
        try:
            max_voltage = round(float(max_voltage), 4)
        except (TypeError, ValueError):
            max_voltage = None

        time_series.append({
            "time_step": t,
            "hour": t,
            "scale": round(float(scale), 3),
            "total_import_mw": round(total_import, 3),
            "total_export_mw": round(total_export, 3),
            "min_voltage": min_voltage,
            "max_voltage": max_voltage,
            "max_loading_percent": None,
            "feasible_base": bool(step_result.get("success", True)),
        })

        for bus in buses:
            try:
                bus_idx = int(bus.get("busIdx"))
            except (TypeError, ValueError):
                continue
            import_mw = _summary_value(bus, "totalImportMw")
            export_mw = _summary_value(bus, "totalExportMw")
            per_bus_rows.append({
                "bus": bus_idx,
                "time_step": t,
                "import_mw": round(import_mw, 3),
                "export_mw": round(export_mw, 3),
            })
            agg = bus_agg.setdefault(bus_idx, {"import": [], "export": []})
            agg["import"].append(import_mw)
            agg["export"].append(export_mw)

        if step_result.get("success", True) is not False:
            final_snapshot = step_result

        if progress_cb:
            progress_cb({
                "phase": "step",
                "step": t + 1,
                "n_steps": n_steps,
                "total_import_mw": round(total_import, 3),
                "total_export_mw": round(total_export, 3),
                "min_voltage": min_voltage,
                "max_voltage": max_voltage,
            })

    bus_summary = []
    for bus_idx in sorted(bus_agg):
        imports = bus_agg[bus_idx]["import"]
        exports = bus_agg[bus_idx]["export"]
        bus_summary.append({
            "bus": int(bus_idx),
            "avg_import_mw": round(sum(imports) / max(len(imports), 1), 3),
            "avg_export_mw": round(sum(exports) / max(len(exports), 1), 3),
            "min_import_mw": round(min(imports) if imports else 0.0, 3),
            "min_export_mw": round(min(exports) if exports else 0.0, 3),
            "max_import_mw": round(max(imports) if imports else 0.0, 3),
            "max_export_mw": round(max(exports) if exports else 0.0, 3),
        })

    meta = {
        "id": network_id,
        "method": method,
        "engine": "multiconductor",
        "result_kind": "timeseries",
        "network_kind": network_kind,
        "n_steps": n_steps,
        "v_min": v_min,
        "v_max": v_max,
        "profile": "synthetic_residential_24h" if use_synthetic_profile else "flat",
        "thermal_limit_percent": thermal_limit_percent,
        "n_bus": info.get("n_bus"),
        "n_line": info.get("n_line"),
        "der_bus_count": (
            final_snapshot.get("summary", {}).get("derBusCount")
            if isinstance(final_snapshot, dict)
            else None
        ),
        **probe_meta,
    }
    if gen_buses_only:
        resolved = sorted(int(b) for b in bus_agg)
        meta["gen_buses_only"] = True
        meta["target_buses"] = sorted(int(b) for b in gen_buses)
        meta["n_target_buses"] = len(gen_buses)
        meta["resolved_gen_buses"] = resolved
        meta["n_resolved_gen_buses"] = len(resolved)
        meta["nameplate_limit"] = bool(use_nameplate_limit)
        meta["gen_profile"] = "synthetic_pv_24h" if apply_gen_profile else "flat"
        if gen_buses and not resolved:
            meta["coverage_note"] = (
                "No generator buses were reachable by the 3-phase analytic "
                "engine. On these feeders the DER are LV-side, behind "
                "single-phase service transformers that the linearized "
                "context does not traverse; OpenDSS models the full network "
                "and reports the headroom at those buses."
            )

    result = {
        "meta": meta,
        "time_series": time_series,
        "per_bus": per_bus_rows,
        "bus_summary": bus_summary,
        "engine": "multiconductor",
        "result_kind": "timeseries",
    }
    if final_snapshot is not None:
        final_snapshot.setdefault("meta", {})
        final_snapshot["meta"].update({
            "id": network_id,
            "method": method,
            "engine": "multiconductor",
            "result_kind": "snapshot",
            "v_min": v_min,
            "v_max": v_max,
        })
        result["snapshot"] = final_snapshot

    return result
