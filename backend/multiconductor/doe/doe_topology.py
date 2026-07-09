"""Network topology graph builder for the DOE Studio.

Converts a pandapower sample network into a JSON-serialisable single-line
diagram representation:

{
  "buses": [
    {"idx": 0, "x": 0.62, "y": 0.79, "vn_kv": 345.0, "name": "Bus 0",
     "role": "slack|gen|load|junction"}
  ],
  "branches": [
    {"from": 0, "to": 1, "kind": "line|trafo", "label": "L0",
     "points": [{"x": ..., "y": ...}, ...]}
  ],
  "bbox": {"xmin": ..., "ymin": ..., "xmax": ..., "ymax": ...}
}

We compute coordinates with networkx's Kamada–Kawai layout (no graphviz
dependency required) and classify each bus by role for visualisation.
"""
from __future__ import annotations

import copy
import math
from functools import lru_cache
from typing import Dict, List, Optional, Tuple

import networkx as nx

from doe_service import get_network_copy, get_mc_network, get_network_kind


def _layout_graph(g: "nx.Graph") -> Dict[int, tuple]:
    """Compute 2-D node positions with a size-aware strategy.

    Kamada–Kawai produces the cleanest single-line-diagram layouts but solves an
    O(N²) optimisation, so it is only used for small networks. Larger networks
    (e.g. multiconductor feeders with hundreds–thousands of buses) fall back to
    a spring layout with a bounded iteration count, then to a random layout.
    """
    n = g.number_of_nodes()
    if n == 0:
        return {}
    try:
        if n <= 250:
            if nx.is_connected(g):
                return nx.kamada_kawai_layout(g)
            return nx.spring_layout(g, seed=42)
        iterations = 50 if n <= 800 else 15
        return nx.spring_layout(g, seed=42, iterations=iterations)
    except Exception:
        try:
            return nx.random_layout(g, seed=42)
        except Exception:
            return {int(node): (0.0, 0.0) for node in g.nodes()}


def _classify_role(net, bus_idx: int) -> str:
    if not net.ext_grid.empty and bus_idx in set(net.ext_grid.bus.tolist()):
        return "slack"
    if not net.gen.empty and bus_idx in set(net.gen.bus.tolist()):
        return "gen"
    if not net.sgen.empty and bus_idx in set(net.sgen.bus.tolist()):
        return "gen"
    if not net.load.empty and bus_idx in set(net.load.bus.tolist()):
        return "load"
    return "junction"


@lru_cache(maxsize=64)
def _build_topology_cached(network_id: str) -> Dict:
    try:
        if get_network_kind(network_id) == "multiconductor":
            return _build_mc_topology_cached(network_id)
    except Exception:
        # Fall through to the pandapower path (uses the converted network).
        pass

    net = get_network_copy(network_id)

    g = nx.Graph()
    for b in net.bus.index:
        g.add_node(int(b))
    for _, ln in net.line.iterrows():
        g.add_edge(int(ln.from_bus), int(ln.to_bus))
    for _, tr in net.trafo.iterrows():
        g.add_edge(int(tr.hv_bus), int(tr.lv_bus))

    pos = _layout_graph(g)

    buses: List[Dict] = []
    for b in net.bus.index:
        x, y = pos[int(b)]
        buses.append({
            "idx": int(b),
            "x": float(x),
            "y": float(y),
            "vn_kv": float(net.bus.at[b, "vn_kv"]),
            "name": str(net.bus.at[b, "name"]) if "name" in net.bus.columns else f"Bus {b}",
            "role": _classify_role(net, int(b)),
        })

    branches: List[Dict] = []
    for i, ln in net.line.iterrows():
        branches.append({
            "id": f"L{int(i)}",
            "from": int(ln.from_bus),
            "to": int(ln.to_bus),
            "kind": "line",
            "length_km": float(ln.length_km) if "length_km" in ln else None,
        })
    for i, tr in net.trafo.iterrows():
        branches.append({
            "id": f"T{int(i)}",
            "from": int(tr.hv_bus),
            "to": int(tr.lv_bus),
            "kind": "trafo",
            "vn_hv_kv": float(tr.vn_hv_kv) if "vn_hv_kv" in tr else None,
            "vn_lv_kv": float(tr.vn_lv_kv) if "vn_lv_kv" in tr else None,
        })

    xs = [b["x"] for b in buses]
    ys = [b["y"] for b in buses]
    bbox = {
        "xmin": min(xs), "ymin": min(ys),
        "xmax": max(xs), "ymax": max(ys),
    } if buses else {"xmin": 0, "ymin": 0, "xmax": 1, "ymax": 1}

    return {
        "network_id": network_id,
        "geo": False,
        "buses": buses,
        "branches": branches,
        "bbox": bbox,
        "counts": {
            "buses": len(buses),
            "lines": int(len(net.line)),
            "trafos": int(len(net.trafo)),
            "loads": int(len(net.load)),
            "gens": int(len(net.gen)) + int(len(net.sgen)),
            "slacks": int(len(net.ext_grid)),
        },
    }


