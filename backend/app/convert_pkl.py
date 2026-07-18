import os
import pickle
import json
import sys

# Helper to load multiconductor if needed
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
try:
    import multiconductor
except ImportError:
    pass

# Default high-fidelity IEEE 14-bus regional network for Silicon Valley fallback
def get_default_ieee_14():
    # Coordinates mapped near Silicon Valley, CA
    buses_raw = [
        {"id": "BUS_1", "name": "Palo Alto (Slack)", "base_kv": 138.0, "type": "slack", "lat": 37.4419, "lng": -122.1430, "v_mag": 1.06},
        {"id": "BUS_2", "name": "Menlo Park", "base_kv": 138.0, "type": "pv", "lat": 37.4529, "lng": -122.1817, "v_mag": 1.045},
        {"id": "BUS_3", "name": "Redwood City", "base_kv": 138.0, "type": "pv", "lat": 37.4852, "lng": -122.2364, "v_mag": 1.01},
        {"id": "BUS_4", "name": "San Mateo", "base_kv": 138.0, "type": "pq", "lat": 37.5630, "lng": -122.3255, "v_mag": 1.0},
        {"id": "BUS_5", "name": "Mountain View", "base_kv": 138.0, "type": "pq", "lat": 37.3861, "lng": -122.0839, "v_mag": 1.0},
        {"id": "BUS_6", "name": "Sunnyvale", "base_kv": 23.0, "type": "pv", "lat": 37.3688, "lng": -122.0363, "v_mag": 1.07},
        {"id": "BUS_7", "name": "Cupertino", "base_kv": 23.0, "type": "pq", "lat": 37.3230, "lng": -122.0322, "v_mag": 1.0},
        {"id": "BUS_8", "name": "Santa Clara", "base_kv": 23.0, "type": "pv", "lat": 37.3541, "lng": -121.9552, "v_mag": 1.09},
        {"id": "BUS_9", "name": "San Jose", "base_kv": 23.0, "type": "pq", "lat": 37.3382, "lng": -121.8863, "v_mag": 1.0},
        {"id": "BUS_10", "name": "Milpitas", "base_kv": 23.0, "type": "pq", "lat": 37.4323, "lng": -121.8996, "v_mag": 1.0},
        {"id": "BUS_11", "name": "Fremont", "base_kv": 23.0, "type": "pq", "lat": 37.5485, "lng": -121.9886, "v_mag": 1.0},
        {"id": "BUS_12", "name": "Newark", "base_kv": 23.0, "type": "pq", "lat": 37.5297, "lng": -122.0402, "v_mag": 1.0},
        {"id": "BUS_13", "name": "Hayward", "base_kv": 23.0, "type": "pq", "lat": 37.6688, "lng": -122.0808, "v_mag": 1.0},
        {"id": "BUS_14", "name": "Union City", "base_kv": 23.0, "type": "pq", "lat": 37.5963, "lng": -122.0816, "v_mag": 1.0}
    ]

    # Calculate 2D coordinates scaled for diagram editor (x: 50 to 950, y: 50 to 750)
    min_lat = min(b["lat"] for b in buses_raw)
    max_lat = max(b["lat"] for b in buses_raw)
    min_lng = min(b["lng"] for b in buses_raw)
    max_lng = max(b["lng"] for b in buses_raw)

    lat_span = (max_lat - min_lat) if max_lat != min_lat else 1.0
    lng_span = (max_lng - min_lng) if max_lng != min_lng else 1.0

    buses = []
    for b in buses_raw:
        x = 50 + (b["lng"] - min_lng) / lng_span * 850
        y = 700 - (b["lat"] - min_lat) / lat_span * 600
        buses.append({
            "id": b["id"],
            "name": b["name"],
            "x": round(x, 1),
            "y": round(y, 1),
            "base_kv": b["base_kv"],
            "type": b["type"],
            "lat": b["lat"],
            "lng": b["lng"],
            "v_mag": b["v_mag"],
            "v_ang": 0.0,
            "substation_id": f"SUB_{b['id']}",
            "substation_name": b["name"]
        })

    # Generators
    generators = [
        {"id": "GEN_1", "bus_id": "BUS_1", "name": "Palo Alto Slack Gen", "p_mw": 232.4, "q_mvar": 0.0, "v_set_pu": 1.06},
        {"id": "GEN_2", "bus_id": "BUS_2", "name": "Menlo Park PV Gen", "p_mw": 40.0, "q_mvar": -42.4, "v_set_pu": 1.045},
        {"id": "GEN_3", "bus_id": "BUS_3", "name": "Redwood City PV Gen", "p_mw": 0.0, "q_mvar": 25.0, "v_set_pu": 1.01},
        {"id": "GEN_4", "bus_id": "BUS_6", "name": "Sunnyvale PV Gen", "p_mw": 0.0, "q_mvar": 12.7, "v_set_pu": 1.07},
        {"id": "GEN_5", "bus_id": "BUS_8", "name": "Santa Clara PV Gen", "p_mw": 0.0, "q_mvar": 17.6, "v_set_pu": 1.09}
    ]

    # Loads
    loads = [
        {"id": "LOAD_1", "bus_id": "BUS_2", "name": "Menlo Park Load", "p_mw": 21.7, "q_mvar": 12.7},
        {"id": "LOAD_2", "bus_id": "BUS_3", "name": "Redwood City Load", "p_mw": 94.2, "q_mvar": 19.0},
        {"id": "LOAD_3", "bus_id": "BUS_4", "name": "San Mateo Load", "p_mw": 47.8, "q_mvar": -3.9},
        {"id": "LOAD_4", "bus_id": "BUS_5", "name": "Mountain View Load", "p_mw": 7.6, "q_mvar": 1.6},
        {"id": "LOAD_5", "bus_id": "BUS_6", "name": "Sunnyvale Load", "p_mw": 11.2, "q_mvar": 7.5},
        {"id": "LOAD_6", "bus_id": "BUS_9", "name": "San Jose Load", "p_mw": 29.5, "q_mvar": 16.6},
        {"id": "LOAD_7", "bus_id": "BUS_10", "name": "Milpitas Load", "p_mw": 9.0, "q_mvar": 5.8},
        {"id": "LOAD_8", "bus_id": "BUS_11", "name": "Fremont Load", "p_mw": 3.5, "q_mvar": 1.8},
        {"id": "LOAD_9", "bus_id": "BUS_12", "name": "Newark Load", "p_mw": 6.1, "q_mvar": 1.6},
        {"id": "LOAD_10", "bus_id": "BUS_13", "name": "Hayward Load", "p_mw": 13.5, "q_mvar": 5.8},
        {"id": "LOAD_11", "bus_id": "BUS_14", "name": "Union City Load", "p_mw": 14.9, "q_mvar": 5.0}
    ]

    # Lines
    lines_raw = [
        ("LINE_1", "BUS_1", "BUS_2", "Line Palo Alto - Menlo Park", 0.01938, 0.05917, 10.5),
        ("LINE_2", "BUS_1", "BUS_5", "Line Palo Alto - Mountain View", 0.05403, 0.22304, 18.2),
        ("LINE_3", "BUS_2", "BUS_3", "Line Menlo Park - Redwood City", 0.04699, 0.19797, 12.1),
        ("LINE_4", "BUS_2", "BUS_4", "Line Menlo Park - San Mateo", 0.05811, 0.17632, 22.4),
        ("LINE_5", "BUS_2", "BUS_5", "Line Menlo Park - Mountain View", 0.05695, 0.17388, 14.3),
        ("LINE_6", "BUS_3", "BUS_4", "Line Redwood City - San Mateo", 0.06701, 0.17103, 11.5),
        ("LINE_7", "BUS_4", "BUS_5", "Line San Mateo - Mountain View", 0.01335, 0.04211, 8.7),
        ("LINE_8", "BUS_6", "BUS_11", "Line Sunnyvale - Fremont", 0.09498, 0.19890, 24.1),
        ("LINE_9", "BUS_6", "BUS_12", "Line Sunnyvale - Newark", 0.12291, 0.25581, 15.6),
        ("LINE_10", "BUS_6", "BUS_13", "Line Sunnyvale - Hayward", 0.06615, 0.13027, 32.4),
        ("LINE_11", "BUS_9", "BUS_10", "Line San Jose - Milpitas", 0.03181, 0.08450, 11.2),
        ("LINE_12", "BUS_9", "BUS_14", "Line San Jose - Union City", 0.12711, 0.27038, 28.5),
        ("LINE_13", "BUS_10", "BUS_11", "Line Milpitas - Fremont", 0.08205, 0.19207, 13.9),
        ("LINE_14", "BUS_12", "BUS_13", "Line Newark - Hayward", 0.22092, 0.19988, 18.3),
        ("LINE_15", "BUS_13", "BUS_14", "Line Hayward - Union City", 0.17093, 0.34802, 10.1)
    ]
    lines = []
    for lid, f, t, name, r, x, length in lines_raw:
        lines.append({
            "id": lid,
            "from_bus": f,
            "to_bus": t,
            "name": name,
            "r_pu": r,
            "x_pu": x,
            "length_km": length
        })

    # Transformers
    transformers_raw = [
        ("XFMR_1", "BUS_4", "BUS_7", "Transformer San Mateo - Cupertino", 0.0, 0.20912, 0.978),
        ("XFMR_2", "BUS_4", "BUS_9", "Transformer San Mateo - San Jose", 0.0, 0.55618, 0.969),
        ("XFMR_3", "BUS_5", "BUS_6", "Transformer Mountain View - Sunnyvale", 0.0, 0.25202, 0.932),
        ("XFMR_4", "BUS_7", "BUS_8", "Transformer Cupertino - Santa Clara", 0.0, 0.17615, 1.0),
        ("XFMR_5", "BUS_7", "BUS_9", "Transformer Cupertino - San Jose", 0.0, 0.11001, 1.0)
    ]
    transformers = []
    for tid, f, t, name, r, x, tap in transformers_raw:
        transformers.append({
            "id": tid,
            "from_bus": f,
            "to_bus": t,
            "name": name,
            "r_pu": r,
            "x_pu": x,
            "tap": tap
        })

    return {
        "id": "IEEE_14",
        "name": "IEEE 14-Bus Test System",
        "description": "Standard IEEE 14-bus test system mapped geographically onto the Silicon Valley power transmission grid infrastructure.",
        "createdAt": "2026-07-01T00:00:00.000Z",
        "updatedAt": "2026-07-01T00:00:00.000Z",
        "data": {
            "buses": buses,
            "generators": generators,
            "loads": loads,
            "lines": lines,
            "transformers": transformers
        }
    }

