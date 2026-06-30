import pickle
import json

# Hawaii Oahu Grid Data
# Substations
substations = {
    1: {"name": "ALOHA", "lat": 21.344246, "lng": -157.939889},
    2: {"name": "FLOWER", "lat": 21.347927, "lng": -157.876274},
    3: {"name": "WAVE", "lat": 21.293143, "lng": -157.848767},
    4: {"name": "HONOLULU", "lat": 21.316548, "lng": -157.845053},
    5: {"name": "SURF", "lat": 21.291518, "lng": -157.826869},
    6: {"name": "KANEOHE", "lat": 21.451733, "lng": -157.824227},
    7: {"name": "TURTLE", "lat": 21.273462, "lng": -157.822444},
    8: {"name": "MAHALO", "lat": 21.355480, "lng": -157.821663},
    9: {"name": "LYCHEE", "lat": 21.320210, "lng": -157.810758},
    10: {"name": "COCONUT", "lat": 21.290612, "lng": -157.788328},
    11: {"name": "KAILUA", "lat": 21.395084, "lng": -157.758188},
    12: {"name": "PALM", "lat": 21.311063, "lng": -157.750269},
    13: {"name": "WAIMANALO", "lat": 21.335013, "lng": -157.710924},
    14: {"name": "VOLCANO", "lat": 21.294518, "lng": -157.688748},
    15: {"name": "PEARL CITY", "lat": 21.417374, "lng": -157.936867},
    16: {"name": "MILILANI", "lat": 21.482531, "lng": -157.934221},
    17: {"name": "AIEA", "lat": 21.406053, "lng": -157.884952},
    18: {"name": "WAIPAHU", "lat": 21.417469, "lng": -157.983838},
    19: {"name": "KAPOLEI", "lat": 21.363106, "lng": -158.082206},
    20: {"name": "EWA BEACH", "lat": 21.344756, "lng": -158.022282},
    21: {"name": "KAHUKU", "lat": 21.658692, "lng": -157.978792},
    22: {"name": "HALEIWA", "lat": 21.621367, "lng": -158.048011},
    23: {"name": "LAIE", "lat": 21.618479, "lng": -157.943953},
    24: {"name": "WAHIAWA", "lat": 21.571390, "lng": -157.979384},
    25: {"name": "WAIALUA", "lat": 21.563640, "lng": -158.185151},
    26: {"name": "HAUULA", "lat": 21.557750, "lng": -157.905396},
    27: {"name": "WAIANAE", "lat": 21.468626, "lng": -158.166919},
    28: {"name": "SCHOFIELD", "lat": 21.478500, "lng": -158.058100},
    29: {"name": "KALAELOA", "lat": 21.303419, "lng": -158.106528},
    30: {"name": "COGEN", "lat": 21.311667, "lng": -158.113889},
    31: {"name": "KAHE", "lat": 21.356395, "lng": -158.128853}
}

