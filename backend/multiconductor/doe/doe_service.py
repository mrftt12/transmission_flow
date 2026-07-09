"""Dynamic Operating Envelope (DOE) calculation service using pandapower.

For each time step and each load bus, compute the maximum additional active power
that can be injected (export) or consumed (import) while respecting voltage and
thermal constraints. Uses a bisection (binary search) approach per bus.
"""
from __future__ import annotations

import copy
import glob
import logging
import math
import os
import pickle
import sys
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandapower as pp
import pandapower.networks as pn

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Repository layout: the core_product network library lives at the repository
# root (one level above ``backend/``). Make sure the root is importable so
# deployment pickles and optional local helpers resolve when the backend runs
# from its own directory.
# ---------------------------------------------------------------------------
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

_CORE_PRODUCT_DIR = _REPO_ROOT / "core_product"

# Synthetic 24-hour residential load profile (normalised, peaks in evening)
SYNTHETIC_DAILY_PROFILE = [
    0.50, 0.45, 0.42, 0.40, 0.42, 0.50,
    0.65, 0.80, 0.85, 0.78, 0.70, 0.70,
    0.72, 0.70, 0.68, 0.70, 0.78, 0.90,
    1.00, 0.95, 0.85, 0.75, 0.65, 0.55,
]

# Synthetic 24-hour solar PV generation profile (normalised, peaks at midday,
# zero overnight). Used to scale distributed generators when a generation
# profile is requested (e.g. the benchmark study).
SYNTHETIC_PV_PROFILE = [
    0.00, 0.00, 0.00, 0.00, 0.00, 0.02,
    0.08, 0.20, 0.38, 0.58, 0.76, 0.90,
    0.98, 1.00, 0.96, 0.86, 0.70, 0.50,
    0.30, 0.14, 0.04, 0.00, 0.00, 0.00,
]

FLAT_PROFILE = [1.0] * 24


def resample_profile(profile: List[float], n_steps: int) -> List[float]:
    """Linearly resample a 24-point daily profile to ``n_steps`` points."""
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


def generator_buses_and_nameplates(net) -> Tuple[List[int], Dict[int, float]]:
    """Return the generator (sgen) buses of a pandapower network and a map of
    each generator bus to its aggregate nameplate rating in MW.

    Nameplate is taken from ``sn_mva`` where available, falling back to the
    base ``p_mw`` injection. A small floor avoids zero-width search intervals.
    """
    buses: List[int] = []
    nameplates: Dict[int, float] = {}
    sgen = getattr(net, "sgen", None)
    if sgen is None or len(sgen) == 0:
        return buses, nameplates
    for _, row in sgen.iterrows():
        try:
            bus = int(row["bus"])
        except (TypeError, ValueError, KeyError):
            continue
        rating = None
        sn = row.get("sn_mva")
        try:
            sn = float(sn)
            if math.isfinite(sn) and sn > 0:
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
    # Floor each nameplate so the search interval is always positive.
    for bus in buses:
        nameplates[bus] = max(nameplates[bus], 1e-4)
    return buses, nameplates


def mc_generator_nameplates(network_id: str) -> Dict[int, float]:
    """Return {bus: aggregate generator nameplate MVA} from the source
    multiconductor network's ``asymmetric_sgen`` table.

    The balanced pandapower conversion drops the per-device ``sn_mva`` rating
    (it keeps only the operating ``p_mw``), which understates the true
    nameplate by roughly the power factor / phase count. Reading the rating
    directly from the multiconductor model keeps the nameplate limit identical
    across the pandapower, multiconductor and OpenDSS engines. Phase rows that
    share a bus are summed so the value is the full three-phase device rating.
    """
    nameplates: Dict[int, float] = {}
    if not str(network_id).startswith("mc::"):
        return nameplates
    try:
        mc = get_mc_network(network_id)
    except Exception:
        return nameplates
    sg = getattr(mc, "asymmetric_sgen", None)
    if sg is None or len(sg) == 0:
        return nameplates
    for _, row in sg.iterrows():
        try:
            bus = int(row["bus"])
        except (TypeError, ValueError, KeyError):
            continue
        rating = None
        try:
            sn = float(row.get("sn_mva"))
            if math.isfinite(sn) and sn > 0:
                rating = sn
        except (TypeError, ValueError):
            rating = None
        if rating is None:
            try:
                rating = abs(float(row.get("p_mw", 0.0) or 0.0))
            except (TypeError, ValueError):
                rating = 0.0
        nameplates[bus] = nameplates.get(bus, 0.0) + max(rating, 0.0)
    for bus in list(nameplates):
        nameplates[bus] = max(nameplates[bus], 1e-4)
    return nameplates

