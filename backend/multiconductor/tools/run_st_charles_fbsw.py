#!/usr/bin/env python3
"""
Run the FBSW solver on ``networks/st_charles_geo.pkl``.

This adapter keeps the primary feeder on the simple radial FBSW model and
adds explicit service-transformer calculations on top:

1. ``ext_grid_sequence`` provides the slack source.
2. Closed bus-bus switches are contracted into a single primary topology.
3. Primary lines are solved with FBSW.
4. LV devices behind ``trafo1ph`` are converted into primary current injections
   through local transformer solves.

The dominant St. Charles service transformer pattern is handled as a proper
3-leg center-tapped single-phase transformer: one primary winding across two
primary phases and two secondary half-windings to neutral.
"""

from __future__ import annotations

import argparse
import pickle
import sys
from collections import defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from multiconductor.tools.fbsw_solver import I_BASE, V_BASE_LN, Z_BASE, fbsw_solver, print_results

NETWORK_PATH = Path("networks/st_charles_geo.pkl")
PHASE_ORDER = (1, 2, 3, 0)
PHASE_TO_SLOT = {phase: slot for slot, phase in enumerate(PHASE_ORDER)}
DEFAULT_TERM_VOLTAGE = {0: 0.0 + 0.0j}
LOCAL_SOLVER_MAX_ITER = 20
LOCAL_SOLVER_TOL = 1e-6


class DisjointSet:
    def __init__(self) -> None:
        self.parent: dict[int, int] = {}

    def find(self, item: int) -> int:
        root = self.parent.setdefault(item, item)
        if root != item:
            root = self.find(root)
            self.parent[item] = root
        return root

    def union(self, left: int, right: int) -> None:
        left_root = self.find(left)
        right_root = self.find(right)
        if left_root != right_root:
            self.parent[right_root] = left_root


@dataclass
class PrimaryEdge:
    edge_id: str
    left: int
    right: int
    name: str
    length_km: float
    z_pu: np.ndarray


@dataclass
class TerminalDevice:
    from_phase: int
    to_phase: int
    s_va: complex


@dataclass
class ServiceTransformer:
    name: str
    primary_bus: int
    kind: str
    z_primary_ohm: complex
    devices: list[TerminalDevice] = field(default_factory=list)

    def primary_current_pu(self, bus_v_pu: np.ndarray) -> np.ndarray:
        raise NotImplementedError


@dataclass
class SplitPhaseTransformer(ServiceTransformer):
    primary_from_phase: int = 0
    primary_to_phase: int = 0
    hot_1_phase: int = 0
    hot_2_phase: int = 0
    ratio_primary_to_full_secondary: float = 1.0
    last_v_secondary_ll: complex | None = None

    def primary_current_pu(self, bus_v_pu: np.ndarray) -> np.ndarray:
        vec = np.zeros(4, dtype=complex)
        vp = (
            bus_v_pu[PHASE_TO_SLOT[self.primary_from_phase]]
            - bus_v_pu[PHASE_TO_SLOT[self.primary_to_phase]]
        ) * V_BASE_LN
        if abs(vp) < 1e-9 or not self.devices:
            return vec

        vs_ll = self.last_v_secondary_ll
        if vs_ll is None or abs(vs_ll) < 1e-9:
            vs_ll = vp / self.ratio_primary_to_full_secondary

        for _ in range(LOCAL_SOLVER_MAX_ITER):
            term_v = {
                self.hot_1_phase: 0.5 * vs_ll,
                self.hot_2_phase: -0.5 * vs_ll,
                0: 0.0 + 0.0j,
            }
            currents = terminal_currents_for_devices(self.devices, term_v)
            i_series = 0.5 * (
                currents.get(self.hot_1_phase, 0.0 + 0.0j)
                - currents.get(self.hot_2_phase, 0.0 + 0.0j)
            )
            i_primary = i_series / self.ratio_primary_to_full_secondary
            next_vs_ll = (vp - self.z_primary_ohm * i_primary) / self.ratio_primary_to_full_secondary
            if abs(next_vs_ll - vs_ll) < LOCAL_SOLVER_TOL:
                vs_ll = next_vs_ll
                break
            vs_ll = next_vs_ll

        self.last_v_secondary_ll = vs_ll
        i_primary = i_series / self.ratio_primary_to_full_secondary
        vec[PHASE_TO_SLOT[self.primary_from_phase]] += i_primary / I_BASE
        vec[PHASE_TO_SLOT[self.primary_to_phase]] -= i_primary / I_BASE
        return vec