buses_raw = [
    (1, "ALOHA138", 138.0, 1, 1),
    (2, "ALOHA69", 69.0, 2, 1),
    (3, "FLOWER69", 69.0, 1, 2),
    (4, "WAVE69", 69.0, 1, 3),
    (5, "HONOLULU138", 138.0, 1, 4),
    (6, "HONOLULU69", 69.0, 1, 4),
    (7, "SURF69", 69.0, 1, 5),
    (8, "KANEOHE69", 69.0, 1, 6),
    (9, "TURTLE138", 138.0, 1, 7),
    (10, "TURTLE69", 69.0, 1, 7),
    (11, "MAHALO69", 69.0, 1, 8),
    (12, "LYCHEE69", 69.0, 1, 9),
    (13, "COCONUT69", 69.0, 1, 10),
    (14, "KAILUA138", 138.0, 1, 11),
    (15, "KAILUA69", 69.0, 1, 11),
    (16, "PALM69", 69.0, 1, 12),
    (17, "WAIMANALO69", 69.0, 1, 13),
    (18, "VOLCANO69", 69.0, 1, 14),
    (19, "PEARL CITY69", 69.0, 1, 15),
    (20, "MILILANI69", 69.0, 1, 16),
    (21, "AIEA69", 69.0, 1, 17),
    (22, "WAIPAHU138", 138.0, 1, 18),
    (23, "WAIPAHU69", 69.0, 2, 18),
    (24, "KAPOLEI69", 69.0, 1, 19),
    (25, "EWA BEACH138", 138.0, 1, 20),
    (26, "EWA BEACH69", 69.0, 1, 20),
    (27, "KAHUKU69", 69.0, 1, 21),
    (28, "HALEIWA69", 69.0, 1, 22),
    (29, "LAIE69", 69.0, 1, 23),
    (30, "WAHIAWA69", 69.0, 1, 24),
    (31, "WAIALUA69", 69.0, 1, 25),
    (32, "HAUULA69", 69.0, 1, 26),
    (33, "WAIANAE69", 69.0, 1, 27),
    (34, "SCHOFIELD69", 69.0, 1, 28),
    (35, "KALAELOA138", 138.0, 2, 29),
    (36, "COGEN69", 69.0, 1, 30),
    (37, "KAHE138", 138.0, 3, 31)  # Slack Bus!
]

# Grid limits for projection to 2D screen coordinate frame
min_lat = 21.27
max_lat = 21.66
min_lng = -158.19
max_lng = -157.68

buses = []
for bid, name, kv, btype_code, sub_id in buses_raw:
    sub = substations[sub_id]
    lat = sub["lat"]
    lng = sub["lng"]
    # Calculate 2D coordinates (x: 50 to 950, y: 50 to 750)
    x = 50 + (lng - min_lng) / (max_lng - min_lng) * 900
    y = 750 - (lat - min_lat) / (max_lat - min_lat) * 700  # Flip Y for screen layout
    
    btype = 'pq'
    if btype_code == 2:
        btype = 'pv'
    elif btype_code == 3 or bid == 37:
        btype = 'slack'
        
    buses.append({
        "id": f"BUS_{bid}",
        "name": name,
        "x": round(x, 1),
        "y": round(y, 1),
        "base_kv": kv,
        "type": btype,
        "lat": lat,
        "lng": lng,
        "substation_id": f"SUB_{sub_id}",
        "substation_name": sub["name"],
        "v_mag": 1.05 if btype == 'slack' else (1.02 if btype == 'pv' else 1.0),
        "v_ang": 0.0
    })

