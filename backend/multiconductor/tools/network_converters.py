import math
import os
import pickle
from typing import Dict, List, Optional, Tuple
from uuid import uuid4
import json

import numpy as np
import pandapower as pp
import pandapower.networks as pn
import pandas as pd

import multiconductor as mc
import multiconductor.shortcircuit as mc_shortcircuit
from multiconductor.pycci import cci_powerflow
from multiconductor.pycci.std_types import create_std_type, std_type_exists
try:
    from pyproj import Transformer
except Exception:  # pragma: no cover - optional dependency for geodata transform
    Transformer = None


def _safe_float(value, default: float = 0.0) -> float:
    """Convert a value to a safe float, handling NaN and Inf."""
    try:
        v = float(value)
        if not math.isfinite(v):
            return default
        return v
    except (TypeError, ValueError):
        return default


def _sanitize_for_json(obj):
    """Recursively replace non-finite floats and numpy types so json.dumps never fails."""
    if isinstance(obj, dict):
        return {k: _sanitize_for_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize_for_json(v) for v in obj]
    if isinstance(obj, float):
        return 0.0 if not math.isfinite(obj) else obj
    # Handle numpy scalar types that json.dumps cannot serialise
    try:
        if hasattr(obj, 'item'):  # numpy scalar
            v = obj.item()
            if isinstance(v, float) and not math.isfinite(v):
                return 0.0
            return v
    except Exception:
        pass
    return obj


def _scale_geodata_positions(
    coords: Dict[int, Tuple[float, float]],
    target_width: int = 2400,
    target_height: int = 1600,
    margin: int = 120,
) -> Dict[int, Tuple[int, int]]:
    if not coords:
        return {}

    xs = [v[0] for v in coords.values() if math.isfinite(v[0])]
    ys = [v[1] for v in coords.values() if math.isfinite(v[1])]
    if not xs or not ys:
        return {}

    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    width = max_x - min_x
    height = max_y - min_y

    if width <= 0 or height <= 0:
        return {}

    # Increase effective drawing area for larger networks to reduce visual bunching
    node_count = max(len(coords), 1)
    density_factor = max(1.0, math.sqrt(node_count / 250.0))
    effective_width = min(int(target_width * density_factor), 7200)
    effective_height = min(int(target_height * density_factor), 4800)

    scale_x = effective_width / width
    scale_y = effective_height / height
    scaled: Dict[int, Tuple[int, int]] = {}
    for bus_idx, (x, y) in coords.items():
        if not math.isfinite(x) or not math.isfinite(y):
            continue
        sx = int((x - min_x) * scale_x + margin)
        sy = int((max_y - y) * scale_y + margin)
        scaled[bus_idx] = (sx, sy)
    return scaled


def _project_epsg4431_to_wgs84(coords: Dict[int, Tuple[float, float]]) -> Dict[int, Tuple[float, float]]:
    if not coords or Transformer is None:
        return {}
    try:
        transformer = Transformer.from_crs("EPSG:4431", "EPSG:4326", always_xy=True)
    except Exception:
        return {}

    projected: Dict[int, Tuple[float, float]] = {}
    for bus_idx, (x, y) in coords.items():
        if not math.isfinite(x) or not math.isfinite(y):
            continue
        lon, lat = transformer.transform(x, y)
        if math.isfinite(lat) and math.isfinite(lon):
            projected[bus_idx] = (lat, lon)
    return projected


def _points_look_like_latlon(points: List[Tuple[float, float]]) -> bool:
    if not points:
        return False
    return all(-180 <= x <= 180 and -90 <= y <= 90 for x, y in points)


def _project_point_sequence_epsg4431_to_wgs84(
    points: List[Tuple[float, float]],
) -> List[Tuple[float, float]]:
    if not points or Transformer is None:
        return []
    try:
        transformer = Transformer.from_crs("EPSG:4431", "EPSG:4326", always_xy=True)
    except Exception:
        return []

    projected: List[Tuple[float, float]] = []
    for x, y in points:
        if not math.isfinite(x) or not math.isfinite(y):
            continue
        lon, lat = transformer.transform(x, y)
        if math.isfinite(lat) and math.isfinite(lon):
            projected.append((lat, lon))
    return projected


def _extract_geo_points(raw_value) -> List[Tuple[float, float]]:
    points: List[Tuple[float, float]] = []
    if isinstance(raw_value, dict):
        for value in raw_value.values():
            points.extend(_extract_geo_points(value))
        return points
    if not isinstance(raw_value, list):
        return points

    for point in raw_value:
        if isinstance(point, dict):
            points.extend(_extract_geo_points(point))
            continue
        if not isinstance(point, (list, tuple)) or len(point) < 2:
            continue
        px = _safe_float(point[0], float("nan"))
        py = _safe_float(point[1], float("nan"))
        if math.isfinite(px) and math.isfinite(py):
            points.append((px, py))
    return points


def _grid_layout_positions(indices: List[int], cols: int = 12, spacing: int = 120, start_x: int = 100, start_y: int = 100) -> Dict[int, Tuple[int, int]]:
    positions: Dict[int, Tuple[int, int]] = {}
    for idx, bus in enumerate(sorted(indices)):
        row = idx // cols
        col = idx % cols
        positions[bus] = (start_x + col * spacing, start_y + row * spacing)
    return positions


def _spring_layout_positions(
    pp_net: pp.pandapowerNet,
    bus_indices: List[int],
    target_width: int = 2400,
    target_height: int = 1600,
    margin: int = 120,
) -> Dict[int, Tuple[int, int]]:
    import networkx as nx
    G = nx.Graph()
    G.add_nodes_from(bus_indices)

    def add_edge(a: int, b: int) -> None:
        if a == b:
            return
        if a in G and b in G:
            G.add_edge(a, b)

    # 1. Lines
    if hasattr(pp_net, "line") and pp_net.line is not None and not pp_net.line.empty:
        for _, line in pp_net.line.iterrows():
            try:
                fb = line.from_bus
                tb = line.to_bus
                if isinstance(fb, tuple):
                    fb = fb[0]
                if isinstance(tb, tuple):
                    tb = tb[0]
                add_edge(int(fb), int(tb))
            except Exception:
                pass

    # 2. Switches
    if hasattr(pp_net, "switch") and pp_net.switch is not None and not pp_net.switch.empty:
        for _, switch in pp_net.switch.iterrows():
            try:
                bus = switch.get("bus")
                element = switch.get("element")
                if isinstance(bus, tuple):
                    bus = bus[0]
                if isinstance(element, tuple):
                    element = element[0]
                if str(switch.get("et", "")).lower() == "b":
                    add_edge(int(bus), int(element))
            except Exception:
                pass

    # 3. Transformers
    if hasattr(pp_net, "trafo") and pp_net.trafo is not None and not pp_net.trafo.empty:
        for _, trafo in pp_net.trafo.iterrows():
            try:
                hb = trafo.hv_bus
                lb = trafo.lv_bus
                if isinstance(hb, tuple):
                    hb = hb[0]
                if isinstance(lb, tuple):
                    lb = lb[0]
                add_edge(int(hb), int(lb))
            except Exception:
                pass

    # 4. Single-phase Transformers
    if hasattr(pp_net, "trafo1ph") and pp_net.trafo1ph is not None and not pp_net.trafo1ph.empty:
        for _, group in pp_net.trafo1ph.groupby(level=0):
            try:
                buses = sorted({int(b[0] if isinstance(b, tuple) else b) for b in group.index.get_level_values("bus")})
            except Exception:
                buses = []
            if len(buses) > 1:
                root = buses[0]
                for bus in buses[1:]:
                    add_edge(root, bus)

    # Compute spring layout
    pos = nx.spring_layout(G, k=1.5 / math.sqrt(max(len(bus_indices), 1)), seed=42)

    # Scale to target dimensions with margins
    node_count = max(len(bus_indices), 1)
    density_factor = max(1.0, math.sqrt(node_count / 250.0))
    effective_width = min(int(target_width * density_factor), 7200)
    effective_height = min(int(target_height * density_factor), 4800)

    width_range = effective_width - 2 * margin
    height_range = effective_height - 2 * margin

    positions: Dict[int, Tuple[int, int]] = {}
    for bus, p in pos.items():
        x = margin + int((p[0] + 1) / 2 * width_range)
        y = margin + int((p[1] + 1) / 2 * height_range)
        positions[bus] = (x, y)

    return positions


def _phase_code_from_numbers(phases: List[int]) -> str:
    labels = []
    for phase in sorted({int(p) for p in phases if p is not None}):
        if phase == 1:
            labels.append("A")
        elif phase == 2:
            labels.append("B")
        elif phase == 3:
            labels.append("C")
    return "".join(labels) or "ABC"


def _spread_overlapping_positions(
    positions: Dict[int, Tuple[int, int]],
    min_separation: int = 80,
) -> Dict[int, Tuple[int, int]]:
    if not positions:
        return {}

    grouped: Dict[Tuple[int, int], List[int]] = {}
    for bus_idx, pos in positions.items():
        grouped.setdefault(pos, []).append(bus_idx)

    adjusted = dict(positions)
    for (x, y), buses in grouped.items():
        if len(buses) <= 1:
            continue
        buses = sorted(buses)
        radius = min_separation * max(1, math.ceil(len(buses) / 10))
        for i, bus_idx in enumerate(buses):
            angle = (2 * math.pi * i) / len(buses)
            adjusted[bus_idx] = (
                int(x + radius * math.cos(angle)),
                int(y + radius * math.sin(angle)),
            )

    return adjusted


def _fill_missing_bus_positions_by_connectivity(
    pp_net: pp.pandapowerNet,
    bus_indices: List[int],
    initial_positions: Dict[int, Tuple[int, int]],
    spacing: int = 180,
) -> Dict[int, Tuple[int, int]]:
    adjacency: Dict[int, set] = {int(bus): set() for bus in bus_indices}

    def add_edge(a: int, b: int) -> None:
        if a == b:
            return
        if a in adjacency and b in adjacency:
            adjacency[a].add(b)
            adjacency[b].add(a)

    if hasattr(pp_net, "line") and pp_net.line is not None and not pp_net.line.empty:
        for _, line in pp_net.line.iterrows():
            add_edge(int(line.from_bus), int(line.to_bus))

    if hasattr(pp_net, "switch") and pp_net.switch is not None and not pp_net.switch.empty:
        for _, switch in pp_net.switch.iterrows():
            if str(switch.get("et", "")).lower() == "b":
                add_edge(int(switch.get("bus")), int(switch.get("element")))

    if hasattr(pp_net, "trafo") and pp_net.trafo is not None and not pp_net.trafo.empty:
        for _, trafo in pp_net.trafo.iterrows():
            add_edge(int(trafo.hv_bus), int(trafo.lv_bus))

    if hasattr(pp_net, "trafo1ph") and pp_net.trafo1ph is not None and not pp_net.trafo1ph.empty:
        for _, group in pp_net.trafo1ph.groupby(level=0):
            try:
                buses = sorted({int(b) for b in group.index.get_level_values("bus")})
            except Exception:
                buses = []
            if len(buses) > 1:
                root = buses[0]
                for bus in buses[1:]:
                    add_edge(root, bus)

    placed = {int(k): (int(v[0]), int(v[1])) for k, v in initial_positions.items()}
    unplaced = {int(bus) for bus in bus_indices if int(bus) not in placed}

    max_iterations = max(len(unplaced), 1)
    for _ in range(max_iterations):
        if not unplaced:
            break
        progress = False
        for bus in sorted(list(unplaced)):
            neighbors = adjacency.get(bus, set())
            anchored = [placed[n] for n in neighbors if n in placed]
            if not anchored:
                continue

            avg_x = sum(p[0] for p in anchored) / len(anchored)
            avg_y = sum(p[1] for p in anchored) / len(anchored)
            angle = (bus * 137.508) % 360
            angle_rad = math.radians(angle)
            radius = spacing
            placed[bus] = (
                int(avg_x + radius * math.cos(angle_rad)),
                int(avg_y + radius * math.sin(angle_rad)),
            )
            unplaced.remove(bus)
            progress = True
        if not progress:
            break

    if unplaced:
        if placed:
            max_x = max(x for x, _ in placed.values())
            min_y = min(y for _, y in placed.values())
        else:
            max_x = 100
            min_y = 100

        cols = 8
        start_x = max_x + spacing * 2
        start_y = max(100, min_y)
        for idx, bus in enumerate(sorted(unplaced)):
            row = idx // cols
            col = idx % cols
            placed[bus] = (start_x + col * spacing, start_y + row * spacing)

    return placed


def _bus_type(pp_net: pp.pandapowerNet, bus_idx: int) -> str:
    if not pp_net.ext_grid.empty and bus_idx in pp_net.ext_grid.bus.values:
        return "slack"
    if not pp_net.gen.empty and bus_idx in pp_net.gen.bus.values:
        return "pv"
    return "pq"


def _vector_group_from_connection(connection_type: str) -> str:
    mapping = {
        "Yg-Yg": "Yy0",
        "Yg-D": "Yd1",
        "D-Yg": "Dy1",
        "D-D": "Dd0",
    }
    return mapping.get(connection_type, "Yy0")


def _connection_type_from_vector_group(vector_group: str) -> str:
    vg = (vector_group or "").lower()
    if vg.startswith("yd") or "y" in vg and "d" in vg and vg.index("y") < vg.index("d"):
        return "Yg-D"
    if vg.startswith("dy") or "d" in vg and "y" in vg and vg.index("d") < vg.index("y"):
        return "D-Yg"
    if "d" in vg and "y" not in vg:
        return "D-D"
    return "Yg-Yg"


def _ensure_sequence_line_type(net: pp.pandapowerNet, r: float, x: float, c_nf: float, max_i_ka: float = 1.0) -> str:
    r = max(r, 1e-6)
    x = max(x, 1e-6)
    c_nf = max(c_nf, 0.0)
    key = (round(r, 6), round(x, 6), round(c_nf, 6), round(max_i_ka, 6))
    name = f"seq_{hash(key) & 0xfffffff}"
    if not std_type_exists(net, name, element="sequence"):
        data = {
            "r_ohm_per_km": r,
            "x_ohm_per_km": x,
            "r0_ohm_per_km": r * 3,
            "x0_ohm_per_km": x * 3,
            "c_nf_per_km": c_nf,
            "c0_nf_per_km": c_nf * 3,
            "max_i_ka": max_i_ka,
        }
        create_std_type(net, data, name, element="sequence", overwrite=True, check_required=False)
    return name


def _ensure_trafo_type(net: pp.pandapowerNet, sn_mva: float, vn_hv_kv: float, vn_lv_kv: float, vk_percent: float,
                       vkr_percent: float, vector_group: str, tap_pos: float) -> str:
    key = (round(sn_mva, 4), round(vn_hv_kv, 4), round(vn_lv_kv, 4), round(vk_percent, 4), round(vkr_percent, 4), vector_group)
    name = f"trafo_{hash(key) & 0xfffffff}"
    if not std_type_exists(net, name, element="trafo"):
        data = {
            "sn_mva": sn_mva,
            "vn_hv_kv": vn_hv_kv,
            "vn_lv_kv": vn_lv_kv,
            "vk_percent": vk_percent,
            "vkr_percent": vkr_percent,
            "pfe_kw": 0.0,
            "i0_percent": 0.0,
            "shift_degree": 0,
            "tap_side": "lv",
            "tap_neutral": 0,
            "tap_min": -5,
            "tap_max": 5,
            "tap_step_percent": 1.25,
            "tap_step_degree": 0,
            "vector_group": vector_group,
        }
        create_std_type(net, data, name, element="trafo", overwrite=True, check_required=False)
    return name