@dataclass
class TwoWindingTransformer(ServiceTransformer):
    primary_from_phase: int = 0
    primary_to_phase: int = 0
    secondary_from_phase: int = 0
    secondary_to_phase: int = 0
    ratio_primary_to_secondary: float = 1.0
    last_v_secondary: complex | None = None

    def primary_current_pu(self, bus_v_pu: np.ndarray) -> np.ndarray:
        vec = np.zeros(4, dtype=complex)
        vp = phase_voltage(bus_v_pu, self.primary_from_phase) - phase_voltage(bus_v_pu, self.primary_to_phase)
        vp *= V_BASE_LN
        if abs(vp) < 1e-9 or not self.devices:
            return vec

        vs = self.last_v_secondary
        if vs is None or abs(vs) < 1e-9:
            vs = vp / self.ratio_primary_to_secondary

        for _ in range(LOCAL_SOLVER_MAX_ITER):
            term_v = two_terminal_voltages(self.secondary_from_phase, self.secondary_to_phase, vs)
            currents = terminal_currents_for_devices(self.devices, term_v)
            i_secondary = currents.get(self.secondary_from_phase, 0.0 + 0.0j)
            i_primary = i_secondary / self.ratio_primary_to_secondary
            next_vs = (vp - self.z_primary_ohm * i_primary) / self.ratio_primary_to_secondary
            if abs(next_vs - vs) < LOCAL_SOLVER_TOL:
                vs = next_vs
                break
            vs = next_vs

        self.last_v_secondary = vs
        i_primary = i_secondary / self.ratio_primary_to_secondary
        vec[PHASE_TO_SLOT[self.primary_from_phase]] += i_primary / I_BASE
        if self.primary_to_phase in PHASE_TO_SLOT:
            vec[PHASE_TO_SLOT[self.primary_to_phase]] -= i_primary / I_BASE
        return vec


class TransformerCurrentModel:
    def __init__(self, transformers: list[ServiceTransformer]) -> None:
        self.by_primary_bus: dict[str, list[ServiceTransformer]] = defaultdict(list)
        for transformer in transformers:
            self.by_primary_bus[str(transformer.primary_bus)].append(transformer)

    def __call__(self, bus_id: str, bus_v_pu: np.ndarray) -> np.ndarray:
        total = np.zeros(4, dtype=complex)
        for transformer in self.by_primary_bus.get(str(bus_id), []):
            total += transformer.primary_current_pu(bus_v_pu)
        return total


def load_net(path: Path):
    with path.open("rb") as handle:
        return pickle.load(handle)


def phase_voltage(bus_v_pu: np.ndarray, phase: int) -> complex:
    slot = PHASE_TO_SLOT.get(phase)
    if slot is None:
        return 0.0 + 0.0j
    return bus_v_pu[slot]


def bus_nominal_kv(net, bus: int) -> float:
    return float(net.bus.xs(bus, level="index")["vn_kv"].iloc[0])


def contract_closed_switches(net) -> DisjointSet:
    dsu = DisjointSet()
    switches = net.switch.reset_index()
    for _, row in switches[switches["closed"] == True].iterrows():
        if str(row["et"]).lower() == "b":
            dsu.union(int(row["bus"]), int(row["element"]))
    return dsu