# Curated list of pandapower sample networks
AVAILABLE_NETWORKS: List[Dict] = [
    {"id": "case4gs", "label": "case4gs (4-bus Grainger/Stevenson)", "factory": "case4gs", "category": "IEEE/Textbook"},
    {"id": "case6ww", "label": "case6ww (6-bus Wood & Wollenberg)", "factory": "case6ww", "category": "IEEE/Textbook"},
    {"id": "case9", "label": "case9 (9-bus WSCC)", "factory": "case9", "category": "IEEE/Textbook"},
    {"id": "case14", "label": "case14 (IEEE 14-bus)", "factory": "case14", "category": "IEEE"},
    {"id": "case30", "label": "case30 (IEEE 30-bus)", "factory": "case30", "category": "IEEE"},
    {"id": "case_ieee30", "label": "case_ieee30 (IEEE 30-bus variant)", "factory": "case_ieee30", "category": "IEEE"},
    {"id": "case39", "label": "case39 (New England 39-bus)", "factory": "case39", "category": "IEEE"},
    {"id": "case57", "label": "case57 (IEEE 57-bus)", "factory": "case57", "category": "IEEE"},
    {"id": "case118", "label": "case118 (IEEE 118-bus)", "factory": "case118", "category": "IEEE"},
    {"id": "example_simple", "label": "example_simple (Pandapower simple example)", "factory": "example_simple", "category": "Pandapower"},
    {"id": "example_multivoltage", "label": "example_multivoltage (Multi-voltage example)", "factory": "example_multivoltage", "category": "Pandapower"},
]
for _entry in AVAILABLE_NETWORKS:
    _entry.setdefault("kind", "pandapower")

_NETWORK_FACTORIES = {n["id"]: getattr(pn, n["factory"]) for n in AVAILABLE_NETWORKS}


# ---------------------------------------------------------------------------
# Multiconductor (3-phase) network library — discovered from core_product/*.pkl
# ---------------------------------------------------------------------------
_MC_CATEGORY = "Core Product (Multiconductor)"
_MC_NETWORK_METADATA: Dict[str, Dict[str, str]] = {
    "ieee123.pkl": {
        "label": "IEEE 123 (3-phase)",
        "category": "IEEE Distribution Feeders",
    },
    "ieee9500.pkl": {
        "label": "IEEE 9500 (3-phase)",
        "category": "IEEE Distribution Feeders",
    },
}


def _humanise_mc_label(filename: str) -> str:
    stem = filename
    for suffix in (".multiconductor.pkl", ".pkl"):
        if stem.endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    return f"{stem} (3-phase)"


def _discover_mc_networks() -> List[Dict]:
    """Scan core_product/ (and its network sub-libraries) for pickled
    multiconductor networks."""
    networks: List[Dict] = []
    seen_ids: set = set()
    if not _CORE_PRODUCT_DIR.is_dir():
        return networks

    # (relative directory, display category)
    scan_dirs = [
        (_CORE_PRODUCT_DIR, _MC_CATEGORY),
        (_CORE_PRODUCT_DIR / "mv_networks_pkl", "MV Feeders (SMART-DS)"),
        (_CORE_PRODUCT_DIR / "lv_meshed_pkl", "LV Meshed Networks"),
    ]
    for directory, category in scan_dirs:
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.pkl")):
            network_id = f"mc::{path.name}"
            if network_id in seen_ids:
                continue
            seen_ids.add(network_id)
            metadata = _MC_NETWORK_METADATA.get(path.name, {})
            networks.append({
                "id": network_id,
                "label": metadata.get("label", _humanise_mc_label(path.name)),
                "category": metadata.get("category", category),
                "kind": "multiconductor",
                "path": str(path),
            })
    return networks


MC_NETWORKS: List[Dict] = _discover_mc_networks()
_MC_NETWORK_INDEX: Dict[str, Dict] = {n["id"]: n for n in MC_NETWORKS}


def list_networks() -> List[Dict]:
    networks = [dict(network) for network in AVAILABLE_NETWORKS]
    for mc in MC_NETWORKS:
        networks.append({k: v for k, v in mc.items() if k != "path"})
    return networks


def is_known_network(network_id: str) -> bool:
    return network_id in _NETWORK_FACTORIES or network_id in _MC_NETWORK_INDEX


def get_network_kind(network_id: str) -> str:
    if network_id in _MC_NETWORK_INDEX:
        return "multiconductor"
    if network_id in _NETWORK_FACTORIES:
        return "pandapower"
    raise ValueError(f"Unknown network: {network_id}")


@lru_cache(maxsize=len(AVAILABLE_NETWORKS))
def _network_template(network_id: str):
    if network_id not in _NETWORK_FACTORIES:
        raise ValueError(f"Unknown network: {network_id}")
    return _NETWORK_FACTORIES[network_id]()


def load_mc_network(network_id: str):
    """Load a fresh multiconductor network object from its pickle file."""
    entry = _MC_NETWORK_INDEX.get(network_id)
    if entry is None:
        raise ValueError(f"Unknown multiconductor network: {network_id}")
    with open(entry["path"], "rb") as fh:
        return pickle.load(fh)


