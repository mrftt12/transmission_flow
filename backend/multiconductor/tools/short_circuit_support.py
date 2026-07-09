"""
Short-circuit duty dispatch for multiconductor networks.

Runs ``multiconductor.shortcircuit.calc_sc`` directly on the
multiconductor network stored in ``networks_store``. Multiconductor's
native solver is phase-aware and already understands the network's
multi-index layout, so we don't need the LFE adapter here.

Response shape matches what the frontend (``LoadFlowAnalysis.tsx``)
expects: ``busResults`` / ``branchResults`` with ``{id, name, values}``
records, plus echoed fault/case/ip/ith and a ``timestamp``.
"""

from __future__ import annotations

import datetime
import logging
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

import multiconductor.shortcircuit as mc_shortcircuit


logger = logging.getLogger(__name__)


# Translate various fault-string conventions into the new pandapower tokens
# (LLL / LL / LG / LLG) accepted by ``mc_shortcircuit.calc_sc``.
_FAULT_ALIASES = {
    "lll": "LLL", "3ph": "LLL", "three_phase": "LLL", "threephase": "LLL",
    "ll":  "LL", "2ph": "LL", "lineline": "LL",
    "lg":  "LG", "1ph": "LG", "slg": "LG", "singlelinetoground": "LG",
    "llg": "LLG", "2ph_g": "LLG", "2phg": "LLG",
}


def _normalize_fault(raw: Optional[str]) -> str:
    if raw is None:
        return "LLL"
    key = str(raw).strip().lower().replace("-", "").replace(" ", "").replace("_", "")
    return _FAULT_ALIASES.get(key, str(raw))


def _bus_name_from_net(net, bus_idx) -> str:
    fallback = f"Bus {bus_idx}"
    try:
        if isinstance(net.bus.index, pd.MultiIndex):
            # Try each phase until we find one that exists.
            for phase in (1, 0, 2):
                try:
                    value = net.bus.loc[(int(bus_idx), phase), "name"]
                    if pd.notna(value) and str(value):
                        return str(value)
                except KeyError:
                    continue
        else:
            value = net.bus.loc[int(bus_idx), "name"]
            if pd.notna(value) and str(value):
                return str(value)
    except Exception:
        pass
    return fallback


def _line_name_from_net(net, line_idx) -> str:
    fallback = f"Line {line_idx}"
    try:
        if isinstance(net.line.index, pd.MultiIndex):
            for phase in (0, 1, 2):
                try:
                    value = net.line.loc[(int(line_idx), phase), "name"]
                    if pd.notna(value) and str(value):
                        return str(value)
                except KeyError:
                    continue
        else:
            value = net.line.loc[int(line_idx), "name"]
            if pd.notna(value) and str(value):
                return str(value)
    except Exception:
        pass
    return fallback


def _json_safe(value):
    """Replace NaN / ±Inf with None so FastAPI can serialise the payload."""
    if isinstance(value, float):
        if not np.isfinite(value):
            return None
    if isinstance(value, (np.floating,)):
        fv = float(value)
        return fv if np.isfinite(fv) else None
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.bool_,)):
        return bool(value)
    return value


def _records_from_sc_table(df: pd.DataFrame) -> List[Dict[str, Any]]:
    """Flatten a result DataFrame (possibly multi-indexed) to JSON-safe dicts."""
    if df is None:
        return []
    try:
        if df.empty:
            return []
    except AttributeError:
        return []
    flat = df.reset_index()
    records = flat.to_dict(orient="records")
    return [{k: _json_safe(v) for k, v in rec.items()} for rec in records]