def slack_voltage_from_sequence(net) -> np.ndarray:
    seq = np.zeros(3, dtype=complex)
    slack = net.ext_grid_sequence.sort_index(level="sequence")
    for (_, sequence), row in slack.iterrows():
        seq[int(sequence)] = row["vm_pu"] * np.exp(1j * np.deg2rad(row["va_degree"]))

    alpha = np.exp(1j * 2 * np.pi / 3)
    transform = np.array(
        [[1, 1, 1], [1, alpha**2, alpha], [1, alpha, alpha**2]],
        dtype=complex,
    )
    v_abc = transform @ seq
    return np.array([v_abc[0], v_abc[1], v_abc[2], 0.0 + 0.0j], dtype=complex)


def _extract_self_ohm_per_km(values, index: int) -> float:
    if values is None:
        return 0.0
    if isinstance(values, (list, tuple, np.ndarray)):
        if len(values) == 0:
            return 0.0
        value = values[min(index, len(values) - 1)]
    else:
        value = values
    return float(0.0 if value is None else value)


def build_line_impedance(net, line_group: pd.DataFrame) -> np.ndarray:
    z = np.zeros((4, 4), dtype=complex)
    std_type = line_group["std_type"].iloc[0]
    std = net.std_types["matrix"].get(std_type)
    if std is None:
        raise KeyError(f"Missing matrix std_type {std_type!r} for line group")

    active_phases = {int(phase) for phase in line_group["from_phase"].tolist()}
    conductor_order = [phase for phase in PHASE_ORDER if phase in active_phases]
    length_km = float(line_group["length_km"].iloc[0])

    for local_idx, phase in enumerate(conductor_order):
        r_values = std.get(f"r_{local_idx + 1}_ohm_per_km")
        x_values = std.get(f"x_{local_idx + 1}_ohm_per_km")
        r_self = _extract_self_ohm_per_km(r_values, local_idx)
        x_self = _extract_self_ohm_per_km(x_values, local_idx)
        z[PHASE_TO_SLOT[phase], PHASE_TO_SLOT[phase]] = complex(r_self, x_self) * length_km / Z_BASE

    return z


def build_primary_edges(net, dsu: DisjointSet, root_rep: int) -> tuple[list[PrimaryEdge], set[int], int]:
    line_df = net.line.reset_index()
    all_edges: list[PrimaryEdge] = []
    adjacency: dict[int, list[PrimaryEdge]] = defaultdict(list)

    for line_idx, group in line_df[line_df["in_service"] == True].groupby("index", sort=False):
        from_bus = dsu.find(int(group["from_bus"].iloc[0]))
        to_bus = dsu.find(int(group["to_bus"].iloc[0]))
        if from_bus == to_bus:
            continue

        edge = PrimaryEdge(
            edge_id=f"line-{int(line_idx)}",
            left=from_bus,
            right=to_bus,
            name=str(group["name"].iloc[0]),
            length_km=float(group["length_km"].iloc[0]),
            z_pu=build_line_impedance(net, group),
        )
        all_edges.append(edge)
        adjacency[from_bus].append(edge)
        adjacency[to_bus].append(edge)

    reachable = {root_rep}
    queue: deque[int] = deque([root_rep])
    spanning_tree: list[PrimaryEdge] = []

    while queue:
        parent = queue.popleft()
        for edge in adjacency.get(parent, []):
            child = edge.right if edge.left == parent else edge.left
            if child in reachable:
                continue
            reachable.add(child)
            queue.append(child)
            if edge.left != parent:
                edge = PrimaryEdge(edge.edge_id, parent, child, edge.name, edge.length_km, edge.z_pu)
            spanning_tree.append(edge)

    reachable_edge_ids = {
        edge.edge_id for edge in all_edges if edge.left in reachable and edge.right in reachable
    }
    dropped_ties = max(0, len(reachable_edge_ids) - len(spanning_tree))
    return spanning_tree, reachable, dropped_ties