lines_raw = [
    (1, 1, 5, "LINE_ALOHA138_HONOLULU138_1", 0.0034, 0.02091),
    (2, 1, 5, "LINE_ALOHA138_HONOLULU138_2", 0.0034, 0.02091),
    (3, 1, 22, "LINE_ALOHA138_WAIPAHU138", 0.0034, 0.02091), # Simulated connection
    (4, 1, 2, "LINE_ALOHA138_ALOHA69", 0.00484, 0.1237),
    (5, 1, 22, "LINE_ALOHA138_WAIPAHU138_2", 0.0034, 0.02091),
    (6, 2, 21, "LINE_ALOHA69_AIEA69", 0.0238, 0.0635),
    (7, 2, 23, "LINE_ALOHA69_WAIPAHU69", 0.0326, 0.0810),
    (8, 2, 26, "LINE_ALOHA69_EWABEACH69", 0.03049, 0.066116),
    (9, 3, 6, "LINE_FLOWER69_HONOLULU69_1", 0.01478, 0.03669),
    (10, 3, 6, "LINE_FLOWER69_HONOLULU69_2", 0.01478, 0.03669),
    (11, 3, 16, "LINE_FLOWER69_PALM69", 0.02383, 0.063585),
    (12, 3, 19, "LINE_FLOWER69_PEARLCITY69", 0.01382, 0.031229),
    (13, 3, 21, "LINE_FLOWER69_AIEA69", 0.02423, 0.047508),
    (14, 4, 13, "LINE_WAVE69_COCONUT69", 0.01214, 0.038486),
    (15, 5, 9, "LINE_HONOLULU138_TURTLE138", 0.00229, 0.012058),
    (16, 5, 14, "LINE_HONOLULU138_KAILUA138", 0.00574, 0.038815),
    (17, 6, 11, "LINE_HONOLULU69_MAHALO69", 0.0198, 0.042395),
    (18, 6, 12, "LINE_HONOLULU69_LYCHEE69_1", 0.01364, 0.033191),
    (19, 6, 12, "LINE_HONOLULU69_LYCHEE69_2", 0.01364, 0.033191),
    (20, 7, 6, "LINE_SURF69_HONOLULU69_1", 0.0040, 0.010),
    (21, 7, 6, "LINE_SURF69_HONOLULU69_2", 0.0040, 0.010),
    (22, 7, 10, "LINE_SURF69_TURTLE69", 0.0040, 0.010),
    (23, 7, 13, "LINE_SURF69_COCONUT69_1", 0.00941, 0.0277),
    (24, 8, 15, "LINE_KANEOHE69_KAILUA69", 0.03139, 0.0758),
    (25, 8, 19, "LINE_KANEOHE69_PEARLCITY69", 0.03699, 0.1024),
    (26, 9, 14, "LINE_TURTLE138_KAILUA138", 0.00933, 0.0378),
    (27, 11, 13, "LINE_MAHALO69_COCONUT69", 0.01844, 0.0477),
    (28, 11, 15, "LINE_MAHALO69_KAILUA69", 0.02328, 0.0692),
    (29, 12, 15, "LINE_LYCHEE69_KAILUA69", 0.01511, 0.0414),
    (30, 12, 17, "LINE_LYCHEE69_WAIMANALO69", 0.02278, 0.0653),
    (31, 13, 16, "LINE_COCONUT69_PALM69", 0.01309, 0.0325),
    (32, 16, 18, "LINE_PALM69_VOLCANO69", 0.01553, 0.0392),
    (33, 17, 18, "LINE_WAIMANALO69_VOLCANO69", 0.00984, 0.0297),
    (34, 19, 23, "LINE_PEARLCITY69_WAIPAHU69_1", 0.01258, 0.0304),
    (35, 19, 23, "LINE_PEARLCITY69_WAIPAHU69_2", 0.01258, 0.0304),
    (36, 20, 23, "LINE_MILILANI69_WAIPAHU69", 0.04266, 0.0748),
    (37, 20, 30, "LINE_MILILANI69_WAHIAWA69", 0.0278, 0.0684),
    (38, 20, 32, "LINE_MILILANI69_HAUULA69", 0.01494, 0.0399),
    (39, 22, 25, "LINE_WAIPAHU138_EWABEACH138", 0.00298, 0.0176),
    (40, 22, 37, "LINE_WAIPAHU138_KAHE138", 0.00682, 0.04084),
    (41,  23, 34, "LINE_WAIPAHU69_SCHOFIELD69_1", 0.03014, 0.09172, 12),
    (42,  24, 26, "LINE_KAPOLEI69_EWABEACH69", 0.01645, 0.05348, 14),
    (43,  24, 33, "LINE_KAPOLEI69_WAIANAE69", 0.01690, 0.03319, 15),
    (44,  24, 36, "LINE_KAPOLEI69_COGEN69", 0.01893, 0.03755, 6),
    (45,  25, 35, "LINE_EWABEACH138_KALAELOA138", 0.00413, 0.02442, 8),
    (46,  25, 37, "LINE_EWABEACH138_KAHE138", 0.00489, 0.02614, 10),
    (47,  27, 29, "LINE_KAHUKU69_LAIE69", 0.02388, 0.04283, 11),
    (48,  28, 30, "LINE_HALEIWA69_WAHIAWA69_1", 0.0112, 0.03139, 9),
    (49,  28, 31, "LINE_HALEIWA69_WAIALUA69", 0.05107, 0.1046, 12),
    (50,  29, 30, "LINE_LAIE69_WAHIAWA69", 0.01479, 0.0366, 10),
    (51,  29, 32, "LINE_LAIE69_HAUULA69", 0.02315, 0.0613, 8),
    (52,  31, 33, "LINE_WAIALUA69_WAIANAE69", 0.02696, 0.0576, 15),
    (53,  33, 34, "LINE_WAIANAE69_SCHOFIELD69", 0.03528, 0.08392, 13),
    (54,  35, 37, "LINE_KALAELOA138_KAHE138", 0.00152, 0.00837, 5)
]

