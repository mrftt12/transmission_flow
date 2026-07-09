from __future__ import annotations

import copy
import logging
import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import networkx as nx

from multiconductor.load_allocation.load_allocation import get_rated_S


logger = logging.getLogger(__name__)


def prepare_load_allocation_view(net):
    net_view = copy.deepcopy(net)
    original_asymmetric_load = net_view.asymmetric_load.copy()

    if isinstance(original_asymmetric_load.index, pd.MultiIndex):
        flat_loads = original_asymmetric_load.reset_index()
        flat_loads["_orig_index"] = list(original_asymmetric_load.index)
        flat_loads.index = pd.RangeIndex(len(flat_loads))
        net_view.asymmetric_load = flat_loads
        load_indices = list(flat_loads.index)
    else:
        net_view.asymmetric_load = original_asymmetric_load.copy()
        net_view.asymmetric_load["_orig_index"] = list(original_asymmetric_load.index)
        load_indices = list(net_view.asymmetric_load.index)

    return net_view, load_indices, original_asymmetric_load


def restore_load_allocation_view(net_view, original_asymmetric_load):
    if "_orig_index" not in net_view.asymmetric_load.columns:
        return net_view

    restored = original_asymmetric_load.copy()
    source = net_view.asymmetric_load
    copy_cols = [col for col in restored.columns if col in source.columns]

    for _, row in source.iterrows():
        orig_idx = row["_orig_index"]
        for col in copy_cols:
            restored.at[orig_idx, col] = row[col]

    net_view.asymmetric_load = restored
    return net_view


def _get_load_phases_for_allocation(row: pd.Series) -> List[int]:
    from_phase = int(row.from_phase)
    to_phase = int(row.to_phase)
    if to_phase == 0:
        return [from_phase]
    return list(range(from_phase, to_phase + 1))


def build_measurement_graph_with_center_tap(net):
    mg = nx.MultiDiGraph()

    if hasattr(net, "line") and len(net.line):
        for line_index, line in net.line.iterrows():
            if isinstance(line_index, tuple):
                idx, circuit = line_index[0], line_index[1] if len(line_index) > 1 else 0
            else:
                idx, circuit = int(line_index), 0
            from_phase = int(line.from_phase)
            to_phase = int(line.to_phase)
            for phase in range(from_phase, to_phase + 1):
                mg.add_edge(
                    (int(line.from_bus), phase),
                    (int(line.to_bus), phase),
                    key=("line", (int(idx), int(circuit))),
                    weight=float(getattr(line, "length_km", 0.01) or 0.01),
                )

    if hasattr(net, "switch") and len(net.switch):
        for switch_index, switch in net.switch.iterrows():
            if isinstance(switch_index, tuple):
                idx, circuit = switch_index[0], switch_index[1] if len(switch_index) > 1 else 0
            else:
                idx, circuit = int(switch_index), 0
            mg.add_edge(
                (int(switch.bus), int(switch.phase)),
                (int(switch.element), int(switch.phase)),
                key=("switch", (int(idx), int(circuit))),
                weight=0.01,
            )

    if hasattr(net, "trafo1ph") and len(net.trafo1ph):
        trafo_table = net.trafo1ph
        if isinstance(trafo_table.index, pd.MultiIndex):
            grouped = trafo_table.groupby(level=0)
        else:
            grouped = ((idx, trafo_table.loc[[idx]]) for idx in trafo_table.index.unique())

        for tidx, trafo in grouped:
            try:
                if isinstance(trafo.index, pd.MultiIndex):
                    first_row = trafo.iloc[0]
                else:
                    first_row = trafo.iloc[0]
                hv_bus = int(first_row.hv_bus)
                lv_bus = int(first_row.lv_bus)
                phases = sorted({int(p) for p in trafo["from_phase"].unique() if pd.notna(p)})
            except Exception:
                continue

            for ph in phases:
                mg.add_edge(
                    (hv_bus, ph),
                    (lv_bus, ph),
                    key=("trafo1ph", (int(tidx), ph)),
                    weight=0.01,
                )

    center_tap = getattr(net, "center_tap_trafo", None)
    if center_tap is None or len(center_tap) == 0:
        return mg

    for tid, row in center_tap.iterrows():
        if "in_service" in row.index and not bool(row["in_service"]):
            continue

        hv_bus = int(row["hv_bus"])
        lv_bus = int(row["lv_bus"])
        hv_from = int(row["hv_from_phase"])
        hv_to = int(row["hv_to_phase"])
        hot_1 = int(row["lv_hot_1_phase"])
        hot_2 = int(row["lv_hot_2_phase"])

        mg.add_edge(
            (hv_bus, hv_from),
            (lv_bus, hot_1),
            key=("center_tap_trafo", (int(tid), hot_1)),
            weight=0.01,
        )
        mg.add_edge(
            (hv_bus, hv_to),
            (lv_bus, hot_2),
            key=("center_tap_trafo", (int(tid), hot_2)),
            weight=0.01,
        )
    return mg