def transformer_impedance_primary_ohm(v_primary_kv: float, sn_mva: float, vk_percent: float, vkr_percent: float) -> complex:
    if sn_mva <= 0:
        return 0.0 + 0.0j
    z_pu = float(vk_percent) / 100.0
    r_pu = float(vkr_percent) / 100.0
    x_pu_sq = max(z_pu**2 - r_pu**2, 0.0)
    x_pu = np.sqrt(x_pu_sq)
    z_base = (v_primary_kv * 1e3) ** 2 / (sn_mva * 1e6)
    return complex(r_pu, x_pu) * z_base


def table_sign(table_name: str) -> int:
    if table_name == "asymmetric_load":
        return 1
    if table_name in {"asymmetric_sgen", "asymmetric_shunt"}:
        return -1
    raise ValueError(f"Unsupported device table {table_name}")


def table_row_enabled(table_name: str, row: pd.Series) -> bool:
    if "in_service" in row and not bool(row["in_service"]):
        return False
    if table_name == "asymmetric_shunt" and "closed" in row and not bool(row["closed"]):
        return False
    return True


def build_device_map(net) -> dict[int, list[TerminalDevice]]:
    device_map: dict[int, list[TerminalDevice]] = defaultdict(list)
    for table_name in ("asymmetric_load", "asymmetric_sgen", "asymmetric_shunt"):
        table = getattr(net, table_name, None)
        if table is None or table.empty:
            continue
        sign = table_sign(table_name)
        for _, row in table.reset_index().iterrows():
            if not table_row_enabled(table_name, row):
                continue
            scaling = float(row.get("scaling", 1.0) or 1.0)
            s_va = sign * complex(float(row["p_mw"]), float(row["q_mvar"])) * scaling * 1e6
            device_map[int(row["bus"])].append(
                TerminalDevice(
                    from_phase=int(row["from_phase"]),
                    to_phase=int(row["to_phase"]),
                    s_va=s_va,
                )
            )
    return device_map


def terminal_currents_for_devices(devices: list[TerminalDevice], terminal_voltages: dict[int, complex]) -> dict[int, complex]:
    currents: dict[int, complex] = defaultdict(complex)
    for device in devices:
        v_from = terminal_voltages.get(device.from_phase, 0.0 + 0.0j)
        v_to = terminal_voltages.get(device.to_phase, 0.0 + 0.0j)
        v_diff = v_from - v_to
        if abs(v_diff) < 1e-9:
            continue
        current = np.conj(device.s_va / v_diff)
        currents[device.from_phase] += current
        currents[device.to_phase] -= current
    return currents


def two_terminal_voltages(from_phase: int, to_phase: int, v_secondary: complex) -> dict[int, complex]:
    if to_phase == 0:
        return {from_phase: v_secondary, 0: 0.0 + 0.0j}
    return {from_phase: 0.5 * v_secondary, to_phase: -0.5 * v_secondary, 0: 0.0 + 0.0j}


def pair_key(from_phase: int, to_phase: int) -> tuple[int, int]:
    return tuple(sorted((int(from_phase), int(to_phase))))


def is_split_phase_group(group: pd.DataFrame, hv_bus: int, lv_bus: int) -> bool:
    if len(group) != 4:
        return False
    hv_rows = group[group["bus"] == hv_bus].sort_values("circuit")
    lv_rows = group[group["bus"] == lv_bus].sort_values("circuit")
    if len(hv_rows) != 2 or len(lv_rows) != 2:
        return False
    if any(int(row["to_phase"]) != 0 for _, row in lv_rows.iterrows()):
        return False
    hv_pairs = [(int(row["from_phase"]), int(row["to_phase"])) for _, row in hv_rows.iterrows()]
    return hv_pairs[1] == (hv_pairs[0][1], hv_pairs[0][0])