# Dynamic parsing of unpickled "net" object
def parse_unpickled_net(net, file_id="IEEE_NETWORK"):
    # Robust scalar extractor for pandas MultiIndex or standard indices/references
    def extract_scalar(val):
        if val is None:
            return None
        if isinstance(val, (tuple, list)):
            if len(val) > 0:
                return extract_scalar(val[0])
            return None
        import math
        try:
            f_val = float(val)
            if math.isnan(f_val):
                return None
            if f_val.is_integer():
                return int(f_val)
            return f_val
        except Exception:
            return str(val)

    # Detect the properties of net (Pandapower format or dictionary format)
    # 1. Extracts buses
    buses = []
    buses_df = getattr(net, "bus", None)
    if buses_df is None and isinstance(net, dict):
        buses_df = net.get("bus")

    # Handle coordinates
    bus_geo = getattr(net, "bus_geo", None)
    if bus_geo is None and isinstance(net, dict):
        bus_geo = net.get("bus_geo")
    if bus_geo is None:
        bus_geo = getattr(net, "bus_geodata", None)
    if bus_geo is None and isinstance(net, dict):
        bus_geo = net.get("bus_geodata")

    line_geo = getattr(net, "line_geodata", None)
    if line_geo is None:
        line_geo = getattr(net, "line_geo", None)
    if line_geo is None and isinstance(net, dict):
        line_geo = net.get("line_geodata")
        if line_geo is None:
            line_geo = net.get("line_geo")

    # Helper to get lat/lng for a bus ID
    def get_coords(bid):
        if bus_geo is not None:
            # If dictionary
            if isinstance(bus_geo, dict):
                for key in [bid, extract_scalar(bid), str(bid)]:
                    if key in bus_geo:
                        coords = bus_geo[key]
                        if isinstance(coords, (list, tuple)) and len(coords) >= 2:
                            return float(coords[0]), float(coords[1])
                        elif isinstance(coords, dict):
                            x = coords.get("x") or coords.get("lng") or coords.get("lon") or coords.get("longitude")
                            y = coords.get("y") or coords.get("lat") or coords.get("latitude")
                            if x is not None and y is not None:
                                  return float(x), float(y)
            # If pandas df
            else:
                try:
                    import pandas as pd
                    if isinstance(bus_geo, pd.DataFrame):
                        for key in [bid, extract_scalar(bid), str(bid)]:
                            has_key = key in bus_geo.index.levels[0] if isinstance(bus_geo.index, pd.MultiIndex) else key in bus_geo.index
                            if has_key:
                                row = bus_geo.loc[key]
                                if isinstance(row, pd.DataFrame):
                                    row = row.iloc[0]
                                cols = list(bus_geo.columns)
                                x_col = next((c for c in cols if c.lower() in ["x", "lng", "lon", "longitude"]), None)
                                y_col = next((c for c in cols if c.lower() in ["y", "lat", "latitude"]), None)
                                if x_col and y_col:
                                    return float(row[x_col]), float(row[y_col])
                except Exception:
                    pass
        return None

    # Helper to get coordinates list for a line ID
    def get_line_coords(line_idx):
        if line_geo is not None:
            try:
                import pandas as pd
                if isinstance(line_geo, pd.DataFrame):
                    for key in [line_idx, extract_scalar(line_idx), str(line_idx)]:
                        has_key = key in line_geo.index.levels[0] if isinstance(line_geo.index, pd.MultiIndex) else key in line_geo.index
                        if has_key:
                            row = line_geo.loc[key]
                            if isinstance(row, pd.DataFrame):
                                row = row.iloc[0]
                            # Check for 'Geometry' or 'coords' or similar
                            for col in ['Geometry', 'coords', 'geometry']:
                                if col in row:
                                    geom = row[col]
                                    if isinstance(geom, (list, tuple)) and len(geom) >= 2:
                                        return [{"lat": float(pt[1]), "lng": float(pt[0])} for pt in geom]
            except Exception:
                pass
        return None

    # Construct buses list
    has_coords = False
    temp_buses = []
    if buses_df is not None:
        # Standard pandapower bus extraction
        try:
            # If pandas DataFrame
            import pandas as pd
            if isinstance(buses_df, pd.DataFrame):
                seen_buses = set()
                for idx, row in buses_df.iterrows():
                    try:
                        import math
                        bus_id_scalar = extract_scalar(idx)
                        if bus_id_scalar is None:
                            continue
                        bid = f"BUS_{bus_id_scalar}"
                        
                        # De-duplicate buses by bid
                        if bid in seen_buses:
                            continue
                        seen_buses.add(bid)
                        
                        bname = str(row.get("name") or f"Bus {bus_id_scalar}")
                        base_kv = float(row.get("vn_kv") or 138.0)
                        
                        coords = get_coords(idx) or get_coords(bname) or get_coords(bus_id_scalar)
                        idx_numeric = 0.0
                        try:
                            idx_numeric = float(bus_id_scalar)
                            if math.isnan(idx_numeric):
                                idx_numeric = 0.0
                        except Exception:
                            pass
                        lat, lng = (coords[1], coords[0]) if coords else (37.4 + idx_numeric * 0.001, -122.1 - idx_numeric * 0.001)
                        if coords:
                            has_coords = True

                        temp_buses.append({
                            "id": bid,
                            "name": bname,
                            "base_kv": base_kv,
                            "type": "pq", # Initial default
                            "lat": lat,
                            "lng": lng
                        })
                    except Exception as bus_err:
                        print(f"[WARN] Failed to parse individual bus row {idx}: {bus_err}")
        except Exception as e:
            print(f"[WARN] Failed to parse pandas bus DataFrame: {e}")
    
    if not temp_buses and isinstance(net, dict):
        # Maybe custom serialized format or custom dictionary list
        custom_buses = net.get("buses") or net.get("data", {}).get("buses", [])
        for b in custom_buses:
            coords = get_coords(b.get("id")) or (b.get("lat"), b.get("lng"))
            if b.get("lat") or b.get("lng"):
                has_coords = True
            temp_buses.append({
                "id": b.get("id"),
                "name": b.get("name") or b.get("id"),
                "base_kv": b.get("base_kv") or 138.0,
                "type": b.get("type") or "pq",
                "lat": b.get("lat") or 37.4,
                "lng": b.get("lng") or -122.1
            })

    # If still empty, return default
    if not temp_buses:
        return get_default_ieee_14()

    # Scale 2D coordinates for the SLD view
    min_lat = min(b["lat"] for b in temp_buses)
    max_lat = max(b["lat"] for b in temp_buses)
    min_lng = min(b["lng"] for b in temp_buses)
    max_lng = max(b["lng"] for b in temp_buses)

    lat_span = (max_lat - min_lat) if max_lat != min_lat else 1.0
    lng_span = (max_lng - min_lng) if max_lng != min_lng else 1.0

    buses = []
    for b in temp_buses:
        x = 50 + (b["lng"] - min_lng) / lng_span * 850
        y = 700 - (b["lat"] - min_lat) / lat_span * 600
        buses.append({
            "id": b["id"],
            "name": b["name"],
            "x": round(x, 1),
            "y": round(y, 1),
            "base_kv": b["base_kv"],
            "type": b["type"],
            "lat": b["lat"],
            "lng": b["lng"],
            "v_mag": b.get("v_mag") or 1.0,
            "v_ang": 0.0,
            "substation_id": f"SUB_{b['id']}",
            "substation_name": b["name"]
        })

    # 2. Extract lines
    lines = []
    lines_df = getattr(net, "line", None)
    if lines_df is None and isinstance(net, dict):
        lines_df = net.get("line")
    if lines_df is not None:
        try:
            import pandas as pd
            if isinstance(lines_df, pd.DataFrame):
                seen_lines = set()
                for idx, row in lines_df.iterrows():
                    try:
                        line_id_scalar = extract_scalar(idx)
                        if line_id_scalar is None:
                            continue
                        
                        from_val = extract_scalar(row.get("from_bus"))
                        to_val = extract_scalar(row.get("to_bus"))
                        
                        if from_val is None or to_val is None:
                            continue

                        lid = f"LINE_{line_id_scalar}"
                        if lid in seen_lines:
                            continue
                        seen_lines.add(lid)

                        line_coords = get_line_coords(idx)
                        line_data = {
                            "id": lid,
                            "from_bus": f"BUS_{from_val}",
                            "to_bus": f"BUS_{to_val}",
                            "name": str(row.get("name") or f"Line {line_id_scalar}"),
                            "r_pu": float(row.get("r_ohm_per_km") or row.get("r_pu") or 0.05) / 100.0, # Approximate pu
                            "x_pu": float(row.get("x_ohm_per_km") or row.get("x_pu") or 0.15) / 100.0,
                            "length_km": float(row.get("length_km") or 10.0),
                            "coordinates": line_coords
                        }
                        for field in ("max_i_ka", "df", "parallel", "max_loading_percent"):
                            value = extract_scalar(row.get(field))
                            if isinstance(value, (int, float)):
                                line_data[field] = value
                        lines.append(line_data)
                    except Exception as row_err:
                        print(f"[WARN] Failed to parse individual line row {idx}: {row_err}")
        except Exception as e:
            print(f"[WARN] Failed to parse lines: {e}")
    elif isinstance(net, dict):
        custom_lines = net.get("lines") or net.get("data", {}).get("lines", [])
        for l in custom_lines:
            line_data = {
                "id": l.get("id"),
                "from_bus": l.get("from_bus"),
                "to_bus": l.get("to_bus"),
                "name": l.get("name") or l.get("id"),
                "r_pu": l.get("r_pu") or 0.01,
                "x_pu": l.get("x_pu") or 0.05,
                "length_km": l.get("length_km") or 10.0,
                "coordinates": l.get("coordinates"),
            }
            for field in ("max_i_ka", "df", "parallel", "max_loading_percent"):
                if l.get(field) is not None:
                    line_data[field] = l.get(field)
            lines.append(line_data)

    # 3. Extract loads
    loads = []
    loads_df = getattr(net, "load", None)
    if loads_df is None and isinstance(net, dict):
        loads_df = net.get("load")
    if loads_df is not None:
        try:
            import pandas as pd
            if isinstance(loads_df, pd.DataFrame):
                seen_loads = set()
                for idx, row in loads_df.iterrows():
                    try:
                        load_id_scalar = extract_scalar(idx)
                        if load_id_scalar is None:
                            continue
                        
                        bus_val = extract_scalar(row.get("bus"))
                        if bus_val is None:
                            continue

                        lid = f"LOAD_{load_id_scalar}"
                        if lid in seen_loads:
                            continue
                        seen_loads.add(lid)

                        loads.append({
                            "id": lid,
                            "bus_id": f"BUS_{bus_val}",
                            "name": str(row.get("name") or f"Load {load_id_scalar}"),
                            "p_mw": float(row.get("p_mw") or 10.0),
                            "q_mvar": float(row.get("q_mvar") or 2.5)
                        })
                    except Exception as row_err:
                        print(f"[WARN] Failed to parse individual load row {idx}: {row_err}")
        except Exception as e:
            print(f"[WARN] Failed to parse loads: {e}")
    elif isinstance(net, dict):
        custom_loads = net.get("loads") or net.get("data", {}).get("loads", [])
        for ld in custom_loads:
            loads.append({
                "id": ld.get("id"),
                "bus_id": ld.get("bus_id"),
                "name": ld.get("name") or ld.get("id"),
                "p_mw": ld.get("p_mw") or 10.0,
                "q_mvar": ld.get("q_mvar") or 2.5
            })

    # 4. Extract generators (gens and ext_grids)
    generators = []
    gens_df = getattr(net, "gen", None)
    if gens_df is None and isinstance(net, dict):
        gens_df = net.get("gen")
    if gens_df is not None:
        try:
            import pandas as pd
            if isinstance(gens_df, pd.DataFrame):
                seen_gens = set()
                for idx, row in gens_df.iterrows():
                    try:
                        gen_id_scalar = extract_scalar(idx)
                        if gen_id_scalar is None:
                            continue
                        
                        bus_val = extract_scalar(row.get("bus"))
                        if bus_val is None:
                            continue

                        gid = f"GEN_{gen_id_scalar}"
                        if gid in seen_gens:
                            continue
                        seen_gens.add(gid)

                        generators.append({
                            "id": gid,
                            "bus_id": f"BUS_{bus_val}",
                            "name": str(row.get("name") or f"Generator {gen_id_scalar}"),
                            "p_mw": float(row.get("p_mw") or 50.0),
                            "q_mvar": float(row.get("q_mvar") or 10.0),
                            "v_set_pu": float(row.get("vm_pu") or 1.0)
                        })
                        # Set bus type to PV
                        bus_id_str = f"BUS_{bus_val}"
                        for b in buses:
                            if b["id"] == bus_id_str:
                                b["type"] = "pv"
                    except Exception as row_err:
                        print(f"[WARN] Failed to parse individual generator row {idx}: {row_err}")
        except Exception as e:
            print(f"[WARN] Failed to parse generators: {e}")
    elif isinstance(net, dict):
        custom_gens = net.get("generators") or net.get("data", {}).get("generators", [])
        for g in custom_gens:
            generators.append({
                "id": g.get("id"),
                "bus_id": g.get("bus_id"),
                "name": g.get("name") or g.get("id"),
                "p_mw": g.get("p_mw") or 50.0,
                "q_mvar": g.get("q_mvar") or 10.0,
                "v_set_pu": g.get("v_set_pu") or 1.0
            })

    # Ext grid is slack bus
    ext_df = getattr(net, "ext_grid", None)
    if ext_df is None and isinstance(net, dict):
        ext_df = net.get("ext_grid")
    if ext_df is not None:
        try:
            import pandas as pd
            if isinstance(ext_df, pd.DataFrame):
                seen_slack = set()
                for idx, row in ext_df.iterrows():
                    try:
                        slack_id_scalar = extract_scalar(idx)
                        if slack_id_scalar is None:
                            continue
                        
                        bus_val = extract_scalar(row.get("bus"))
                        if bus_val is None:
                            continue

                        sid = f"GEN_SLACK_{slack_id_scalar}"
                        if sid in seen_slack:
                            continue
                        seen_slack.add(sid)

                        generators.append({
                            "id": sid,
                            "bus_id": f"BUS_{bus_val}",
                            "name": str(row.get("name") or f"Slack Gen {slack_id_scalar}"),
                            "p_mw": 100.0, # estimate
                            "q_mvar": 30.0,
                            "v_set_pu": float(row.get("vm_pu") or 1.05)
                        })
                        # Set bus type to Slack
                        bus_id_str = f"BUS_{bus_val}"
                        for b in buses:
                            if b["id"] == bus_id_str:
                                b["type"] = "slack"
                                b["v_mag"] = float(row.get("vm_pu") or 1.05)
                    except Exception as row_err:
                        print(f"[WARN] Failed to parse individual slack row {idx}: {row_err}")
        except Exception as e:
            print(f"[WARN] Failed to parse external grids (slack): {e}")

    # 5. Extract transformers
    transformers = []
    trafos_df = getattr(net, "trafo", None)
    if trafos_df is None and isinstance(net, dict):
        trafos_df = net.get("trafo")
    if trafos_df is not None:
        try:
            import pandas as pd
            if isinstance(trafos_df, pd.DataFrame):
                seen_trafos = set()
                for idx, row in trafos_df.iterrows():
                    try:
                        trafo_id_scalar = extract_scalar(idx)
                        if trafo_id_scalar is None:
                            continue
                        
                        hv_bus_val = extract_scalar(row.get("hv_bus"))
                        lv_bus_val = extract_scalar(row.get("lv_bus"))
                        
                        if hv_bus_val is None or lv_bus_val is None:
                            continue

                        tid = f"XFMR_{trafo_id_scalar}"
                        if tid in seen_trafos:
                            continue
                        seen_trafos.add(tid)

                        transformer_data = {
                            "id": tid,
                            "from_bus": f"BUS_{hv_bus_val}",
                            "to_bus": f"BUS_{lv_bus_val}",
                            "name": str(row.get("name") or f"Transformer {trafo_id_scalar}"),
                            "r_pu": 0.0,
                            "x_pu": float(row.get("vk_percent") or 10.0) / 100.0, # vk % approx
                            "tap": float(row.get("tap_pos") or 1.0)
                        }
                        for field in ("sn_mva", "df", "parallel", "max_loading_percent"):
                            value = extract_scalar(row.get(field))
                            if isinstance(value, (int, float)):
                                transformer_data[field] = value
                        transformers.append(transformer_data)
                    except Exception as row_err:
                        print(f"[WARN] Failed to parse individual transformer row {idx}: {row_err}")
        except Exception as e:
            print(f"[WARN] Failed to parse transformers: {e}")
    elif isinstance(net, dict):
        custom_trafos = net.get("transformers") or net.get("data", {}).get("transformers", [])
        for tf in custom_trafos:
            transformer_data = {
                "id": tf.get("id"),
                "from_bus": tf.get("from_bus"),
                "to_bus": tf.get("to_bus"),
                "name": tf.get("name") or tf.get("id"),
                "r_pu": tf.get("r_pu") or 0.0,
                "x_pu": tf.get("x_pu") or 0.1,
                "tap": tf.get("tap") or 1.0,
                "coordinates": tf.get("coordinates"),
            }
            for field in ("sn_mva", "df", "parallel", "max_loading_percent"):
                if tf.get(field) is not None:
                    transformer_data[field] = tf.get(field)
            transformers.append(transformer_data)

    # If custom files are loaded, we compile a full grid definition
    return {
        "id": file_id,
        "name": file_id.replace("_", " ").title(),
        "description": "Custom IEEE power transmission grid imported dynamically from committed network pickle representation.",
        "createdAt": "2026-07-01T00:00:00.000Z",
        "updatedAt": "2026-07-01T00:00:00.000Z",
        "data": {
            "buses": buses,
            "generators": generators,
            "loads": loads,
            "lines": lines,
            "transformers": transformers
        }
    }