def _mc_unique_bus_ids(mc) -> List[int]:
    bus = getattr(mc, "bus", None)
    if bus is None or len(bus) == 0:
        return []
    index = bus.index
    if getattr(index, "nlevels", 1) > 1:
        return [int(b) for b in index.get_level_values(0).unique().tolist()]
    return [int(b) for b in index.tolist()]


def _mc_first_phase_value(mc_table, bus_idx: int, column: str):
    """Return the column value for the first phase row of a MultiIndex bus."""
    try:
        rows = mc_table.loc[bus_idx]
    except (KeyError, TypeError):
        return None
    try:
        if hasattr(rows, "iloc") and getattr(rows, "ndim", 1) == 2:
            if column in rows.columns:
                return rows[column].iloc[0]
            return None
        return rows.get(column)
    except (KeyError, IndexError, TypeError):
        return None


def _mc_bus_roles(mc, bus_ids: List[int]) -> Dict[int, str]:
    roles: Dict[int, str] = {b: "junction" for b in bus_ids}

    def _buses_of(table_name: str) -> set:
        df = getattr(mc, table_name, None)
        if df is None or len(df) == 0 or "bus" not in getattr(df, "columns", []):
            return set()
        try:
            return {int(b) for b in df["bus"].tolist()}
        except (TypeError, ValueError):
            return set()

    for b in _buses_of("asymmetric_load") | _buses_of("load"):
        if b in roles:
            roles[b] = "load"
    for b in _buses_of("asymmetric_sgen") | _buses_of("sgen"):
        if b in roles:
            roles[b] = "gen"

    slack_buses: set = set()
    for table_name in ("ext_grid_sequence", "ext_grid"):
        df = getattr(mc, table_name, None)
        if df is None or len(df) == 0 or "bus" not in getattr(df, "columns", []):
            continue
        try:
            slack_buses = {int(b) for b in df["bus"].tolist()}
        except (TypeError, ValueError):
            slack_buses = set()
        if slack_buses:
            break
    for b in slack_buses:
        if b in roles:
            roles[b] = "slack"
    return roles


def _mc_edges(mc) -> List[Tuple[int, int, str, str]]:
    """Return [(from_bus, to_bus, kind, id)] for lines and 1-ph transformers."""
    edges: List[Tuple[int, int, str, str]] = []

    line = getattr(mc, "line", None)
    if line is not None and len(line):
        seen = set()
        for raw_idx, row in line.iterrows():
            lidx = int(raw_idx[0]) if isinstance(raw_idx, tuple) else int(raw_idx)
            if lidx in seen:
                continue
            seen.add(lidx)
            try:
                fb = int(row["from_bus"])
                tb = int(row["to_bus"])
            except (KeyError, TypeError, ValueError):
                continue
            edges.append((fb, tb, "line", f"L{lidx}"))

    trafo = getattr(mc, "trafo1ph", None)
    if trafo is not None and len(trafo):
        trafo_df = trafo.reset_index()
        if "index" in trafo_df.columns and "bus" in trafo_df.columns:
            for tidx, grp in trafo_df.groupby("index"):
                buses = [int(b) for b in grp["bus"].unique().tolist()]
                if len(buses) == 2:
                    edges.append((buses[0], buses[1], "trafo", f"T{int(tidx)}"))
    return edges


def _finite_pair(x, y) -> Optional[Tuple[float, float]]:
    try:
        xf = float(x)
        yf = float(y)
    except (TypeError, ValueError):
        return None
    if math.isfinite(xf) and math.isfinite(yf):
        return (xf, yf)
    return None