def build_split_phase_transformer(group: pd.DataFrame, hv_bus: int, lv_bus: int, hv_rep: int, devices: list[TerminalDevice]) -> SplitPhaseTransformer:
    hv_rows = group[group["bus"] == hv_bus].sort_values("circuit")
    lv_rows = group[group["bus"] == lv_bus].sort_values("circuit")

    primary_from = int(hv_rows.iloc[0]["from_phase"])
    primary_to = int(hv_rows.iloc[0]["to_phase"])
    hot_1 = int(lv_rows.iloc[0]["from_phase"])
    hot_2 = int(lv_rows.iloc[1]["from_phase"])

    v_primary_kv = float(hv_rows.iloc[0]["vn_kv"])
    v_leg_kv = float(lv_rows.iloc[0]["vn_kv"])
    ratio = v_primary_kv / max(2.0 * v_leg_kv, 1e-9)
    sn_total_mva = float(hv_rows["sn_mva"].sum())
    z_primary = transformer_impedance_primary_ohm(
        v_primary_kv=v_primary_kv,
        sn_mva=sn_total_mva,
        vk_percent=float(hv_rows.iloc[0]["vk_percent"]),
        vkr_percent=float(hv_rows.iloc[0]["vkr_percent"]),
    )

    return SplitPhaseTransformer(
        name=str(group["name"].iloc[0]),
        primary_bus=hv_rep,
        kind="split_phase_center_tap",
        z_primary_ohm=z_primary,
        devices=devices,
        primary_from_phase=primary_from,
        primary_to_phase=primary_to,
        hot_1_phase=hot_1,
        hot_2_phase=hot_2,
        ratio_primary_to_full_secondary=ratio,
    )


def build_two_winding_transformers(group: pd.DataFrame, hv_bus: int, lv_bus: int, hv_rep: int, devices: list[TerminalDevice]) -> list[TwoWindingTransformer]:
    remaining_devices = list(devices)
    transformers: list[TwoWindingTransformer] = []

    for circuit, circuit_rows in group.groupby("circuit", sort=False):
        hv_row = circuit_rows[circuit_rows["bus"] == hv_bus]
        lv_row = circuit_rows[circuit_rows["bus"] == lv_bus]
        if len(hv_row) != 1 or len(lv_row) != 1:
            continue

        hv_row = hv_row.iloc[0]
        lv_row = lv_row.iloc[0]
        sec_key = pair_key(lv_row["from_phase"], lv_row["to_phase"])
        matched_devices = [device for device in remaining_devices if pair_key(device.from_phase, device.to_phase) == sec_key]
        remaining_devices = [device for device in remaining_devices if pair_key(device.from_phase, device.to_phase) != sec_key]

        ratio = float(hv_row["vn_kv"]) / max(float(lv_row["vn_kv"]), 1e-9)
        z_primary = transformer_impedance_primary_ohm(
            v_primary_kv=float(hv_row["vn_kv"]),
            sn_mva=float(hv_row["sn_mva"]),
            vk_percent=float(hv_row["vk_percent"]),
            vkr_percent=float(hv_row["vkr_percent"]),
        )
        transformers.append(
            TwoWindingTransformer(
                name=f"{hv_row['name']}:c{int(circuit)}",
                primary_bus=hv_rep,
                kind="two_winding",
                z_primary_ohm=z_primary,
                devices=matched_devices,
                primary_from_phase=int(hv_row["from_phase"]),
                primary_to_phase=int(hv_row["to_phase"]),
                secondary_from_phase=int(lv_row["from_phase"]),
                secondary_to_phase=int(lv_row["to_phase"]),
                ratio_primary_to_secondary=ratio,
            )
        )

    return transformers