def clean_nans(obj):
    if isinstance(obj, dict):
        return {k: clean_nans(v) for k, v in obj.items()}
    elif isinstance(obj, list):
        return [clean_nans(v) for v in obj]
    elif isinstance(obj, float) and obj != obj:
        return None
    return obj


def main():
    print("----------------------------------------")
    print("[IEEE GRID CONVERTER] Starting conversion...")
    
    app_dir = os.path.dirname(__file__)
    repo_dir = os.path.dirname(os.path.dirname(app_dir))
    networks_dir = os.path.join(repo_dir, "networks")
    
    # Scan committed fallbacks in backend/app/ and source models in networks/.
    pkl_targets = []
    
    if os.path.exists(app_dir):
        for f in os.listdir(app_dir):
            if f.endswith(".pkl"):
                pkl_targets.append((os.path.join(app_dir, f), f))
                
    if os.path.exists(networks_dir):
        for f in os.listdir(networks_dir):
            if f.endswith(".pkl"):
                # Avoid duplicates
                if not any(t[1] == f for t in pkl_targets):
                    pkl_targets.append((os.path.join(networks_dir, f), f))
    
    converted_any = False
    
    for pkl_path, pkl_name in pkl_targets:
        file_id = os.path.splitext(pkl_name)[0].upper()
        json_path = os.path.join(app_dir, f"{os.path.splitext(pkl_name)[0]}.json")
        
        print(f"Found pickle network file: {pkl_name} at {pkl_path}")
        try:
            with open(pkl_path, "rb") as f:
                net = pickle.load(f)
            
            project_obj = clean_nans(parse_unpickled_net(net, file_id))
            with open(json_path, "w") as f:
                json.dump(project_obj, f, indent=2)
                
            print(f"[SUCCESS] Parsed and converted {pkl_name} -> {os.path.basename(json_path)}")
            converted_any = True
        except Exception as e:
            # Check if there is a healthy sibling JSON file we can use to self-heal
            if os.path.exists(json_path):
                print(f"[INFO] Sibling JSON {os.path.basename(json_path)} exists. Self-healing {pkl_name}...")
                try:
                    with open(json_path, "r") as fj:
                        project_obj = json.load(fj)
                    with open(pkl_path, "wb") as fp:
                        pickle.dump(project_obj, fp)
                    print(f"[SUCCESS] Healed and converted {pkl_name} using healthy sibling JSON!")
                    converted_any = True
                except Exception as heal_err:
                    print(f"[WARN] Failed to self-heal {pkl_name} from JSON: {heal_err}")
            else:
                print(f"[INFO] Failed to unpickle {pkl_name}: {e}")

    # 2. If no custom pkl file successfully parsed, create the high-quality Silicon Valley IEEE 14 fallback
    default_json_path = os.path.join(app_dir, "ieee_network.json")
    default_pkl_path = os.path.join(app_dir, "ieee_network.pkl")
    
    if not converted_any:
        print("No custom pkl files found or parsed. Writing Silicon Valley IEEE 14-Bus System fallback...")
        try:
            default_grid = get_default_ieee_14()
            
            # Save fallback JSON
            with open(default_json_path, "w") as f:
                json.dump(default_grid, f, indent=2)
            print(f"[SUCCESS] Generated fallback JSON: {default_json_path}")
            
            # Save fallback PKL for user reference in directory
            with open(default_pkl_path, "wb") as f:
                pickle.dump(default_grid, f)
            print(f"[SUCCESS] Generated fallback PKL: {default_pkl_path}")
            
        except Exception as e:
            print(f"[WARN] Failed to save default fallback grids: {e}")
            
    print("[IEEE GRID CONVERTER] Completed.")
    print("----------------------------------------")

if __name__ == "__main__":
    main()