# --- Resilient multiconductor -> balanced pandapower conversion -------------
# Core-product MV pickles store multiconductor tables directly in a
# pandapowerNet-like object. Convert the tables in-process so deployments do
# not require the ignored local ``multiconductor/`` package. Line std_type
# fields vary between sequence and matrix naming schemes, so the reader accepts
# both canonical and core-product aliases.
_LINE_PARAM_DEFAULTS = (0.1, 0.3, 0.0, 1.0)  # r_ohm/km, x_ohm/km, c_nf/km, max_i_ka


def _mc_table(mc_net, table_name: str):
    return getattr(mc_net, table_name, None)


def _mc_len(table) -> int:
    if table is None:
        return 0
    try:
        return int(len(table))
    except Exception:
        return 0


def _safe_float(value, default=None):
    if value is None:
        return default
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    return default if math.isnan(result) else result


def _first_numeric(value, default=1.0):
    scalar = _safe_float(value)
    if scalar is not None:
        return scalar
    try:
        iterator = iter(value)
    except TypeError:
        return default
    for item in iterator:
        scalar = _safe_float(item)
        if scalar is not None:
            return scalar
    return default


def _matrix_diag_mean(params: Dict, prefix: str, suffix: str, default=0.0) -> float:
    values = []
    for phase in (1, 2, 3):
        row = params.get(f"{prefix}_{phase}_{suffix}")
        if row is None:
            continue
        try:
            value = row[phase - 1]
        except (TypeError, IndexError, KeyError):
            value = row
        scalar = _safe_float(value)
        if scalar is not None:
            values.append(scalar)
    return float(sum(values) / len(values)) if values else float(default)


def _get_pos_seq_params_local(std_types, std_type_name, model_type, f_hz):
    seq = std_types.get("sequence", {}) if isinstance(std_types, dict) else {}
    mat = std_types.get("matrix", {}) if isinstance(std_types, dict) else {}
    name = str(std_type_name)

    def _get_numeric(params, *keys, default=0.0):
        for key in keys:
            value = _safe_float(params.get(key))
            if value is not None:
                return value
        return default

    if model_type == "matrix" and name in mat:
        params = mat.get(name) or {}
        r1 = _matrix_diag_mean(params, "r", "ohm_per_km", default=_LINE_PARAM_DEFAULTS[0])
        x1 = _matrix_diag_mean(params, "x", "ohm_per_km", default=_LINE_PARAM_DEFAULTS[1])
        b1 = _matrix_diag_mean(params, "b", "us_per_km", default=0.0)
        c1 = max(0.0, b1 * 1000.0 / (2.0 * math.pi * float(f_hz or 60.0)))
        return r1, x1, c1, _first_numeric(params.get("max_i_ka"), _LINE_PARAM_DEFAULTS[3])

    params = seq.get(name)
    if isinstance(params, dict):
        return (
            _get_numeric(params, "r1_ohm_per_km", "r_ohm_per_km", default=_LINE_PARAM_DEFAULTS[0]),
            _get_numeric(params, "x1_ohm_per_km", "x_ohm_per_km", default=_LINE_PARAM_DEFAULTS[1]),
            _get_numeric(params, "c1_nf_per_km", "c_nf_per_km", default=_LINE_PARAM_DEFAULTS[2]),
            _first_numeric(params.get("max_i_ka"), _LINE_PARAM_DEFAULTS[3]),
        )

    return _LINE_PARAM_DEFAULTS


def _convert_mc_buses(mc_net, pp_net) -> Dict[int, int]:
    bus_index_map: Dict[int, int] = {}
    bus = _mc_table(mc_net, "bus")
    if bus is None or len(bus) == 0:
        raise ValueError("MV network has no bus table.")
    for bus_idx in bus.index.get_level_values(0).unique():
        rows = bus.loc[bus_idx]
        vn_kv = _safe_float(rows["vn_kv"].iloc[0], 0.4)
        raw_name = rows["name"].iloc[0] if "name" in rows.columns else bus_idx
        name = str(raw_name) if raw_name is not None else str(bus_idx)
        bus_index_map[int(bus_idx)] = pp.create_bus(pp_net, vn_kv=vn_kv, name=name)
    return bus_index_map