def _geometry_points(geom) -> List[Tuple[float, float]]:
    if not isinstance(geom, (list, tuple)):
        return []
    points: List[Tuple[float, float]] = []
    for point in geom:
        if not isinstance(point, (list, tuple)) or len(point) < 2:
            continue
        pair = _finite_pair(point[0], point[1])
        if pair is not None:
            points.append(pair)
    return points if len(points) >= 2 else []


def _mc_line_geometry(mc) -> Dict[int, List[Tuple[float, float]]]:
    line_geodata = getattr(mc, "line_geodata", None)
    if line_geodata is None or len(line_geodata) == 0:
        return {}

    geom_col = None
    for col in line_geodata.columns:
        if str(col).lower() in ("geometry", "coords"):
            geom_col = col
            break
    if geom_col is None:
        return {}

    geometry: Dict[int, List[Tuple[float, float]]] = {}
    for raw_idx, row in line_geodata.iterrows():
        line_idx = int(raw_idx[0]) if isinstance(raw_idx, tuple) else int(raw_idx)
        if line_idx in geometry:
            continue
        points = _geometry_points(row[geom_col])
        if points:
            geometry[line_idx] = points
    return geometry


def _mc_geo_coords(
    mc, bus_ids: List[int], edges: List[Tuple[int, int, str, str]]
) -> Dict[int, Tuple[float, float]]:
    """Extract per-bus (x, y) coordinates from bus_geodata / line_geodata.

    bus_geodata is a MultiIndex (index, phase) frame with either
    ``Longitude``/``Latitude`` or ``x``/``y`` columns. When bus coordinates are
    missing or all-NaN (e.g. european_lv), bus positions are recovered from the
    ``line_geodata`` ``Geometry`` poly-lines (first point = from-bus, last point
    = to-bus). y is stored as latitude/northing so the north-up frontend renders
    correctly.
    """
    coords: Dict[int, Tuple[float, float]] = {}

    bg = getattr(mc, "bus_geodata", None)
    if bg is not None and len(bg):
        col_lookup = {str(c).lower(): c for c in bg.columns}
        xcol = col_lookup.get("longitude") or col_lookup.get("x")
        ycol = col_lookup.get("latitude") or col_lookup.get("y")
        if xcol is not None and ycol is not None:
            for raw_idx, row in bg.iterrows():
                bidx = int(raw_idx[0]) if isinstance(raw_idx, tuple) else int(raw_idx)
                if bidx in coords:
                    continue
                pair = _finite_pair(row[xcol], row[ycol])
                if pair is not None:
                    coords[bidx] = pair

    missing = [b for b in bus_ids if b not in coords]
    lg = getattr(mc, "line_geodata", None)
    line = getattr(mc, "line", None)
    if missing and lg is not None and len(lg) and line is not None and len(line):
        geom_col = None
        for c in lg.columns:
            if str(c).lower() in ("geometry", "coords"):
                geom_col = c
                break
        if geom_col is not None:
            line_endpoints: Dict[int, Tuple[int, int]] = {}
            seen = set()
            for raw_idx, row in line.iterrows():
                lidx = int(raw_idx[0]) if isinstance(raw_idx, tuple) else int(raw_idx)
                if lidx in seen:
                    continue
                seen.add(lidx)
                try:
                    line_endpoints[lidx] = (int(row["from_bus"]), int(row["to_bus"]))
                except (KeyError, TypeError, ValueError):
                    continue
            seen_geo = set()
            for raw_idx, row in lg.iterrows():
                lidx = int(raw_idx[0]) if isinstance(raw_idx, tuple) else int(raw_idx)
                if lidx in seen_geo or lidx not in line_endpoints:
                    continue
                seen_geo.add(lidx)
                points = _geometry_points(row[geom_col])
                if not points:
                    continue
                start = points[0]
                end = points[-1]
                fb, tb = line_endpoints[lidx]
                if fb not in coords:
                    coords[fb] = start
                if tb not in coords:
                    coords[tb] = end

    return coords


