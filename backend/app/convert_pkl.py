import os
import pickle
import json
import sys

# Helper to load multiconductor if needed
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

    # Helper to get lat/lng for a bus ID
    def get_coords(bid):
        if bus_geo is not None:
            # If dictionary
            if isinstance(bus_geo, dict):
                if bid in bus_geo:
                    coords = bus_geo[bid]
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
                        if bid in bus_geo.index:
                            row = bus_geo.loc[bid]
                            cols = list(bus_geo.columns)
                            x_col = next((c for c in cols if c.lower() in ["x", "lng", "lon", "longitude"]), None)
                            y_col = next((c for c in cols if c.lower() in ["y", "lat", "latitude"]), None)
                            if x_col and y_col:
                                return float(row[x_col]), float(row[y_col])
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
                for idx, row in buses_df.iterrows():
                    bid = f"BUS_{idx}"
                    bname = str(row.get("name") or f"Bus {idx}")
                    base_kv = float(row.get("vn_kv") or 138.0)
                    
                    coords = get_coords(idx) or get_coords(bname)
                    lat, lng = (coords[1], coords[0]) if coords else (37.4 + idx * 0.01, -122.1 - idx * 0.01)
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
    lines_df = getattr(net, "line", None) or (net.get("line") if isinstance(net, dict) else None)
    if lines_df is not None:
        try:
            import pandas as pd
            if isinstance(lines_df, pd.DataFrame):
                for idx, row in lines_df.iterrows():
                    from_bus_idx = int(row.get("from_bus") or 0)
                    to_bus_idx = int(row.get("to_bus") or 0)
                    lines.append({
                        "id": f"LINE_{idx}",
                        "from_bus": f"BUS_{from_bus_idx}",
                        "to_bus": f"BUS_{to_bus_idx}",
                        "name": str(row.get("name") or f"Line {idx}"),
                        "r_pu": float(row.get("r_ohm_per_km") or 0.05) / 100.0, # Approximate pu
                        "x_pu": float(row.get("x_ohm_per_km") or 0.15) / 100.0,
                        "length_km": float(row.get("length_km") or 10.0)
                    })
        except Exception as e:
            print(f"[WARN] Failed to parse lines: {e}")

    # 3. Extract loads
    loads = []
    loads_df = getattr(net, "load", None) or (net.get("load") if isinstance(net, dict) else None)
    if loads_df is not None:
        try:
            import pandas as pd
            if isinstance(loads_df, pd.DataFrame):
                for idx, row in loads_df.iterrows():
                    bus_idx = int(row.get("bus") or 0)
                    loads.append({
                        "id": f"LOAD_{idx}",
                        "bus_id": f"BUS_{bus_idx}",
                        "name": str(row.get("name") or f"Load {idx}"),
                        "p_mw": float(row.get("p_mw") or 10.0),
                        "q_mvar": float(row.get("q_mvar") or 2.5)
                    })
        except Exception as e:
            print(f"[WARN] Failed to parse loads: {e}")

    # 4. Extract generators (gens and ext_grids)
    generators = []
    gens_df = getattr(net, "gen", None) or (net.get("gen") if isinstance(net, dict) else None)
    if gens_df is not None:
        try:
            import pandas as pd
            if isinstance(gens_df, pd.DataFrame):
                for idx, row in gens_df.iterrows():
                    bus_idx = int(row.get("bus") or 0)
                    generators.append({
                        "id": f"GEN_{idx}",
                        "bus_id": f"BUS_{bus_idx}",
                        "name": str(row.get("name") or f"Generator {idx}"),
                        "p_mw": float(row.get("p_mw") or 50.0),
                        "q_mvar": float(row.get("q_mvar") or 10.0),
                        "v_set_pu": float(row.get("vm_pu") or 1.0)
                    })
                    # Set bus type to PV
                    for b in buses:
                        if b["id"] == f"BUS_{bus_idx}":
                            b["type"] = "pv"
        except Exception as e:
            print(f"[WARN] Failed to parse generators: {e}")

    # Ext grid is slack bus
    ext_df = getattr(net, "ext_grid", None) or (net.get("ext_grid") if isinstance(net, dict) else None)
    if ext_df is not None:
        try:
            import pandas as pd
            if isinstance(ext_df, pd.DataFrame):
                for idx, row in ext_df.iterrows():
                    bus_idx = int(row.get("bus") or 0)
                    generators.append({
                        "id": f"GEN_SLACK_{idx}",
                        "bus_id": f"BUS_{bus_idx}",
                        "name": str(row.get("name") or f"Slack Gen {idx}"),
                        "p_mw": 100.0, # estimate
                        "q_mvar": 30.0,
                        "v_set_pu": float(row.get("vm_pu") or 1.05)
                    })
                    # Set bus type to Slack
                    for b in buses:
                        if b["id"] == f"BUS_{bus_idx}":
                            b["type"] = "slack"
                            b["v_mag"] = float(row.get("vm_pu") or 1.05)
        except Exception as e:
            print(f"[WARN] Failed to parse external grids (slack): {e}")

    # 5. Extract transformers
    transformers = []
    trafos_df = getattr(net, "trafo", None) or (net.get("trafo") if isinstance(net, dict) else None)
    if trafos_df is not None:
        try:
            import pandas as pd
            if isinstance(trafos_df, pd.DataFrame):
                for idx, row in trafos_df.iterrows():
                    from_bus_idx = int(row.get("hv_bus") or 0)
                    to_bus_idx = int(row.get("lv_bus") or 0)
                    transformers.append({
                        "id": f"XFMR_{idx}",
                        "from_bus": f"BUS_{from_bus_idx}",
                        "to_bus": f"BUS_{to_bus_idx}",
                        "name": str(row.get("name") or f"Transformer {idx}"),
                        "r_pu": 0.0,
                        "x_pu": float(row.get("vk_percent") or 10.0) / 100.0, # vk % approx
                        "tap": float(row.get("tap_pos") or 1.0)
                    })
        except Exception as e:
            print(f"[WARN] Failed to parse transformers: {e}")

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


def main():
    print("----------------------------------------")
    print("[IEEE GRID CONVERTER] Starting conversion...")
    
    app_dir = os.path.dirname(__file__)
    
    # 1. Look for custom pkl files in backend/app/
    pkl_files = [f for f in os.listdir(app_dir) if f.endswith(".pkl") and f != "hawaii_grid.pkl"]
    
    converted_any = False
    
    for pkl_name in pkl_files:
        pkl_path = os.path.join(app_dir, pkl_name)
        file_id = os.path.splitext(pkl_name)[0].upper()
        json_path = os.path.join(app_dir, f"{os.path.splitext(pkl_name)[0]}.json")
        
        print(f"Found custom pickle network file: {pkl_name}")
        try:
            with open(pkl_path, "rb") as f:
                net = pickle.load(f)
            
            project_obj = parse_unpickled_net(net, file_id)
            with open(json_path, "w") as f:
                json.dump(project_obj, f, indent=2)
                
            print(f"[SUCCESS] Parsed and converted {pkl_name} -> {os.path.basename(json_path)}")
            converted_any = True
        except Exception as e:
            print(f"[ERROR] Failed to unpickle or parse {pkl_name}: {e}")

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
            print(f"[ERROR] Failed to save default fallback grids: {e}")
            
    print("[IEEE GRID CONVERTER] Completed.")
    print("----------------------------------------")

if __name__ == "__main__":
    main()