def _add_ext_grid_mc(mc_net, pp_net, bus_index_map: Dict[int, int]) -> None:
    ext_grid_sequence = _mc_table(mc_net, "ext_grid_sequence")
    ext_grid = _mc_table(mc_net, "ext_grid")
    if _mc_len(ext_grid_sequence) > 0:
        eg = ext_grid_sequence.reset_index()
        pos = eg[eg["sequence"] == 1] if "sequence" in eg.columns else eg.iloc[[0]]
        if len(pos) == 0:
            pos = eg.iloc[[0]]
        row = pos.iloc[0]
    elif _mc_len(ext_grid) > 0:
        eg = ext_grid.reset_index()
        ph1 = eg[eg["from_phase"] == 1] if "from_phase" in eg.columns else eg.iloc[[0]]
        if len(ph1) == 0:
            ph1 = eg.iloc[[0]]
        row = ph1.iloc[0]
    else:
        raise ValueError("MV network has no external grid/slack table.")
    pp.create_ext_grid(
        pp_net,
        bus=bus_index_map[int(row["bus"])],
        vm_pu=_safe_float(row.get("vm_pu"), 1.0),
        va_degree=_safe_float(row.get("va_degree"), 0.0),
    )


def _is_missing(value) -> bool:
    if value is None:
        return True
    try:
        return math.isnan(float(value))
    except (TypeError, ValueError):
        return False


def _add_switches_mc(mc_net, pp_net, bus_index_map: Dict[int, int]) -> None:
    switch = _mc_table(mc_net, "switch")
    if _mc_len(switch) == 0:
        return
    switches = switch.reset_index()
    for switch_idx, grp in switches.groupby("index"):
        row = grp.iloc[0]
        if str(row.get("et", "")) != "b":
            continue
        try:
            bus = bus_index_map[int(row["bus"])]
            element = bus_index_map[int(row["element"])]
        except Exception:
            continue
        raw_type = row.get("type")
        switch_type = None if _is_missing(raw_type) else str(raw_type)
        raw_name = row.get("name")
        name = str(switch_idx) if _is_missing(raw_name) else str(raw_name)
        pp.create_switch(
            pp_net,
            bus=bus,
            element=element,
            et="b",
            closed=bool(grp["closed"].all()) if "closed" in grp.columns else True,
            type=switch_type,
            name=name,
            z_ohm=_safe_float(row.get("r_ohm"), 0.0),
        )


def _add_lines_resilient(mc_net, pp_net, bus_index_map: Dict[int, int]) -> None:
    line = _mc_table(mc_net, "line")
    if _mc_len(line) == 0:
        return
    lines = line.reset_index()
    for line_idx, grp in lines.groupby("index"):
        row = grp.iloc[0]
        from_bus = int(row["from_bus"])
        to_bus = int(row["to_bus"])
        if from_bus not in bus_index_map or to_bus not in bus_index_map:
            continue
        try:
            r1, x1, c1, max_i_ka = _resilient_line_params(
                mc_net.std_types,
                row.get("std_type"),
                row.get("model_type", "sequence"),
                getattr(mc_net, "f_hz", 60.0),
            )
        except Exception:
            r1, x1, c1, max_i_ka = _LINE_PARAM_DEFAULTS
        try:
            length_km = float(row.get("length_km", 1.0) or 1.0)
        except (TypeError, ValueError):
            length_km = 1.0
        pp.create_line_from_parameters(
            pp_net,
            from_bus=bus_index_map[from_bus],
            to_bus=bus_index_map[to_bus],
            length_km=max(length_km, 1e-3),
            r_ohm_per_km=r1,
            x_ohm_per_km=x1,
            c_nf_per_km=c1,
            max_i_ka=max(max_i_ka, 1e-3),
            name=str(line_idx),
        )


def _resilient_line_params(std_types, std_type_name, model_type, f_hz):
    return _get_pos_seq_params_local(std_types, std_type_name, model_type, f_hz)


def _add_loads_mc(mc_net, pp_net, bus_index_map: Dict[int, int]) -> None:
    load = _mc_table(mc_net, "asymmetric_load")
    if _mc_len(load) == 0:
        return
    loads = load.reset_index()
    if "from_phase" in loads.columns:
        loads = loads[loads["from_phase"].isin([1, 2, 3])]
    for load_idx, grp in loads.groupby("index"):
        row = grp.iloc[0]
        try:
            bus = bus_index_map[int(row["bus"])]
        except Exception:
            continue
        pp.create_load(
            pp_net,
            bus=bus,
            p_mw=float(grp["p_mw"].sum()) if "p_mw" in grp.columns else 0.0,
            q_mvar=float(grp["q_mvar"].sum()) if "q_mvar" in grp.columns else 0.0,
            name=str(load_idx),
        )


def _add_sgens_mc(mc_net, pp_net, bus_index_map: Dict[int, int]) -> None:
    sgen = _mc_table(mc_net, "asymmetric_sgen")
    if _mc_len(sgen) == 0:
        return
    sgens = sgen.reset_index()
    if "from_phase" in sgens.columns:
        sgens = sgens[sgens["from_phase"].isin([1, 2, 3])]
    for sgen_idx, grp in sgens.groupby("index"):
        row = grp.iloc[0]
        try:
            bus = bus_index_map[int(row["bus"])]
        except Exception:
            continue
        kwargs = {}
        if "sn_mva" in grp.columns:
            sn_mva = _safe_float(grp["sn_mva"].sum())
            if sn_mva is not None:
                kwargs["sn_mva"] = sn_mva
        pp.create_sgen(
            pp_net,
            bus=bus,
            p_mw=float(grp["p_mw"].sum()) if "p_mw" in grp.columns else 0.0,
            q_mvar=float(grp["q_mvar"].sum()) if "q_mvar" in grp.columns else 0.0,
            name=str(sgen_idx),
            **kwargs,
        )