def _get_connected_capacity_from_any_transformer(net, mg, load_idx):
    if mg is None:
        return np.nan
    if (not hasattr(net, "trafo1ph") or len(net.trafo1ph) == 0) and (
        not hasattr(net, "center_tap_trafo") or len(net.center_tap_trafo) == 0
    ):
        return np.nan

    row = net.asymmetric_load.loc[load_idx]
    load_bus = int(row.bus)
    phases = _get_load_phases_for_allocation(row)
    if not phases:
        return np.nan

    reverse_graph = mg.reverse(copy=False)
    number_of_phases = len(phases)

    def get_trafo1ph_sn_mva(trafo_index):
        try:
            trafo_rows = net.trafo1ph.xs(trafo_index, level="index")
        except KeyError:
            return np.nan
        return float(trafo_rows["sn_mva"].iloc[0])

    def get_center_tap_sn_mva(trafo_index):
        table = getattr(net, "center_tap_trafo", None)
        if table is None or len(table) == 0 or trafo_index not in table.index:
            return np.nan
        row = table.loc[trafo_index]
        if isinstance(row, pd.DataFrame):
            row = row.iloc[0]
        return float(row["sn_mva"])

    capacities = []
    for phase in phases:
        start_node = (load_bus, int(phase))
        if start_node not in reverse_graph:
            continue

        nodes_to_visit = [start_node]
        visited_nodes = {start_node}
        trafo_capacity = np.nan

        while nodes_to_visit:
            current_node = nodes_to_visit.pop(0)
            for _, upstream_node, edge_key, _ in reverse_graph.out_edges(current_node, keys=True, data=True):
                if isinstance(edge_key, tuple):
                    if edge_key[0] == "trafo1ph":
                        trafo_capacity = get_trafo1ph_sn_mva(int(edge_key[1][0]))
                        nodes_to_visit.clear()
                        break
                    if edge_key[0] == "center_tap_trafo":
                        trafo_capacity = get_center_tap_sn_mva(int(edge_key[1][0]))
                        nodes_to_visit.clear()
                        break

                if upstream_node not in visited_nodes:
                    visited_nodes.add(upstream_node)
                    nodes_to_visit.append(upstream_node)

            if not nodes_to_visit and pd.notna(trafo_capacity):
                break

        if pd.notna(trafo_capacity):
            capacities.append(trafo_capacity / number_of_phases)

    return float(sum(capacities)) if capacities else np.nan


def get_rated_s_with_center_tap(net, mg, load_indices, include_trafo: bool = True) -> Dict[Any, float]:
    rated: Dict[Any, float] = {}
    for idx in load_indices:
        cap = np.nan
        if include_trafo:
            cap = _get_connected_capacity_from_any_transformer(net, mg, idx)
        if pd.notna(cap) and cap > 0:
            rated[idx] = float(cap)
            continue

        rated[idx] = float(get_rated_S(net, mg, [idx], include_trafo=False)[idx])
    return rated


def apply_connected_capacity_allocation(
    net,
    *,
    p_mw: float,
    power_factor: float,
    include_trafo: bool = True,
) -> Tuple[Any, Dict[str, float]]:
    if p_mw < 0:
        raise ValueError("Connected-capacity load allocation requires p_mw >= 0.")
    if power_factor <= 0 or power_factor > 1:
        raise ValueError("Connected-capacity load allocation requires power_factor in (0, 1].")

    net_view, load_indices, original_asymmetric_load = prepare_load_allocation_view(net)
    measurement_graph = build_measurement_graph_with_center_tap(net_view)
    rated_s = get_rated_s_with_center_tap(
        net_view,
        measurement_graph,
        load_indices,
        include_trafo=include_trafo,
    )

    total_rated_s = sum(rated_s.values())
    if total_rated_s <= 0:
        raise RuntimeError("Sum of connected capacities is zero, cannot allocate load power.")

    phi = math.acos(power_factor)
    q_over_p = math.tan(phi)

    target = float(p_mw)
    for idx in load_indices:
        allocated_p = (rated_s[idx] / total_rated_s) * target
        net_view.asymmetric_load.at[idx, "p_mw"] = allocated_p
        if "q_mvar" in net_view.asymmetric_load.columns:
            net_view.asymmetric_load.at[idx, "q_mvar"] = allocated_p * q_over_p

    net_restored = restore_load_allocation_view(net_view, original_asymmetric_load)
    return net_restored, {
        "target_p_mw": target,
        "power_factor": float(power_factor),
        "total_connected_capacity_mva": float(total_rated_s),
    }