lines = []
for i, f, t, name, r, x, *opt in lines_raw:
    length = opt[0] if opt else 10.0
    lines.append({
        "id": f"LINE_{i}",
        "from_bus": f"BUS_{f}",
        "to_bus": f"BUS_{t}",
        "name": name,
        "r_pu": r,
        "x_pu": x,
        "length_km": length
    })

# Add transformers
transformers_raw = [
    (1, 1, 2, "XFMR_ALOHA138_ALOHA69_1", 0.00484, 0.1237, 1.0),
    (2, 1, 2, "XFMR_ALOHA138_ALOHA69_2", 0.00484, 0.1237, 1.0),
    (3, 1, 2, "XFMR_ALOHA138_ALOHA69_3", 0.00484, 0.1237, 1.0),
    (4, 5, 6, "XFMR_HONOLULU138_HONOLULU69", 0.00479, 0.1395, 1.0),
    (5, 9, 10, "XFMR_TURTLE138_TURTLE69", 0.00468, 0.1256, 1.0),
    (6, 14, 15, "XFMR_KAILUA138_KAILUA69_1", 0.00325, 0.1315, 1.0),
    (7, 14, 15, "XFMR_KAILUA138_KAILUA69_2", 0.00325, 0.1315, 1.0),
    (8, 22, 23, "XFMR_WAIPAHU138_WAIPAHU69_1", 0.00445, 0.1165, 1.0),
    (9, 22, 23, "XFMR_WAIPAHU138_WAIPAHU69_2", 0.00445, 0.1165, 1.0),
    (10, 22, 23, "XFMR_WAIPAHU138_WAIPAHU69_3", 0.00445, 0.1165, 1.0),
    (11, 25, 26, "XFMR_EWABEACH138_EWABEACH69_1", 0.00532, 0.1472, 1.0),
    (12, 25, 26, "XFMR_EWABEACH138_EWABEACH69_2", 0.00532, 0.1472, 1.0)
]

transformers = []
for i, f, t, name, r, x, tap in transformers_raw:
    transformers.append({
        "id": f"XFMR_{i}",
        "from_bus": f"BUS_{f}",
        "to_bus": f"BUS_{t}",
        "name": name,
        "r_pu": r,
        "x_pu": x,
        "tap": tap
    })

# Add Generators
generators_raw = [
    (1, 2, "GEN_ALOHA69_G1", 10.0, 2.5),
    (2, 2, "GEN_ALOHA69_G2", 10.0, 2.5),
    (3, 23, "GEN_WAIPAHU69_G1", 69.2, 20.0),
    (4, 23, "GEN_WAIPAHU69_G2", 39.1, 10.0),
    (5, 35, "GEN_KALAELOA138_G1", 58.0, 15.0),
    (6, 35, "GEN_KALAELOA138_G2", 28.0, 5.0),
    (7, 36, "GEN_COGEN69", 8.5, 2.0),
    (8, 37, "GEN_KAHE138_G1", 128.7, 45.0),
    (9, 37, "GEN_KAHE138_G2", 82.1, 20.0)
]