def _add_shunts_mc(mc_net, pp_net, bus_index_map: Dict[int, int]) -> None:
    shunt = _mc_table(mc_net, "asymmetric_shunt")
    if _mc_len(shunt) == 0:
        return
    shunts = shunt.reset_index()
    if "from_phase" in shunts.columns:
        shunts = shunts[shunts["from_phase"].isin([1, 2, 3])]
    for shunt_idx, grp in shunts.groupby("index"):
        row = grp.iloc[0]
        try:
            bus = bus_index_map[int(row["bus"])]
        except Exception:
            continue
        kwargs = {}
        vn_kv = _safe_float(row.get("vn_kv"))
        if vn_kv is not None:
            kwargs["vn_kv"] = vn_kv
        pp.create_shunt(
            pp_net,
            bus=bus,
            p_mw=float(grp["p_mw"].sum()) if "p_mw" in grp.columns else 0.0,
            q_mvar=float(grp["q_mvar"].sum()) if "q_mvar" in grp.columns else 0.0,
            name=str(shunt_idx),
            **kwargs,
        )


def _add_transformers_mc(mc_net, pp_net, bus_index_map: Dict[int, int]) -> None:
    trafo = _mc_table(mc_net, "trafo1ph")
    if _mc_len(trafo) == 0:
        return
    bus_table = _mc_table(mc_net, "bus")
    trafos = trafo.reset_index()
    for trafo_idx, grp in trafos.groupby("index"):
        try:
            buses = grp["bus"].unique()
        except Exception:
            continue
        if len(buses) != 2:
            continue
        try:
            vn0 = float(bus_table.loc[int(buses[0])]["vn_kv"].iloc[0])
            vn1 = float(bus_table.loc[int(buses[1])]["vn_kv"].iloc[0])
        except Exception:
            continue
        if vn0 >= vn1:
            hv_mc, lv_mc, vn_hv, vn_lv = int(buses[0]), int(buses[1]), vn0, vn1
        else:
            hv_mc, lv_mc, vn_hv, vn_lv = int(buses[1]), int(buses[0]), vn1, vn0
        if hv_mc not in bus_index_map or lv_mc not in bus_index_map:
            continue
        row = grp.iloc[0]
        n_circuits = int(grp["circuit"].nunique()) if "circuit" in grp.columns else 1
        n_rows = max(int(len(grp)), 1)
        pp.create_transformer_from_parameters(
            pp_net,
            hv_bus=bus_index_map[hv_mc],
            lv_bus=bus_index_map[lv_mc],
            sn_mva=max(_safe_float(row.get("sn_mva"), 0.001) * n_circuits, 1e-4),
            vn_hv_kv=vn_hv,
            vn_lv_kv=vn_lv,
            vk_percent=max(_safe_float(row.get("vk_percent"), 0.001) * 2.0, 0.001),
            vkr_percent=max(_safe_float(row.get("vkr_percent"), 0.0) * 2.0, 0.0),
            pfe_kw=max(_safe_float(row.get("pfe_kw"), 0.0) * n_rows, 0.0),
            i0_percent=max(_safe_float(row.get("i0_percent"), 1e-6) * 2.0, 1e-6),
            name=str(trafo_idx),
        )


def mc_to_pp_resilient(mc_net):
    """Convert a multiconductor network to a balanced pandapower network.

    Builds the balanced equivalent directly from the MV pickle tables.  Earlier
    versions imported ``multiconductor.pycci.run_balanced_loadflow`` here, but
    that local package is intentionally ignored by git and is absent in
    Streamlit Cloud deployments.  Keeping this conversion internal lets the
    tracked MV pickle files run anywhere the normal DOE dependencies exist.
    """
    pp_net = pp.create_empty_network(
        f_hz=float(getattr(mc_net, "f_hz", 60.0)),
        sn_mva=float(getattr(mc_net, "sn_mva", 1.0)),
    )
    bus_index_map = _convert_mc_buses(mc_net, pp_net)
    try:
        _add_ext_grid_mc(mc_net, pp_net, bus_index_map)
    except Exception as exc:
        logger.warning("MC->pp: ext_grid conversion failed: %s", exc)
    for adder in (
        _add_switches_mc,
        _add_lines_resilient,
        _add_loads_mc,
        _add_sgens_mc,
        _add_shunts_mc,
        _add_transformers_mc,
    ):
        try:
            adder(mc_net, pp_net, bus_index_map)
        except Exception as exc:
            logger.warning("MC->pp: %s failed: %s", adder.__name__, exc)
    return pp_net