@lru_cache(maxsize=64)
def _build_mc_topology_cached(network_id: str) -> Dict:
    mc = get_mc_network(network_id)
    bus_ids = _mc_unique_bus_ids(mc)
    if not bus_ids:
        raise ValueError("Empty multiconductor network — no buses found.")

    edges = _mc_edges(mc)
    roles = _mc_bus_roles(mc, bus_ids)
    geo = _mc_geo_coords(mc, bus_ids, edges)
    line_geometry = _mc_line_geometry(mc)

    # Use geographic coordinates only when they cover most of the network;
    # otherwise fall back to a computed graph layout for a coherent diagram.
    coverage = len(geo) / max(len(bus_ids), 1)
    used_geo = coverage >= 0.6

    if used_geo:
        adj: Dict[int, List[int]] = {b: [] for b in bus_ids}
        for fb, tb, _kind, _id in edges:
            if fb in adj and tb in adj:
                adj[fb].append(tb)
                adj[tb].append(fb)
        for _ in range(5):
            still_missing = [b for b in bus_ids if b not in geo]
            if not still_missing:
                break
            progressed = False
            for b in still_missing:
                located = [geo[nb] for nb in adj.get(b, []) if nb in geo]
                if located:
                    geo[b] = (
                        sum(p[0] for p in located) / len(located),
                        sum(p[1] for p in located) / len(located),
                    )
                    progressed = True
            if not progressed:
                break
        if any(b not in geo for b in bus_ids):
            cx = sum(p[0] for p in geo.values()) / max(len(geo), 1)
            cy = sum(p[1] for p in geo.values()) / max(len(geo), 1)
            for b in bus_ids:
                geo.setdefault(b, (cx, cy))
        pos = geo
    else:
        g = nx.Graph()
        for b in bus_ids:
            g.add_node(b)
        for fb, tb, _kind, _id in edges:
            if fb in roles and tb in roles:
                g.add_edge(fb, tb)
        pos = _layout_graph(g)
        for b in bus_ids:
            pos.setdefault(b, (0.0, 0.0))

    bus_table = getattr(mc, "bus", None)
    buses: List[Dict] = []
    for b in bus_ids:
        x, y = pos[b]
        vn_kv = _mc_first_phase_value(bus_table, b, "vn_kv") if bus_table is not None else None
        name = _mc_first_phase_value(bus_table, b, "name") if bus_table is not None else None
        try:
            vn_kv = float(vn_kv) if vn_kv is not None else 0.0
        except (TypeError, ValueError):
            vn_kv = 0.0
        buses.append({
            "idx": int(b),
            "x": float(x),
            "y": float(y),
            "vn_kv": vn_kv,
            "name": str(name) if isinstance(name, str) and name.strip() else f"Bus {b}",
            "role": roles.get(b, "junction"),
        })

    branches: List[Dict] = []
    n_lines = 0
    n_trafos = 0
    for fb, tb, kind, edge_id in edges:
        branch = {"id": edge_id, "from": int(fb), "to": int(tb), "kind": kind}
        if used_geo and kind == "line" and edge_id.startswith("L"):
            try:
                line_idx = int(edge_id[1:])
            except ValueError:
                line_idx = None
            points = line_geometry.get(line_idx) if line_idx is not None else None
            if points:
                branch["points"] = [{"x": float(x), "y": float(y)} for x, y in points]
        branches.append(branch)
        if kind == "line":
            n_lines += 1
        elif kind == "trafo":
            n_trafos += 1

    branch_points = [
        point
        for branch in branches
        for point in branch.get("points", [])
    ]
    xs = [b["x"] for b in buses] + [p["x"] for p in branch_points]
    ys = [b["y"] for b in buses] + [p["y"] for p in branch_points]
    bbox = {
        "xmin": min(xs), "ymin": min(ys),
        "xmax": max(xs), "ymax": max(ys),
    } if buses else {"xmin": 0, "ymin": 0, "xmax": 1, "ymax": 1}

    def _n_unique_buses(table_name: str) -> int:
        df = getattr(mc, table_name, None)
        if df is None or len(df) == 0 or "bus" not in getattr(df, "columns", []):
            return 0
        try:
            return int(df["bus"].nunique())
        except (TypeError, ValueError):
            return 0

    return {
        "network_id": network_id,
        "geo": used_geo,
        "buses": buses,
        "branches": branches,
        "bbox": bbox,
        "counts": {
            "buses": len(buses),
            "lines": n_lines,
            "trafos": n_trafos,
            "loads": _n_unique_buses("asymmetric_load") or _n_unique_buses("load"),
            "gens": _n_unique_buses("asymmetric_sgen") or _n_unique_buses("sgen"),
            "slacks": sum(1 for b in buses if b["role"] == "slack"),
        },
    }


def build_topology(network_id: str) -> Dict:
    return copy.deepcopy(_build_topology_cached(network_id))