generators = []
for i, bus_id, name, p, q in generators_raw:
    generators.append({
        "id": f"GEN_{i}",
        "bus_id": f"BUS_{bus_id}",
        "name": name,
        "p_mw": p,
        "q_mvar": q,
        "v_set_pu": 1.02 if bus_id != 37 else 1.05
    })

# Add Loads
loads_raw = [
    (1, 2, "LOAD_ALOHA69", 60.7, 15.0),
    (2, 3, "LOAD_FLOWER69", 59.4, 18.0),
    (3, 4, "LOAD_WAVE69", 22.4, 5.0),
    (4, 6, "LOAD_HONOLULU69", 27.4, 7.0),
    (5, 7, "LOAD_SURF69", 37.0, 10.0),
    (6, 8, "LOAD_KANEOHE69", 65.1, 16.0),
    (7, 10, "LOAD_TURTLE69", 37.7, 10.0),
    (8, 11, "LOAD_MAHALO69", 18.4, 4.0),
    (9, 12, "LOAD_LYCHEE69", 15.1, 3.5),
    (10, 13, "LOAD_COCONUT69", 13.0, 3.0),
    (11, 15, "LOAD_KAILUA69", 16.5, 4.0),
    (12, 16, "LOAD_PALM69", 23.8, 6.0),
    (13, 17, "LOAD_WAIMANALO69", 12.0, 3.0),
    (14, 18, "LOAD_VOLCANO69", 36.3, 9.0),
    (15, 19, "LOAD_PEARLCITY69", 48.6, 12.0),
    (16, 20, "LOAD_MILILANI69", 64.9, 16.0),
    (17, 21, "LOAD_AIEA69", 48.3, 12.0),
    (18, 23, "LOAD_WAIPAHU69", 86.7, 21.0),
    (19, 24, "LOAD_KAPOLEI69", 46.5, 11.0),
    (20, 26, "LOAD_EWABEACH69", 75.2, 18.0),
    (21, 27, "LOAD_KAHUKU69", 3.9, 1.0),
    (22, 28, "LOAD_HALEIWA69", 8.8, 2.0),
    (23, 29, "LOAD_LAIE69", 7.7, 2.0),
    (24, 30, "LOAD_WAHIAWA69", 49.0, 12.0),
    (25, 31, "LOAD_WAIALUA69", 9.6, 2.0),
    (26, 32, "LOAD_HAUULA69", 6.6, 1.5),
    (27, 33, "LOAD_WAIANAE69", 58.2, 14.0)
]

loads = []
for i, bus_id, name, p, q in loads_raw:
    loads.append({
        "id": f"LOAD_{i}",
        "bus_id": f"BUS_{bus_id}",
        "name": name,
        "p_mw": p,
        "q_mvar": q
    })

project_data = {
    "buses": buses,
    "generators": generators,
    "loads": loads,
    "lines": lines,
    "transformers": transformers
}

project = {
    "id": "HAWAII_GRID",
    "name": "Hawaii Oahu Transmission Grid",
    "description": "High voltage 138kV/69kV transmission network model for Oahu, Hawaii with geothermal, diesel, and cogen energy injection blocks.",
    "createdAt": "2026-06-30T00:00:00.000Z",
    "updatedAt": "2026-06-30T00:00:00.000Z",
    "data": project_data
}

# 1. Save to hawaii_grid.pkl using pickle.dump
with open("backend/app/hawaii_grid.pkl", "wb") as f:
    pickle.dump(project, f)
print("[SUCCESS] Wrote to hawaii_grid.pkl!")

# 2. Output to json for inclusion in TypeScript/Express backends
with open("backend/app/hawaii_grid.json", "w") as f:
    json.dump(project, f, indent=2)
print("[SUCCESS] Wrote to hawaii_grid.json!")