def run_short_circuit_analysis(
    pp_net,
    *,
    fault: Optional[str] = "LLL",
    case: str = "max",
    lv_tol_percent: float = 10.0,
    topology: str = "auto",
    ip: bool = False,
    ith: bool = False,
    tk_s: float = 1.0,
    kappa_method: str = "C",
    r_fault_ohm: float = 0.0,
    x_fault_ohm: float = 0.0,
    use_pre_fault_voltage: bool = False,
    bus_ids: Optional[List[int]] = None,
    network_id: Optional[str] = None,
    **_ignored: Any,
) -> Dict[str, Any]:
    """Run short-circuit analysis on a multiconductor network.

    Returns a dict shaped like what the UI consumes:
    ``{success, networkId, fault, case, ip, ith, timestamp,
       busResults:[{busId, busName, values}], branchResults:[...]}``.
    """
    if getattr(pp_net, "ext_grid", None) is None or pp_net.ext_grid.empty:
        return {
            "success": False,
            "error": "Short-circuit analysis requires at least one external grid source.",
            "networkId": network_id,
        }

    # Reset stale solver options that may have been left behind by a
    # prior run (pandapower stashes them on the net).
    for key in ("user_pf_options", "_options"):
        try:
            pp_net[key] = {}
        except Exception:
            pass

    normalized_fault = _normalize_fault(fault)

    def _run(branch_results: bool) -> None:
        mc_shortcircuit.calc_sc(
            pp_net,
            bus=bus_ids if bus_ids else None,
            fault=normalized_fault,
            case=case,
            lv_tol_percent=lv_tol_percent,
            topology=topology,
            ip=ip,
            ith=ith,
            tk_s=tk_s,
            kappa_method=kappa_method,
            r_fault_ohm=r_fault_ohm,
            x_fault_ohm=x_fault_ohm,
            branch_results=branch_results,
            use_pre_fault_voltage=use_pre_fault_voltage,
        )

    try:
        try:
            _run(True)
        except ValueError as exc:
            # Some topologies compute bus duty fine but break when expanding
            # per-branch phase results. Retry without branch results.
            if "apply_along_axis when any iteration dimensions are 0" not in str(exc):
                raise
            _run(False)
        except TypeError as exc:
            # Older options state can leak in via user_pf_options; clear and retry.
            if "enforce_p_lims" not in str(exc):
                raise
            for key in ("user_pf_options", "_options"):
                try:
                    pp_net[key] = {}
                except Exception:
                    pass
            _run(True)
    except Exception as exc:
        logger.exception("Short-circuit solve failed")
        return {
            "success": False,
            "error": f"Short-circuit solve failed: {exc}",
            "networkId": network_id,
            "fault": fault,
            "case": case,
        }

    bus_results: List[Dict[str, Any]] = []
    bus_df = getattr(pp_net, "res_bus_sc", None)
    for record in _records_from_sc_table(bus_df):
        bus_idx = record.get("bus", record.get("index"))
        # Flatten record fields (ikss_ka, ip_ka, ith_ka, ...) onto the top
        # level so the frontend (results-dock.scBusField, analysis-plots.scBusNames)
        # — which reads them flat off the bus record — can find them. Also
        # expose the bus label as `name` (not `busName`) to match the load-flow
        # bus-result shape consumed by the same components.
        flat = {k: v for k, v in record.items() if k not in ("bus", "index")}
        bus_results.append({
            "busId": str(bus_idx) if bus_idx is not None else "",
            "name": _bus_name_from_net(pp_net, bus_idx),
            **flat,
        })

    branch_results: List[Dict[str, Any]] = []
    line_df = getattr(pp_net, "res_line_sc", None)
    for record in _records_from_sc_table(line_df):
        line_idx = record.get("line", record.get("index"))
        # Flatten record fields onto the top level for frontend parity
        # with load-flow line results.
        flat = {k: v for k, v in record.items() if k not in ("line", "index")}
        branch_results.append({
            "branchId": str(line_idx) if line_idx is not None else "",
            "name": _line_name_from_net(pp_net, line_idx),
            **flat,
        })

    # Serialize the post-analysis network so the PKL viewer (fed by
    # NetworkService.currentNetworkData) can show updated res_bus_sc /
    # res_line_sc tables after a successful short-circuit run.
    try:
        from .network_serialization import network_to_dict
    except ImportError:
        try:
            from network_serialization import network_to_dict
        except ImportError:
            network_to_dict = None  # type: ignore
    try:
        network_data = network_to_dict(pp_net) if network_to_dict is not None else None
    except Exception:
        network_data = None

    return {
        "success": True,
        "networkId": network_id,
        "fault": fault,
        "case": case,
        "ip": ip,
        "ith": ith,
        "timestamp": datetime.datetime.now().isoformat(),
        "busResults": bus_results,
        "branchResults": branch_results,
        "networkData": network_data,
    }