def _mc_to_pp(network_id: str):
    return mc_to_pp_resilient(load_mc_network(network_id))


def get_network_copy(network_id: str):
    """Return an isolated pandapower network for any registered network id.

    Pandapower factory networks are returned directly; multiconductor networks
    are loaded and converted to a balanced single-phase equivalent so the
    pandapower DOE algorithms can operate on them.
    """
    if network_id in _NETWORK_FACTORIES:
        return copy.deepcopy(_network_template(network_id))
    if network_id in _MC_NETWORK_INDEX:
        return _mc_to_pp(network_id)
    raise ValueError(f"Unknown network: {network_id}")


def get_mc_network(network_id: str):
    """Return the native network object best suited to the 3-phase engine.

    Multiconductor ids load their pickled 3-phase network; pandapower ids
    return the balanced factory network (the 3-phase engine handles both).
    """
    if network_id in _MC_NETWORK_INDEX:
        return load_mc_network(network_id)
    if network_id in _NETWORK_FACTORIES:
        return copy.deepcopy(_network_template(network_id))
    raise ValueError(f"Unknown network: {network_id}")


@lru_cache(maxsize=len(AVAILABLE_NETWORKS))
def _get_network_info_cached(network_id: str) -> Dict:
    net = get_network_copy(network_id)
    return {
        "id": network_id,
        "n_bus": int(len(net.bus)),
        "n_load": int(len(net.load)),
        "n_gen": int(len(net.gen)),
        "n_line": int(len(net.line)),
        "n_trafo": int(len(net.trafo)),
        "load_buses": [int(b) for b in net.load.bus.unique().tolist()],
        "total_load_mw": float(net.load.p_mw.sum()),
    }


def _n_elements(table) -> int:
    if table is None:
        return 0
    index = getattr(table, "index", None)
    if index is None:
        return 0
    if getattr(index, "nlevels", 1) > 1:
        return int(index.get_level_values(0).nunique())
    return int(len(table))


@lru_cache(maxsize=max(len(MC_NETWORKS), 1))
def _get_mc_network_info_cached(network_id: str) -> Dict:
    mc = load_mc_network(network_id)
    load_df = getattr(mc, "asymmetric_load", None)
    sgen_df = getattr(mc, "asymmetric_sgen", None)

    total_load_mw = 0.0
    load_buses: List[int] = []
    if load_df is not None and len(load_df):
        try:
            total_load_mw = float(load_df["p_mw"].sum())
        except Exception:
            total_load_mw = 0.0
        try:
            load_buses = sorted({int(b) for b in load_df["bus"].unique().tolist()})
        except Exception:
            load_buses = []

    return {
        "id": network_id,
        "kind": "multiconductor",
        "n_bus": _n_elements(getattr(mc, "bus", None)),
        "n_load": _n_elements(load_df),
        "n_gen": _n_elements(sgen_df),
        "n_line": _n_elements(getattr(mc, "line", None)),
        "n_trafo": _n_elements(getattr(mc, "trafo1ph", None)),
        "load_buses": load_buses,
        "total_load_mw": total_load_mw,
    }


def get_network_info(network_id: str) -> Dict:
    if network_id in _MC_NETWORK_INDEX:
        return copy.deepcopy(_get_mc_network_info_cached(network_id))
    return copy.deepcopy(_get_network_info_cached(network_id))


def _check_feasible(net, v_min: float, v_max: float, loading_max: float = 100.0) -> bool:
    """Check whether the current power flow result is within constraints.

    Buses with a NaN voltage are isolated/out-of-service islands produced by
    the resilient multiconductor->pandapower conversion; they carry no
    constraint and are ignored rather than failing the whole check.
    """
    try:
        vm = net.res_bus.vm_pu.dropna()
        if len(vm) == 0:
            return False
        if vm.min() < v_min - 1e-6:
            return False
        if vm.max() > v_max + 1e-6:
            return False
        if len(net.line) and net.res_line.loading_percent.max() > loading_max + 1e-6:
            return False
        if len(net.trafo) and net.res_trafo.loading_percent.max() > loading_max + 1e-6:
            return False
        return True
    except Exception:
        return False


def _run_pf(net) -> bool:
    try:
        pp.runpp(net, numba=False, init="results" if hasattr(net, "res_bus") and len(net.res_bus) else "auto")
        return True
    except Exception:
        return False


