from __future__ import annotations

from typing import Any, Dict, List

import numpy as np
import pandas as pd


def network_to_dict(net) -> Dict[str, Any]:
    """Safely serialize supported multiconductor network tables."""
    safe_keys = {
        "bus",
        "line",
        "trafo1ph",
        "switch",
        "ext_grid",
        "ext_grid_sequence",
        "asymmetric_load",
        "asymmetric_sgen",
        "asymmetric_gen",
        "measurement",
        "bus_geodata",
        "line_geodata",
        "res_bus",
        "res_line",
        "res_trafo",
        "res_bus_sc",
        "res_line_sc",
    }
    result: Dict[str, Any] = {}

    def df_to_records(df: pd.DataFrame):
        if isinstance(df.index, pd.MultiIndex):
            temp = df.reset_index()
            # reset_index() preserves the original level names as column names.
            # Only rename unnamed levels (None) to index_N to avoid ambiguity.
            renames = {}
            for level, name in enumerate(df.index.names):
                if name is None:
                    renames[temp.columns[level]] = f"index_{level}"
            if renames:
                temp = temp.rename(columns=renames)
        else:
            temp = df.reset_index()

        for col in temp.columns:
            if temp[col].dtype == object:
                try:
                    temp[col] = temp[col].apply(
                        lambda value: list(value)
                        if isinstance(value, range)
                        else (tuple(value) if isinstance(value, tuple) else value)
                    )
                    temp[col] = temp[col].astype(str)
                except Exception:
                    temp[col] = temp[col].apply(
                        lambda value: str(value) if value is not None else None
                    )
        return temp.replace({np.nan: None, np.inf: None, -np.inf: None}).to_dict(orient="records")

    for key in net.keys():
        try:
            if isinstance(net[key], pd.DataFrame):
                if key in safe_keys:
                    result[key] = df_to_records(net[key]) if not net[key].empty else []
            elif isinstance(net[key], (int, float, str, bool, type(None))):
                result[key] = net[key]
            elif isinstance(net[key], np.integer):
                result[key] = int(net[key])
            elif isinstance(net[key], np.floating):
                result[key] = float(net[key])
        except Exception:
            pass

    result["std_types"] = getattr(net, "std_types", {})
    result["name"] = net.name if hasattr(net, "name") else ""
    result["f_hz"] = float(net.f_hz) if hasattr(net, "f_hz") else 50.0
    result["sn_mva"] = float(net.sn_mva) if hasattr(net, "sn_mva") else 1.0
    return result


def restore_network_data(net, data: Dict[str, Any]) -> None:
    """Restore supported multiconductor network tables from a serialized payload."""
    if "std_types" in data:
        net.std_types = data["std_types"]

    # Mapping from table name to the MultiIndex level columns used at creation.
    # Only trafo1ph uses ("index", "bus", "circuit"); all others use 2-level
    # indices.  The old heuristic of checking which candidate columns exist
    # was ambiguous – tables like asymmetric_load contain a *data* column
    # called "bus" which was incorrectly consumed into the index.
    _known_index_cols: Dict[str, List[str]] = {
        "bus": ["index", "phase"],
        "line": ["index", "circuit"],
        "trafo1ph": ["index", "bus", "circuit"],
        "switch": ["index", "circuit"],
        "ext_grid": ["index", "circuit"],
        "ext_grid_sequence": ["index", "sequence"],
        "asymmetric_load": ["index", "circuit"],
        "asymmetric_sgen": ["index", "circuit"],
        "asymmetric_gen": ["index", "circuit"],
        "asymmetric_shunt": ["index", "circuit"],
        "measurement": ["index"],
    }

    def restore_table(key: str) -> None:
        records = data.get(key)
        if records is None:
            return
        df = pd.DataFrame(records)
        if df.empty:
            net[key] = net[key].iloc[0:0].copy()
            return

        index_cols: List[str] = []
        if key in _known_index_cols:
            candidate = _known_index_cols[key]
            if all(col in df.columns for col in candidate):
                index_cols = list(candidate)
        if not index_cols and "index" in df.columns:
            index_cols = ["index"]
        if index_cols:
            df = df.set_index(index_cols)

        if key in net:
            template_cols = list(net[key].columns)
            for col in template_cols:
                if col not in df.columns:
                    df[col] = np.nan
            # Keep extra columns from the serialized data that aren't in the
            # template (e.g. tap_side, tap_step_degree added after network
            # creation).
            extra_cols = [c for c in df.columns if c not in template_cols]
            df = df[template_cols + extra_cols]
        net[key] = df

    for key in [
        "bus",
        "line",
        "trafo1ph",
        "switch",
        "ext_grid",
        "ext_grid_sequence",
        "asymmetric_load",
        "asymmetric_sgen",
        "asymmetric_gen",
        "measurement",
        "bus_geodata",
        "line_geodata",
        "res_bus",
        "res_line",
        "res_trafo",
        "res_bus_sc",
        "res_line_sc",
    ]:
        restore_table(key)