def has_measurements(net) -> bool:
    """Return True if ``net`` has a non-empty measurement table."""
    meas = getattr(net, "measurement", None)
    if meas is None:
        return False
    try:
        return not meas.empty
    except AttributeError:
        return bool(len(meas))


def _records(df) -> list:
    if df is None:
        return []
    try:
        if df.empty:
            return []
    except AttributeError:
        return []
    return df.replace({np.nan: None}).reset_index().to_dict(orient="records")


def _post_allocation_results(net) -> Dict[str, Any]:
    """
    Collect the ``res_*`` tables the UI expects after a load allocation run.

    Runs a best-effort power flow first so the result tables are actually
    populated; if the pf fails we fall back to the input tables so the UI
    still has data to display.
    """
    import multiconductor as mc  # deferred — keeps module import cheap

    converged = False
    try:
        mc.run_pf(net, MaxIter=50, run_control=True)
        converged = bool(getattr(net, "converged", True))
    except Exception as exc:
        logger.warning("Post-allocation power flow failed: %s", exc)

    def _pick(attr: str, fallback_attr: Optional[str] = None):
        table = getattr(net, attr, None)
        records = _records(table)
        if not records and fallback_attr:
            records = _records(getattr(net, fallback_attr, None))
        return records

    return {
        "converged": converged,
        "measurements": _records(getattr(net, "measurement", None)),
        "res_bus": _pick("res_bus"),
        "res_line": _pick("res_line"),
        "res_load": _pick("res_asymmetric_load", fallback_attr="asymmetric_load"),
        "res_sgen": _pick("res_asymmetric_sgen", fallback_attr="asymmetric_sgen"),
        "res_ext_grid": _pick("res_ext_grid", fallback_attr="ext_grid"),
    }


def _existing_load_total_mw(net) -> float:
    total = 0.0
    asym = getattr(net, "asymmetric_load", None)
    if asym is not None and not asym.empty and "p_mw" in asym.columns:
        total += float(asym["p_mw"].fillna(0.0).sum())
    sym = getattr(net, "load", None)
    if sym is not None and not sym.empty and "p_mw" in sym.columns:
        total += float(sym["p_mw"].fillna(0.0).sum())
    return total


def dispatch_load_allocation(
    net,
    *,
    method: Optional[str] = None,
    target_p_mw: Optional[float] = None,
    power_factor: float = 0.9,
    include_trafo: bool = True,
    network_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Dispatch load allocation for a multiconductor network.

    Returns a payload shaped for the frontend:
    ``{success, networkId, timestamp, method, allocationInputs, results, error?}``.
    """
    import datetime

    resolved_method = method
    if resolved_method is None:
        resolved_method = "measurements" if has_measurements(net) else "connected_capacity"

    if resolved_method == "connected_capacity":
        p_mw = target_p_mw if target_p_mw is not None else _existing_load_total_mw(net)
        if p_mw is None or p_mw <= 0:
            return {
                "success": False,
                "networkId": network_id,
                "method": resolved_method,
                "error": (
                    "No positive load target available for connected-capacity "
                    "allocation. Provide target_p_mw (pMw) or seed loads with "
                    "nonzero power."
                ),
            }
        try:
            net_out, summary = apply_connected_capacity_allocation(
                net,
                p_mw=float(p_mw),
                power_factor=float(power_factor),
                include_trafo=include_trafo,
            )
        except Exception as exc:
            logger.exception("Connected-capacity allocation failed")
            return {
                "success": False,
                "networkId": network_id,
                "method": resolved_method,
                "error": f"Connected-capacity allocation failed: {exc}",
            }

        return {
            "success": True,
            "networkId": network_id,
            "timestamp": datetime.datetime.now().isoformat(),
            "method": "connected_capacity",
            "allocationInputs": summary,
            "results": _post_allocation_results(net_out),
        }

    # Measurement-based path is handled by the caller (server.py) which has
    # the full measurement-graph pipeline wired up. Surface a clear error
    # here so the caller knows to dispatch to that path instead.
    return {
        "success": False,
        "networkId": network_id,
        "method": resolved_method,
        "error": (
            "Measurement-based load allocation must be executed through the "
            "measurement-based path — dispatch_load_allocation only covers "
            "connected-capacity allocation."
        ),
    }