def _bisect_headroom(
    net,
    bus_idx: int,
    direction: str,  # "import" => additional load; "export" => additional generation
    v_min: float,
    v_max: float,
    p_max_mw: float,
    tol: float = 0.05,
    max_iter: int = 14,
) -> float:
    """Binary-search the maximum additional MW at `bus_idx` that keeps the
    grid within voltage and thermal limits.

    direction = "import"  -> add a static load (consumption)
    direction = "export"  -> add a static gen (injection)
    """
    if p_max_mw <= 0:
        return 0.0

    # direction sign retained for documentation: +1=import, -1=export
    lo, hi = 0.0, p_max_mw

    if direction == "import":
        table = net.load
        idx = pp.create_load(net, bus=bus_idx, p_mw=0.0, q_mvar=0.0, name="__doe_probe__")
    else:
        table = net.sgen
        idx = pp.create_sgen(net, bus=bus_idx, p_mw=0.0, q_mvar=0.0, name="__doe_probe__")

    try:
        # Helper to test feasibility for an injection of `p` MW at bus.
        def feasible(p: float) -> bool:
            table.at[idx, "p_mw"] = float(p)
            return _run_pf(net) and _check_feasible(net, v_min, v_max)

        # First test the upper bound
        if feasible(hi):
            return hi

        for _ in range(max_iter):
            mid = 0.5 * (lo + hi)
            if feasible(mid):
                lo = mid
            else:
                hi = mid
            if (hi - lo) < tol:
                break
        return lo
    finally:
        if direction == "import":
            net.load.drop(idx, inplace=True)
        else:
            net.sgen.drop(idx, inplace=True)