def build_service_transformers(net, dsu: DisjointSet, primary_reps: set[int], device_map: dict[int, list[TerminalDevice]]):
    transformers: list[ServiceTransformer] = []
    handled_lv_buses: set[int] = set()
    summary = defaultdict(int)

    if not hasattr(net, "trafo1ph") or net.trafo1ph.empty:
        return transformers, handled_lv_buses, summary

    trafo_df = net.trafo1ph.reset_index()
    for _, group in trafo_df[trafo_df["in_service"] == True].groupby("index", sort=False):
        buses = sorted({int(bus) for bus in group["bus"].tolist()})
        if len(buses) != 2:
            continue

        hv_bus = max(buses, key=lambda bus: bus_nominal_kv(net, bus))
        lv_bus = min(buses, key=lambda bus: bus_nominal_kv(net, bus))
        hv_rep = dsu.find(hv_bus)
        if hv_rep not in primary_reps:
            continue

        devices = device_map.get(lv_bus, [])
        if is_split_phase_group(group, hv_bus, lv_bus):
            transformers.append(build_split_phase_transformer(group, hv_bus, lv_bus, hv_rep, devices))
            summary["split_phase_center_tap"] += 1
        else:
            transformers.extend(build_two_winding_transformers(group, hv_bus, lv_bus, hv_rep, devices))
            summary["two_winding"] += len(group["circuit"].unique())

        handled_lv_buses.add(lv_bus)

    return transformers, handled_lv_buses, summary


def _add_power(agg: dict[int, np.ndarray], bus_rep: int, phase: int, power_pu: complex) -> None:
    slot = PHASE_TO_SLOT.get(phase)
    if slot is None:
        return
    agg.setdefault(bus_rep, np.zeros(4, dtype=complex))[slot] += power_pu


def aggregate_primary_injections(net, table_name: str, dsu: DisjointSet, primary_reps: set[int], excluded_buses: set[int]) -> dict[int, np.ndarray]:
    table = getattr(net, table_name, None)
    if table is None or table.empty:
        return {}

    sign = table_sign(table_name)
    agg: dict[int, np.ndarray] = {}

    for _, row in table.reset_index().iterrows():
        if not table_row_enabled(table_name, row):
            continue
        original_bus = int(row["bus"])
        if original_bus in excluded_buses:
            continue
        bus_rep = dsu.find(original_bus)
        if bus_rep not in primary_reps:
            continue

        scaling = float(row.get("scaling", 1.0) or 1.0)
        s_pu = sign * complex(float(row["p_mw"]), float(row["q_mvar"])) * scaling
        from_phase = int(row["from_phase"])
        to_phase = int(row["to_phase"])

        if to_phase == 0:
            _add_power(agg, bus_rep, from_phase, s_pu)
        else:
            _add_power(agg, bus_rep, from_phase, 0.5 * s_pu)
            _add_power(agg, bus_rep, to_phase, 0.5 * s_pu)

    return agg


def rows_from_aggregate(agg: dict[int, np.ndarray]) -> pd.DataFrame:
    return pd.DataFrame(
        [{"bus_id": str(bus_rep), "S_pu": values} for bus_rep, values in sorted(agg.items())]
    )