def _safe_float(value: float, default: float = 0.0) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return v if math.isfinite(v) else default


def _extract_bus_xy(bus_row) -> Optional[Tuple[float, float]]:
    if bus_row is None or not hasattr(bus_row, "get"):
        return None
    candidates = [
        ("x", "y"),
        ("x_ft", "y_ft"),
        ("x_coord", "y_coord"),
        ("x_coord_ft", "y_coord_ft"),
        ("x_usft", "y_usft"),
        ("utm_x", "utm_y"),
        ("x_utm", "y_utm"),
        ("easting", "northing"),
        ("east", "north"),
    ]
    for x_key, y_key in candidates:
        if x_key in bus_row and y_key in bus_row:
            x = _safe_float(bus_row.get(x_key), float("nan"))
            y = _safe_float(bus_row.get(y_key), float("nan"))
            if math.isfinite(x) and math.isfinite(y):
                return (x, y)
    return None


def _schematic_to_latlon(
    coords: Dict[int, Tuple[float, float]],
    center_lat: float = 34.0,
    center_lon: float = -118.0,
    span_deg: float = 0.15,
) -> Dict[int, Tuple[float, float]]:
    """Map schematic (x, y) coordinates into a small lat/lon bounding box."""
    if not coords:
        return {}
    xs = [v[0] for v in coords.values() if math.isfinite(v[0])]
    ys = [v[1] for v in coords.values() if math.isfinite(v[1])]
    if not xs or not ys:
        return {}
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    width = max_x - min_x or 1.0
    height = max_y - min_y or 1.0
    aspect = width / height
    span_lon = span_deg * max(aspect, 1.0)
    span_lat = span_deg * max(1.0 / aspect, 1.0)
    result: Dict[int, Tuple[float, float]] = {}
    for bus_idx, (x, y) in coords.items():
        if not math.isfinite(x) or not math.isfinite(y):
            continue
        norm_x = (x - min_x) / width
        norm_y = (y - min_y) / height
        lon = center_lon - span_lon / 2 + norm_x * span_lon
        lat = center_lat - span_lat / 2 + norm_y * span_lat
        result[bus_idx] = (lat, lon)
    return result


def _pandapower_net_to_ui(pp_net: pp.pandapowerNet) -> Dict[str, List[Dict]]:
    bus_indices = list(pp_net.bus.index)

    # Use bus_geodata for positions when available, otherwise fall back to spring layout
    bus_latlon: Dict[int, Tuple[float, float]] = {}
    if hasattr(pp_net, "bus_geodata") and pp_net.bus_geodata is not None and not pp_net.bus_geodata.empty:
        geo_coords: Dict[int, Tuple[float, float]] = {}
        for bus_idx in bus_indices:
            if bus_idx in pp_net.bus_geodata.index:
                row = pp_net.bus_geodata.loc[bus_idx]
                x = _safe_float(row.get("x") if hasattr(row, "get") else None, float("nan"))
                y = _safe_float(row.get("y") if hasattr(row, "get") else None, float("nan"))
                if math.isfinite(x) and math.isfinite(y):
                    geo_coords[bus_idx] = (x, y)
        if geo_coords:
            positions = _scale_geodata_positions(geo_coords)
            bus_latlon = _schematic_to_latlon(geo_coords)
            # Fill any missing buses using connectivity layout
            positions = _fill_missing_bus_positions_by_connectivity(pp_net, bus_indices, positions)
        else:
            positions = _spring_layout_positions(pp_net, bus_indices)
            bus_latlon = _schematic_to_latlon(positions)
    else:
        positions = _spring_layout_positions(pp_net, bus_indices)
        bus_latlon = _schematic_to_latlon(positions)

    elements: List[Dict] = []
    connections: List[Dict] = []
    bus_id_map: Dict[int, str] = {}

    for bus_idx in bus_indices:
        bus_id = str(uuid4())
        bus_id_map[bus_idx] = bus_id
        x, y = positions[bus_idx]
        bus_type = _bus_type(pp_net, bus_idx)
        el: Dict = {
            "id": bus_id,
            "name": pp_net.bus.at[bus_idx, "name"] if "name" in pp_net.bus.columns else f"Bus {bus_idx}",
            "type": "bus",
            "x": x,
            "y": y,
            "rotation": 0,
            "enabled": True,
            "nominalVoltageKV": _safe_float(pp_net.bus.at[bus_idx, "vn_kv"]),
            "busType": bus_type,
        }
        if bus_idx in bus_latlon:
            el["geoLat"] = bus_latlon[bus_idx][0]
            el["geoLon"] = bus_latlon[bus_idx][1]
        elements.append(el)

    # External grid(s)
    for eg_idx, eg in pp_net.ext_grid.iterrows():
        bus_id = bus_id_map.get(int(eg.bus))
        if not bus_id:
            continue
        x, y = positions[int(eg.bus)]
        source_id = str(uuid4())
        elements.append({
            "id": source_id,
            "name": eg.get("name") or f"Grid {eg.bus}",
            "type": "external_source",
            "x": x - 60,
            "y": y,
            "rotation": 0,
            "enabled": True,
            "voltageKV": _safe_float(pp_net.bus.at[int(eg.bus), "vn_kv"]),
            "shortCircuitMVA": 5000,
            "xrRatio": 15,
            "phaseAngle": _safe_float(eg.get("va_degree", 0)),
        })
        connections.append({
            "id": str(uuid4()),
            "fromElementId": source_id,
            "toElementId": bus_id,
            "fromPort": "output",
            "toPort": "input",
        })

    # Generators (PV buses)
    for gen_idx, gen in pp_net.gen.iterrows():
        bus_id = bus_id_map.get(int(gen.bus))
        if not bus_id:
            continue
        x, y = positions[int(gen.bus)]
        gen_id = str(uuid4())
        elements.append({
            "id": gen_id,
            "name": gen.get("name") or f"Gen {gen.bus}",
            "type": "generator",
            "x": x + 60,
            "y": y - 30,
            "rotation": 0,
            "enabled": True,
            "ratingMVA": _safe_float(gen.get("sn_mva")) or max(_safe_float(gen.p_mw) * 1.2, 1.0),
            "activePowerMW": _safe_float(gen.p_mw),
            "voltageSetpointPU": _safe_float(gen.get("vm_pu", 1.0), 1.0),
            "minReactivePowerMVAR": _safe_float(gen.get("min_q_mvar", -_safe_float(gen.p_mw) * 0.5)),
            "maxReactivePowerMVAR": _safe_float(gen.get("max_q_mvar", _safe_float(gen.p_mw) * 0.6)),
            "connectedBusId": bus_id,
        })
        connections.append({
            "id": str(uuid4()),
            "fromElementId": gen_id,
            "toElementId": bus_id,
            "fromPort": "output",
            "toPort": "input",
        })

    # Loads
    for load_idx, load in pp_net.load.iterrows():
        bus_id = bus_id_map.get(int(load.bus))
        if not bus_id:
            continue
        x, y = positions[int(load.bus)]
        load_id = str(uuid4())
        elements.append({
            "id": load_id,
            "name": load.get("name") or f"Load {load.bus}",
            "type": "load",
            "x": x + 60,
            "y": y + 30,
            "rotation": 0,
            "enabled": True,
            "activePowerKW": _safe_float(load.p_mw) * 1000,
            "reactivePowerKVAR": _safe_float(load.q_mvar) * 1000,
            "loadModel": "constant_power",
            "unbalanced": False,
            "phaseAPower": 33.33,
            "phaseBPower": 33.33,
            "phaseCPower": 33.34,
            "connectedBusId": bus_id,
        })
        connections.append({
            "id": str(uuid4()),
            "fromElementId": load_id,
            "toElementId": bus_id,
            "fromPort": "output",
            "toPort": "input",
        })

    # Lines
    for line_idx, line in pp_net.line.iterrows():
        from_bus_id = bus_id_map.get(int(line.from_bus))
        to_bus_id = bus_id_map.get(int(line.to_bus))
        if not from_bus_id or not to_bus_id:
            continue
        fx, fy = positions[int(line.from_bus)]
        tx, ty = positions[int(line.to_bus)]
        line_id = str(uuid4())
        c_nf = float(line.get("c_nf_per_km", 0))
        susceptance = 2 * math.pi * float(pp_net.f_hz) * (c_nf * 1e-9)
        elements.append({
            "id": line_id,
            "name": line.get("name") or f"L{line.from_bus}-{line.to_bus}",
            "type": "line",
            "x": (fx + tx) / 2,
            "y": (fy + ty) / 2,
            "rotation": 0,
            "enabled": True,
            "lengthKm": _safe_float(line.length_km, 1.0) if _safe_float(line.length_km, 1.0) > 0 else 1.0,
            "resistanceOhmPerKm": _safe_float(line.r_ohm_per_km),
            "reactanceOhmPerKm": _safe_float(line.x_ohm_per_km),
            "susceptanceSPerKm": _safe_float(susceptance),
            "fromElementId": from_bus_id,
            "toElementId": to_bus_id,
            "fromBusId": from_bus_id,
            "toBusId": to_bus_id,
        })
        connections.append({
            "id": str(uuid4()),
            "fromElementId": from_bus_id,
            "toElementId": line_id,
            "fromPort": "output",
            "toPort": "input",
        })
        connections.append({
            "id": str(uuid4()),
            "fromElementId": line_id,
            "toElementId": to_bus_id,
            "fromPort": "output",
            "toPort": "input",
        })

    # Transformers
    if hasattr(pp_net, "trafo") and not pp_net.trafo.empty:
        for tr_idx, tr in pp_net.trafo.iterrows():
            from_bus_id = bus_id_map.get(int(tr.hv_bus))
            to_bus_id = bus_id_map.get(int(tr.lv_bus))
            if not from_bus_id or not to_bus_id:
                continue
            fx, fy = positions[int(tr.hv_bus)]
            tx, ty = positions[int(tr.lv_bus)]
            trafo_id = str(uuid4())
            xr_ratio = 10.0
            if _safe_float(tr.get("vkr_percent", 0)) > 0 and _safe_float(tr.get("vk_percent", 0)) > 0:
                r = _safe_float(tr.vkr_percent)
                z = _safe_float(tr.vk_percent)
                x = math.sqrt(max(z * z - r * r, 0))
                if r > 0:
                    xr_ratio = x / r
            elements.append({
                "id": trafo_id,
                "name": tr.get("name") or f"T{tr.hv_bus}-{tr.lv_bus}",
                "type": "transformer",
                "x": (fx + tx) / 2,
                "y": (fy + ty) / 2,
                "rotation": 0,
                "enabled": True,
                "ratingMVA": _safe_float(tr.sn_mva),
                "primaryVoltageKV": _safe_float(tr.vn_hv_kv),
                "secondaryVoltageKV": _safe_float(tr.vn_lv_kv),
                "impedancePercent": _safe_float(tr.vk_percent),
                "xrRatio": xr_ratio,
                "tapPosition": _safe_float(tr.get("tap_pos", 0)),
                "connectionType": _connection_type_from_vector_group(tr.get("vector_group", "")),
                "fromBusId": from_bus_id,
                "toBusId": to_bus_id,
            })
            connections.append({
                "id": str(uuid4()),
                "fromElementId": from_bus_id,
                "toElementId": trafo_id,
                "fromPort": "output",
                "toPort": "input",
            })
            connections.append({
                "id": str(uuid4()),
                "fromElementId": trafo_id,
                "toElementId": to_bus_id,
                "fromPort": "output",
                "toPort": "input",
            })

    # Propagate geoLat/geoLon from buses to attached elements
    if bus_latlon:
        bus_id_to_latlon: Dict[str, Tuple[float, float]] = {}
        for bus_idx, uid in bus_id_map.items():
            if bus_idx in bus_latlon:
                bus_id_to_latlon[uid] = bus_latlon[bus_idx]
        for el in elements:
            if "geoLat" in el:
                continue
            # Elements attached to a single bus
            cbus = el.get("connectedBusId")
            if cbus and cbus in bus_id_to_latlon:
                el["geoLat"] = bus_id_to_latlon[cbus][0]
                el["geoLon"] = bus_id_to_latlon[cbus][1]
                continue
            # Lines / transformers between two buses
            fb = el.get("fromBusId")
            tb = el.get("toBusId")
            if fb and tb and fb in bus_id_to_latlon and tb in bus_id_to_latlon:
                fll = bus_id_to_latlon[fb]
                tll = bus_id_to_latlon[tb]
                el["geoLat"] = (fll[0] + tll[0]) / 2
                el["geoLon"] = (fll[1] + tll[1]) / 2

            # Fallback: find connected bus via connections list
            el_id = el.get("id")
            if el_id:
                for conn in connections:
                    peer = None
                    if conn.get("fromElementId") == el_id:
                        peer = conn.get("toElementId")
                    elif conn.get("toElementId") == el_id:
                        peer = conn.get("fromElementId")
                    if peer and peer in bus_id_to_latlon:
                        el["geoLat"] = bus_id_to_latlon[peer][0]
                        el["geoLon"] = bus_id_to_latlon[peer][1]
                        break

    return {"elements": elements, "connections": connections}


def pandapower_ieee118_to_ui() -> Dict[str, List[Dict]]:
    pkl_path = os.path.join(os.path.dirname(__file__), "data", "samples", "ieee118.pkl")
    if os.path.exists(pkl_path):
        with open(pkl_path, "rb") as f:
            net = pickle.load(f)
        return _pandapower_net_to_ui(net)
    return _pandapower_net_to_ui(pn.case118())


def pandapower_ieee9_to_ui() -> Dict[str, List[Dict]]:
    return _pandapower_net_to_ui(pn.case9())


def pandapower_ieee30_to_ui() -> Dict[str, List[Dict]]:
    return _pandapower_net_to_ui(pn.case30())


def pandapower_ieee123_to_ui() -> Dict[str, List[Dict]]:
    pkl_path = os.path.join(os.path.dirname(__file__), "data", "samples", "ieee123.pkl")
    with open(pkl_path, "rb") as f:
        net = pickle.load(f)
    return _pandapower_net_to_ui(net)


def ieee9500_sample_to_ui() -> Dict:
    pkl_path = os.path.join(os.path.dirname(__file__), "data", "samples", "ieee9500.pkl")
    with open(pkl_path, "rb") as f:
        net = pickle.load(f)
        pkl_bytes = None
    # Re-read as bytes for kernel registration
    with open(pkl_path, "rb") as f:
        pkl_bytes = f.read()
    from .network_serialization import network_to_dict
    from .kernel_manager import kernel_manager
    kernel_source = kernel_manager.register_uploaded_pkl(pkl_bytes, "ieee9500.pkl")
    payload = multiconductor_net_to_ui(net)
    payload["name"] = "IEEE 9500-Node"
    payload["description"] = "IEEE 9500-Node Test Feeder (multiconductor)"
    payload["kernelSource"] = kernel_source
    payload["networkData"] = network_to_dict(net)
    payload["analysisCapabilities"] = {
        "hasMeasurements": bool(
            hasattr(net, "measurement")
            and net.measurement is not None
            and not net.measurement.empty
        )
    }
    return payload