def calculate_doe(
    network_id: str,
    n_steps: int = 24,
    v_min: float = 0.95,
    v_max: float = 1.05,
    use_synthetic_profile: bool = True,
    p_probe_max_mw: Optional[float] = None,
    progress_cb: Optional[callable] = None,
    gen_buses_only: bool = False,
    apply_gen_profile: bool = False,
    use_nameplate_limit: bool = False,
) -> Dict:
    """Run the DOE calculation across n_steps for a given network.

    When ``gen_buses_only`` is set the envelope is evaluated only at buses that
    host a distributed generator (sgen); ``use_nameplate_limit`` then caps each
    bus search at the generator nameplate, and ``apply_gen_profile`` scales the
    generators by a solar PV day curve while loads follow the residential
    curve. These options power the generator-bus benchmark study and leave the
    default load-bus behaviour unchanged.

    Returns dict with:
      - time_series: list of {time_step, hour, total_import_mw, total_export_mw,
                              min_voltage, max_voltage, max_loading_percent}
      - per_bus: list of {bus, time_step, import_mw, export_mw}
      - bus_summary: list of {bus, avg_import_mw, avg_export_mw, min_import_mw, min_export_mw}
      - meta: network metadata + parameters
    """
    if not is_known_network(network_id):
        raise ValueError(f"Unknown network: {network_id}")

    base_net = get_network_copy(network_id)
    if not _run_pf(base_net):
        raise RuntimeError("Baseline power flow failed on this network.")

    base_load_p = base_net.load.p_mw.copy()
    base_load_q = base_net.load.q_mvar.copy()
    has_sgen = hasattr(base_net, "sgen") and len(base_net.sgen) > 0
    base_sgen_p = base_net.sgen.p_mw.copy() if has_sgen else None

    # Profile
    if use_synthetic_profile:
        profile = SYNTHETIC_DAILY_PROFILE[:]
    else:
        profile = FLAT_PROFILE[:]
    profile = resample_profile(profile, n_steps)
    if apply_gen_profile:
        gen_profile = resample_profile(
            SYNTHETIC_PV_PROFILE[:] if use_synthetic_profile else FLAT_PROFILE[:],
            n_steps,
        )
    else:
        gen_profile = [1.0] * n_steps

    # Target buses + per-bus probe ceilings.
    nameplates: Dict[int, float] = {}
    if gen_buses_only:
        target_buses, nameplates = generator_buses_and_nameplates(base_net)
        # Prefer the source multiconductor sn_mva rating (the balanced pp
        # conversion drops it) so the nameplate limit matches OpenDSS.
        mc_np = mc_generator_nameplates(network_id)
        for bus, rating in mc_np.items():
            if bus in nameplates:
                nameplates[bus] = rating
    else:
        target_buses = sorted({int(b) for b in base_net.load.bus.tolist()})

    # Auto-scale probe size to total system load (per bus): use total_load * 0.5 capped between 5 and 200 MW
    total_load = float(base_net.load.p_mw.sum())
    if p_probe_max_mw is None:
        p_probe_max_mw = max(5.0, min(200.0, total_load * 0.5))

    def _ceiling_for(bus: int) -> float:
        if gen_buses_only and use_nameplate_limit:
            return float(nameplates.get(bus, p_probe_max_mw))
        return float(p_probe_max_mw)

    time_series: List[Dict] = []
    per_bus_rows: List[Dict] = []
    bus_agg: Dict[int, Dict[str, List[float]]] = {b: {"import": [], "export": []} for b in target_buses}

    if progress_cb:
        progress_cb({"phase": "start", "n_steps": n_steps, "n_load_buses": len(target_buses)})

    net = copy.deepcopy(base_net)
    for t, scale in enumerate(profile):
        net.load.p_mw = base_load_p * scale
        net.load.q_mvar = base_load_q * scale
        if has_sgen and apply_gen_profile:
            net.sgen.p_mw = base_sgen_p * gen_profile[t]
        if not _run_pf(net):
            # Skip infeasible base
            time_series.append({
                "time_step": t,
                "hour": t,
                "scale": float(scale),
                "total_import_mw": 0.0,
                "total_export_mw": 0.0,
                "min_voltage": None,
                "max_voltage": None,
                "max_loading_percent": None,
                "feasible_base": False,
            })
            for b in target_buses:
                per_bus_rows.append({
                    "bus": int(b), "time_step": t, "import_mw": 0.0, "export_mw": 0.0,
                })
                bus_agg[b]["import"].append(0.0)
                bus_agg[b]["export"].append(0.0)
            if progress_cb:
                progress_cb({
                    "phase": "step", "step": t + 1, "n_steps": n_steps,
                    "total_import_mw": 0.0, "total_export_mw": 0.0,
                    "min_voltage": None, "max_voltage": None,
                })
            continue

        base_min_v = float(net.res_bus.vm_pu.min())
        base_max_v = float(net.res_bus.vm_pu.max())
        base_max_loading = 0.0
        if len(net.line):
            base_max_loading = max(base_max_loading, float(net.res_line.loading_percent.max()))
        if len(net.trafo):
            base_max_loading = max(base_max_loading, float(net.res_trafo.loading_percent.max()))

        # If baseline already violates constraints, skip envelope
        base_feasible = _check_feasible(net, v_min, v_max)

        total_imp = 0.0
        total_exp = 0.0
        for b in target_buses:
            if base_feasible:
                ceiling = _ceiling_for(b)
                imp = _bisect_headroom(net, b, "import", v_min, v_max, ceiling)
                exp = _bisect_headroom(net, b, "export", v_min, v_max, ceiling)
            else:
                imp, exp = 0.0, 0.0
            per_bus_rows.append({
                "bus": int(b), "time_step": t,
                "import_mw": round(float(imp), 3),
                "export_mw": round(float(exp), 3),
            })
            bus_agg[b]["import"].append(imp)
            bus_agg[b]["export"].append(exp)
            total_imp += imp
            total_exp += exp

        time_series.append({
            "time_step": t,
            "hour": t,
            "scale": round(float(scale), 3),
            "total_import_mw": round(total_imp, 3),
            "total_export_mw": round(total_exp, 3),
            "min_voltage": round(base_min_v, 4),
            "max_voltage": round(base_max_v, 4),
            "max_loading_percent": round(base_max_loading, 2),
            "feasible_base": bool(base_feasible),
        })

        if progress_cb:
            progress_cb({
                "phase": "step",
                "step": t + 1,
                "n_steps": n_steps,
                "total_import_mw": round(total_imp, 3),
                "total_export_mw": round(total_exp, 3),
                "min_voltage": round(base_min_v, 4),
                "max_voltage": round(base_max_v, 4),
            })

    bus_summary = []
    for b in target_buses:
        imps = bus_agg[b]["import"]
        exps = bus_agg[b]["export"]
        bus_summary.append({
            "bus": int(b),
            "avg_import_mw": round(sum(imps) / max(len(imps), 1), 3),
            "avg_export_mw": round(sum(exps) / max(len(exps), 1), 3),
            "min_import_mw": round(min(imps) if imps else 0.0, 3),
            "min_export_mw": round(min(exps) if exps else 0.0, 3),
            "max_import_mw": round(max(imps) if imps else 0.0, 3),
            "max_export_mw": round(max(exps) if exps else 0.0, 3),
        })

    meta = get_network_info(network_id)
    meta.update({
        "n_steps": n_steps,
        "v_min": v_min,
        "v_max": v_max,
        "profile": "synthetic_residential_24h" if use_synthetic_profile else "flat",
        "p_probe_max_mw": round(float(p_probe_max_mw), 3),
        "method": "iterative",
        "gen_buses_only": bool(gen_buses_only),
        "target_buses": [int(b) for b in target_buses],
        "n_target_buses": len(target_buses),
    })
    if gen_buses_only:
        meta["nameplate_limit"] = bool(use_nameplate_limit)
        meta["gen_profile"] = "synthetic_pv_24h" if apply_gen_profile else "flat"
        meta["resolved_gen_buses"] = [int(b) for b in target_buses]
        meta["n_resolved_gen_buses"] = len(target_buses)
        meta["nameplates_mw"] = {int(b): round(float(nameplates.get(b, 0.0)), 5) for b in target_buses}

    return {
        "meta": meta,
        "time_series": time_series,
        "per_bus": per_bus_rows,
        "bus_summary": bus_summary,
    }