def build_solver_inputs(net):
    dsu = contract_closed_switches(net)
    slack_bus = int(net.ext_grid_sequence["bus"].iloc[0])
    root_rep = dsu.find(slack_bus)

    primary_edges, primary_reps, dropped_ties = build_primary_edges(net, dsu, root_rep)
    device_map = build_device_map(net)
    transformers, handled_lv_buses, transformer_counts = build_service_transformers(
        net, dsu, primary_reps, device_map
    )

    buses_df = pd.DataFrame(
        [
            {
                "bus_id": str(bus_rep),
                "is_slack": bus_rep == root_rep,
                "vbase": bus_nominal_kv(net, bus_rep) * 1000 / np.sqrt(3),
            }
            for bus_rep in sorted(primary_reps)
        ]
    )

    branches_df = pd.DataFrame(
        [
            {
                "from_bus": str(edge.left),
                "to_bus": str(edge.right),
                "length_km": edge.length_km,
                "Z_pu": edge.z_pu,
                "name": edge.name,
            }
            for edge in primary_edges
        ]
    )

    loads_df = rows_from_aggregate(
        aggregate_primary_injections(net, "asymmetric_load", dsu, primary_reps, handled_lv_buses)
    )
    sgen_df = rows_from_aggregate(
        aggregate_primary_injections(net, "asymmetric_sgen", dsu, primary_reps, handled_lv_buses)
    )
    shunt_df = rows_from_aggregate(
        aggregate_primary_injections(net, "asymmetric_shunt", dsu, primary_reps, handled_lv_buses)
    )

    summary = {
        "slack_bus": slack_bus,
        "root_rep": root_rep,
        "primary_bus_count": len(primary_reps),
        "primary_branch_count": len(branches_df),
        "dropped_tie_edges": dropped_ties,
        "transformer_count": len(transformers),
        "split_phase_transformers": transformer_counts.get("split_phase_center_tap", 0),
        "two_winding_transformers": transformer_counts.get("two_winding", 0),
        "handled_lv_buses": len(handled_lv_buses),
    }

    return (
        buses_df,
        branches_df,
        loads_df,
        sgen_df,
        shunt_df,
        slack_voltage_from_sequence(net),
        TransformerCurrentModel(transformers),
        summary,
    )


def print_summary(summary: dict, loads_df: pd.DataFrame, sgen_df: pd.DataFrame, shunt_df: pd.DataFrame) -> None:
    total_load = loads_df["S_pu"].apply(np.sum).sum() if not loads_df.empty else 0.0 + 0.0j
    total_sgen = sgen_df["S_pu"].apply(np.sum).sum() if not sgen_df.empty else 0.0 + 0.0j
    total_shunt = shunt_df["S_pu"].apply(np.sum).sum() if not shunt_df.empty else 0.0 + 0.0j

    print("St. Charles FBSW adapter summary")
    print(f"  Slack bus: {summary['slack_bus']} (contracted root {summary['root_rep']})")
    print(
        "  Primary model: "
        f"{summary['primary_bus_count']} buses, {summary['primary_branch_count']} branches, "
        f"{summary['dropped_tie_edges']} dropped tie/loop edges"
    )
    print(
        "  Transformer models: "
        f"{summary['transformer_count']} total, "
        f"split-phase={summary['split_phase_transformers']}, "
        f"two-winding={summary['two_winding_transformers']}"
    )
    print(f"  LV buses handled explicitly: {summary['handled_lv_buses']}")
    print(
        "  Direct primary injections: "
        f"load={total_load.real:.4f}+j{total_load.imag:.4f} pu, "
        f"sgen={total_sgen.real:.4f}+j{total_sgen.imag:.4f} pu, "
        f"shunt={total_shunt.real:.4f}+j{total_shunt.imag:.4f} pu"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--network", type=Path, default=NETWORK_PATH, help="Path to the pickled multiconductor network")
    parser.add_argument("--print-results", action="store_true", help="Print the full voltage/current tables after solving")
    args = parser.parse_args()

    net = load_net(args.network)
    buses_df, branches_df, loads_df, sgen_df, shunt_df, v_root_pu, transformer_current_model, summary = build_solver_inputs(net)
    print_summary(summary, loads_df, sgen_df, shunt_df)

    v_final, i_branch, conv_history, branch_map, bfs_order, converged = fbsw_solver(
        buses_df=buses_df,
        branches_df=branches_df,
        loads_df=loads_df,
        n_phases=4,
        sgen_df=sgen_df,
        shunt_df=shunt_df,
        v_root_pu=v_root_pu,
        extra_bus_current_fn=transformer_current_model,
    )

    if args.print_results and i_branch is not None:
        print_results(v_final, i_branch, branch_map, bfs_order, 4)

    print(f"Converged: {converged}")
    print(f"Iterations: {len(conv_history)}")
    if conv_history:
        print(f"Final max |dV|: {conv_history[-1]:.6e} pu")
    return 0 if converged else 1


if __name__ == "__main__":
    raise SystemExit(main())