def multiconductor_net_to_ui(pp_net: pp.pandapowerNet) -> Dict[str, List[Dict]]:
    bus_indices = sorted(set(idx[0] if isinstance(idx, (tuple, list)) else idx for idx in pp_net.bus.index))
    bus_positions: Dict[int, Tuple[int, int]] = {}
    bus_geo_coords: Dict[int, Tuple[float, float]] = {}
    bus_geo_latlon: Dict[int, Tuple[float, float]] = {}

    def get_bus_row(bus_idx: int):
        bus_rows = None
        try:
            bus_rows = pp_net.bus.xs(bus_idx, level=0)
        except Exception:
            try:
                bus_rows = pp_net.bus.loc[bus_idx]
            except Exception:
                bus_rows = None
        if bus_rows is not None:
            if getattr(bus_rows, "ndim", 1) > 1 and not bus_rows.empty:
                return bus_rows.iloc[0]
            return bus_rows
        return None

    def _coords_look_like_latlon(coords: Dict[int, Tuple[float, float]]) -> bool:
        if not coords:
            return False
        return all(-180 <= x <= 180 and -90 <= y <= 90 for x, y in coords.values())

    if hasattr(pp_net, "bus_geodata") and pp_net.bus_geodata is not None and not pp_net.bus_geodata.empty:
        for bus_idx in bus_indices:
            geo_row = None
            try:
                geo_rows = pp_net.bus_geodata.xs(bus_idx, level=0)
                geo_row = geo_rows.iloc[0] if getattr(geo_rows, "ndim", 1) > 1 and not geo_rows.empty else geo_rows
            except Exception:
                try:
                    geo_row = pp_net.bus_geodata.loc[bus_idx]
                    if getattr(geo_row, "ndim", 1) > 1 and not geo_row.empty:
                        geo_row = geo_row.iloc[0]
                except Exception:
                    geo_row = None

            if geo_row is None:
                continue

            x = _safe_float(geo_row.get("x") if hasattr(geo_row, "get") else None, float("nan"))
            y = _safe_float(geo_row.get("y") if hasattr(geo_row, "get") else None, float("nan"))
            if (not math.isfinite(x) or not math.isfinite(y)) and hasattr(geo_row, "get"):
                x = _safe_float(geo_row.get("Longitude"), float("nan"))
                y = _safe_float(geo_row.get("Latitude"), float("nan"))
            if (not math.isfinite(x) or not math.isfinite(y)) and hasattr(geo_row, "get"):
                coords = geo_row.get("coords")
                if isinstance(coords, list) and coords:
                    point = coords[len(coords) // 2]
                    if isinstance(point, (list, tuple)) and len(point) >= 2:
                        x = _safe_float(point[0], float("nan"))
                        y = _safe_float(point[1], float("nan"))

            if math.isfinite(x) and math.isfinite(y):
                bus_geo_coords[bus_idx] = (x, y)

    if not bus_geo_coords:
        for bus_idx in bus_indices:
            bus_row = get_bus_row(bus_idx)
            xy = _extract_bus_xy(bus_row)
            if xy:
                bus_geo_coords[bus_idx] = xy

    if bus_geo_coords:
        bus_positions = _scale_geodata_positions(bus_geo_coords)
        if _coords_look_like_latlon(bus_geo_coords):
            bus_geo_latlon = {idx: (coord[1], coord[0]) for idx, coord in bus_geo_coords.items()}
        else:
            bus_geo_latlon = _project_epsg4431_to_wgs84(bus_geo_coords)

    if not bus_positions:
        bus_positions = _spring_layout_positions(pp_net, bus_indices)
        bus_geo_latlon = _schematic_to_latlon(bus_positions)
    else:
        bus_positions = _fill_missing_bus_positions_by_connectivity(
            pp_net,
            bus_indices,
            bus_positions,
            spacing=240,
        )

    bus_positions = _spread_overlapping_positions(bus_positions, min_separation=90)

    elements: List[Dict] = []
    connections: List[Dict] = []
    bus_id_map: Dict[int, str] = {}

    ext_grid_buses = set()
    if hasattr(pp_net, "ext_grid") and not pp_net.ext_grid.empty:
        ext_grid_buses = set(int(b) for b in pp_net.ext_grid.bus.values)

    for bus_idx in bus_indices:
        bus_row = get_bus_row(bus_idx)
        bus_id = str(uuid4())
        bus_id_map[bus_idx] = bus_id
        x, y = bus_positions.get(bus_idx, (100, 100))
        bus_type = "slack" if bus_idx in ext_grid_buses else "pq"
        elements.append({
            "id": bus_id,
            "name": bus_row.get("name") if bus_row is not None and hasattr(bus_row, "get") else f"Bus {bus_idx}",
            "type": "bus",
            "x": x,
            "y": y,
            "rotation": 0,
            "enabled": True,
            "nominalVoltageKV": _safe_float(bus_row.get("vn_kv") if bus_row is not None and hasattr(bus_row, "get") else None, 12.47),
            "busType": bus_type,
        })
        if bus_idx in bus_geo_coords:
            elements[-1]["geoX"] = bus_geo_coords[bus_idx][0]
            elements[-1]["geoY"] = bus_geo_coords[bus_idx][1]
        if bus_idx in bus_geo_latlon:
            elements[-1]["geoLat"] = bus_geo_latlon[bus_idx][0]
            elements[-1]["geoLon"] = bus_geo_latlon[bus_idx][1]

    # External grid(s)
    if hasattr(pp_net, "ext_grid") and not pp_net.ext_grid.empty:
        for _, eg in pp_net.ext_grid.iterrows():
            bus_idx = int(eg.bus)
            bus_id = bus_id_map.get(bus_idx)
            if not bus_id:
                continue
            x, y = bus_positions.get(bus_idx, (100, 100))
            bus_row = None
            try:
                bus_rows = pp_net.bus.xs(bus_idx, level=0)
                bus_row = bus_rows.iloc[0] if getattr(bus_rows, "ndim", 1) > 1 else bus_rows
            except Exception:
                try:
                    bus_row = pp_net.bus.loc[bus_idx]
                except Exception:
                    bus_row = None
            source_id = str(uuid4())
            elements.append({
                "id": source_id,
                "name": eg.get("name") or f"Grid {bus_idx}",
                "type": "external_source",
                "sourceType": "ext_grid",
                "x": x - 60,
                "y": y,
                "rotation": 0,
                "enabled": True,
                "voltageKV": _safe_float(bus_row.get("vn_kv") if bus_row is not None and hasattr(bus_row, "get") else None, 12.47),
                "shortCircuitMVA": 5000,
                "xrRatio": 15,
                "phaseAngle": _safe_float(eg.get("va_degree", 0)),
                "connectedBusId": bus_id,
            })
            connections.append({
                "id": str(uuid4()),
                "fromElementId": source_id,
                "toElementId": bus_id,
                "fromPort": "output",
                "toPort": "input",
            })

    # Loads
    if hasattr(pp_net, "load") and not pp_net.load.empty:
        for _, load in pp_net.load.iterrows():
            bus_id = bus_id_map.get(int(load.bus))
            if not bus_id:
                continue
            x, y = bus_positions.get(int(load.bus), (100, 100))
            load_id = str(uuid4())
            elements.append({
                "id": load_id,
                "name": load.get("name") or f"Load {load.bus}",
                "type": "load",
                "x": x + 60,
                "y": y + 30,
                "rotation": 0,
                "enabled": True,
                "activePowerKW": _safe_float(load.p_mw) * 1000,
                "reactivePowerKVAR": _safe_float(load.q_mvar) * 1000,
                "loadModel": "constant_power",
                "unbalanced": False,
                "phaseAPower": 33.33,
                "phaseBPower": 33.33,
                "phaseCPower": 33.34,
                "connectedBusId": bus_id,
            })
            connections.append({
                "id": str(uuid4()),
                "fromElementId": load_id,
                "toElementId": bus_id,
                "fromPort": "output",
                "toPort": "input",
            })

    # Asymmetric Loads
    if hasattr(pp_net, "asymmetric_load") and not pp_net.asymmetric_load.empty:
        load_df = pp_net.asymmetric_load
        group_cols = ["bus"]
        if "name" in load_df.columns:
            group_cols.append("name")
        grouped = load_df.groupby(group_cols)
        for keys, group in grouped:
            if isinstance(keys, tuple):
                bus_idx = int(keys[0])
                name = keys[1] if len(keys) > 1 else None
            else:
                bus_idx = int(keys)
                name = None
            bus_id = bus_id_map.get(bus_idx)
            if not bus_id:
                continue
            p_mw = _safe_float(group.get("p_mw", 0).sum())
            q_mvar = _safe_float(group.get("q_mvar", 0).sum())
            x, y = bus_positions.get(bus_idx, (100, 100))
            load_id = str(uuid4())
            elements.append({
                "id": load_id,
                "name": name or f"Load {bus_idx}",
                "type": "load",
                "sourceType": "asymmetric_load",
                "x": x + 40,
                "y": y + 24,
                "rotation": 0,
                "enabled": True,
                "activePowerKW": p_mw * 1000,
                "reactivePowerKVAR": q_mvar * 1000,
                "loadModel": "constant_power",
                "unbalanced": False,
                "phaseAPower": 33.33,
                "phaseBPower": 33.33,
                "phaseCPower": 33.34,
                "connectedBusId": bus_id,
            })
            connections.append({
                "id": str(uuid4()),
                "fromElementId": load_id,
                "toElementId": bus_id,
                "fromPort": "output",
                "toPort": "input",
            })

    # Generators
    if hasattr(pp_net, "sgen") and not pp_net.sgen.empty:
        for _, gen in pp_net.sgen.iterrows():
            bus_id = bus_id_map.get(int(gen.bus))
            if not bus_id:
                continue
            x, y = bus_positions.get(int(gen.bus), (100, 100))
            gen_id = str(uuid4())
            elements.append({
                "id": gen_id,
                "name": gen.get("name") or f"Gen {gen.bus}",
                "type": "generator",
                "x": x + 60,
                "y": y - 30,
                "rotation": 0,
                "enabled": True,
                "ratingMVA": _safe_float(gen.get("sn_mva")) or max(_safe_float(gen.p_mw) * 1.2, 1.0),
                "activePowerMW": _safe_float(gen.p_mw),
                "voltageSetpointPU": 1.0,
                "minReactivePowerMVAR": _safe_float(gen.get("min_q_mvar", -_safe_float(gen.p_mw) * 0.5)),
                "maxReactivePowerMVAR": _safe_float(gen.get("max_q_mvar", _safe_float(gen.p_mw) * 0.6)),
                "connectedBusId": bus_id,
            })
            connections.append({
                "id": str(uuid4()),
                "fromElementId": gen_id,
                "toElementId": bus_id,
                "fromPort": "output",
                "toPort": "input",
            })

    # Asymmetric Generators
    if hasattr(pp_net, "asymmetric_gen") and not pp_net.asymmetric_gen.empty:
        gen_df = pp_net.asymmetric_gen
        group_cols = ["bus"]
        if "name" in gen_df.columns:
            group_cols.append("name")
        grouped = gen_df.groupby(group_cols)
        for keys, group in grouped:
            if isinstance(keys, tuple):
                bus_idx = int(keys[0])
                name = keys[1] if len(keys) > 1 else None
            else:
                bus_idx = int(keys)
                name = None
            bus_id = bus_id_map.get(bus_idx)
            if not bus_id:
                continue
            p_mw = _safe_float(group.get("p_mw", 0).sum())
            sn_mva = _safe_float(group.get("sn_mva", 0).sum())
            vm_pu = _safe_float(group.get("vm_pu", 1.0).mean() if "vm_pu" in group else 1.0, 1.0)
            if p_mw == 0 and sn_mva == 0:
                continue
            x, y = bus_positions.get(bus_idx, (100, 100))
            gen_id = str(uuid4())
            elements.append({
                "id": gen_id,
                "name": name or f"Gen {bus_idx}",
                "type": "generator",
                "x": x + 40,
                "y": y - 24,
                "rotation": 0,
                "enabled": True,
                "ratingMVA": sn_mva or max(p_mw * 1.2, 1.0),
                "activePowerMW": p_mw,
                "voltageSetpointPU": vm_pu,
                "minReactivePowerMVAR": -abs(p_mw) * 0.5,
                "maxReactivePowerMVAR": abs(p_mw) * 0.6,
                "connectedBusId": bus_id,
            })
            connections.append({
                "id": str(uuid4()),
                "fromElementId": gen_id,
                "toElementId": bus_id,
                "fromPort": "output",
                "toPort": "input",
            })

    if hasattr(pp_net, "asymmetric_sgen") and not pp_net.asymmetric_sgen.empty:
        sgen_df = pp_net.asymmetric_sgen
        group_cols = ["bus"]
        if "name" in sgen_df.columns:
            group_cols.append("name")
        grouped = sgen_df.groupby(group_cols)
        for keys, group in grouped:
            if isinstance(keys, tuple):
                bus_idx = int(keys[0])
                name = keys[1] if len(keys) > 1 else None
            else:
                bus_idx = int(keys)
                name = None
            bus_id = bus_id_map.get(bus_idx)
            if not bus_id:
                continue
            p_mw = _safe_float(group.get("p_mw", 0).sum())
            sn_mva = _safe_float(group.get("sn_mva", 0).sum())
            if p_mw == 0 and sn_mva == 0:
                continue
            x, y = bus_positions.get(bus_idx, (100, 100))
            gen_id = str(uuid4())
            elements.append({
                "id": gen_id,
                "name": name or f"SGen {bus_idx}",
                "type": "generator",
                "sourceType": "asymmetric_sgen",
                "x": x + 40,
                "y": y - 24,
                "rotation": 0,
                "enabled": True,
                "ratingMVA": sn_mva or max(p_mw * 1.2, 1.0),
                "activePowerMW": p_mw,
                "voltageSetpointPU": 1.0,
                "minReactivePowerMVAR": -abs(p_mw) * 0.5,
                "maxReactivePowerMVAR": abs(p_mw) * 0.6,
                "connectedBusId": bus_id,
            })
            connections.append({
                "id": str(uuid4()),
                "fromElementId": gen_id,
                "toElementId": bus_id,
                "fromPort": "output",
                "toPort": "input",
            })

    # External Grid Sequence sources
    if hasattr(pp_net, "ext_grid_sequence") and pp_net.ext_grid_sequence is not None and not pp_net.ext_grid_sequence.empty:
        seq_df = pp_net.ext_grid_sequence
        group_cols = ["bus"]
        if "name" in seq_df.columns:
            group_cols.append("name")
        grouped = seq_df.groupby(group_cols)
        for keys, group in grouped:
            if isinstance(keys, tuple):
                bus_idx = int(keys[0])
                name = keys[1] if len(keys) > 1 else None
            else:
                bus_idx = int(keys)
                name = None
            bus_id = bus_id_map.get(bus_idx)
            if not bus_id:
                continue
            x, y = bus_positions.get(bus_idx, (100, 100))
            vm_pu = _safe_float(group.get("vm_pu", 1.0).mean() if "vm_pu" in group else 1.0, 1.0)
            va_degree = _safe_float(group.get("va_degree", 0.0).mean() if "va_degree" in group else 0.0, 0.0)
            r_ohm = _safe_float(group.get("r_ohm", 0.0).mean() if "r_ohm" in group else 0.0, 0.0)
            x_ohm = _safe_float(group.get("x_ohm", 0.0).mean() if "x_ohm" in group else 0.0, 0.0)
            seq_id = str(uuid4())
            elements.append({
                "id": seq_id,
                "name": name or f"Seq Grid {bus_idx}",
                "type": "external_source",
                "sourceType": "ext_grid_sequence",
                "x": x - 70,
                "y": y - 24,
                "rotation": 0,
                "enabled": True,
                "voltageSetpointPU": vm_pu,
                "phaseAngle": va_degree,
                "resistanceOhm": r_ohm,
                "reactanceOhm": x_ohm,
                "connectedBusId": bus_id,
            })
            connections.append({
                "id": str(uuid4()),
                "fromElementId": seq_id,
                "toElementId": bus_id,
                "fromPort": "output",
                "toPort": "input",
            })

    # Shunts -> Capacitors
    if hasattr(pp_net, "shunt") and pp_net.shunt is not None and not pp_net.shunt.empty:
        for _, shunt in pp_net.shunt.iterrows():
            bus_idx = int(shunt.get("bus"))
            bus_id = bus_id_map.get(bus_idx)
            if not bus_id:
                continue
            x, y = bus_positions.get(bus_idx, (100, 100))
            shunt_id = str(uuid4())
            q_mvar = _safe_float(shunt.get("q_mvar", 0.0), 0.0)
            elements.append({
                "id": shunt_id,
                "name": shunt.get("name") or f"Shunt {bus_idx}",
                "type": "capacitor",
                "sourceType": "shunt",
                "x": x - 40,
                "y": y + 24,
                "rotation": 0,
                "enabled": True,
                "reactivePowerKVAR": q_mvar * 1000,
                "connectedBusId": bus_id,
            })
            connections.append({
                "id": str(uuid4()),
                "fromElementId": shunt_id,
                "toElementId": bus_id,
                "fromPort": "output",
                "toPort": "input",
            })

    # Switches (bus-bus)
    if hasattr(pp_net, "switch") and not pp_net.switch.empty:
        for switch_idx, group in pp_net.switch.groupby(level=0):
            row = group.iloc[0]
            if str(row.get("et", "")).lower() != "b":
                continue
            bus_a = int(row.get("bus"))
            bus_b = int(row.get("element"))
            bus_a_id = bus_id_map.get(bus_a)
            bus_b_id = bus_id_map.get(bus_b)
            if not bus_a_id or not bus_b_id:
                continue
            fx, fy = bus_positions.get(bus_a, (100, 100))
            tx, ty = bus_positions.get(bus_b, (100, 100))
            switch_id = str(uuid4())
            closed_val = row.get("closed", True)
            if isinstance(closed_val, str):
                is_closed = closed_val.strip().lower() in ("true", "1", "yes", "y", "t")
            else:
                is_closed = bool(closed_val)
            elements.append({
                "id": switch_id,
                "name": row.get("name") or f"SW{bus_a}-{bus_b}",
                "type": "switch",
                "x": (fx + tx) / 2,
                "y": (fy + ty) / 2,
                "rotation": 0,
                "enabled": True,
                "isClosed": is_closed,
                "fromBusId": bus_a_id,
                "toBusId": bus_b_id,
            })
            connections.append({
                "id": str(uuid4()),
                "fromElementId": bus_a_id,
                "toElementId": switch_id,
                "fromPort": "output",
                "toPort": "input",
            })
            connections.append({
                "id": str(uuid4()),
                "fromElementId": switch_id,
                "toElementId": bus_b_id,
                "fromPort": "output",
                "toPort": "input",
            })

    # Single-phase transformers (trafo1ph)
    if hasattr(pp_net, "trafo1ph") and not pp_net.trafo1ph.empty:
        for trafo_idx, group in pp_net.trafo1ph.groupby(level=0):
            bus_levels = group.index.get_level_values("bus")
            buses = sorted({int(b) for b in bus_levels})
            if len(buses) < 2:
                continue
            bus_v = {}
            for bus_id, sub in group.groupby(level="bus"):
                bus_v[int(bus_id)] = _safe_float(sub.get("vn_kv", 0).mean(), 0.0)
            buses_sorted = sorted(buses, key=lambda b: bus_v.get(b, 0.0), reverse=True)
            hv_bus = buses_sorted[0]
            hv_bus_id = bus_id_map.get(hv_bus)
            if not hv_bus_id:
                continue
            name = None
            if "name" in group.columns:
                name_series = group["name"].dropna()
                if not name_series.empty:
                    name = name_series.iloc[0]
            sn_mva = _safe_float(group.get("sn_mva", 0).sum(), 0.0)
            vk_percent = _safe_float(group.get("vk_percent", 0).mean(), 5.75)
            vkr_percent = _safe_float(group.get("vkr_percent", 0).mean(), 0.0)
            xr_ratio = 10.0
            if vkr_percent > 0 and vk_percent > 0:
                x = math.sqrt(max(vk_percent * vk_percent - vkr_percent * vkr_percent, 0))
                xr_ratio = x / vkr_percent if vkr_percent > 0 else xr_ratio
            tap_pos = _safe_float(group.get("tap_pos", 0).mean(), 0.0)
            in_service_val = group.get("in_service", True)
            if hasattr(in_service_val, "all"):
                in_service_val = in_service_val.all()
            if isinstance(in_service_val, str):
                in_service = in_service_val.strip().lower() in ("true", "1", "yes", "y", "t")
            else:
                in_service = bool(in_service_val)
            for lv_bus in buses_sorted[1:]:
                lv_bus_id = bus_id_map.get(lv_bus)
                if not lv_bus_id:
                    continue
                fx, fy = bus_positions.get(hv_bus, (100, 100))
                tx, ty = bus_positions.get(lv_bus, (100, 100))
                trafo_id = str(uuid4())
                elements.append({
                    "id": trafo_id,
                    "name": name or f"T1ph{trafo_idx}",
                    "type": "transformer",
                    "x": (fx + tx) / 2,
                    "y": (fy + ty) / 2,
                    "rotation": 0,
                    "enabled": in_service,
                    "ratingMVA": sn_mva or 0.1,
                    "primaryVoltageKV": bus_v.get(hv_bus, 0.0),
                    "secondaryVoltageKV": bus_v.get(lv_bus, 0.0),
                    "impedancePercent": vk_percent,
                    "xrRatio": xr_ratio,
                    "tapPosition": tap_pos,
                    "connectionType": "Yg-Yg",
                    "fromBusId": hv_bus_id,
                    "toBusId": lv_bus_id,
                })
                connections.append({
                    "id": str(uuid4()),
                    "fromElementId": hv_bus_id,
                    "toElementId": trafo_id,
                    "fromPort": "output",
                    "toPort": "input",
                })
                connections.append({
                    "id": str(uuid4()),
                    "fromElementId": trafo_id,
                    "toElementId": lv_bus_id,
                    "fromPort": "output",
                    "toPort": "input",
                })

    # Lines – extract line_geodata coordinates
    line_geo_coords: Dict[int, Tuple[float, float]] = {}
    line_geo_latlon: Dict[int, Tuple[float, float]] = {}
    line_geo_paths: Dict[int, List[Tuple[float, float]]] = {}
    line_geo_paths_latlon: Dict[int, List[Tuple[float, float]]] = {}
    line_positions: Dict[int, Tuple[int, int]] = {}
    if hasattr(pp_net, "line_geodata") and pp_net.line_geodata is not None and not pp_net.line_geodata.empty:
        for line_idx in sorted(set(idx[0] for idx in pp_net.line.index)):
            geo_row = None
            try:
                geo_rows = pp_net.line_geodata.xs(line_idx, level=0)
                geo_row = geo_rows.iloc[0] if getattr(geo_rows, "ndim", 1) > 1 and not geo_rows.empty else geo_rows
            except Exception:
                try:
                    geo_row = pp_net.line_geodata.loc[line_idx]
                    if getattr(geo_row, "ndim", 1) > 1 and not geo_row.empty:
                        geo_row = geo_row.iloc[0]
                except Exception:
                    geo_row = None

            if geo_row is None:
                continue

            valid_points: List[Tuple[float, float]] = []
            if hasattr(geo_row, "get"):
                coords = geo_row.get("coords")
                valid_points = _extract_geo_points(coords)
                if not valid_points:
                    valid_points = _extract_geo_points(geo_row.get("Geometry"))

            lx = _safe_float(geo_row.get("x") if hasattr(geo_row, "get") else None, float("nan"))
            ly = _safe_float(geo_row.get("y") if hasattr(geo_row, "get") else None, float("nan"))
            if (not math.isfinite(lx) or not math.isfinite(ly)) and valid_points:
                mid_point = valid_points[len(valid_points) // 2]
                lx = mid_point[0]
                ly = mid_point[1]
            if (not math.isfinite(lx) or not math.isfinite(ly)) and hasattr(geo_row, "get"):
                lx = _safe_float(geo_row.get("Longitude"), float("nan"))
                ly = _safe_float(geo_row.get("Latitude"), float("nan"))

            if valid_points:
                line_geo_paths[line_idx] = valid_points
            elif math.isfinite(lx) and math.isfinite(ly):
                line_geo_paths[line_idx] = [(lx, ly)]

            if math.isfinite(lx) and math.isfinite(ly):
                line_geo_coords[line_idx] = (lx, ly)
    if line_geo_coords:
        if _coords_look_like_latlon(line_geo_coords):
            line_geo_latlon = {idx: (coord[1], coord[0]) for idx, coord in line_geo_coords.items()}
        else:
            line_geo_latlon = _project_epsg4431_to_wgs84(line_geo_coords)
        # Scale line coords together with bus coords so they share the same viewport
        combined: Dict[int, Tuple[float, float]] = {}
        offset = max(bus_geo_coords.keys(), default=-1) + 1
        combined.update(bus_geo_coords)
        line_offset_map: Dict[int, int] = {}
        for i, (lidx, coord) in enumerate(line_geo_coords.items()):
            key = offset + i
            combined[key] = coord
            line_offset_map[lidx] = key
        combined_positions = _scale_geodata_positions(combined)
        for lidx, key in line_offset_map.items():
            if key in combined_positions:
                line_positions[lidx] = combined_positions[key]
    for line_idx, points in line_geo_paths.items():
        if _points_look_like_latlon(points):
            line_geo_paths_latlon[line_idx] = [(y, x) for x, y in points]
            continue
        projected_points = _project_point_sequence_epsg4431_to_wgs84(points)
        if projected_points:
            line_geo_paths_latlon[line_idx] = projected_points

    if hasattr(pp_net, "line") and not pp_net.line.empty:
        std_sequence = {}
        if hasattr(pp_net, "std_types") and isinstance(pp_net.std_types, dict):
            std_sequence = pp_net.std_types.get("sequence", {}) or {}

        for line_idx, group in pp_net.line.groupby(level=0):
            line = group.iloc[0]
            from_bus_id = bus_id_map.get(int(line.from_bus))
            to_bus_id = bus_id_map.get(int(line.to_bus))
            if not from_bus_id or not to_bus_id:
                continue
            fx, fy = bus_positions.get(int(line.from_bus), (100, 100))
            tx, ty = bus_positions.get(int(line.to_bus), (100, 100))
            line_id = str(uuid4())
            std_name = line.get("std_type")
            std = std_sequence.get(std_name, {}) if std_name else {}
            r = _safe_float(std.get("r_ohm_per_km", 0.1), 0.1)
            x = _safe_float(std.get("x_ohm_per_km", 0.4), 0.4)
            c_nf = _safe_float(std.get("c_nf_per_km", 0.0), 0.0)
            susceptance = 2 * math.pi * float(pp_net.f_hz) * (c_nf * 1e-9)
            phase_numbers = []
            if "from_phase" in group.columns:
                phase_numbers.extend(
                    int(phase)
                    for phase in group["from_phase"].dropna().tolist()
                    if _safe_float(phase, float("nan")) in (1, 2, 3)
                )
            if not phase_numbers and "to_phase" in group.columns:
                phase_numbers.extend(
                    int(phase)
                    for phase in group["to_phase"].dropna().tolist()
                    if _safe_float(phase, float("nan")) in (1, 2, 3)
                )
            phase_code = _phase_code_from_numbers(phase_numbers)
            in_service_val = group.get("in_service", True)
            if hasattr(in_service_val, "all"):
                in_service_val = in_service_val.all()
            if isinstance(in_service_val, str):
                in_service = in_service_val.strip().lower() in ("true", "1", "yes", "y", "t")
            else:
                in_service = bool(in_service_val)
            # Use line_geodata position if available, otherwise midpoint of from/to bus
            if int(line_idx) in line_positions:
                mx, my = line_positions[int(line_idx)]
            else:
                mx, my = (fx + tx) / 2, (fy + ty) / 2
            el = {
                "id": line_id,
                "name": line.get("name") or f"L{line.from_bus}-{line.to_bus}",
                "type": "line",
                "x": mx,
                "y": my,
                "rotation": 0,
                "enabled": in_service,
                "lengthKm": _safe_float(line.length_km, 1.0) if _safe_float(line.length_km, 1.0) > 0 else 1.0,
                "resistanceOhmPerKm": r,
                "reactanceOhmPerKm": x,
                "susceptanceSPerKm": _safe_float(susceptance),
                "fromElementId": from_bus_id,
                "toElementId": to_bus_id,
                "fromBusId": from_bus_id,
                "toBusId": to_bus_id,
                "phaseCode": phase_code,
            }
            if int(line_idx) in line_geo_coords:
                el["geoX"] = line_geo_coords[int(line_idx)][0]
                el["geoY"] = line_geo_coords[int(line_idx)][1]
            if int(line_idx) in line_geo_latlon:
                el["geoLat"] = line_geo_latlon[int(line_idx)][0]
                el["geoLon"] = line_geo_latlon[int(line_idx)][1]
            if int(line_idx) in line_geo_paths_latlon:
                el["geoPath"] = [
                    [lat, lon] for lat, lon in line_geo_paths_latlon[int(line_idx)]
                ]
            elements.append(el)

    return {"elements": elements, "connections": connections}


def build_mc_from_ui(elements: List[Dict], connections: List[Dict]) -> pp.pandapowerNet:
    net = mc.create_empty_network(sn_mva=100)
    element_by_id = {el["id"]: el for el in elements}
    bus_map: Dict[str, int] = {}

    # Create buses
    for el in elements:
        if el.get("type") != "bus":
            continue
        bus_idx = mc.create_bus(
            net,
            vn_kv=float(el.get("nominalVoltageKV", 13.8)),
            num_phases=4,
            grounded_phases=(0,),
            name=el.get("name"),
        )
        bus_map[el["id"]] = bus_idx

    def connected_bus_id(element_id: str) -> Optional[str]:
        element = element_by_id.get(element_id, {})
        if element.get("connectedBusId"):
            return element["connectedBusId"]
        candidates = []
        for conn in connections:
            if conn.get("fromElementId") == element_id:
                candidates.append(conn.get("toElementId"))
            elif conn.get("toElementId") == element_id:
                candidates.append(conn.get("fromElementId"))
        for cid in candidates:
            if cid in bus_map:
                return cid
        return None

    def connected_bus_ids(element_id: str) -> List[str]:
        element = element_by_id.get(element_id, {})
        if element.get("fromBusId") and element.get("toBusId"):
            return [element.get("fromBusId"), element.get("toBusId")]
        candidates = []
        for conn in connections:
            if conn.get("fromElementId") == element_id:
                candidates.append(conn.get("toElementId"))
            elif conn.get("toElementId") == element_id:
                candidates.append(conn.get("fromElementId"))
        return [cid for cid in candidates if cid in bus_map]

    # External sources
    for el in elements:
        if el.get("type") != "external_source":
            continue
        bus_id = connected_bus_id(el["id"])
        if not bus_id:
            continue
        bus_idx = bus_map[bus_id]
        v_kv = float(el.get("voltageKV", 13.8))
        sc_mva = float(el.get("shortCircuitMVA", 100))
        xr = float(el.get("xrRatio", 10))
        z_ohm = (v_kv ** 2) / sc_mva if sc_mva > 0 else 0.001
        r_ohm = z_ohm / math.sqrt(1 + xr * xr) if xr > 0 else z_ohm
        x_ohm = r_ohm * xr
        ext_grid_idx = mc.create_ext_grid(
            net,
            bus=bus_idx,
            from_phase=(1, 2, 3),
            to_phase=0,
            vm_pu=1.0,
            va_degree=float(el.get("phaseAngle", 0)),
            r_ohm=r_ohm,
            x_ohm=x_ohm,
            name=el.get("name"),
        )
        try:
            net.ext_grid.at[ext_grid_idx, "s_sc_max_mva"] = sc_mva
            net.ext_grid.at[ext_grid_idx, "s_sc_min_mva"] = sc_mva
            net.ext_grid.at[ext_grid_idx, "rx_max"] = 1 / xr if xr else 0.1
            net.ext_grid.at[ext_grid_idx, "rx_min"] = 1 / xr if xr else 0.1
            net.ext_grid.at[ext_grid_idx, "x0x_max"] = 1.0
            net.ext_grid.at[ext_grid_idx, "x0x_min"] = 1.0
            net.ext_grid.at[ext_grid_idx, "r0x0_max"] = 0.1
            net.ext_grid.at[ext_grid_idx, "r0x0_min"] = 0.1
        except Exception:
            pass

    # Loads
    for el in elements:
        if el.get("type") != "load":
            continue
        bus_id = connected_bus_id(el["id"])
        if not bus_id:
            continue
        bus_idx = bus_map[bus_id]
        p_mw_total = float(el.get("activePowerKW", 0)) / 1000
        q_mvar_total = float(el.get("reactivePowerKVAR", 0)) / 1000
        load_model = el.get("loadModel") or "constant_power"
        const_z_percent_p = 0
        const_i_percent_p = 0
        const_z_percent_q = 0
        const_i_percent_q = 0
        if load_model == "constant_current":
            const_i_percent_p = 100
            const_i_percent_q = 100
        elif load_model == "constant_impedance":
            const_z_percent_p = 100
            const_z_percent_q = 100

        unbalanced = bool(el.get("unbalanced"))
        if unbalanced:
            phase_a = float(el.get("phaseAPower", 33.33) or 0)
            phase_b = float(el.get("phaseBPower", 33.33) or 0)
            phase_c = float(el.get("phaseCPower", 33.34) or 0)
            total = phase_a + phase_b + phase_c
            if total <= 0:
                weights = (1 / 3, 1 / 3, 1 / 3)
            else:
                weights = (phase_a / total, phase_b / total, phase_c / total)
            p_mw = tuple(p_mw_total * w for w in weights)
            q_mvar = tuple(q_mvar_total * w for w in weights)
        else:
            p_mw = p_mw_total / 3
            q_mvar = q_mvar_total / 3
        mc.create_asymmetric_load(
            net,
            bus=bus_idx,
            from_phase=(1, 2, 3),
            to_phase=0,
            p_mw=p_mw,
            q_mvar=q_mvar,
            name=el.get("name"),
            type=load_model,
            const_z_percent_p=const_z_percent_p,
            const_i_percent_p=const_i_percent_p,
            const_z_percent_q=const_z_percent_q,
            const_i_percent_q=const_i_percent_q,
        )

    # Generators (PQ)
    for el in elements:
        if el.get("type") != "generator":
            continue
        bus_id = connected_bus_id(el["id"])
        if not bus_id:
            continue
        bus_idx = bus_map[bus_id]
        p_mw_total = float(el.get("activePowerMW", 0))
        sn_mva = float(el.get("ratingMVA", p_mw_total * 1.2)) / 3 if p_mw_total else None
        mc.create_asymmetric_sgen(
            net,
            bus=bus_idx,
            from_phase=(1, 2, 3),
            to_phase=0,
            p_mw=p_mw_total / 3,
            q_mvar=0.0,
            sn_mva=sn_mva,
            name=el.get("name"),
        )

    # Lines and cables
    for el in elements:
        if el.get("type") not in ["line", "cable"]:
            continue
        bus_ids = connected_bus_ids(el["id"])
        if len(bus_ids) < 2:
            continue
        from_bus_id, to_bus_id = bus_ids[0], bus_ids[1]
        from_bus = bus_map[from_bus_id]
        to_bus = bus_map[to_bus_id]
        length_km = float(el.get("lengthKm", 1)) or 1.0
        r_ohm = float(el.get("resistanceOhmPerKm", 0.1))
        x_ohm = float(el.get("reactanceOhmPerKm", 0.4))
        susceptance = float(el.get("susceptanceSPerKm", 0))
        c_nf = (susceptance / (2 * math.pi * net.f_hz)) * 1e9 if susceptance else 0.0
        std_name = _ensure_sequence_line_type(net, r_ohm, x_ohm, c_nf)
        mc.create_line(
            net,
            std_type=std_name,
            model_type="sequence",
            from_bus=from_bus,
            from_phase=(1, 2, 3),
            to_bus=to_bus,
            to_phase=(1, 2, 3),
            length_km=length_km,
            name=el.get("name"),
        )

    # Switches (bus-bus)
    for el in elements:
        if el.get("type") != "switch":
            continue
        bus_ids = connected_bus_ids(el["id"])
        if len(bus_ids) < 2:
            continue
        from_bus_id, to_bus_id = bus_ids[0], bus_ids[1]
        from_bus = bus_map[from_bus_id]
        to_bus = bus_map[to_bus_id]
        is_closed = bool(el.get("isClosed", True))
        mc.create_switch(
            net,
            bus=from_bus,
            phase=(1, 2, 3),
            element=to_bus,
            et="b",
            closed=is_closed,
            name=el.get("name"),
        )

    # Transformers
    for el in elements:
        if el.get("type") != "transformer":
            continue
        bus_ids = connected_bus_ids(el["id"])
        if len(bus_ids) < 2:
            continue
        from_bus_id, to_bus_id = bus_ids[0], bus_ids[1]
        from_bus_el = element_by_id.get(from_bus_id, {})
        to_bus_el = element_by_id.get(to_bus_id, {})
        from_v = float(from_bus_el.get("nominalVoltageKV", 0) or 0)
        to_v = float(to_bus_el.get("nominalVoltageKV", 0) or 0)
        if from_v >= to_v:
            hv_bus_id, lv_bus_id = from_bus_id, to_bus_id
        else:
            hv_bus_id, lv_bus_id = to_bus_id, from_bus_id
        hv_bus = bus_map[hv_bus_id]
        lv_bus = bus_map[lv_bus_id]
        vk_percent = float(el.get("impedancePercent", 5.75))
        xr_ratio = float(el.get("xrRatio", 10))
        vkr_percent = vk_percent / math.sqrt(1 + xr_ratio * xr_ratio) if xr_ratio > 0 else vk_percent
        std_name = _ensure_trafo_type(
            net,
            sn_mva=float(el.get("ratingMVA", 10)),
            vn_hv_kv=float(el.get("primaryVoltageKV", 13.8)),
            vn_lv_kv=float(el.get("secondaryVoltageKV", 0.48)),
            vk_percent=vk_percent,
            vkr_percent=vkr_percent,
            vector_group=_vector_group_from_connection(el.get("connectionType", "Yg-Yg")),
            tap_pos=float(el.get("tapPosition", 0)),
        )
        mc.create_transformer_3ph(
            net,
            hv_bus=hv_bus,
            lv_bus=lv_bus,
            std_type=std_name,
            tap_pos=float(el.get("tapPosition", 0)),
            name=el.get("name", "Trafo"),
        )

    return net


def run_mc_loadflow(elements: List[Dict], connections: List[Dict], network_id: str, options: Dict = None) -> Dict:
    import time
    import logging as _logging
    _lf_log = _logging.getLogger("run_mc_loadflow")

    net = build_mc_from_ui(elements, connections)

    # ── Pre-solve diagnostic audit ────────────────────────────────────────────
    try:
        from .pf_diagnostics import audit_network as _audit
    except ImportError:
        try:
            from pf_diagnostics import audit_network as _audit
        except ImportError:
            _audit = None

    audit_findings: Dict = {}
    if _audit is not None:
        audit_findings = _audit(net, verbose=False)
        for issue in audit_findings.get("errors", []):
            _lf_log.error("[pre-solve] %s", issue)
        for issue in audit_findings.get("warnings", []):
            _lf_log.warning("[pre-solve] %s", issue)
        _lf_log.info(
            "[pre-solve] network=%s  buses=%d  lines=%d  trafos=%d  loads=%d",
            network_id,
            audit_findings.get("n_bus", 0),
            audit_findings.get("n_line", 0),
            audit_findings.get("n_trafo", 0),
            audit_findings.get("n_load", 0),
        )

    # ── Run solver with timing ────────────────────────────────────────────────
    t0 = time.perf_counter()
    
    tol_vmag = 1e-5
    tol_vang = 1e-5
    max_iter = 100
    run_control = False
    if options:
        tol_vmag = float(options.get("tolVmag", 1e-5))
        tol_vang = float(options.get("tolVang", 1e-5))
        max_iter = int(options.get("maxIter", 100))
        run_control = bool(options.get("runControl", False))

    try:
        cci_powerflow.run_pf(
            net,
            tol_vmag_pu=tol_vmag,
            tol_vang_rad=tol_vang,
            MaxIter=max_iter,
            run_control=run_control
        )
    except Exception as _pf_exc:
        elapsed = time.perf_counter() - t0
        _lf_log.error("[solver] FAILED after %.2fs: %s", elapsed, _pf_exc)
        try:
            from .pf_diagnostics import diagnose_failure as _diag
        except ImportError:
            try:
                from pf_diagnostics import diagnose_failure as _diag
            except ImportError:
                _diag = None
        if _diag is not None:
            diag = _diag(net, verbose=False)
            for cause in diag.get("likely_causes", []):
                _lf_log.error("[solver] likely cause: %s", cause)
        raise

    elapsed = time.perf_counter() - t0
    _lf_log.info(
        "[solver] done in %.2fs  converged=%s  iterations=%s",
        elapsed,
        getattr(net, "converged", "?"),
        getattr(getattr(net, "model", None), "iterations", "?"),
    )

    # ── Post-solve voltage summary ────────────────────────────────────────────
    if hasattr(net, "res_bus") and not net.res_bus.empty and "vm_pu" in net.res_bus.columns:
        vm = net.res_bus["vm_pu"].dropna()
        if not vm.empty:
            _lf_log.info(
                "[post-solve] vm_pu min=%.4f  max=%.4f  mean=%.4f  NaN=%d",
                vm.min(), vm.max(), vm.mean(), net.res_bus["vm_pu"].isna().sum(),
            )
            if vm.min() < 0.80:
                _lf_log.warning(
                    "[post-solve] vm_pu min=%.4f < 0.80 — severe under-voltage; "
                    "check load vs transformer capacity.", vm.min()
                )
    failure_diagnostics: Dict = {}
    if not getattr(net, "converged", True):
        _lf_log.warning(
            "[post-solve] Power flow did NOT converge (network=%s). "
            "Run audit_network(net) and diagnose_failure(net) from pf_diagnostics for details.",
            network_id,
        )
        try:
            from .pf_diagnostics import diagnose_failure as _diag
        except ImportError:
            try:
                from pf_diagnostics import diagnose_failure as _diag
            except ImportError:
                _diag = None
        if _diag is not None:
            try:
                diag = _diag(net, verbose=False)
                failure_diagnostics = {
                    "likelyCauses": [str(c) for c in diag.get("likely_causes", [])],
                    "auditErrors": [str(e) for e in audit_findings.get("errors", [])],
                    "auditWarnings": [str(w) for w in audit_findings.get("warnings", [])],
                }
            except Exception as _diag_exc:
                _lf_log.warning("[post-solve] diagnose_failure raised: %s", _diag_exc)

    # ── Bus results ───────────────────────────────────────────────────────────
    # net.res_bus is a MultiIndex DataFrame keyed by (bus_idx, phase). Multiconductor
    # numbers phases 0=neutral, 1=A, 2=B, 3=C; pf_results._bus_results_pf excludes
    # phase 0. Pivot via `unstack` to get one row per bus with phases as columns,
    # so a missing phase shows as NaN rather than silently falling back to phase A.
    bus_results: List[Dict] = []
    if hasattr(net, "res_bus") and not net.res_bus.empty:
        import pandas as _pd
        res_bus = net.res_bus

        def _wide(field: str):
            if field not in res_bus.columns:
                return None
            try:
                return res_bus[field].unstack(level=-1)
            except Exception as exc:
                _lf_log.warning("[bus-extract] unstack(%s) failed: %s", field, exc)
                return None

        vm_w = _wide("vm_pu")
        va_w = _wide("va_degree")
        p_w = _wide("p_mw")
        q_w = _wide("q_mvar")

        def _at(wide, bus_idx, phase) -> Optional[float]:
            if wide is None or phase is None or bus_idx not in wide.index:
                return None
            try:
                val = wide.at[bus_idx, phase]
            except (KeyError, ValueError):
                return None
            if val is None or (isinstance(val, float) and not math.isfinite(val)):
                return None
            if hasattr(_pd, "isna") and _pd.isna(val):
                return None
            return _safe_float(val, 0.0)

        bus_indices = sorted({idx[0] for idx in res_bus.index})
        for bus_idx in bus_indices:
            vm_a = _at(vm_w, bus_idx, 1)
            vm_b = _at(vm_w, bus_idx, 2)
            vm_c = _at(vm_w, bus_idx, 3)
            va_a = _at(va_w, bus_idx, 1)
            va_b = _at(va_w, bus_idx, 2)
            va_c = _at(va_w, bus_idx, 3)
            p_a = _at(p_w, bus_idx, 1)
            p_b = _at(p_w, bus_idx, 2)
            p_c = _at(p_w, bus_idx, 3)
            q_a = _at(q_w, bus_idx, 1)
            q_b = _at(q_w, bus_idx, 2)
            q_c = _at(q_w, bus_idx, 3)

            bus_name: Optional[str] = None
            if hasattr(net, "bus") and "name" in net.bus.columns:
                for ph_probe in (1, 2, 3, 0):
                    try:
                        candidate = net.bus.loc[(bus_idx, ph_probe), "name"]
                    except (KeyError, TypeError):
                        continue
                    if candidate is not None and not (
                        isinstance(candidate, float) and not math.isfinite(candidate)
                    ):
                        bus_name = str(candidate)
                        break
            if not bus_name:
                bus_name = f"Bus {bus_idx}"

            def _avg(*vals):
                present = [v for v in vals if v is not None]
                return sum(present) / len(present) if present else None

            def _sum(*vals):
                present = [v for v in vals if v is not None]
                return sum(present) if present else None

            bus_results.append({
                "name": bus_name,
                "vmAPu": vm_a,
                "vmBPu": vm_b,
                "vmCPu": vm_c,
                "vaADegree": va_a,
                "vaBDegree": va_b,
                "vaCDegree": va_c,
                "pAMw": p_a,
                "pBMw": p_b,
                "pCMw": p_c,
                "qAMvar": q_a,
                "qBMvar": q_b,
                "qCMvar": q_c,
                "vmPu": _avg(vm_a, vm_b, vm_c),
                "vaDegree": va_a,
                "pMw": _sum(p_a, p_b, p_c),
                "qMvar": _sum(q_a, q_b, q_c),
            })

    # ── Branch (line) results ─────────────────────────────────────────────────
    # net.res_line MultiIndex levels are (index, circuit) where `circuit` is the
    # 0-indexed position of from_phase in net.line — NOT the phase number.
    # We look up from_phase per (line_idx, circuit) to map circuit -> phase A/B/C.
    branch_results: List[Dict] = []
    if hasattr(net, "res_line") and not net.res_line.empty:
        import pandas as _pd
        res_line = net.res_line
        line_meta = net.line if hasattr(net, "line") else None

        def _wide_line(field: str):
            if field not in res_line.columns:
                return None
            try:
                return res_line[field].unstack(level=-1)
            except Exception as exc:
                _lf_log.warning("[line-extract] unstack(%s) failed: %s", field, exc)
                return None

        p_from_w = _wide_line("p_from_mw")
        p_to_w = _wide_line("p_to_mw")
        loading_w = _wide_line("loading_percent")

        def _at_line(wide, line_idx, circuit) -> Optional[float]:
            if wide is None or circuit is None or line_idx not in wide.index:
                return None
            try:
                val = wide.at[line_idx, circuit]
            except (KeyError, ValueError):
                return None
            if val is None or (isinstance(val, float) and not math.isfinite(val)):
                return None
            if hasattr(_pd, "isna") and _pd.isna(val):
                return None
            return _safe_float(val, 0.0)

        def _circuit_for_phase(line_idx: int, target_phase: int) -> Optional[int]:
            """Find the circuit index where from_phase == target_phase."""
            if line_meta is None or "from_phase" not in line_meta.columns:
                return None
            try:
                sub = line_meta.loc[line_idx]
            except (KeyError, TypeError):
                return None
            if hasattr(sub, "columns"):
                # DataFrame: multiple circuits for this line
                matching = sub.index[sub["from_phase"] == target_phase]
                if len(matching) > 0:
                    return int(matching[0])
            else:
                # Series: single circuit
                if _safe_float(sub.get("from_phase"), -1) == target_phase:
                    return 0
            return None

        line_indices = sorted({idx[0] for idx in res_line.index})
        for line_idx in line_indices:
            # Phase A=1, B=2, C=3 at the bus level → look up the matching circuits.
            c_a = _circuit_for_phase(line_idx, 1)
            c_b = _circuit_for_phase(line_idx, 2)
            c_c = _circuit_for_phase(line_idx, 3)
            # If from_phase mapping wasn't usable, fall back to positional 0/1/2.
            if c_a is None and c_b is None and c_c is None:
                circuits_avail = sorted({idx[1] for idx in res_line.index if idx[0] == line_idx})
                c_a = circuits_avail[0] if len(circuits_avail) > 0 else None
                c_b = circuits_avail[1] if len(circuits_avail) > 1 else None
                c_c = circuits_avail[2] if len(circuits_avail) > 2 else None

            p_a_from = _at_line(p_from_w, line_idx, c_a)
            p_b_from = _at_line(p_from_w, line_idx, c_b)
            p_c_from = _at_line(p_from_w, line_idx, c_c)
            p_a_to = _at_line(p_to_w, line_idx, c_a)
            p_b_to = _at_line(p_to_w, line_idx, c_b)
            p_c_to = _at_line(p_to_w, line_idx, c_c)
            loading_a = _at_line(loading_w, line_idx, c_a)
            loading_b = _at_line(loading_w, line_idx, c_b)
            loading_c = _at_line(loading_w, line_idx, c_c)

            line_name: Optional[str] = None
            if line_meta is not None and "name" in line_meta.columns:
                try:
                    sub = line_meta.loc[line_idx]
                    name_val = sub["name"].iloc[0] if hasattr(sub, "columns") else sub.get("name")
                    if name_val is not None and not (
                        isinstance(name_val, float) and not math.isfinite(name_val)
                    ):
                        line_name = str(name_val)
                except Exception:
                    line_name = None
            if not line_name:
                line_name = f"Line {line_idx}"

            def _sum_present(*vals):
                present = [v for v in vals if v is not None]
                return sum(present) if present else None

            def _max_present(*vals):
                present = [v for v in vals if v is not None]
                return max(present) if present else None

            branch_results.append({
                "name": line_name,
                "pAFromMw": p_a_from,
                "pBFromMw": p_b_from,
                "pCFromMw": p_c_from,
                "pAToMw": p_a_to,
                "pBToMw": p_b_to,
                "pCToMw": p_c_to,
                "loadingAPercent": loading_a,
                "loadingBPercent": loading_b,
                "loadingCPercent": loading_c,
                "pFromMw": _sum_present(p_a_from, p_b_from, p_c_from),
                "pToMw": _sum_present(p_a_to, p_b_to, p_c_to),
                "loadingPercent": _max_present(loading_a, loading_b, loading_c),
            })

    if hasattr(net, "res_trafo") and not net.res_trafo.empty:
        for trafo_idx in sorted(set(idx[0] for idx in net.res_trafo.index)):
            rows = net.res_trafo.loc[trafo_idx]
            if hasattr(rows, "columns"):
                rows_df = rows
            else:
                rows_df = rows.to_frame().T
            i_ka = rows_df["i_ka"] if "i_ka" in rows_df.columns else 0
            p_mw = rows_df["p_mw"] if "p_mw" in rows_df.columns else 0
            q_mvar = rows_df["q_mvar"] if "q_mvar" in rows_df.columns else 0
            losses = rows_df["pl_mw"] if "pl_mw" in rows_df.columns else 0

            i_ka_values = i_ka.values if hasattr(i_ka, "values") else [float(i_ka)]
            phase_currents = [_safe_float(v) * 1000 for v in (list(i_ka_values) + [0, 0, 0])[:3]]

            p_mw_val = _safe_float(p_mw.sum()) if hasattr(p_mw, "sum") else _safe_float(p_mw)
            losses_val = _safe_float(losses.sum()) if hasattr(losses, "sum") else _safe_float(losses)

            branch_results.append({
                "name": f"Trafo {trafo_idx}",
                "pFromMw": p_mw_val,
                "pToMw": p_mw_val - losses_val,
                "loadingPercent": 0.0,
            })

    import datetime

    # Compute element summary counts using unique indices
    def _unique_count(table_name: str) -> int:
        tbl = getattr(net, table_name, None)
        if tbl is None or tbl.empty:
            return 0
        return len(tbl.index.get_level_values(0).unique()) if tbl.index.nlevels > 1 else len(tbl.index.unique())

    total_load_mw = 0.0
    total_load_mvar = 0.0
    if hasattr(net, "asymmetric_load") and not net.asymmetric_load.empty:
        total_load_mw = _safe_float(net.asymmetric_load.p_mw.sum())
        total_load_mvar = _safe_float(net.asymmetric_load.q_mvar.sum())

    total_gen_mw = 0.0
    if hasattr(net, "asymmetric_sgen") and not net.asymmetric_sgen.empty:
        total_gen_mw = _safe_float(net.asymmetric_sgen.p_mw.sum())

    element_summary = {
        "busCount": _unique_count("bus"),
        "lineCount": _unique_count("line"),
        "loadCount": _unique_count("asymmetric_load"),
        "genCount": _unique_count("asymmetric_sgen"),
        "switchCount": _unique_count("switch"),
        "trafoCount": _unique_count("trafo") + _unique_count("trafo1ph"),
        "totalLoadMw": total_load_mw,
        "totalLoadMvar": total_load_mvar,
        "totalGenMw": total_gen_mw,
    }

    # Serialize the post-analysis network so the PKL viewer (fed by
    # NetworkService.currentNetworkData) can show updated res_bus / res_line
    # tables after a successful load-flow run.
    try:
        from .network_serialization import network_to_dict
    except ImportError:
        from network_serialization import network_to_dict
    try:
        network_data = network_to_dict(net)
    except Exception:
        network_data = None

    payload: Dict = {
        "networkId": network_id,
        "converged": bool(getattr(net.model, "solved", True)),
        "iterations": int(getattr(net.model, "iterations", 0)),
        "timestamp": datetime.datetime.now().isoformat(),
        "busResults": bus_results,
        "lineResults": branch_results,
        "elementSummary": element_summary,
        "networkData": network_data,
    }
    if failure_diagnostics:
        payload["diagnostics"] = failure_diagnostics
    return _sanitize_for_json(payload)




def run_pandapower_loadflow(elements: List[Dict], connections: List[Dict], network_id: str, options: Dict = None) -> Dict:
    """Run load flow analysis using pandapower for non-multiconductor networks."""
    import datetime
    import logging as _logging
    _lf_log = _logging.getLogger("run_pp_loadflow")

    # Build a pandapower network from UI elements
    net = pp.create_empty_network()

    # Create buses
    bus_id_map = {}  # UI element id -> pandapower bus index
    buses = [el for el in elements if el.get("type") == "bus"]
    for bus_el in buses:
        bus_idx = pp.create_bus(
            net,
            vn_kv=_safe_float(bus_el.get("nominalVoltageKV", 13.8)),
            name=bus_el.get("name", "Bus"),
        )
        bus_id_map[bus_el["id"]] = bus_idx

    # Create external grids (sources)
    sources = [el for el in elements if el.get("type") == "external_source"]
    for src_el in sources:
        connected_bus = None
        for conn in connections:
            if conn.get("fromElementId") == src_el["id"]:
                connected_bus = bus_id_map.get(conn.get("toElementId"))
                break
            if conn.get("toElementId") == src_el["id"]:
                connected_bus = bus_id_map.get(conn.get("fromElementId"))
                break
        if connected_bus is not None:
            pp.create_ext_grid(
                net,
                bus=connected_bus,
                vm_pu=1.0,
                va_degree=_safe_float(src_el.get("phaseAngle", 0)),
                name=src_el.get("name", "External Grid"),
            )

    # Create generators
    generators = [el for el in elements if el.get("type") == "generator"]
    for gen_el in generators:
        connected_bus = None
        for conn in connections:
            if conn.get("fromElementId") == gen_el["id"]:
                connected_bus = bus_id_map.get(conn.get("toElementId"))
                break
            if conn.get("toElementId") == gen_el["id"]:
                connected_bus = bus_id_map.get(conn.get("fromElementId"))
                break
        if connected_bus is not None:
            pp.create_gen(
                net,
                bus=connected_bus,
                p_mw=_safe_float(gen_el.get("activePowerMW", 0)),
                vm_pu=_safe_float(gen_el.get("voltageSetpointPU", 1.0)),
                name=gen_el.get("name", "Generator"),
            )

    # Create loads
    loads = [el for el in elements if el.get("type") == "load"]
    for load_el in loads:
        connected_bus = None
        for conn in connections:
            if conn.get("fromElementId") == load_el["id"]:
                connected_bus = bus_id_map.get(conn.get("toElementId"))
                break
            if conn.get("toElementId") == load_el["id"]:
                connected_bus = bus_id_map.get(conn.get("fromElementId"))
                break
        if connected_bus is not None:
            pp.create_load(
                net,
                bus=connected_bus,
                p_mw=_safe_float(load_el.get("activePowerKW", 100)) / 1000,
                q_mvar=_safe_float(load_el.get("reactivePowerKVAR", 30)) / 1000,
                name=load_el.get("name", "Load"),
            )

    # Create lines
    line_id_map = {}  # UI element id -> pandapower line index
    lines = [el for el in elements if el.get("type") == "line"]
    for line_el in lines:
        from_bus = bus_id_map.get(line_el.get("fromElementId"))
        to_bus = bus_id_map.get(line_el.get("toElementId"))
        if from_bus is not None and to_bus is not None:
            line_idx = pp.create_line(
                net,
                from_bus=from_bus,
                to_bus=to_bus,
                length_km=_safe_float(line_el.get("lengthKm", 1.0)),
                std_type="NAYY 4x50 SE",  # Default standard type
                name=line_el.get("name", "Line"),
            )
            line_id_map[line_el["id"]] = line_idx

    # Create transformers
    trafos = [el for el in elements if el.get("type") == "transformer"]
    for trafo_el in trafos:
        from_bus = bus_id_map.get(trafo_el.get("fromBusId"))
        to_bus = bus_id_map.get(trafo_el.get("toBusId"))
        if from_bus is not None and to_bus is not None:
            pp.create_transformer(
                net,
                hv_bus=from_bus,
                lv_bus=to_bus,
                std_type="0.25 MVA 10/0.4 kV",  # Default standard type
                name=trafo_el.get("name", "Transformer"),
            )

    # Run pandapower power flow
    run_control = False
    if options:
        run_control = bool(options.get("runControl", False))
    try:
        pp.runpp(net, run_control=run_control)
        converged = True
        iterations = 0  # pandapower doesn't expose iteration count directly
    except Exception as pf_exc:
        _lf_log.error(f"Pandapower load flow failed: {pf_exc}")
        converged = False
        iterations = 0

    # Build results
    bus_results = []
    if hasattr(net, "res_bus") and not net.res_bus.empty:
        for bus_idx in net.res_bus.index:
            bus_name = net.bus.at[bus_idx, "name"] if "name" in net.bus.columns else f"Bus {bus_idx}"
            row = net.res_bus.loc[bus_idx]
            bus_results.append({
                "name": bus_name,
                "vmPu": _safe_float(row.get("vm_pu")),
                "vaDegree": _safe_float(row.get("va_degree")),
                "pMw": _safe_float(row.get("p_mw")),
                "qMvar": _safe_float(row.get("q_mvar")),
            })

    branch_results = []
    if hasattr(net, "res_line") and not net.res_line.empty:
        for line_idx in net.res_line.index:
            line_name = net.line.at[line_idx, "name"] if "name" in net.line.columns else f"Line {line_idx}"
            row = net.res_line.loc[line_idx]
            branch_results.append({
                "name": line_name,
                "pFromMw": _safe_float(row.get("p_from_mw")),
                "pToMw": _safe_float(row.get("p_to_mw")),
                "loadingPercent": _safe_float(row.get("loading_percent")),
            })

    if hasattr(net, "res_trafo") and not net.res_trafo.empty:
        for trafo_idx in net.res_trafo.index:
            trafo_name = net.trafo.at[trafo_idx, "name"] if "name" in net.trafo.columns else f"Trafo {trafo_idx}"
            row = net.res_trafo.loc[trafo_idx]
            branch_results.append({
                "name": trafo_name,
                "pFromMw": _safe_float(row.get("p_hv_mw")),
                "pToMw": _safe_float(row.get("p_lv_mw")),
                "loadingPercent": _safe_float(row.get("loading_percent")),
            })

    return {
        "success": True,
        "networkId": network_id,
        "converged": converged,
        "iterations": iterations,
        "timestamp": datetime.datetime.now().isoformat(),
        "busResults": bus_results,
        "lineResults": branch_results,
    }


def run_pandapower_loadflow_from_data(network_data: Dict, network_id: str, options: Dict = None) -> Dict:
    """Run load flow analysis using a serialized pandapower network dict."""
    import datetime
    import logging as _logging
    _lf_log = _logging.getLogger("run_pp_loadflow_from_data")

    try:
        import pickle, base64, io
        # network_data may contain a base64-encoded pickle or a JSON-serializable dict
        if isinstance(network_data, dict) and "pickle_b64" in network_data:
            raw = base64.b64decode(network_data["pickle_b64"])
            net = pickle.loads(raw)
        else:
            # Try to reconstruct from a JSON dict using pandapower's from_json_string
            import json
            net = pp.from_json_string(json.dumps(network_data))
    except Exception as exc:
        _lf_log.error(f"Failed to deserialize pandapower network: {exc}")
        return {"success": False, "networkId": network_id, "error": str(exc), "busResults": [], "lineResults": []}

    try:
        run_control = False
        if options:
            run_control = bool(options.get("runControl", False))
        pp.runpp(net, run_control=run_control)
        converged = True
    except Exception as pf_exc:
        _lf_log.error(f"Pandapower load flow failed: {pf_exc}")
        converged = False

    bus_results = []
    if hasattr(net, "res_bus") and not net.res_bus.empty:
        for bus_idx in net.res_bus.index:
            bus_name = net.bus.at[bus_idx, "name"] if "name" in net.bus.columns else f"Bus {bus_idx}"
            row = net.res_bus.loc[bus_idx]
            bus_results.append({
                "name": bus_name,
                "vmPu": _safe_float(row.get("vm_pu")),
                "vaDegree": _safe_float(row.get("va_degree")),
                "pMw": _safe_float(row.get("p_mw")),
                "qMvar": _safe_float(row.get("q_mvar")),
            })

    branch_results = []
    if hasattr(net, "res_line") and not net.res_line.empty:
        for line_idx in net.res_line.index:
            line_name = net.line.at[line_idx, "name"] if "name" in net.line.columns else f"Line {line_idx}"
            row = net.res_line.loc[line_idx]
            branch_results.append({
                "name": line_name,
                "pFromMw": _safe_float(row.get("p_from_mw")),
                "pToMw": _safe_float(row.get("p_to_mw")),
                "loadingPercent": _safe_float(row.get("loading_percent")),
            })

    if hasattr(net, "res_trafo") and not net.res_trafo.empty:
        for trafo_idx in net.res_trafo.index:
            trafo_name = net.trafo.at[trafo_idx, "name"] if "name" in net.trafo.columns else f"Trafo {trafo_idx}"
            row = net.res_trafo.loc[trafo_idx]
            branch_results.append({
                "name": trafo_name,
                "pFromMw": _safe_float(row.get("p_hv_mw")),
                "pToMw": _safe_float(row.get("p_lv_mw")),
                "loadingPercent": _safe_float(row.get("loading_percent")),
            })

    return {
        "success": True,
        "networkId": network_id,
        "converged": converged,
        "iterations": 0,
        "timestamp": datetime.datetime.now().isoformat(),
        "busResults": bus_results,
        "lineResults": branch_results,
    }


def run_dss_loadflow(elements: List[Dict], connections: List[Dict], network_id: str, options: Dict = None) -> Dict:
    """Run load flow analysis using OpenDSSDirect for networks imported from .dss files."""
    import datetime
    import logging as _logging
    import math
    _lf_log = _logging.getLogger("run_dss_loadflow")

    try:
        import opendssdirect as dss
    except ImportError:
        return {
            "success": False,
            "networkId": network_id,
            "error": "opendssdirect package not installed. Run: pip install opendssdirect.py",
            "busResults": [],
            "lineResults": [],
        }

    try:
        dss.run_command("Clear")

        bus_name_map: Dict[str, str] = {}
        bus_display_name_map: Dict[str, str] = {}
        voltage_bases = set()

        for el in elements:
            if el.get("type") == "bus":
                safe_name = f"bus_{el['id'].replace('-', '_')}"
                bus_name_map[el["id"]] = safe_name
                bus_display_name_map[safe_name.lower()] = el.get("name", el["id"])
                kv = _safe_float(el.get("nominalVoltageKV"))
                if kv:
                    voltage_bases.add(kv)

        # Find which bus the external source connects to, and get its voltage rating
        source_bus = None
        source_kv = 4.16  # fallback
        for el in elements:
            if el.get("type") == "external_source":
                for conn in connections:
                    if conn.get("fromElementId") == el["id"]:
                        source_bus = bus_name_map.get(conn.get("toElementId"))
                        break
                    if conn.get("toElementId") == el["id"]:
                        source_bus = bus_name_map.get(conn.get("fromElementId"))
                        break
                source_kv = _safe_float(el.get("voltageKV", 4.16)) or 4.16
                voltage_bases.add(source_kv)
                break

        # Define circuit with correct source bus and voltage base
        if source_bus:
            dss.run_command(f"New Circuit.Network bus1={source_bus} basekv={source_kv} pu=1.0 phases=3")
        else:
            dss.run_command(f"New Circuit.Network basekv={source_kv} pu=1.0 phases=3")

        # Configure solution parameters if options provided
        if options:
            tolerance = options.get("tolVmag")
            max_iter = options.get("maxIter")
            run_control = options.get("runControl")

            if tolerance is not None:
                dss.run_command(f"Set Tolerance={tolerance}")
            if max_iter is not None:
                dss.run_command(f"Set Maxiterations={max_iter}")
            if run_control is not None:
                control_mode = "static" if run_control else "off"
                dss.run_command(f"Set ControlMode={control_mode}")

        for el in elements:
            if el.get("type") == "load":
                # Find connected bus
                bus_conn = None
                for conn in connections:
                    if conn.get("fromElementId") == el["id"]:
                        bus_conn = bus_name_map.get(conn.get("toElementId"))
                        break
                    if conn.get("toElementId") == el["id"]:
                        bus_conn = bus_name_map.get(conn.get("fromElementId"))
                        break
                if bus_conn:
                    # Find nominal voltage of connected bus to set rated load kV correctly
                    bus_kv = source_kv
                    for b_el in elements:
                        if b_el.get("type") == "bus" and bus_name_map.get(b_el["id"]) == bus_conn:
                            bus_kv = _safe_float(b_el.get("nominalVoltageKV", source_kv)) or source_kv
                            break

                    kw = _safe_float(el.get("activePowerKW", 100)) or 100.0
                    kvar = _safe_float(el.get("reactivePowerKVAR", 30)) or 30.0
                    name = el.get("name", el["id"]).replace(" ", "_")
                    dss.run_command(f"New Load.{name} bus1={bus_conn} kv={bus_kv} kw={kw} kvar={kvar}")

        line_display_name_map: Dict[str, str] = {}
        for el in elements:
            if el.get("type") == "line":
                from_bus = bus_name_map.get(el.get("fromElementId"))
                to_bus = bus_name_map.get(el.get("toElementId"))
                if from_bus and to_bus:
                    length = _safe_float(el.get("lengthKm", 1.0)) or 1.0
                    r1 = _safe_float(el.get("resistanceOhmPerKm", 0.1))
                    if r1 is None: r1 = 0.1
                    x1 = _safe_float(el.get("reactanceOhmPerKm", 0.4))
                    if x1 is None: x1 = 0.4
                    
                    name = el.get("name", el["id"]).replace(" ", "_")
                    line_display_name_map[name.lower()] = el.get("name", el["id"])
                    dss.run_command(
                        f"New Line.{name} bus1={from_bus} bus2={to_bus} "
                        f"length={length} units=km r1={r1} x1={x1} c1=0"
                    )

        # Set voltage bases and calculate them
        if voltage_bases:
            bases_str = ",".join(str(v) for v in sorted(voltage_bases))
            dss.run_command(f"Set VoltageBases=[{bases_str}]")
            dss.run_command("CalcVoltageBases")

        dss.Solution.Solve()
        converged = dss.Solution.Converged()
        iterations = int(dss.Solution.Iterations()) if hasattr(dss, 'Solution') else 0
    except Exception as exc:
        _lf_log.error(f"DSS load flow error: {exc}")
        return {
            "success": False,
            "networkId": network_id,
            "error": str(exc),
            "busResults": [],
            "lineResults": [],
        }

    bus_results = []
    try:
        def _avg(*vals):
            present = [v for v in vals if v is not None]
            return sum(present) / len(present) if present else None

        for bname in dss.Circuit.AllBusNames():
            dss.Circuit.SetActiveBus(bname)
            nodes = dss.Bus.Nodes()
            pu_voltages = dss.Bus.puVmagAngle()
            vmag_angle = dss.Bus.VMagAngle()
            kv_base = dss.Bus.kVBase()

            node_voltages = {}
            for idx, node in enumerate(nodes):
                v_pu = None
                ang = None
                if pu_voltages and len(pu_voltages) > 2 * idx:
                    if kv_base > 0:
                        v_pu = pu_voltages[2 * idx]
                        ang = pu_voltages[2 * idx + 1]

                if (v_pu is None or v_pu == 0.0) and vmag_angle and len(vmag_angle) > 2 * idx:
                    v_volts = vmag_angle[2 * idx]
                    ang = vmag_angle[2 * idx + 1]
                    if kv_base > 0:
                        v_pu = v_volts / (kv_base * 1000.0)
                    else:
                        v_pu = 1.0

                node_voltages[node] = (v_pu, ang)

            vm_a, va_a = node_voltages.get(1, (None, None))
            vm_b, va_b = node_voltages.get(2, (None, None))
            vm_c, va_c = node_voltages.get(3, (None, None))

            vm_pu_avg = _avg(vm_a, vm_b, vm_c)
            if vm_pu_avg is None and node_voltages:
                vm_pu_avg = _avg(*(v[0] for v in node_voltages.values()))

            va_deg = va_a
            if va_deg is None and node_voltages:
                va_deg = list(node_voltages.values())[0][1]

            display_name = bus_display_name_map.get(bname.lower(), bname)
            bus_results.append({
                "name": display_name,
                "vmAPu": _safe_float(vm_a),
                "vmBPu": _safe_float(vm_b),
                "vmCPu": _safe_float(vm_c),
                "vaADegree": _safe_float(va_a),
                "vaBDegree": _safe_float(va_b),
                "vaCDegree": _safe_float(va_c),
                "vmPu": _safe_float(vm_pu_avg),
                "vaDegree": _safe_float(va_deg),
                "pMw": None,
                "qMvar": None,
            })
    except Exception as exc:
        _lf_log.error(f"Error extracting DSS bus results: {exc}")

    branch_results = []
    try:
        dss.Lines.First()
        line_name = dss.Lines.Name()
        while line_name:
            dss.Circuit.SetActiveElement(f"Line.{line_name}")
            powers = dss.CktElement.Powers()
            num_conductors = dss.CktElement.NumConductors()

            p_from_kw = 0.0
            p_to_kw = 0.0
            if powers and len(powers) >= 4 * num_conductors:
                for cond in range(num_conductors):
                    p_from_kw += powers[2 * cond]
                    p_to_kw += powers[2 * num_conductors + 2 * cond]

            p_from_mw = p_from_kw / 1000.0
            p_to_mw = p_to_kw / 1000.0

            currents_mag_ang = dss.CktElement.CurrentsMagAng()
            max_i = 0.0
            if currents_mag_ang:
                for cond in range(num_conductors):
                    if len(currents_mag_ang) > 2 * cond:
                        max_i = max(max_i, currents_mag_ang[2 * cond])

            norm_amps = dss.CktElement.NormalAmps()
            loading_pct = (max_i / norm_amps * 100.0) if norm_amps > 0 else 0.0

            display_name = line_display_name_map.get(line_name.lower(), line_name)
            branch_results.append({
                "name": display_name,
                "pFromMw": _safe_float(p_from_mw),
                "pToMw": _safe_float(p_to_mw),
                "loadingPercent": _safe_float(loading_pct),
            })
            line_name = dss.Lines.Next()
    except Exception as exc:
        _lf_log.error(f"Error extracting DSS line results: {exc}")

    return {
        "success": True,
        "networkId": network_id,
        "converged": converged,
        "iterations": iterations,
        "timestamp": datetime.datetime.now().isoformat(),
        "busResults": bus_results,
        "lineResults": branch_results,
    }


def run_lfe_loadflow(elements: List[Dict], connections: List[Dict], network_id: str, network_data: Dict = None) -> Dict:
    """Run load flow analysis using the load_flow_engine (LFE) Python package."""
    import datetime
    import logging as _logging
    _lf_log = _logging.getLogger("run_lfe_loadflow")

    try:
        import sys, os, pickle, base64
        # Try to import from the workspace load_flow_engine package
        lfe_path = os.path.join(os.path.dirname(__file__), "..", "..")
        if lfe_path not in sys.path:
            sys.path.insert(0, lfe_path)
        from load_flow_engine.network import Network as LFENetwork
        from load_flow_engine.solver import solve
    except ImportError as exc:
        return {
            "success": False,
            "networkId": network_id,
            "error": f"load_flow_engine package not available: {exc}",
            "busResults": [],
            "lineResults": [],
        }

    try:
        if network_data and isinstance(network_data, dict) and "pickle_b64" in network_data:
            raw = base64.b64decode(network_data["pickle_b64"])
            net = pickle.loads(raw)
        else:
            # Build an LFE network from UI elements (basic scaffold)
            net = LFENetwork()
            for el in elements:
                if el.get("type") == "bus":
                    net.add_bus(el["id"], vnom_kv=_safe_float(el.get("nominalVoltageKV", 13.8)) or 13.8)
            for conn in connections:
                fid = conn.get("fromElementId")
                tid = conn.get("toElementId")
                if fid in [b["id"] for b in elements if b.get("type") == "bus"] and \
                   tid in [b["id"] for b in elements if b.get("type") == "bus"]:
                    net.add_line(fid, tid, r_ohm=0.1, x_ohm=0.1, length_km=1.0)

        result = solve(net)
        converged = getattr(result, "converged", True)

        bus_results = []
        for bus in getattr(result, "buses", []):
            bus_results.append({
                "name": getattr(bus, "name", str(bus)),
                "vmPu": _safe_float(getattr(bus, "vm_pu", None)),
                "vaDegree": _safe_float(getattr(bus, "va_degree", None)),
                "pMw": _safe_float(getattr(bus, "p_mw", None)),
                "qMvar": _safe_float(getattr(bus, "q_mvar", None)),
            })

        branch_results = []
        for branch in getattr(result, "branches", []):
            branch_results.append({
                "name": getattr(branch, "name", str(branch)),
                "pFromMw": _safe_float(getattr(branch, "p_from_mw", None)),
                "pToMw": _safe_float(getattr(branch, "p_to_mw", None)),
                "loadingPercent": _safe_float(getattr(branch, "loading_percent", None)),
            })

        return {
            "success": True,
            "networkId": network_id,
            "converged": converged,
            "iterations": getattr(result, "iterations", 0),
            "timestamp": datetime.datetime.now().isoformat(),
            "busResults": bus_results,
            "lineResults": branch_results,
        }
    except Exception as exc:
        _lf_log.error(f"LFE load flow error: {exc}")
        return {
            "success": False,
            "networkId": network_id,
            "error": str(exc),
            "busResults": [],
            "lineResults": [],
        }


def run_mc_short_circuit(
    elements: List[Dict],
    connections: List[Dict],
    network_id: str,
    *,
    fault: str = "LLL",
    case: str = "max",
    ip: bool = False,
    ith: bool = False,
    lv_tol_percent: float = 10.0,
    topology: str = "auto",
    tk_s: float = 1.0,
) -> Dict:
    net = build_mc_from_ui(elements, connections)
    # Some imported or previously-processed nets can carry PF-only options that
    # newer pandapower short-circuit setup does not accept (for example
    # `enforce_p_lims`). Reset them so SCD starts from a clean options state.
    try:
        net["user_pf_options"] = {}
    except Exception:
        pass
    try:
        if "_options" in net:
            net["_options"] = {}
    except Exception:
        pass

    if getattr(net, "ext_grid", None) is None or net.ext_grid.empty:
        raise ValueError("Short-circuit analysis requires at least one external source.")

    def _run_calc(branch_results: bool) -> None:
        mc_shortcircuit.calc_sc(
            net,
            fault=fault,
            case=case,
            lv_tol_percent=lv_tol_percent,
            topology=topology,
            ip=ip,
            ith=ith,
            tk_s=tk_s,
            branch_results=branch_results,
        )

    try:
        _run_calc(True)
    except TypeError as exc:
        if "enforce_p_lims" not in str(exc):
            raise
        try:
            net["user_pf_options"] = {}
        except Exception:
            pass
        try:
            net["_options"] = {}
        except Exception:
            pass
        _run_calc(True)
    except ValueError as exc:
        # Some network shapes can compute bus short-circuit duty correctly but
        # fail while expanding per-branch phase results. Fall back to bus-only
        # results instead of failing the whole analysis.
        if "apply_along_axis when any iteration dimensions are 0" not in str(exc):
            raise
        _run_calc(False)

    bus_results = []
    if hasattr(net, "res_bus_sc") and not net.res_bus_sc.empty:
        bus_df = net.res_bus_sc.reset_index()
        if "bus" not in bus_df.columns and "index" in bus_df.columns:
            bus_df = bus_df.rename(columns={"index": "bus"})
        bus_df = bus_df.where(pd.notna(bus_df), None)
        for record in bus_df.to_dict(orient="records"):
            bus_idx = record.get("bus")
            bus_name = f"Bus {bus_idx}"
            try:
                if isinstance(net.bus.index, pd.MultiIndex):
                    name_value = net.bus.loc[(bus_idx, 1), "name"]
                else:
                    name_value = net.bus.loc[bus_idx, "name"]
                if name_value:
                    bus_name = str(name_value)
            except Exception:
                pass
            # Flatten record fields (ikss_ka, ip_ka, ith_ka, ...) onto the top
            # level so the frontend (results-dock.scBusField, analysis-plots.scBusNames)
            # — which reads them flat off the bus record — can find them.
            flat_values = {key: value for key, value in record.items() if key != "bus"}
            bus_results.append(
                {
                    "busId": str(bus_idx),
                    "name": bus_name,
                    **flat_values,
                }
            )

    branch_results = []
    if hasattr(net, "res_line_sc") and not net.res_line_sc.empty:
        line_df = net.res_line_sc.reset_index()
        if "line" not in line_df.columns and "index" in line_df.columns:
            line_df = line_df.rename(columns={"index": "line"})
        line_df = line_df.where(pd.notna(line_df), None)
        for record in line_df.to_dict(orient="records"):
            line_idx = record.get("line")
            branch_name = f"Line {line_idx}"
            try:
                if isinstance(net.line.index, pd.MultiIndex):
                    name_value = net.line.loc[(line_idx, 0), "name"]
                else:
                    name_value = net.line.loc[line_idx, "name"]
                if name_value:
                    branch_name = str(name_value)
            except Exception:
                pass
            # Flatten record fields onto the top level for frontend parity
            # with load-flow line results (which expose fields directly).
            flat_values = {key: value for key, value in record.items() if key != "line"}
            branch_results.append(
                {
                    "branchId": str(line_idx),
                    "name": branch_name,
                    **flat_values,
                }
            )

    import datetime

    def _sanitize_floats(obj):
        """Replace NaN/Inf float values with None for JSON compliance."""
        if isinstance(obj, float):
            if math.isnan(obj) or math.isinf(obj):
                return None
            return obj
        if isinstance(obj, dict):
            return {k: _sanitize_floats(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [_sanitize_floats(v) for v in obj]
        if isinstance(obj, np.floating):
            v = float(obj)
            if math.isnan(v) or math.isinf(v):
                return None
            return v
        if isinstance(obj, np.integer):
            return int(obj)
        return obj

    # Serialize the post-analysis network so the PKL viewer (fed by
    # NetworkService.currentNetworkData) can show updated res_bus_sc /
    # res_line_sc tables after a successful short-circuit run.
    try:
        from .network_serialization import network_to_dict
    except ImportError:
        from network_serialization import network_to_dict
    try:
        network_data = network_to_dict(net)
    except Exception:
        network_data = None

    return _sanitize_floats({
        "success": True,
        "networkId": network_id,
        "fault": fault,
        "case": case,
        "ip": ip,
        "ith": ith,
        "timestamp": datetime.datetime.now().isoformat(),
        "busResults": bus_results,
        "lineResults": branch_results,
        "networkData": network_data,
    })


def run_dss_short_circuit(
    elements: List[Dict],
    connections: List[Dict],
    network_id: str,
    options: Dict = None,
) -> Dict:
    """Run short-circuit duty analysis using OpenDSSDirect for networks imported from .dss files."""
    import datetime
    import logging as _logging
    import math
    _sc_log = _logging.getLogger("run_dss_short_circuit")

    if options is None:
        options = {}

    try:
        import opendssdirect as dss
    except ImportError:
        return {
            "success": False,
            "networkId": network_id,
            "error": "opendssdirect package not installed. Run: pip install opendssdirect.py",
            "busResults": [],
            "branchResults": [],
            "lineResults": [],
        }

    # Normalise fault type
    fault = str(options.get("fault", "LLL"))
    case = str(options.get("case", "max"))
    ip = bool(options.get("ip", False))
    ith = bool(options.get("ith", False))
    tk_s = float(options.get("tkS", 1.0))

    fault_type = "LLL"
    f_lower = fault.lower()
    if "lg" in f_lower or "1ph" in f_lower or "single" in f_lower:
        fault_type = "LG"
    elif "llg" in f_lower:
        fault_type = "LLG"
    elif "ll" in f_lower or "2ph" in f_lower:
        fault_type = "LL"

    try:
        dss.run_command("Clear")

        bus_name_map = {}
        bus_display_name_map = {}
        voltage_bases = set()

        for el in elements:
            if el.get("type") == "bus":
                safe_name = f"bus_{el['id'].replace('-', '_')}"
                bus_name_map[el["id"]] = safe_name
                bus_display_name_map[safe_name.lower()] = el.get("name", el["id"])
                kv = _safe_float(el.get("nominalVoltageKV"))
                if kv:
                    voltage_bases.add(kv)

        # Find external source
        source_bus = None
        source_kv = 4.16  # fallback
        for el in elements:
            if el.get("type") == "external_source":
                for conn in connections:
                    if conn.get("fromElementId") == el["id"]:
                        source_bus = bus_name_map.get(conn.get("toElementId"))
                        break
                    if conn.get("toElementId") == el["id"]:
                        source_bus = bus_name_map.get(conn.get("fromElementId"))
                        break
                source_kv = _safe_float(el.get("voltageKV", 4.16)) or 4.16
                voltage_bases.add(source_kv)
                break

        if source_bus:
            dss.run_command(f"New Circuit.Network bus1={source_bus} basekv={source_kv} pu=1.0 phases=3")
        else:
            dss.run_command(f"New Circuit.Network basekv={source_kv} pu=1.0 phases=3")

        for el in elements:
            if el.get("type") == "load":
                bus_conn = None
                for conn in connections:
                    if conn.get("fromElementId") == el["id"]:
                        bus_conn = bus_name_map.get(conn.get("toElementId"))
                        break
                    if conn.get("toElementId") == el["id"]:
                        bus_conn = bus_name_map.get(conn.get("fromElementId"))
                        break
                if bus_conn:
                    bus_kv = source_kv
                    for b_el in elements:
                        if b_el.get("type") == "bus" and bus_name_map.get(b_el["id"]) == bus_conn:
                            bus_kv = _safe_float(b_el.get("nominalVoltageKV", source_kv)) or source_kv
                            break
                    kw = _safe_float(el.get("activePowerKW", 100)) or 100.0
                    kvar = _safe_float(el.get("reactivePowerKVAR", 30)) or 30.0
                    name = el.get("name", el["id"]).replace(" ", "_")
                    dss.run_command(f"New Load.{name} bus1={bus_conn} kv={bus_kv} kw={kw} kvar={kvar}")

        line_display_name_map = {}
        for el in elements:
            if el.get("type") == "line":
                from_bus = bus_name_map.get(el.get("fromElementId"))
                to_bus = bus_name_map.get(el.get("toElementId"))
                if from_bus and to_bus:
                    length = _safe_float(el.get("lengthKm", 1.0)) or 1.0
                    r1 = _safe_float(el.get("resistanceOhmPerKm", 0.1))
                    if r1 is None: r1 = 0.1
                    x1 = _safe_float(el.get("reactanceOhmPerKm", 0.4))
                    if x1 is None: x1 = 0.4
                    name = el.get("name", el["id"]).replace(" ", "_")
                    line_display_name_map[name.lower()] = el.get("name", el["id"])
                    dss.run_command(
                        f"New Line.{name} bus1={from_bus} bus2={to_bus} "
                        f"length={length} units=km r1={r1} x1={x1} c1=0"
                    )

        if voltage_bases:
            bases_str = ",".join(str(v) for v in sorted(voltage_bases))
            dss.run_command(f"Set VoltageBases=[{bases_str}]")
            dss.run_command("CalcVoltageBases")

        # Create fault once at the first bus to initialize it
        bus_names = list(dss.Circuit.AllBusNames())
        if not bus_names:
            raise ValueError("No buses found in the built circuit.")

        first_bus = bus_names[0]
        if fault_type == "LLL":
            dss.run_command(f"New Fault.F_sc bus1={first_bus} phases=3")
        elif fault_type == "LG":
            dss.run_command(f"New Fault.F_sc bus1={first_bus}.1 phases=1")
        elif fault_type == "LL":
            dss.run_command(f"New Fault.F_sc bus1={first_bus}.1 bus2={first_bus}.2 phases=1")
        elif fault_type == "LLG":
            dss.run_command(f"New Fault.F_sc bus1={first_bus}.1.2 bus2={first_bus}.0 phases=2")

        bus_results = []
        max_line_currents = {}

        for bname in bus_names:
            # Reassign fault connection to this bus
            if fault_type == "LLL":
                dss.run_command(f"Fault.F_sc.bus1={bname}")
            elif fault_type == "LG":
                dss.run_command(f"Fault.F_sc.bus1={bname}.1")
            elif fault_type == "LL":
                dss.run_command(f"Fault.F_sc.bus1={bname}.1")
                dss.run_command(f"Fault.F_sc.bus2={bname}.2")
            elif fault_type == "LLG":
                dss.run_command(f"Fault.F_sc.bus1={bname}.1.2")
                dss.run_command(f"Fault.F_sc.bus2={bname}.0")

            dss.Solution.Solve()

            # Find nominal voltage of this bus to calculate skss_mw
            dss.Circuit.SetActiveBus(bname)
            kv_base = dss.Bus.kVBase()
            v_nom_ll = (kv_base * math.sqrt(3)) if kv_base > 0 else source_kv

            # Extract short-circuit current from Fault element
            dss.Circuit.SetActiveElement("Fault.F_sc")
            curr = dss.CktElement.CurrentsMagAng()
            sc_amp = curr[0] if curr else 0.0
            sc_ka = sc_amp / 1000.0

            # Calculate short-circuit power in MVA (skss_mw)
            skss_mw = math.sqrt(3) * v_nom_ll * sc_ka

            # Get display name
            display_name = bus_display_name_map.get(bname.lower(), bname)
            # Find the original bus ID
            bus_id = bname
            for uid, sname in bus_name_map.items():
                if sname.lower() == bname.lower():
                    bus_id = uid
                    break

            bus_results.append({
                "busId": str(bus_id),
                "name": display_name,
                "ikss_ka": _safe_float(sc_ka),
                "ip_ka": _safe_float(sc_ka * 1.8 if ip else sc_ka),
                "ith_ka": _safe_float(sc_ka if ith else sc_ka),
                "skss_mw": _safe_float(skss_mw),
            })

            # Record currents in all lines for this fault case
            dss.Lines.First()
            line_name = dss.Lines.Name()
            while line_name:
                dss.Circuit.SetActiveElement(f"Line.{line_name}")
                l_curr = dss.CktElement.CurrentsMagAng()
                num_conductors = dss.CktElement.NumConductors()
                max_i = 0.0
                if l_curr:
                    for cond in range(num_conductors):
                        if len(l_curr) > 2 * cond:
                            max_i = max(max_i, l_curr[2 * cond])

                if line_name not in max_line_currents or max_i > max_line_currents[line_name]:
                    max_line_currents[line_name] = max_i

                line_name = dss.Lines.Next()

    except Exception as exc:
        _sc_log.error(f"Error executing OpenDSS short circuit: {exc}")
        return {
            "success": False,
            "networkId": network_id,
            "error": str(exc),
            "busResults": [],
            "branchResults": [],
            "lineResults": [],
        }

    # Format branch results
    branch_results = []
    for lname, max_i in max_line_currents.items():
        display_name = line_display_name_map.get(lname.lower(), lname)
        sc_ka = max_i / 1000.0
        # Find original line ID
        line_id = lname
        for el in elements:
            if el.get("type") == "line":
                name = el.get("name", el["id"]).replace(" ", "_")
                if name.lower() == lname.lower():
                    line_id = el["id"]
                    break

        branch_results.append({
            "branchId": str(line_id),
            "name": display_name,
            "ikss_ka": _safe_float(sc_ka),
            "ip_ka": _safe_float(sc_ka * 1.8 if ip else sc_ka),
            "ith_ka": _safe_float(sc_ka if ith else sc_ka),
        })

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
        "lineResults": branch_results,
    }
