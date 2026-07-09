import sys
import io
from typing import List
import math
import json
import numpy as np
import pandas as pd
from copy import deepcopy

from multiconductor.file_io import create_empty_network
import multiconductor.create as mc
from multiconductor.create import tras_conn

# pandapower removed — all element creation now uses multiconductor API.
# Stubs kept so downstream code that hasn't been fully refactored yet doesn't crash.
pp = None
control = None
sc = None
contingency = None
top = None
diagnostic = None
ts = None
DFData = None


Busbars = {}


def safe_float(value, default=0.0):
    """Convert value to float. Returns default for None, 'null', 'None', empty string, or invalid values."""
    if value is None or value in ('None', 'null', ''):
        return default
    try:
        result = float(value)
        if math.isnan(result):
            return default
        return result
    except (ValueError, TypeError):
        return default


def safe_int(value, default=1):
    """Convert value to int with default fallback. Handles 'null', 'None', empty string."""
    if value is None or value in ('None', 'null', ''):
        return default
    try:
        result = float(value)
        if math.isnan(result) or math.isinf(result):
            return default
        return int(result)
    except (ValueError, TypeError, OverflowError):
        return default


def parse_vector_group(vector_group):
    """Parse vector group string to extract base group and phase shift number.
    E.g., 'Dyn11' -> ('Dyn', 11), 'YNyn0' -> ('YNyn', 0), 'Dd' -> ('Dd', 0)
    """
    if not vector_group or not isinstance(vector_group, str):
        return ('', 0)
    import re
    match = re.match(r'^([A-Za-z]+)(\d+)?$', vector_group.strip())
    if match:
        base = match.group(1)
        shift = int(match.group(2)) if match.group(2) else 0
        return (base, shift)
    return (vector_group.strip(), 0)


def get_display_name(user_friendly_name, technical_id, element_type, element_index, simulation_type='opf'):
    """Build a display name combining user-friendly name with technical ID."""
    if user_friendly_name and user_friendly_name != technical_id:
        return f"{user_friendly_name} ({technical_id})"
    if technical_id:
        return str(technical_id)
    return f"{element_type}_{element_index}"


def get_element_display_name(net, element_type, element_index):
    """Get user-friendly display name for a network element.

    For multiconductor networks, element_index may be a multiindex tuple.
    Extract the base index (first element) for name lookup.
    """
    # Extract base index from multiindex tuple if needed
    base_idx = element_index[0] if isinstance(element_index, tuple) else element_index

    # Try to get name from the element table
    table_name = element_type
    table = getattr(net, table_name, None)
    if table is not None and not table.empty:
        try:
            if 'name' in table.columns:
                # For multiindex DataFrames, use level 0 filtering
                if isinstance(table.index, pd.MultiIndex):
                    mask = table.index.get_level_values(0) == base_idx
                    if mask.any():
                        name_val = table.loc[mask, 'name'].iloc[0]
                        if name_val and str(name_val) != 'nan':
                            # Check user_friendly_names
                            ufn = getattr(net, 'user_friendly_names', {}).get(str(name_val), '')
                            if ufn:
                                return f"{ufn} ({name_val})"
                            return str(name_val)
                else:
                    if base_idx in table.index:
                        name_val = table.at[base_idx, 'name']
                        if name_val and str(name_val) != 'nan':
                            ufn = getattr(net, 'user_friendly_names', {}).get(str(name_val), '')
                            if ufn:
                                return f"{ufn} ({name_val})"
                            return str(name_val)
        except (KeyError, IndexError, TypeError):
            pass

    # Fallback: check user_friendly_names directly
    ufn_dict = getattr(net, 'user_friendly_names', {})
    for tech_name, friendly_name in ufn_dict.items():
        if str(base_idx) in str(tech_name):
            return f"{friendly_name} ({tech_name})"

    return f"{element_type}_{base_idx}"


def _json_serialize_default(obj):
    """Handle numpy types and custom objects for json.dumps. Works with NumPy 1.x and 2.x."""
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    # numpy scalars (bool_, int64, float64, etc.) have .item() -> native Python type
    if hasattr(obj, 'item') and callable(getattr(obj, 'item')):
        return obj.item()
    if hasattr(obj, '__dict__'):
        return obj.__dict__
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def create_network(in_data, f_hz=50):
    """Create an empty multiconductor network from input data.

    Args:
        in_data: Input data dictionary containing element definitions.
        f_hz: System frequency in Hz (default 50).

    Returns:
        net: A multiconductor network (pandapowerNet-like attrdict) with multiindex DataFrames.
    """
    net = create_empty_network(name="", sn_mva=1, rho_ohmm=100, f_hz=f_hz, add_stdtypes=True)
    net.user_friendly_names = {}
    net.warnings = []
    return net


def _build_sequence_std_type_data(r_ohm_per_km, x_ohm_per_km, r0_ohm_per_km, x0_ohm_per_km, c_nf_per_km, c0_nf_per_km, max_i_ka):
    return {
        'r_ohm_per_km': safe_float(r_ohm_per_km, 0.0),
        'x_ohm_per_km': safe_float(x_ohm_per_km, 0.0),
        'r0_ohm_per_km': safe_float(r0_ohm_per_km, 0.0),
        'x0_ohm_per_km': safe_float(x0_ohm_per_km, 0.0),
        'c_nf_per_km': safe_float(c_nf_per_km, 0.0),
        'c0_nf_per_km': safe_float(c0_nf_per_km, 0.0),
        'max_i_ka': safe_float(max_i_ka, 1.0),
    }


def _get_sequence_std_type_from_table(net, std_type_name):
    if not hasattr(net, 'sequence_std_type') or net.sequence_std_type is None or net.sequence_std_type.empty:
        return None
    if 'name' not in net.sequence_std_type.columns:
        return None
    std_match = net.sequence_std_type[net.sequence_std_type['name'] == std_type_name]
    if std_match.empty:
        return None
    st = std_match.iloc[0]
    return _build_sequence_std_type_data(
        st.get('r_ohm_per_km', 0.0),
        st.get('x_ohm_per_km', 0.0),
        st.get('r0_ohm_per_km', 0.0),
        st.get('x0_ohm_per_km', 0.0),
        st.get('c_nf_per_km', 0.0),
        st.get('c0_nf_per_km', 0.0),
        st.get('max_i_ka', 1.0),
    )


def _ensure_sequence_std_type(net, std_type_name, std_type_data):
    if not hasattr(net, 'std_types') or net.std_types is None:
        net.std_types = {}
    if 'sequence' not in net.std_types or net.std_types['sequence'] is None:
        net.std_types['sequence'] = {}

    if std_type_name not in net.std_types['sequence']:
        net.std_types['sequence'][std_type_name] = dict(std_type_data)

    if not hasattr(net, 'sequence_std_type') or net.sequence_std_type is None:
        net.sequence_std_type = pd.DataFrame(columns=['name', *std_type_data.keys()])

    if 'name' not in net.sequence_std_type.columns:
        net.sequence_std_type['name'] = pd.Series(dtype='object')

    if not (net.sequence_std_type['name'] == std_type_name).any():
        new_idx = len(net.sequence_std_type)
        net.sequence_std_type.loc[new_idx] = {
            'name': std_type_name,
            **std_type_data,
        }


def _get_matrix_std_type_from_table(net, std_type_name):
    """Return matrix std type data dict from net.std_types['matrix'] or net.matrix_std_type DataFrame."""
    if (hasattr(net, 'std_types') and isinstance(net.std_types, dict)
            and 'matrix' in net.std_types
            and std_type_name in net.std_types['matrix']):
        return dict(net.std_types['matrix'][std_type_name])
    if not hasattr(net, 'matrix_std_type') or net.matrix_std_type is None or net.matrix_std_type.empty:
        return None
    df = net.matrix_std_type
    try:
        # 'name' is a regular column; multi-index levels are (index, circuit) or (circuit, name)
        if 'name' in df.columns:
            mask = df['name'] == std_type_name
        elif 'name' in (list(df.index.names) if df.index.names else []):
            mask = df.index.get_level_values('name') == std_type_name
        else:
            return None
        if not mask.any():
            return None
        rows = df[mask]
        # Sort by circuit level if present, else by DataFrame order
        circuit_level = next(
            (lvl for lvl in (list(rows.index.names) if isinstance(rows.index, pd.MultiIndex) else [])
             if lvl == 'circuit'),
            None
        )
        if circuit_level is not None:
            rows = rows.sort_index(level='circuit')
        elif 'circuit' in rows.columns:
            rows = rows.sort_values('circuit')
        nc = len(rows)
        data = {'max_i_ka': rows['max_i_ka'].tolist()}
        for k in range(1, nc + 1):
            for col in [f'r_{k}_ohm_per_km', f'x_{k}_ohm_per_km',
                        f'g_{k}_us_per_km', f'b_{k}_us_per_km']:
                if col in rows.columns:
                    vals = rows[col].tolist()
                    if not all(v is None or (isinstance(v, float) and pd.isna(v)) for v in vals):
                        data[col] = vals
        return data if nc > 0 else None
    except Exception:
        return None


def _ensure_matrix_std_type(net, std_type_name, std_type_data):
    """Register a matrix std type in net.std_types['matrix'] if absent."""
    if not hasattr(net, 'std_types') or net.std_types is None:
        net.std_types = {}
    if 'matrix' not in net.std_types or net.std_types['matrix'] is None:
        net.std_types['matrix'] = {}
    if std_type_name not in net.std_types['matrix']:
        net.std_types['matrix'][std_type_name] = dict(std_type_data)


def _fit_matrix_std_type_to_nc(std_type_name, mat_data, nc_line):
    """Trim matrix std type data to nc_line conductors and fix the name suffix.

    Cable types in the database may include a neutral conductor (e.g. nc=3 for
    a 2-phase+neutral cable), while the multiconductor model handles neutral
    via bus grounding.  This trims the Zu/Yu matrices to the nc_line × nc_line
    top-left submatrix that corresponds to the energised phase conductors, and
    updates the trailing _N suffix so the name ends with _nc_line.
    """
    import re
    nc_data = len(mat_data.get('max_i_ka') or [])
    if nc_data <= nc_line:
        return std_type_name, mat_data  # nothing to trim

    trimmed = {'max_i_ka': list(mat_data['max_i_ka'])[:nc_line]}
    for k in range(1, nc_line + 1):
        for suffix, unit in [('r', 'ohm'), ('x', 'ohm'), ('g', 'us'), ('b', 'us')]:
            col = f'{suffix}_{k}_{unit}_per_km'
            val = mat_data.get(col)
            if val is not None:
                trimmed[col] = list(val)[:nc_line]

    # Normalize the trailing _N suffix to match nc_line
    m = re.match(r'^(.*?)_(\d+)$', std_type_name)
    if m and int(m.group(2)) != nc_line:
        corrected_name = f"{m.group(1)}_{nc_line}"
    else:
        corrected_name = std_type_name

    return corrected_name, trimmed


def generate_mc_python_code(net, in_data, Busbars, algorithm, calculate_voltage_angles, init):
    """Generate Python code to recreate the multiconductor network."""
    lines = []

    # Add header
    lines.append("# Multiconductor Network Model")
    lines.append("# Auto-generated code to recreate the network")
    lines.append("")
    lines.append("from multiconductor.file_io import create_empty_network")
    lines.append("import multiconductor.create as mc")
    lines.append("from multiconductor.pycci.cci_powerflow import run_pf")
    lines.append("")

    # Get frequency from network
    frequency = net.f_hz
    lines.append(f"# Create empty network with {frequency} Hz")
    lines.append(f"net = create_empty_network(name='', sn_mva=1, rho_ohmm=100, f_hz={frequency}, add_stdtypes=True)")
    lines.append("")

    # --- Helper to iterate unique element indices from multiindex DataFrames ---
    def _unique_indices(df):
        """Return unique level-0 indices from a multiindex DataFrame."""
        if isinstance(df.index, pd.MultiIndex):
            return df.index.get_level_values(0).unique()
        return df.index

    def _first_row(df, idx):
        """Return the first row for a given level-0 index."""
        if isinstance(df.index, pd.MultiIndex):
            mask = df.index.get_level_values(0) == idx
            return df.loc[mask].iloc[0]
        return df.loc[idx]

    # Build reverse mapping: bus_index -> variable name
    bus_var_map = {}
    if Busbars:
        for bname, bidx in Busbars.items():
            bus_var_map[bidx] = f"bus_{bname}"

    # Create buses
    lines.append("# Create buses")
    for bus_idx in _unique_indices(net.bus):
        row = _first_row(net.bus, bus_idx)
        name = row['name'] if 'name' in row and str(row['name']) != 'nan' else f"Bus_{bus_idx}"
        vn_kv = row['vn_kv']
        var_name = bus_var_map.get(bus_idx, f"bus_{bus_idx}")

        lines.append(
            f"{var_name} = mc.create_bus(net, vn_kv={vn_kv}, "
            f"num_phases=4, grounded_phases=(0,), name='{name}')"
        )
    lines.append("")

    # Create external grids (sequence-based)
    if hasattr(net, 'ext_grid_sequence') and not net.ext_grid_sequence.empty:
        lines.append("# Create external grids (sequence)")
        for eg_idx in _unique_indices(net.ext_grid_sequence):
            row = _first_row(net.ext_grid_sequence, eg_idx)
            bus = row['bus']
            bus_ref = bus_var_map.get(bus, f"bus_{bus}")
            vm_pu = row.get('vm_pu', 1.0)
            va_degree = row.get('va_degree', 0.0)
            r_ohm = row.get('r_ohm', 0.0)
            x_ohm = row.get('x_ohm', 0.0)
            name = row['name'] if 'name' in row and str(row['name']) != 'nan' else f"EG_{eg_idx}"
            in_service = row.get('in_service', True)
            # Compute sn_mva from impedance if available
            lines.append(
                f"mc.create_ext_grid_sequence(net, bus={bus_ref}, from_phase=range(1, 4), to_phase=0, "
                f"vm_pu={vm_pu}, va_degree={va_degree}, "
                f"sn_mva=100, rx=0.1, x0x=1.0, r0x0=0.1, "
                f"name='{name}', in_service={in_service})"
            )
        lines.append("")

    # Create external grids (direct)
    if hasattr(net, 'ext_grid') and not net.ext_grid.empty:
        lines.append("# Create external grids (direct)")
        for eg_idx in _unique_indices(net.ext_grid):
            row = _first_row(net.ext_grid, eg_idx)
            bus = row['bus']
            bus_ref = bus_var_map.get(bus, f"bus_{bus}")
            vm_pu = row.get('vm_pu', 1.0)
            va_degree = row.get('va_degree', 0.0)
            r_ohm = row.get('r_ohm', 0.0)
            x_ohm = row.get('x_ohm', 0.0)
            name = row['name'] if 'name' in row and str(row['name']) != 'nan' else f"EG_{eg_idx}"
            in_service = row.get('in_service', True)
            lines.append(
                f"mc.create_ext_grid(net, bus={bus_ref}, from_phase=range(1, 4), to_phase=0, "
                f"vm_pu={vm_pu}, va_degree={va_degree}, r_ohm={r_ohm}, x_ohm={x_ohm}, "
                f"name='{name}', in_service={in_service})"
            )
        lines.append("")

    # Register std_types and create lines
    if not net.line.empty:
        lines.append("# Register std_types and create lines")
        lines.append("if not hasattr(net, 'std_types') or net.std_types is None:")
        lines.append("    net.std_types = {}")
        lines.append("if 'sequence' not in net.std_types or net.std_types['sequence'] is None:")
        lines.append("    net.std_types['sequence'] = {}")
        lines.append("if 'matrix' not in net.std_types or net.std_types['matrix'] is None:")
        lines.append("    net.std_types['matrix'] = {}")
        lines.append("_registered_seq_std_types = set(net.std_types['sequence'].keys())")
        lines.append("_registered_mat_std_types = set(net.std_types['matrix'].keys())")
        for line_idx in _unique_indices(net.line):
            row = _first_row(net.line, line_idx)
            std_type = row.get('std_type', f'line_type_{line_idx}')
            model_type = row.get('model_type', 'sequence')
            from_bus = row['from_bus']
            to_bus = row['to_bus']
            from_bus_ref = bus_var_map.get(from_bus, f"bus_{from_bus}")
            to_bus_ref = bus_var_map.get(to_bus, f"bus_{to_bus}")
            length_km = row['length_km']
            name = row['name'] if 'name' in row and str(row['name']) != 'nan' else f"Line_{line_idx}"
            in_service = row.get('in_service', True)

            # Collect actual phases from all circuits of this line
            if isinstance(net.line.index, pd.MultiIndex):
                _line_mask = net.line.index.get_level_values(0) == line_idx
                _line_rows = net.line.loc[_line_mask]
            else:
                _line_rows = net.line.loc[[line_idx]]
            from_phases = sorted(int(v) for v in _line_rows['from_phase'].tolist())
            to_phases = sorted(int(v) for v in _line_rows['to_phase'].tolist())

            if model_type == 'matrix':
                mat_data = _get_matrix_std_type_from_table(net, std_type)
                if mat_data is not None:
                    # Trim to the line's actual nc and normalise the name suffix
                    nc_line = len(from_phases)
                    std_type, mat_data = _fit_matrix_std_type_to_nc(std_type, mat_data, nc_line)
                    lines.append(f"if {std_type!r} not in _registered_mat_std_types:")
                    lines.append(f"    net.std_types['matrix'][{std_type!r}] = {mat_data!r}")
                    lines.append(f"    _registered_mat_std_types.add({std_type!r})")
            else:
                std_data = _get_sequence_std_type_from_table(net, std_type)
                if std_data is None and hasattr(net, 'std_types') and isinstance(net.std_types, dict):
                    std_data = net.std_types.get('sequence', {}).get(std_type)

                if std_data is not None:
                    std_data = _build_sequence_std_type_data(
                        std_data.get('r_ohm_per_km', 0.0),
                        std_data.get('x_ohm_per_km', 0.0),
                        std_data.get('r0_ohm_per_km', 0.0),
                        std_data.get('x0_ohm_per_km', 0.0),
                        std_data.get('c_nf_per_km', 0.0),
                        std_data.get('c0_nf_per_km', 0.0),
                        std_data.get('max_i_ka', 1.0),
                    )
                    lines.append(f"if {std_type!r} not in _registered_seq_std_types:")
                    lines.append(f"    net.std_types['sequence'][{std_type!r}] = {std_data!r}")
                    lines.append("    if hasattr(net, 'sequence_std_type') and 'name' in net.sequence_std_type.columns and not (net.sequence_std_type['name'] == " + repr(std_type) + ").any():")
                    lines.append("        _st_idx = len(net.sequence_std_type)")
                    lines.append("        net.sequence_std_type.loc[_st_idx] = {'name': " + repr(std_type) + ", **net.std_types['sequence'][" + repr(std_type) + "]}")
                    lines.append(f"    _registered_seq_std_types.add({std_type!r})")

            lines.append(
                f"mc.create_line(net, std_type={std_type!r}, model_type={model_type!r}, "
                f"from_bus={from_bus_ref}, from_phase={from_phases!r}, "
                f"to_bus={to_bus_ref}, to_phase={to_phases!r}, "
                f"length_km={length_km}, name={name!r}, in_service={in_service})"
            )
        lines.append("")

    # Create transformers (trafo1ph)
    if hasattr(net, 'trafo1ph') and not net.trafo1ph.empty:
        lines.append("# Create transformers")
        for trafo_idx in _unique_indices(net.trafo1ph):
            row = _first_row(net.trafo1ph, trafo_idx)
            name = row['name'] if 'name' in row and str(row['name']) != 'nan' else f"Trafo_{trafo_idx}"
            sn_mva = row.get('sn_mva', 1.0)
            vk_percent = row.get('vk_percent', 6.0)
            vkr_percent = row.get('vkr_percent', 1.0)
            pfe_kw = row.get('pfe_kw', 0.0)
            i0_percent = row.get('i0_percent', 0.0)
            tap_side = row.get('tap_side', 'hv')
            tap_pos = row.get('tap_pos', 0)
            tap_neutral = row.get('tap_neutral', 0)
            tap_min = row.get('tap_min', 0)
            tap_max = row.get('tap_max', 0)
            tap_step_percent = row.get('tap_step_percent', 0.0)
            in_service = row.get('in_service', True)

            # Get bus and phase info from the multiindex
            trafo_rows = net.trafo1ph.loc[net.trafo1ph.index.get_level_values(0) == trafo_idx]
            buses = list(trafo_rows.index.get_level_values('bus').unique())
            vn_kv_vals = []
            for b in buses:
                bus_rows = net.bus.loc[net.bus.index.get_level_values(0) == b]
                if not bus_rows.empty:
                    vn_kv_vals.append(bus_rows.iloc[0]['vn_kv'])
                else:
                    vn_kv_vals.append(0.0)

            from_phases = list(trafo_rows['from_phase'].values)
            to_phases = list(trafo_rows['to_phase'].values)
            buses_tuple = tuple(buses)
            vn_kv_tuple = tuple(vn_kv_vals)

            lines.append(
                f"mc.create_transformer1ph(net, buses={buses_tuple}, "
                f"from_phase={from_phases}, to_phase={to_phases}, "
                f"vn_kv={vn_kv_tuple}, sn_mva={sn_mva}, "
                f"vk_percent={vk_percent}, vkr_percent={vkr_percent}, "
                f"pfe_kw={pfe_kw}, i0_percent={i0_percent}, "
                f"tap_side='{tap_side}', tap_pos={tap_pos}, tap_neutral={tap_neutral}, "
                f"tap_min={tap_min}, tap_max={tap_max}, tap_step_percent={tap_step_percent}, "
                f"name='{name}', in_service={in_service})"
            )
        lines.append("")

    # Create asymmetric loads
    if hasattr(net, 'asymmetric_load') and not net.asymmetric_load.empty:
        lines.append("# Create asymmetric loads")
        for load_idx in _unique_indices(net.asymmetric_load):
            row = _first_row(net.asymmetric_load, load_idx)
            bus = row['bus']
            bus_ref = bus_var_map.get(bus, f"bus_{bus}")
            p_mw = row['p_mw']
            q_mvar = row['q_mvar']
            name = row['name'] if 'name' in row and str(row['name']) != 'nan' else f"Load_{load_idx}"
            in_service = row.get('in_service', True)
            lines.append(
                f"mc.create_asymmetric_load(net, bus={bus_ref}, from_phase=range(1, 4), to_phase=0, "
                f"p_mw={p_mw}, q_mvar={q_mvar}, name='{name}', in_service={in_service})"
            )
        lines.append("")

    # Create asymmetric static generators
    if hasattr(net, 'asymmetric_sgen') and not net.asymmetric_sgen.empty:
        lines.append("# Create asymmetric static generators")
        for sgen_idx in _unique_indices(net.asymmetric_sgen):
            row = _first_row(net.asymmetric_sgen, sgen_idx)
            bus = row['bus']
            bus_ref = bus_var_map.get(bus, f"bus_{bus}")
            p_mw = row['p_mw']
            q_mvar = row['q_mvar']
            name = row['name'] if 'name' in row and str(row['name']) != 'nan' else f"SGen_{sgen_idx}"
            in_service = row.get('in_service', True)
            lines.append(
                f"mc.create_asymmetric_sgen(net, bus={bus_ref}, from_phase=range(1, 4), to_phase=0, "
                f"p_mw={p_mw}, q_mvar={q_mvar}, name='{name}', in_service={in_service})"
            )
        lines.append("")

    # Create asymmetric generators
    if hasattr(net, 'asymmetric_gen') and not net.asymmetric_gen.empty:
        lines.append("# Create asymmetric generators")
        for gen_idx in _unique_indices(net.asymmetric_gen):
            row = _first_row(net.asymmetric_gen, gen_idx)
            bus = row['bus']
            bus_ref = bus_var_map.get(bus, f"bus_{bus}")
            p_mw = row['p_mw']
            vm_pu = row.get('vm_pu', 1.0)
            name = row['name'] if 'name' in row and str(row['name']) != 'nan' else f"Gen_{gen_idx}"
            in_service = row.get('in_service', True)
            lines.append(
                f"mc.create_asymmetric_gen(net, bus={bus_ref}, from_phase=range(1, 4), to_phase=0, "
                f"p_mw={p_mw}, vm_pu={vm_pu}, name='{name}', in_service={in_service})"
            )
        lines.append("")

    # Create asymmetric shunts
    if hasattr(net, 'asymmetric_shunt') and not net.asymmetric_shunt.empty:
        lines.append("# Create asymmetric shunts")
        for shunt_idx in _unique_indices(net.asymmetric_shunt):
            row = _first_row(net.asymmetric_shunt, shunt_idx)
            bus = row['bus']
            bus_ref = bus_var_map.get(bus, f"bus_{bus}")
            q_mvar = row['q_mvar']
            p_mw = row['p_mw']
            name = row['name'] if 'name' in row and str(row['name']) != 'nan' else f"Shunt_{shunt_idx}"
            in_service = row.get('in_service', True)
            lines.append(
                f"mc.create_asymmetric_shunt(net, bus={bus_ref}, from_phase=range(1, 4), to_phase=0, "
                f"q_mvar={q_mvar}, p_mw={p_mw}, name='{name}', in_service={in_service})"
            )
        lines.append("")

    # Create switches
    if hasattr(net, 'switch') and not net.switch.empty:
        lines.append("# Create switches")
        for sw_idx in _unique_indices(net.switch):
            row = _first_row(net.switch, sw_idx)
            bus = row['bus']
            bus_ref = bus_var_map.get(bus, f"bus_{bus}")
            element = row['element']
            et = row.get('et', 'l')
            name = row['name'] if 'name' in row and str(row['name']) != 'nan' else f"Switch_{sw_idx}"
            closed = row.get('closed', True)
            switch_type = row.get('type', 'CB')
            r_ohm = row.get('r_ohm', 0.0)
            # For bus-to-bus switches, element is a bus index — resolve it to the variable name
            if et == 'b':
                element_ref = bus_var_map.get(element, f"bus_{element}")
            else:
                element_ref = repr(element)
            lines.append(
                f"mc.create_switch(net, bus={bus_ref}, phase=range(1, 4), element={element_ref}, "
                f"et='{et}', type='{switch_type}', closed={closed}, name='{name}', r_ohm={r_ohm})"
            )
        lines.append("")

    # Run power flow
    lines.append("# Run power flow")
    lines.append("run_pf(net)")
    lines.append("")

    # Add results printing
    lines.append("# Print results")
    lines.append("print('\\nBus Results:')")
    lines.append("print(net.res_bus)")
    lines.append("print('\\nLine Results:')")
    lines.append("print(net.res_line)")

    return '\n'.join(lines)


def create_busbars(in_data, net):
    """Create buses from input data using multiconductor API.

    Args:
        in_data: Input data dictionary.
        net: Multiconductor network object.

    Returns:
        Busbars: Dict mapping bus names to bus indices.
    """
    Busbars = {}

    # Initialize user_friendly_names if not already present
    if not hasattr(net, 'user_friendly_names'):
        net.user_friendly_names = {}

    for x in in_data:
        if "DC Bus" in in_data[x]['typ']:
            # DC buses not supported in multiconductor — skip with warning
            user_friendly_name = in_data[x].get('userFriendlyName', in_data[x].get('name', 'Unknown'))
            print(f"Note: Skipping DC Bus '{user_friendly_name}' — DC buses are not supported in multiconductor.")
            continue
        elif "Bus" in in_data[x]['typ']:
            bus_name = in_data[x]['name']
            user_friendly_name = in_data[x].get('userFriendlyName', bus_name)

            # Get in_service parameter (default to True)
            in_service = True
            if 'in_service' in in_data[x]:
                val = in_data[x]['in_service']
                if isinstance(val, bool):
                    in_service = val
                else:
                    in_service = str(val).lower() in ('true', '1', 'yes')

            vn_kv = float(in_data[x].get('vn_kv', 0.0))

            bus_idx = mc.create_bus(
                net,
                vn_kv=vn_kv,
                num_phases=4,
                grounded_phases=(0,),
                grounding_r_ohm=0,
                grounding_x_ohm=0,
                name=bus_name,
                in_service=in_service
            )

            Busbars[bus_name] = bus_idx
            net.user_friendly_names[bus_name] = user_friendly_name

    return Busbars


def apply_sgen_q_capability_curves(net, in_data, rpc_use_diagram_curves=False):
    """Build Q capability curve table for static generators from input data.

    Stores curve data in net.q_capability_curve_table and sets
    net._electrisim_enforce_q_lims = True when any curve is applied.
    """
    if in_data is None:
        return

    # Check if asymmetric_sgen table exists and has entries
    if not hasattr(net, 'asymmetric_sgen') or net.asymmetric_sgen.empty:
        return

    def _truthy(val):
        if val is None:
            return False
        if isinstance(val, bool):
            return val
        s = str(val).strip().lower()
        return s in ('true', '1', 'yes', 'on')

    rows = []
    sgen_curve_map = []  # (sgen_name, curve_id, curve_style)
    next_curve_id = 0

    for key, elem in in_data.items():
        if not isinstance(elem, dict):
            continue
        typ = elem.get('typ') or ''
        if not typ.startswith('Static Generator'):
            continue

        curve_requested = _truthy(elem.get('reactive_capability_curve'))
        if not curve_requested and rpc_use_diagram_curves:
            raw_try = elem.get('q_capability_curve_json') or elem.get('q_capability_curve_points')
            if raw_try is not None and (not isinstance(raw_try, str) or str(raw_try).strip()):
                curve_requested = True
        if not curve_requested:
            continue

        raw_json = elem.get('q_capability_curve_json') or elem.get('q_capability_curve_points')
        if raw_json is None or (isinstance(raw_json, str) and not raw_json.strip()):
            continue

        try:
            if isinstance(raw_json, str):
                points = json.loads(raw_json)
            else:
                points = raw_json
        except (json.JSONDecodeError, TypeError):
            print(f"Warning: Static Generator '{elem.get('name', key)}': invalid q_capability_curve_json, skipping.")
            continue

        if not isinstance(points, list) or len(points) < 2:
            print(f"Warning: Static Generator '{elem.get('name', key)}': Q capability curve needs at least 2 points, skipping.")
            continue

        style = elem.get('curve_style') or 'straightLineYValues'
        if style not in ('straightLineYValues', 'constantYValue'):
            style = 'straightLineYValues'

        sgen_name = elem.get('name', key)
        curve_id = next_curve_id
        next_curve_id += 1

        try:
            parsed_pts = []
            for pt in points:
                if not isinstance(pt, dict):
                    continue
                parsed_pts.append({
                    'id_q_capability_curve': curve_id,
                    'p_mw': float(pt['p_mw']),
                    'q_min_mvar': float(pt['q_min_mvar']),
                    'q_max_mvar': float(pt['q_max_mvar']),
                })
            if len(parsed_pts) < 2:
                print(f"Warning: Static Generator '{elem.get('name', key)}': fewer than 2 valid curve points, skipping.")
                next_curve_id -= 1
                continue
            parsed_pts.sort(key=lambda r: r['p_mw'])
            rows.extend(parsed_pts)
            sgen_curve_map.append((sgen_name, curve_id, style))
        except (KeyError, TypeError, ValueError) as ex:
            print(f"Warning: Static Generator '{elem.get('name', key)}': bad Q curve point data: {ex}")
            next_curve_id -= 1
            continue

    if not rows:
        return

    # Store curve table on the network
    net['q_capability_curve_table'] = pd.DataFrame(rows)

    # Store curve mapping for each sgen
    for sgen_name, curve_id, style in sgen_curve_map:
        # Find matching sgen in asymmetric_sgen by name
        if hasattr(net, 'asymmetric_sgen') and 'name' in net.asymmetric_sgen.columns:
            mask = net.asymmetric_sgen['name'] == sgen_name
            if mask.any():
                matching_indices = net.asymmetric_sgen.index[mask]
                for idx in matching_indices:
                    net.asymmetric_sgen.at[idx, 'id_q_capability_characteristic'] = curve_id
                    net.asymmetric_sgen.at[idx, 'curve_style'] = style

    net._electrisim_enforce_q_lims = True
    print(f"Applied {len(sgen_curve_map)} static generator Q capability curve(s); power flow will use enforce_q_lims=True.")


def _electrisim_enforce_q_lims_kw(net):
    """Keyword args for pp.runpp when static generator Q capability curves are present."""
    return {'enforce_q_lims': bool(getattr(net, '_electrisim_enforce_q_lims', False))}


def create_other_elements(in_data,net,x, Busbars):

    #tworzymy zmienne ktorych nazwa odpowiada modelowi z js - np.Hwap0ntfbV98zYtkLMVm-8

    # Helper function for safe type conversion (local version with different default)
    def safe_float_local(value, default=None):
        if value is None or value == 'None' or value == '':
            return default
        try:
            return float(value)
        except (ValueError, TypeError):
            return default

    # Maps for Switch element lookup: line/trafo name -> pandapower index
    LinesDict = {}
    TrafoDict = {}
    Trafo3wDict = {}

    def _map_et_to_pandapower(et):
        """Map frontend et values to pandapower single-letter codes."""
        if et is None or et == '':
            return 'l'
        et_lower = str(et).lower()
        if et_lower in ('l', 'line'):
            return 'l'
        if et_lower in ('t', 'trafo', 'transformer'):
            return 't'
        if et_lower in ('t3', 'trafo3w', 'trafo3winding'):
            return 't3'
        if et_lower == 'b':
            return 'b'
        return et_lower[0] if et_lower else 'l'

    for name,value in Busbars.items():
        globals()[name] = value    
       
    for x in in_data:
      
        if (in_data[x]['typ'].startswith("Line")):
            # Get bus references
            bus_from = in_data[x].get('busFrom')
            bus_to = in_data[x].get('busTo')
            
            from_bus_idx = Busbars.get(bus_from)
            to_bus_idx = Busbars.get(bus_to)
            
            element_name = in_data[x].get('userFriendlyName', in_data[x].get('name', 'Unknown'))
            
            # Validate bus references (Task 4.2)
            if from_bus_idx is None:
                raise ValueError(
                    f"CONNECTION ERROR: Line '{element_name}' is trying to connect from bus '{bus_from}', "
                    f"but this bus does not exist in your diagram.\n\n"
                    f"SOLUTION: Please ensure that:\n"
                    f"1. You have placed Bus/Busbar elements at both ends of the line\n"
                    f"2. The line is properly connected to these Bus elements\n"
                    f"3. Lines must connect two Bus elements (from_bus and to_bus)"
                )
            if to_bus_idx is None:
                raise ValueError(
                    f"CONNECTION ERROR: Line '{element_name}' is trying to connect to bus '{bus_to}', "
                    f"but this bus does not exist in your diagram.\n\n"
                    f"SOLUTION: Please ensure that:\n"
                    f"1. You have placed Bus/Busbar elements at both ends of the line\n"
                    f"2. The line is properly connected to these Bus elements\n"
                    f"3. Lines must connect two Bus elements (from_bus and to_bus)"
                )
            
            # Extract electrical parameters
            line_name = in_data[x]['name']
            r_ohm_per_km = safe_float(in_data[x].get('r_ohm_per_km', 0.122), 0.122)
            x_ohm_per_km = safe_float(in_data[x].get('x_ohm_per_km', 0.112), 0.112)
            c_nf_per_km = safe_float(in_data[x].get('c_nf_per_km', 304.0), 304.0)
            max_i_ka = safe_float(in_data[x].get('max_i_ka', 1.0), 1.0)
            length_km = safe_float(in_data[x].get('length_km', 1.0), 1.0)
            
            # Zero-sequence parameters with defaults
            r0_ohm_per_km = safe_float(in_data[x].get('r0_ohm_per_km'), 1.0)
            x0_ohm_per_km = safe_float(in_data[x].get('x0_ohm_per_km'), 1.0)
            c0_nf_per_km = safe_float(in_data[x].get('c0_nf_per_km'), 0.0)
            
            # in_service
            in_service = True
            if 'in_service' in in_data[x]:
                val = in_data[x]['in_service']
                if isinstance(val, bool):
                    in_service = val
                else:
                    in_service = str(val).lower() in ('true', '1', 'yes')
            
            # Resolve std_type (prefer provided non-empty name, otherwise deterministic fallback)
            input_std_type = in_data[x].get('std_type')
            if isinstance(input_std_type, str) and input_std_type.strip():
                std_type_name = input_std_type.strip()
            else:
                std_type_name = f"line_{line_name}"

            # Detect matrix vs sequence: check net.std_types['matrix'] first, then DataFrame
            matrix_std_data = _get_matrix_std_type_from_table(net, std_type_name)
            if matrix_std_data is not None:
                _ensure_matrix_std_type(net, std_type_name, matrix_std_data)
                line_model_type = 'matrix'
                # Derive nc from max_i_ka list length; fall back to 3 if missing
                _nc = len(matrix_std_data.get('max_i_ka', [1, 1, 1]))
                line_from_phase = range(1, _nc + 1)
                line_to_phase = range(1, _nc + 1)
            else:
                std_type_data = _build_sequence_std_type_data(
                    r_ohm_per_km,
                    x_ohm_per_km,
                    r0_ohm_per_km,
                    x0_ohm_per_km,
                    c_nf_per_km,
                    c0_nf_per_km,
                    max_i_ka,
                )
                existing_std_data = _get_sequence_std_type_from_table(net, std_type_name)
                if existing_std_data is not None:
                    std_type_data = existing_std_data
                _ensure_sequence_std_type(net, std_type_name, std_type_data)
                line_model_type = 'sequence'
                line_from_phase = range(1, 4)
                line_to_phase = range(1, 4)

            # Create line using multiconductor API
            line_idx = mc.create_line(
                net,
                std_type=std_type_name,
                model_type=line_model_type,
                from_bus=from_bus_idx,
                from_phase=line_from_phase,
                to_bus=to_bus_idx,
                to_phase=line_to_phase,
                length_km=length_km,
                name=line_name,
                in_service=in_service,
            )
            
            LinesDict[line_name] = line_idx
            
            # Store user-friendly name
            user_friendly_name = in_data[x].get('userFriendlyName', line_name)
            if not hasattr(net, 'user_friendly_names'):
                net.user_friendly_names = {}
            net.user_friendly_names[line_name] = user_friendly_name
        
        if (in_data[x]['typ'].startswith("External Grid") or in_data[x]['typ'].startswith("ExternalGrid")):
            bus_idx = Busbars.get(in_data[x]['bus'])
            element_name = in_data[x].get('userFriendlyName', in_data[x].get('name', 'Unknown'))
            
            # Validate bus reference
            if bus_idx is None:
                bus_name = in_data[x]['bus']
                if bus_name is None:
                    raise ValueError(
                        f"CONNECTION ERROR: External Grid '{element_name}' (ID: {in_data[x].get('id', 'Unknown')}) is NOT CONNECTED to any bus.\n\n"
                        f"SOLUTION: Please ensure that:\n"
                        f"1. You have placed a Bus/Busbar element in your diagram\n"
                        f"2. Draw a connection line from the External Grid to a Bus element\n"
                        f"3. Verify the connection line is properly attached at both ends\n\n"
                        f"IMPORTANT: Every electrical component must be connected to at least one Bus element."
                    )
                else:
                    raise ValueError(
                        f"CONNECTION ERROR: External Grid '{element_name}' is trying to connect to bus '{bus_name}', "
                        f"but this bus does not exist in your diagram.\n\n"
                        f"SOLUTION: Please ensure that:\n"
                        f"1. You have placed a Bus/Busbar element in your diagram\n"
                        f"2. The External Grid is connected to this Bus element with a connection line"
                    )
            
            # in_service
            in_service = True
            if 'in_service' in in_data[x]:
                val = in_data[x]['in_service']
                if isinstance(val, bool):
                    in_service = val
                else:
                    in_service = str(val).lower() in ('true', '1', 'yes')
            
            # vm_pu auto-correction (Task 5.2)
            ext_grid_vm_pu = safe_float(in_data[x].get('vm_pu', 1.0), 1.0)
            bus_vn_kv = net.bus.loc[net.bus.index.get_level_values(0) == bus_idx, 'vn_kv'].iloc[0]
            
            if ext_grid_vm_pu == 0:
                ext_grid_vm_pu = 1.0
                print(f"WARNING: External Grid '{element_name}' had vm_pu=0, auto-corrected to 1.0 p.u.")
            elif ext_grid_vm_pu > 1.5 and bus_vn_kv > 0:
                corrected_vm_pu = ext_grid_vm_pu / bus_vn_kv
                print(f"WARNING: External Grid '{element_name}' has vm_pu={ext_grid_vm_pu}, "
                      f"auto-correcting to {corrected_vm_pu:.4f} p.u.")
                if not hasattr(net, 'warnings'):
                    net.warnings = []
                net.warnings.append(
                    f"External Grid '{element_name}': vm_pu was {ext_grid_vm_pu}, "
                    f"auto-corrected to {corrected_vm_pu:.4f} p.u. (bus vn_kv={bus_vn_kv})"
                )
                ext_grid_vm_pu = corrected_vm_pu
            
            ext_grid_name = in_data[x]['name']
            va_degree = safe_float(in_data[x].get('va_degree', 0.0), 0.0)
            
            # Check if this is a direct ext_grid (has r_ohm/x_ohm) or sequence-based
            r_ohm = safe_float(in_data[x].get('r_ohm'), None)
            x_ohm = safe_float(in_data[x].get('x_ohm'), None)
            
            if r_ohm is not None and x_ohm is not None:
                # Direct impedance specification
                mc.create_ext_grid(
                    net,
                    bus=bus_idx,
                    from_phase=range(1, 4),
                    to_phase=0,
                    vm_pu=ext_grid_vm_pu,
                    va_degree=va_degree,
                    r_ohm=r_ohm,
                    x_ohm=x_ohm,
                    name=ext_grid_name,
                    in_service=in_service,
                )
            else:
                # Sequence-based specification (default)
                s_sc_max_mva = safe_float(in_data[x].get('s_sc_max_mva', 100.0), 100.0)
                rx_max = safe_float(in_data[x].get('rx_max', 0.1), 0.1)
                x0x_max = safe_float(in_data[x].get('x0x_max', 1.0), 1.0)
                r0x0_max = safe_float(in_data[x].get('r0x0_max', 0.1), 0.1)
                
                mc.create_ext_grid_sequence(
                    net,
                    bus=bus_idx,
                    from_phase=range(1, 4),
                    to_phase=0,
                    vm_pu=ext_grid_vm_pu,
                    va_degree=va_degree,
                    sn_mva=s_sc_max_mva,
                    rx=rx_max,
                    x0x=x0x_max,
                    r0x0=r0x0_max,
                    name=ext_grid_name,
                    in_service=in_service,
                )
            
            # Store user-friendly name
            user_friendly_name = in_data[x].get('userFriendlyName', ext_grid_name)
            if not hasattr(net, 'user_friendly_names'):
                net.user_friendly_names = {}
            net.user_friendly_names[ext_grid_name] = user_friendly_name
       
        if (in_data[x]['typ'].startswith("Generator")):
            bus_idx = Busbars.get(in_data[x]['bus'])
            element_name = in_data[x].get('userFriendlyName', in_data[x].get('name', 'Unknown'))
            
            if bus_idx is None:
                bus_name = in_data[x]['bus']
                if bus_name is None:
                    raise ValueError(
                        f"CONNECTION ERROR: Generator '{element_name}' (ID: {in_data[x].get('id', 'Unknown')}) is NOT CONNECTED to any bus."
                    )
                else:
                    raise ValueError(
                        f"CONNECTION ERROR: Generator '{element_name}' is trying to connect to bus '{bus_name}', "
                        f"but this bus does not exist in your diagram."
                    )
            
            in_service = True
            if 'in_service' in in_data[x]:
                val = in_data[x]['in_service']
                if isinstance(val, bool):
                    in_service = val
                else:
                    in_service = str(val).lower() in ('true', '1', 'yes')
            
            gen_name = in_data[x]['name']
            p_mw = safe_float(in_data[x].get('p_mw', 0.0), 0.0)
            sn_mva = safe_float(in_data[x].get('sn_mva', 0.0), 0.0)
            scaling = safe_float(in_data[x].get('scaling', 1.0), 1.0)
            
            # vm_pu auto-correction (same as ext_grid)
            gen_vm_pu = safe_float(in_data[x].get('vm_pu', 1.0), 1.0)
            bus_vn_kv = net.bus.loc[net.bus.index.get_level_values(0) == bus_idx, 'vn_kv'].iloc[0]
            
            if gen_vm_pu == 0:
                gen_vm_pu = 1.0
                print(f"WARNING: Generator '{element_name}' had vm_pu=0, auto-corrected to 1.0 p.u.")
            elif gen_vm_pu > 1.5 and bus_vn_kv > 0:
                corrected = gen_vm_pu / bus_vn_kv
                print(f"WARNING: Generator '{element_name}' has vm_pu={gen_vm_pu}, auto-correcting to {corrected:.4f} p.u.")
                if not hasattr(net, 'warnings'):
                    net.warnings = []
                net.warnings.append(f"Generator '{element_name}': vm_pu was {gen_vm_pu}, auto-corrected to {corrected:.4f} p.u.")
                gen_vm_pu = corrected
            elif gen_vm_pu > 0 and gen_vm_pu < 0.5:
                print(f"WARNING: Generator '{element_name}' has unusually low vm_pu={gen_vm_pu}.")
            
            mc.create_asymmetric_gen(
                net,
                bus=bus_idx,
                from_phase=range(1, 4),
                to_phase=0,
                p_mw=p_mw / 3,
                vm_pu=gen_vm_pu,
                sn_mva=sn_mva,
                scaling=scaling,
                in_service=in_service,
                name=gen_name,
            )
            
            user_friendly_name = in_data[x].get('userFriendlyName', gen_name)
            if not hasattr(net, 'user_friendly_names'):
                net.user_friendly_names = {}
            net.user_friendly_names[gen_name] = user_friendly_name
        
        if (in_data[x]['typ'].startswith("Static Generator")):
            bus_idx = Busbars.get(in_data[x]['bus'])
            element_name = in_data[x].get('userFriendlyName', in_data[x].get('name', 'Unknown'))
            
            if bus_idx is None:
                bus_name = in_data[x]['bus']
                if bus_name is None:
                    raise ValueError(
                        f"CONNECTION ERROR: Static Generator '{element_name}' (ID: {in_data[x].get('id', 'Unknown')}) is NOT CONNECTED to any bus."
                    )
                else:
                    raise ValueError(
                        f"CONNECTION ERROR: Static Generator '{element_name}' is trying to connect to bus '{bus_name}', "
                        f"but this bus does not exist in your diagram."
                    )
            
            in_service = True
            if 'in_service' in in_data[x]:
                val = in_data[x]['in_service']
                if isinstance(val, bool):
                    in_service = val
                else:
                    in_service = str(val).lower() in ('true', '1', 'yes')
            
            sgen_name = in_data[x]['name']
            p_mw = safe_float(in_data[x].get('p_mw', 0.0), 0.0)
            q_mvar = safe_float(in_data[x].get('q_mvar', 0.0), 0.0)
            sn_mva = safe_float(in_data[x].get('sn_mva', 0.0), 0.0)
            scaling = safe_float(in_data[x].get('scaling', 1.0), 1.0)
            sgen_type = in_data[x].get('type', '')
            
            slack = False
            if 'slack' in in_data[x]:
                slack_val = in_data[x]['slack']
                if isinstance(slack_val, bool):
                    slack = slack_val
                else:
                    slack = str(slack_val).lower() in ('true', '1', 'yes')
            
            mc.create_asymmetric_sgen(
                net,
                bus=bus_idx,
                from_phase=range(1, 4),
                to_phase=0,
                p_mw=p_mw / 3,
                q_mvar=q_mvar / 3,
                sn_mva=sn_mva,
                scaling=scaling,
                in_service=in_service,
                name=sgen_name,
            )
            
            user_friendly_name = in_data[x].get('userFriendlyName', sgen_name)
            if not hasattr(net, 'user_friendly_names'):
                net.user_friendly_names = {}
            net.user_friendly_names[sgen_name] = user_friendly_name
        
        if (in_data[x]['typ'].startswith("Asymmetric Static Generator")):
            bus_idx = Busbars.get(in_data[x]['bus'])
            if bus_idx is None:
                continue
            
            in_service = True
            if 'in_service' in in_data[x]:
                val = in_data[x]['in_service']
                if isinstance(val, bool):
                    in_service = val
                else:
                    in_service = str(val).lower() in ('true', '1', 'yes')
            
            asgen_name = in_data[x]['name']
            p_a = safe_float(in_data[x].get('p_a_mw', 0.0), 0.0)
            p_b = safe_float(in_data[x].get('p_b_mw', 0.0), 0.0)
            p_c = safe_float(in_data[x].get('p_c_mw', 0.0), 0.0)
            q_a = safe_float(in_data[x].get('q_a_mvar', 0.0), 0.0)
            q_b = safe_float(in_data[x].get('q_b_mvar', 0.0), 0.0)
            q_c = safe_float(in_data[x].get('q_c_mvar', 0.0), 0.0)
            
            mc.create_asymmetric_sgen(
                net,
                bus=bus_idx,
                from_phase=[1, 2, 3],
                to_phase=0,
                p_mw=[p_a, p_b, p_c],
                q_mvar=[q_a, q_b, q_c],
                in_service=in_service,
                name=asgen_name,
            )   
        #Zero sequence parameters** (Added through std_type For Three phase load flow) :
            #vk0_percent** - zero sequence relative short-circuit voltage
            #vkr0_percent** - real part of zero sequence relative short-circuit voltage
            #mag0_percent** - ratio between magnetizing and short circuit impedance (zero sequence)                                
            #mag0_rx**  - zero sequence magnetizing r/x  ratio
            #si0_hv_partial** - zero sequence short circuit impedance  distribution in hv side
            #vk0_percent=in_data[x]['vk0_percent'], vkr0_percent=in_data[x]['vkr0_percent'], mag0_percent=in_data[x]['mag0_percent'], si0_hv_partial=in_data[x]['si0_hv_partial'],
        if (in_data[x]['typ'].startswith("Transformer")):
            # Get values with default fallbacks
            vector_group_raw = in_data[x].get('vector_group', None)
            vector_group, phase_shift_from_group = parse_vector_group(vector_group_raw)

            # Get bus indices
            hv_bus_name = in_data[x]['hv_bus']
            lv_bus_name = in_data[x]['lv_bus']
            hv_bus_idx = Busbars.get(hv_bus_name)
            lv_bus_idx = Busbars.get(lv_bus_name)

            if hv_bus_idx is None or lv_bus_idx is None:
                continue

            trafo_name = in_data[x]['name']

            # Tap parameters (Task 6.3)
            tap_step_value = safe_float(in_data[x].get('tap_step_percent'), 0.0)
            tap_max_val = safe_int(in_data[x].get('tap_max', 0))
            tap_min_val = safe_int(in_data[x].get('tap_min', 0))
            if tap_step_value == 0.0 and tap_max_val != tap_min_val:
                tap_step_value = 1.5  # Default for distribution transformers

            tap_changer_type = in_data[x].get('tap_changer_type', 'Ratio')
            if tap_changer_type not in ('Ratio', 'Symmetrical', 'Ideal'):
                tap_changer_type = 'Ratio'

            tap_pos = float(safe_int(in_data[x].get('tap_pos', 0)))
            tap_neutral = float(safe_int(in_data[x].get('tap_neutral', 0)))
            tap_side = in_data[x].get('tap_side', 'hv')

            # in_service
            in_service = True
            if 'in_service' in in_data[x]:
                val = in_data[x]['in_service']
                if isinstance(val, bool):
                    in_service = val
                else:
                    in_service = str(val).lower() in ('true', '1', 'yes')

            sn_mva = safe_float(in_data[x].get('sn_mva', 1.0), 1.0)
            vn_hv_kv = safe_float(in_data[x].get('vn_hv_kv', 110.0), 110.0)
            vn_lv_kv = safe_float(in_data[x].get('vn_lv_kv', 10.0), 10.0)
            vk_percent = safe_float(in_data[x].get('vk_percent', 6.0), 6.0)
            vkr_percent = safe_float(in_data[x].get('vkr_percent', 1.0), 1.0)
            pfe_kw = safe_float(in_data[x].get('pfe_kw', 0.0), 0.0)
            i0_percent = safe_float(in_data[x].get('i0_percent', 0.0), 0.0)

            # Check if a matching std_type exists
            std_type_name = in_data[x].get('std_type', None)
            has_std_type = (std_type_name is not None
                          and std_type_name not in ('', 'None', 'null')
                          and hasattr(net, 'std_types')
                          and 'trafo' in net.std_types
                          and std_type_name in net.std_types['trafo'])

            if has_std_type:
                trafo_idx = mc.create_transformer_3ph(
                    net,
                    hv_bus=hv_bus_idx,
                    lv_bus=lv_bus_idx,
                    std_type=std_type_name,
                    tap_pos=tap_pos,
                    name=trafo_name,
                    in_service=in_service,
                )
            else:
                # Determine from_phase/to_phase using tras_conn based on vector group
                # Default: Dyn (Delta HV, Wye-neutral LV)
                vg = vector_group if vector_group else 'Dyn'

                # HV side connection type from first character
                hv_char = vg[0].upper() if vg else 'D'
                hv_conn = 'd' if hv_char == 'D' else 'y'
                hv_from, hv_to = tras_conn(hv_conn, 0)

                # LV side - find the lowercase part and extract group number
                lv_part = ''
                for i, c in enumerate(vg):
                    if c.islower():
                        lv_part = vg[i:]
                        break
                lv_char = lv_part[0].lower() if lv_part else 'y'
                lv_conn = 'd' if lv_char == 'd' else 'y'
                lv_from, lv_to = tras_conn(lv_conn, phase_shift_from_group)

                # Combine from_phase/to_phase for both windings
                from_phase = list(hv_from) + list(lv_from)
                to_phase = list(hv_to) + list(lv_to)

                trafo_idx = mc.create_transformer1ph(
                    net,
                    buses=(hv_bus_idx, lv_bus_idx),
                    from_phase=from_phase,
                    to_phase=to_phase,
                    vn_kv=(vn_hv_kv, vn_lv_kv),
                    sn_mva=sn_mva,
                    vk_percent=vk_percent,
                    vkr_percent=vkr_percent,
                    pfe_kw=pfe_kw,
                    i0_percent=i0_percent,
                    tap_side=tap_side,
                    tap_neutral=tap_neutral,
                    tap_min=float(tap_min_val),
                    tap_max=float(tap_max_val),
                    tap_step_percent=tap_step_value,
                    tap_pos=tap_pos,
                    name=trafo_name,
                    in_service=in_service,
                )

            TrafoDict[trafo_name] = trafo_idx

            # Store user-friendly name
            user_friendly_name = in_data[x].get('userFriendlyName', trafo_name)
            if not hasattr(net, 'user_friendly_names'):
                net.user_friendly_names = {}
            net.user_friendly_names[trafo_name] = user_friendly_name

            # Task 6.4: Discrete tap control storage
            discrete_tap = in_data[x].get('discrete_tap_control')
            if discrete_tap in (True, 'true', 'True', '1'):
                vm_lo = safe_float(in_data[x].get('vm_lower_pu', 0.99), 0.99)
                vm_hi = safe_float(in_data[x].get('vm_upper_pu', 1.01), 1.01)
                control_side = in_data[x].get('control_side', 'lv')
                if not hasattr(net, 'trafo_discrete_tap_controllers'):
                    net.trafo_discrete_tap_controllers = []
                net.trafo_discrete_tap_controllers.append((trafo_idx, control_side, vm_lo, vm_hi))
       
        if (in_data[x]['typ'].startswith("Three Winding Transformer")):
            vector_group_raw = in_data[x].get('vector_group', None)
            vector_group, phase_shift_from_group = parse_vector_group(vector_group_raw)

            hv_bus_idx = Busbars.get(in_data[x]['hv_bus'])
            mv_bus_idx = Busbars.get(in_data[x]['mv_bus'])
            lv_bus_idx = Busbars.get(in_data[x]['lv_bus'])

            if hv_bus_idx is None or mv_bus_idx is None or lv_bus_idx is None:
                continue

            trafo3w_name = in_data[x]['name']
            tap_pos = float(safe_int(in_data[x].get('tap_pos', 0)))

            in_service = True
            if 'in_service' in in_data[x]:
                val = in_data[x]['in_service']
                if isinstance(val, bool):
                    in_service = val
                else:
                    in_service = str(val).lower() in ('true', '1', 'yes')

            # Check for std_type
            std_type_name = in_data[x].get('std_type', None)
            has_std_type = (std_type_name is not None
                          and std_type_name not in ('', 'None', 'null')
                          and hasattr(net, 'std_types')
                          and 'trafo3w' in net.std_types
                          and std_type_name in net.std_types['trafo3w'])

            if has_std_type:
                trafo3w_idx = mc.create_transformer3w(
                    net,
                    hv_bus=hv_bus_idx,
                    mv_bus=mv_bus_idx,
                    lv_bus=lv_bus_idx,
                    std_type=std_type_name,
                    tap_pos=tap_pos,
                    name=trafo3w_name,
                    in_service=in_service,
                )
            else:
                # Use create_transformer1ph with 3-bus multiindex
                sn_mva = safe_float(in_data[x].get('sn_hv_mva', 1.0), 1.0)
                vn_hv = safe_float(in_data[x].get('vn_hv_kv', 110.0), 110.0)
                vn_mv = safe_float(in_data[x].get('vn_mv_kv', 33.0), 33.0)
                vn_lv = safe_float(in_data[x].get('vn_lv_kv', 10.0), 10.0)
                vk_percent = safe_float(in_data[x].get('vk_hv_percent', 6.0), 6.0)
                vkr_percent = safe_float(in_data[x].get('vkr_hv_percent', 1.0), 1.0)
                pfe_kw = safe_float(in_data[x].get('pfe_kw', 0.0), 0.0)
                i0_percent = safe_float(in_data[x].get('i0_percent', 0.0), 0.0)

                # Default wye connection for all windings
                from_phase = [1, 2, 3] * 3  # HV, MV, LV
                to_phase = [0, 0, 0] * 3    # All to neutral

                trafo3w_idx = mc.create_transformer1ph(
                    net,
                    buses=(hv_bus_idx, mv_bus_idx, lv_bus_idx),
                    from_phase=from_phase,
                    to_phase=to_phase,
                    vn_kv=(vn_hv, vn_mv, vn_lv),
                    sn_mva=sn_mva,
                    vk_percent=vk_percent,
                    vkr_percent=vkr_percent,
                    pfe_kw=pfe_kw,
                    i0_percent=i0_percent,
                    tap_pos=tap_pos,
                    name=trafo3w_name,
                    in_service=in_service,
                )

            Trafo3wDict[trafo3w_name] = trafo3w_idx

            # Store user-friendly name
            user_friendly_name = in_data[x].get('userFriendlyName', trafo3w_name)
            if not hasattr(net, 'user_friendly_names'):
                net.user_friendly_names = {}
            net.user_friendly_names[trafo3w_name] = user_friendly_name
        
        if (in_data[x]['typ'].startswith("Shunt Reactor")):
            bus_idx = Busbars.get(in_data[x]['bus'])
            if bus_idx is None:
                continue
            in_service = True
            if 'in_service' in in_data[x]:
                val = in_data[x]['in_service']
                if isinstance(val, bool):
                    in_service = val
                else:
                    in_service = str(val).lower() in ('true', '1', 'yes')
            
            mc.create_asymmetric_shunt(
                net,
                bus=bus_idx,
                from_phase=range(1, 4),
                to_phase=0,
                q_mvar=safe_float(in_data[x].get('q_mvar', 0.0), 0.0),
                p_mw=safe_float(in_data[x].get('p_mw', 0.0), 0.0),
                vn_kv=safe_float(in_data[x].get('vn_kv', 0.0), 0.0),
                name=in_data[x]['name'],
                in_service=in_service,
            )
        
        if (in_data[x]['typ'].startswith("Capacitor")):
            bus_idx = Busbars.get(in_data[x]['bus'])
            if bus_idx is None:
                continue
            in_service = True
            if 'in_service' in in_data[x]:
                val = in_data[x]['in_service']
                if isinstance(val, bool):
                    in_service = val
                else:
                    in_service = str(val).lower() in ('true', '1', 'yes')
            
            q_mvar = safe_float(in_data[x].get('q_mvar', 0.0), 0.0)
            loss_factor = safe_float(in_data[x].get('loss_factor', 0.0), 0.0)
            vn_kv = safe_float(in_data[x].get('vn_kv', 0.0), 0.0)
            control_mode = in_data[x].get('control_mode', None)
            closed = in_data[x].get('closed', True)
            if isinstance(closed, str):
                closed = closed.lower() in ('true', '1', 'yes')
            v_threshold_on = safe_float(in_data[x].get('v_threshold_on'), None)
            v_threshold_off = safe_float(in_data[x].get('v_threshold_off'), None)
            
            shunt_kwargs = dict(
                bus=bus_idx,
                from_phase=range(1, 4),
                to_phase=0,
                q_mvar=q_mvar,
                p_mw=loss_factor * abs(q_mvar),
                vn_kv=vn_kv,
                name=in_data[x]['name'],
                in_service=in_service,
            )
            if control_mode is not None:
                shunt_kwargs['control_mode'] = control_mode
            if closed is not None:
                shunt_kwargs['closed'] = closed
            if v_threshold_on is not None:
                shunt_kwargs['v_threshold_on'] = v_threshold_on
            if v_threshold_off is not None:
                shunt_kwargs['v_threshold_off'] = v_threshold_off
            
            mc.create_asymmetric_shunt(net, **shunt_kwargs)
        
        if (in_data[x]['typ'].startswith("Load")):
            bus_idx = Busbars.get(in_data[x]['bus'])
            element_name = in_data[x].get('userFriendlyName', in_data[x].get('name', 'Unknown'))
            
            if bus_idx is None:
                bus_name = in_data[x]['bus']
                if bus_name is None:
                    raise ValueError(
                        f"CONNECTION ERROR: Load '{element_name}' (ID: {in_data[x].get('id', 'Unknown')}) is NOT CONNECTED to any bus.\n\n"
                        f"SOLUTION: Draw a connection from the Load to a Bus element."
                    )
                else:
                    raise ValueError(
                        f"CONNECTION ERROR: Load '{element_name}' is trying to connect to bus '{bus_name}', "
                        f"but this bus does not exist in your diagram."
                    )
            
            in_service = True
            if 'in_service' in in_data[x]:
                val = in_data[x]['in_service']
                if isinstance(val, bool):
                    in_service = val
                else:
                    in_service = str(val).lower() in ('true', '1', 'yes')
            
            load_name = in_data[x]['name']
            p_mw = safe_float(in_data[x].get('p_mw', 0.0), 0.0)
            q_mvar = safe_float(in_data[x].get('q_mvar', 0.0), 0.0)
            const_z_percent = safe_float(in_data[x].get('const_z_percent', 0.0), 0.0)
            const_i_percent = safe_float(in_data[x].get('const_i_percent', 0.0), 0.0)
            sn_mva = safe_float(in_data[x].get('sn_mva', 0.0), 0.0)
            scaling = safe_float(in_data[x].get('scaling', 1.0), 1.0)
            load_type = in_data[x].get('type', 'wye')
            
            # Balanced load: split equally across 3 phases
            mc.create_asymmetric_load(
                net,
                bus=bus_idx,
                from_phase=range(1, 4),
                to_phase=0,
                p_mw=p_mw / 3,
                q_mvar=q_mvar / 3,
                const_z_percent_p=const_z_percent,
                const_i_percent_p=const_i_percent,
                sn_mva=sn_mva,
                scaling=scaling,
                in_service=in_service,
                name=load_name,
            )
            
            # Store user-friendly name
            user_friendly_name = in_data[x].get('userFriendlyName', load_name)
            if not hasattr(net, 'user_friendly_names'):
                net.user_friendly_names = {}
            net.user_friendly_names[load_name] = user_friendly_name
      
        if (in_data[x]['typ'].startswith("Asymmetric Load")):
            bus_idx = Busbars.get(in_data[x]['bus'])
            if bus_idx is None:
                continue
            
            in_service = True
            if 'in_service' in in_data[x]:
                val = in_data[x]['in_service']
                if isinstance(val, bool):
                    in_service = val
                else:
                    in_service = str(val).lower() in ('true', '1', 'yes')
            
            aload_name = in_data[x]['name']
            p_a = safe_float(in_data[x].get('p_a_mw', 0.0), 0.0)
            p_b = safe_float(in_data[x].get('p_b_mw', 0.0), 0.0)
            p_c = safe_float(in_data[x].get('p_c_mw', 0.0), 0.0)
            q_a = safe_float(in_data[x].get('q_a_mvar', 0.0), 0.0)
            q_b = safe_float(in_data[x].get('q_b_mvar', 0.0), 0.0)
            q_c = safe_float(in_data[x].get('q_c_mvar', 0.0), 0.0)
            
            # Per-phase values as arrays for from_phase=[1,2,3], to_phase=0 (wye)
            mc.create_asymmetric_load(
                net,
                bus=bus_idx,
                from_phase=[1, 2, 3],
                to_phase=0,
                p_mw=[p_a, p_b, p_c],
                q_mvar=[q_a, q_b, q_c],
                in_service=in_service,
                name=aload_name,
            )         
   
        if (in_data[x]['typ'].startswith("Impedance")):
            from_bus_idx = Busbars.get(in_data[x].get('busFrom'))
            to_bus_idx = Busbars.get(in_data[x].get('busTo'))
            if from_bus_idx is None or to_bus_idx is None:
                continue
            in_service = True
            if 'in_service' in in_data[x]:
                val = in_data[x]['in_service']
                if isinstance(val, bool):
                    in_service = val
                else:
                    in_service = str(val).lower() in ('true', '1', 'yes')
            
            imp_name = in_data[x].get('name', 'Impedance')
            rft_pu = safe_float(in_data[x].get('rft_pu', 0.0), 0.0)
            xft_pu = safe_float(in_data[x].get('xft_pu', 0.0), 0.0)
            sn_mva = safe_float(in_data[x].get('sn_mva', 1.0), 1.0)
            
            # Convert pu impedance to ohm/km for a 1km line
            bus_vn_kv = net.bus.loc[net.bus.index.get_level_values(0) == from_bus_idx, 'vn_kv'].iloc[0]
            z_base = (bus_vn_kv ** 2) / sn_mva if sn_mva > 0 else 1.0
            r_ohm_per_km = rft_pu * z_base
            x_ohm_per_km = xft_pu * z_base
            
            std_type_name = f"impedance_{imp_name}"
            std_type_data = _build_sequence_std_type_data(
                r_ohm_per_km,
                x_ohm_per_km,
                r_ohm_per_km,
                x_ohm_per_km,
                0.0,
                0.0,
                10.0,
            )
            _ensure_sequence_std_type(net, std_type_name, std_type_data)
            
            mc.create_line(
                net, std_type=std_type_name, model_type='sequence',
                from_bus=from_bus_idx, from_phase=range(1, 4),
                to_bus=to_bus_idx, to_phase=range(1, 4),
                length_km=1.0, name=imp_name, in_service=in_service,
            )
         
        if (in_data[x]['typ'].startswith("Extended Ward")):
            bus_idx = Busbars.get(in_data[x]['bus'])
            if bus_idx is None:
                continue
            in_service = True
            if 'in_service' in in_data[x]:
                val = in_data[x]['in_service']
                if isinstance(val, bool):
                    in_service = val
                else:
                    in_service = str(val).lower() in ('true', '1', 'yes')
            
            ps_mw = safe_float(in_data[x].get('ps_mw', 0.0), 0.0)
            qs_mvar = safe_float(in_data[x].get('qs_mvar', 0.0), 0.0)
            pz_mw = safe_float(in_data[x].get('pz_mw', 0.0), 0.0)
            qz_mvar = safe_float(in_data[x].get('qz_mvar', 0.0), 0.0)
            
            # Constant power component as asymmetric load
            if ps_mw != 0 or qs_mvar != 0:
                mc.create_asymmetric_load(
                    net, bus=bus_idx, from_phase=range(1, 4), to_phase=0,
                    p_mw=ps_mw / 3, q_mvar=qs_mvar / 3,
                    in_service=in_service, name=in_data[x].get('name', '') + '_S',
                )
            
            # Constant impedance component as asymmetric shunt
            if pz_mw != 0 or qz_mvar != 0:
                bus_vn_kv = net.bus.loc[net.bus.index.get_level_values(0) == bus_idx, 'vn_kv'].iloc[0]
                mc.create_asymmetric_shunt(
                    net, bus=bus_idx, from_phase=range(1, 4), to_phase=0,
                    q_mvar=qz_mvar, p_mw=pz_mw, vn_kv=bus_vn_kv,
                    in_service=in_service, name=in_data[x].get('name', '') + '_Z',
                )
        
        elif (in_data[x]['typ'].startswith("Ward")):
            bus_idx = Busbars.get(in_data[x]['bus'])
            if bus_idx is None:
                continue
            in_service = True
            if 'in_service' in in_data[x]:
                val = in_data[x]['in_service']
                if isinstance(val, bool):
                    in_service = val
                else:
                    in_service = str(val).lower() in ('true', '1', 'yes')
            
            ps_mw = safe_float(in_data[x].get('ps_mw', 0.0), 0.0)
            qs_mvar = safe_float(in_data[x].get('qs_mvar', 0.0), 0.0)
            pz_mw = safe_float(in_data[x].get('pz_mw', 0.0), 0.0)
            qz_mvar = safe_float(in_data[x].get('qz_mvar', 0.0), 0.0)
            
            if ps_mw != 0 or qs_mvar != 0:
                mc.create_asymmetric_load(
                    net, bus=bus_idx, from_phase=range(1, 4), to_phase=0,
                    p_mw=ps_mw / 3, q_mvar=qs_mvar / 3,
                    in_service=in_service, name=in_data[x].get('name', '') + '_S',
                )
            
            if pz_mw != 0 or qz_mvar != 0:
                bus_vn_kv = net.bus.loc[net.bus.index.get_level_values(0) == bus_idx, 'vn_kv'].iloc[0]
                mc.create_asymmetric_shunt(
                    net, bus=bus_idx, from_phase=range(1, 4), to_phase=0,
                    q_mvar=qz_mvar, p_mw=pz_mw, vn_kv=bus_vn_kv,
                    in_service=in_service, name=in_data[x].get('name', '') + '_Z',
                )
   
        if (in_data[x]['typ'].startswith("Motor")):
            bus_idx = Busbars.get(in_data[x]['bus'])
            if bus_idx is None:
                continue
            in_service = True
            if 'in_service' in in_data[x]:
                val = in_data[x]['in_service']
                if isinstance(val, bool):
                    in_service = val
                else:
                    in_service = str(val).lower() in ('true', '1', 'yes')
            
            # Convert mechanical power to electrical
            pn_mech_mw = safe_float(in_data[x].get('pn_mech_mw', 0.0), 0.0)
            cos_phi = safe_float(in_data[x].get('cos_phi', 0.85), 0.85)
            efficiency = safe_float(in_data[x].get('efficiency_n_percent', 90.0), 90.0) / 100.0
            
            p_electrical = pn_mech_mw / efficiency if efficiency > 0 else pn_mech_mw
            q_electrical = p_electrical * math.sqrt(1 - cos_phi**2) / cos_phi if cos_phi > 0 else 0.0
            
            mc.create_asymmetric_load(
                net,
                bus=bus_idx,
                from_phase=range(1, 4),
                to_phase=0,
                p_mw=p_electrical / 3,
                q_mvar=q_electrical / 3,
                in_service=in_service,
                name=in_data[x].get('name', ''),
            )
   
        
        if (in_data[x]['typ'].startswith("SVC")):
            bus_idx = Busbars.get(in_data[x]['bus'])
            if bus_idx is None:
                continue
            in_service = True
            if 'in_service' in in_data[x]:
                val = in_data[x]['in_service']
                if isinstance(val, bool):
                    in_service = val
                else:
                    in_service = str(val).lower() in ('true', '1', 'yes')
            
            # Model SVC as asymmetric shunt
            bus_vn_kv = net.bus.loc[net.bus.index.get_level_values(0) == bus_idx, 'vn_kv'].iloc[0]
            
            mc.create_asymmetric_shunt(
                net, bus=bus_idx, from_phase=range(1, 4), to_phase=0,
                q_mvar=0.0, p_mw=0.0, vn_kv=bus_vn_kv,
                in_service=in_service, name=in_data[x].get('name', ''),
            )
         
        if (in_data[x]['typ'].startswith("TCSC")):
            from_bus_idx = Busbars.get(in_data[x].get('busFrom'))
            to_bus_idx = Busbars.get(in_data[x].get('busTo'))
            if from_bus_idx is None or to_bus_idx is None:
                continue
            in_service = True
            if 'in_service' in in_data[x]:
                val = in_data[x]['in_service']
                if isinstance(val, bool):
                    in_service = val
                else:
                    in_service = str(val).lower() in ('true', '1', 'yes')
            
            # Model TCSC as equivalent line with custom std_type
            tcsc_name = in_data[x].get('name', 'TCSC')
            std_type_name = f"tcsc_{tcsc_name}"
            x_l_ohm = safe_float(in_data[x].get('x_l_ohm', 0.01), 0.01)

            std_type_data = _build_sequence_std_type_data(
                0.001,
                x_l_ohm,
                0.001,
                x_l_ohm,
                0.0,
                0.0,
                10.0,
            )
            _ensure_sequence_std_type(net, std_type_name, std_type_data)
            
            mc.create_line(
                net, std_type=std_type_name, model_type='sequence',
                from_bus=from_bus_idx, from_phase=range(1, 4),
                to_bus=to_bus_idx, to_phase=range(1, 4),
                length_km=1.0, name=tcsc_name, in_service=in_service,
            )
                   
        if (in_data[x]['typ'].startswith("SSC")):
            bus_idx = Busbars.get(in_data[x]['bus'])
            if bus_idx is None:
                continue
            in_service = True
            if 'in_service' in in_data[x]:
                val = in_data[x]['in_service']
                if isinstance(val, bool):
                    in_service = val
                else:
                    in_service = str(val).lower() in ('true', '1', 'yes')
            
            bus_vn_kv = net.bus.loc[net.bus.index.get_level_values(0) == bus_idx, 'vn_kv'].iloc[0]
            
            mc.create_asymmetric_shunt(
                net, bus=bus_idx, from_phase=range(1, 4), to_phase=0,
                q_mvar=0.0, p_mw=0.0, vn_kv=bus_vn_kv,
                in_service=in_service, name=in_data[x].get('name', ''),
            )
        

        if (in_data[x]['typ'].startswith("Storage")):
            bus_idx = Busbars.get(in_data[x]['bus'])
            if bus_idx is None:
                continue
            in_service = True
            if 'in_service' in in_data[x]:
                val = in_data[x]['in_service']
                if isinstance(val, bool):
                    in_service = val
                else:
                    in_service = str(val).lower() in ('true', '1', 'yes')
            
            p_mw = safe_float(in_data[x].get('p_mw', 0.0), 0.0)
            q_mvar = safe_float(in_data[x].get('q_mvar', 0.0), 0.0)
            storage_name = in_data[x].get('name', '')
            
            # Model storage as asymmetric sgen with negative p_mw for charging
            mc.create_asymmetric_sgen(
                net,
                bus=bus_idx,
                from_phase=range(1, 4),
                to_phase=0,
                p_mw=-p_mw / 3,
                q_mvar=q_mvar / 3,
                in_service=in_service,
                name=storage_name,
            )
            
            # Store user-friendly name
            user_friendly_name = in_data[x].get('userFriendlyName', storage_name)
            if not hasattr(net, 'user_friendly_names'):
                net.user_friendly_names = {}
            net.user_friendly_names[storage_name] = user_friendly_name
   
        if (in_data[x]['typ'].startswith("Load DC")):
            element_name = in_data[x].get('userFriendlyName', in_data[x].get('name', 'Unknown'))
            print(f"Note: Skipping {in_data[x]['typ']} '{element_name}' — DC elements not supported in multiconductor.")
            continue
        
        if (in_data[x]['typ'].startswith("Source DC")):
            element_name = in_data[x].get('userFriendlyName', in_data[x].get('name', 'Unknown'))
            print(f"Note: Skipping {in_data[x]['typ']} '{element_name}' — DC elements not supported in multiconductor.")
            continue
        
        if (in_data[x]['typ'].startswith("Switch")):
            bus_idx = Busbars.get(in_data[x].get('bus'))
            if bus_idx is None:
                continue
            
            element_name_ref = in_data[x].get('element')
            et = in_data[x].get('et', 'l')
            # Map et to single-letter codes
            et_lower = str(et).lower() if et else 'l'
            if et_lower in ('l', 'line'):
                et_code = 'l'
                element_idx = LinesDict.get(element_name_ref)
            elif et_lower in ('t', 'trafo', 'transformer'):
                et_code = 't'
                element_idx = TrafoDict.get(element_name_ref)
            elif et_lower in ('t3', 'trafo3w'):
                et_code = 't'
                element_idx = Trafo3wDict.get(element_name_ref)
            elif et_lower == 'b':
                et_code = 'b'
                element_idx = Busbars.get(element_name_ref)
            else:
                et_code = 'l'
                element_idx = LinesDict.get(element_name_ref)
            
            if element_idx is None:
                continue
            
            closed = in_data[x].get('closed', True)
            if isinstance(closed, str):
                closed = closed.lower() in ('true', '1', 'yes')
            
            switch_type = in_data[x].get('type', 'CB')
            r_ohm = safe_float(in_data[x].get('r_ohm', 0.0), 0.0)
            
            mc.create_switch(
                net,
                bus=bus_idx,
                phase=range(1, 4),
                element=element_idx,
                et=et_code,
                type=switch_type,
                closed=closed,
                name=in_data[x].get('name', ''),
                r_ohm=r_ohm,
            )
        
        if (in_data[x]['typ'].startswith("VSC") or in_data[x]['typ'].startswith("B2B VSC")):
            element_name = in_data[x].get('userFriendlyName', in_data[x].get('name', 'Unknown'))
            print(f"Note: Skipping {in_data[x]['typ']} '{element_name}' — DC elements not supported in multiconductor.")
            continue
        
        if (in_data[x]['typ'].startswith("DC Line")):
            element_name = in_data[x].get('userFriendlyName', in_data[x].get('name', 'Unknown'))
            print(f"Note: Skipping {in_data[x]['typ']} '{element_name}' — DC elements not supported in multiconductor.")
            continue

    apply_sgen_q_capability_curves(net, in_data)


def powerflow(net, algorithm, calculate_voltage_angles, init, export_python=False, in_data=None, Busbars=None, run_control=False):
    """Run multiconductor power flow and return JSON results."""
    from multiconductor.pycci.cci_powerflow import run_pf, LoadflowNotConverged
    from multiconductor.control.load_tap_changer_control import add_load_tap_changer_control

    # Initialize tap_control_results before try block so it's accessible in else block
    tap_control_results = []

    # Redirect stdout/stderr to a safe UTF-8 buffer during power flow
    # to prevent UnicodeEncodeError on Windows (cp1252 can't handle emoji/Unicode
    # characters that the solver or our code may print)
    import io as _io
    _orig_stdout = sys.stdout
    _orig_stderr = sys.stderr
    _safe_buf = _io.StringIO()
    sys.stdout = _safe_buf
    sys.stderr = _safe_buf

    try:
        # Check for isolated buses: verify ext_grid or ext_grid_sequence exists
        has_ext_grid = (hasattr(net, 'ext_grid') and not net.ext_grid.empty)
        has_ext_grid_seq = (hasattr(net, 'ext_grid_sequence') and not net.ext_grid_sequence.empty)
        if not has_ext_grid and not has_ext_grid_seq:
            raise ValueError("No external grid found. At least one External Grid element is required for power flow simulation.")

        # Check bus connectivity: all buses with loads/sgens should be reachable
        # Simple check: ensure all buses referenced by elements exist in net.bus
        bus_indices = set(net.bus.index.get_level_values(0).unique())
        for tname in ['asymmetric_load', 'asymmetric_sgen']:
            tbl = getattr(net, tname, None)
            if tbl is not None and not tbl.empty:
                elem_buses = set(tbl['bus'].unique())
                missing = elem_buses - bus_indices
                if missing:
                    raise ValueError(f"Isolated buses found: {missing}. Check your network connectivity.")

        # Add LoadTapChangerControl for transformers when "Include controllers" is enabled
        if run_control and getattr(net, 'trafo_discrete_tap_controllers', None):
            print(f"Creating LoadTapChangerControl for {len(net.trafo_discrete_tap_controllers)} transformers")
            for (trafo_idx, control_side, vm_lower_pu, vm_upper_pu) in net.trafo_discrete_tap_controllers:
                try:
                    add_load_tap_changer_control(
                        net,
                        trafo_top_level_index=trafo_idx,
                        mode='gang',
                        vm_lower_pu=vm_lower_pu,
                        vm_upper_pu=vm_upper_pu,
                        detect_oscillation=True,
                    )
                    print(f"  Controller created for trafo {trafo_idx}, side={control_side}, limits=[{vm_lower_pu}, {vm_upper_pu}]")
                except Exception as ctrl_err:
                    print(f"  Failed to create controller for trafo {trafo_idx}: {ctrl_err}")

        # Run multiconductor power flow
        run_pf(net, run_control=run_control)
                
        # Build tap_control_results from multiconductor trafo1ph table
        if run_control and not net.trafo1ph.empty and getattr(net, 'trafo_discrete_tap_controllers', None):
            controlled_trafo_indices = set(ctrl_data[0] for ctrl_data in net.trafo_discrete_tap_controllers)
            trafo_top_indices = net.trafo1ph.index.get_level_values(0).unique()

            for tidx in trafo_top_indices:
                if tidx not in controlled_trafo_indices:
                    continue
                trafo_data = net.trafo1ph.loc[tidx]
                buses_in_trafo = trafo_data.index.get_level_values('bus').unique()
                hv_bus_idx = buses_in_trafo[0]
                lv_bus_idx = buses_in_trafo[1] if len(buses_in_trafo) > 1 else hv_bus_idx

                # Read tap parameters from first circuit of lv side
                first_row = trafo_data.iloc[0]
                name = first_row.get('name', f'trafo_{tidx}')
                tap_pos = float(first_row.get('tap_pos', 0))
                tap_min = float(first_row.get('tap_min', 0))
                tap_max = float(first_row.get('tap_max', 0))
                tap_step = float(first_row.get('tap_step_percent', 0))

                # Get bus voltages from res_bus (multiindex: phase 1 as representative)
                hv_vm_pu = float(net.res_bus.loc[(hv_bus_idx, 1), 'vm_pu']) if (hv_bus_idx, 1) in net.res_bus.index else 1.0
                lv_vm_pu = float(net.res_bus.loc[(lv_bus_idx, 1), 'vm_pu']) if (lv_bus_idx, 1) in net.res_bus.index else 1.0

                user_friendly_name = net.user_friendly_names.get(name, name) if hasattr(net, 'user_friendly_names') else name

                ctrl_data = next((c for c in net.trafo_discrete_tap_controllers if c[0] == tidx), None)
                if ctrl_data:
                    ctrl_side, vm_lower, vm_upper = ctrl_data[1], ctrl_data[2], ctrl_data[3]
                    controlled_vm = lv_vm_pu if ctrl_side == 'lv' else hv_vm_pu
                    in_limits = vm_lower <= controlled_vm <= vm_upper
                    at_limit_type = None
                    if tap_pos == tap_max:
                        at_limit_type = "max"
                    elif tap_pos == tap_min:
                        at_limit_type = "min"
                    taps_needed = None
                    if not in_limits and (tap_pos == tap_max or tap_pos == tap_min) and tap_step > 0:
                        voltage_gap = abs(controlled_vm - vm_upper) if controlled_vm > vm_upper else abs(vm_lower - controlled_vm)
                        taps_needed = int(voltage_gap / (tap_step / 100) / max(controlled_vm, 0.01)) + 1

                    tap_control_results.append({
                        'name': str(user_friendly_name),
                        'id': str(name),
                        'tap_pos': tap_pos,
                        'tap_min': tap_min,
                        'tap_max': tap_max,
                        'tap_step_percent': tap_step,
                        'control_side': str(ctrl_side),
                        'controlled_vm_pu': round(float(controlled_vm), 4),
                        'vm_lower_pu': float(vm_lower),
                        'vm_upper_pu': float(vm_upper),
                        'hv_vm_pu': round(hv_vm_pu, 4),
                        'lv_vm_pu': round(lv_vm_pu, 4),
                        'in_limits': bool(in_limits),
                        'at_limit': at_limit_type,
                        'taps_needed': int(taps_needed) if taps_needed is not None else None,
                    })

    except Exception as e:
        # Restore stdout/stderr before handling error
        sys.stdout = _orig_stdout
        sys.stderr = _orig_stderr

        # Initialize diagnostic response
        diagnostic_response = {
            "error": True,
            "message": "Power flow calculation failed",
            "exception": str(e),
            "diagnostic": {},
        }

        # Detect disconnected elements using multiconductor network tables
        try:
            # Get ext_grid buses
            ext_grid_buses = set()
            if hasattr(net, 'ext_grid') and not net.ext_grid.empty:
                ext_grid_buses.update(net.ext_grid['bus'].unique())
            if hasattr(net, 'ext_grid_sequence') and not net.ext_grid_sequence.empty:
                ext_grid_buses.update(net.ext_grid_sequence['bus'].unique())

            all_bus_indices = set(net.bus.index.get_level_values(0).unique())

            # Find buses connected via lines/trafos (simple BFS from ext_grid buses)
            connected_buses = set()
            frontier = set(ext_grid_buses)
            line_connections = []
            if hasattr(net, 'line') and not net.line.empty:
                for _, row in net.line.iterrows():
                    line_connections.append((int(row['from_bus']), int(row['to_bus'])))
            trafo_connections = []
            if hasattr(net, 'trafo1ph') and not net.trafo1ph.empty:
                for tidx in net.trafo1ph.index.get_level_values(0).unique():
                    buses_in_t = net.trafo1ph.loc[tidx].index.get_level_values('bus').unique().tolist()
                    for i in range(len(buses_in_t)):
                        for j in range(i + 1, len(buses_in_t)):
                            trafo_connections.append((int(buses_in_t[i]), int(buses_in_t[j])))
            all_connections = line_connections + trafo_connections

            while frontier:
                bus = frontier.pop()
                if bus in connected_buses:
                    continue
                connected_buses.add(bus)
                for a, b in all_connections:
                    if a == bus and b not in connected_buses:
                        frontier.add(b)
                    elif b == bus and a not in connected_buses:
                        frontier.add(a)

            isolated_buses = all_bus_indices - connected_buses
            if isolated_buses:
                isolated_list = [int(x) for x in isolated_buses]
                diagnostic_response["diagnostic"]["isolated_buses"] = isolated_list
                diagnostic_response["diagnostic"]["num_isolated_buses"] = len(isolated_list)

                # Find elements connected to isolated buses
                disconnected_elements = {"buses": isolated_list, "trafos": [], "sgens": [], "loads": [], "generators": []}
                if hasattr(net, 'asymmetric_load') and not net.asymmetric_load.empty:
                    for bus_val in net.asymmetric_load['bus'].unique():
                        if int(bus_val) in isolated_buses:
                            disconnected_elements["loads"].append(int(bus_val))
                if hasattr(net, 'asymmetric_sgen') and not net.asymmetric_sgen.empty:
                    for bus_val in net.asymmetric_sgen['bus'].unique():
                        if int(bus_val) in isolated_buses:
                            disconnected_elements["sgens"].append(int(bus_val))
                total_disconnected = sum(len(v) for v in disconnected_elements.values())
                diagnostic_response["diagnostic"]["disconnected_elements"] = disconnected_elements
                diagnostic_response["diagnostic"]["total_disconnected_elements"] = total_disconnected
        except Exception:
            pass

        # Check if external grid exists
        has_eg = (hasattr(net, 'ext_grid') and not net.ext_grid.empty)
        has_egs = (hasattr(net, 'ext_grid_sequence') and not net.ext_grid_sequence.empty)
        if not has_eg and not has_egs:
            diagnostic_response["diagnostic"]["no_external_grid"] = True
            diagnostic_response["message"] = "No external grid found. At least one External Grid element is required for power flow simulation."

        # Enhance message with diagnostic summary
        if "no_external_grid" in diagnostic_response["diagnostic"]:
            pass  # message already set
        elif "disconnected_elements" in diagnostic_response["diagnostic"]:
            disconnected = diagnostic_response["diagnostic"]["disconnected_elements"]
            total_elements = diagnostic_response["diagnostic"].get("total_disconnected_elements", 0)
            elements_summary = []
            for k, v in disconnected.items():
                if v:
                    elements_summary.append(f"{len(v)} {k}")
            summary_text = ", ".join(elements_summary) if elements_summary else "elements"
            diagnostic_response["message"] = f"Network connectivity issue: {total_elements} disconnected {summary_text} found. All network sections must be connected to an External Grid element."
        elif "isolated_buses" in diagnostic_response["diagnostic"]:
            num_isolated = diagnostic_response["diagnostic"].get("num_isolated_buses", 0)
            diagnostic_response["message"] = f"Network connectivity issue: {num_isolated} isolated bus(es) found. All buses must be connected to an External Grid."

        if not diagnostic_response["diagnostic"]:
            diagnostic_response["diagnostic"]["general_error"] = str(e)

        # Convert numpy types for JSON serialization
        def convert_numpy_types(obj):
            if isinstance(obj, (np.integer,)):
                return int(obj)
            elif isinstance(obj, (np.floating,)):
                return float(obj)
            elif isinstance(obj, np.ndarray):
                return obj.tolist()
            elif isinstance(obj, dict):
                return {key: convert_numpy_types(value) for key, value in obj.items()}
            elif isinstance(obj, (list, tuple)):
                return [convert_numpy_types(item) for item in obj]
            elif isinstance(obj, set):
                return [convert_numpy_types(item) for item in obj]
            return obj

        diagnostic_response = convert_numpy_types(diagnostic_response)
        return json.dumps(diagnostic_response, separators=(',', ':'))
    else:
        # Restore stdout/stderr after successful power flow
        sys.stdout = _orig_stdout
        sys.stderr = _orig_stderr

        result = {}

        # --- Helper to safely get a float from a possibly-NaN value ---
        def _sf(val, default=0.0):
            try:
                v = float(val)
                return v if not math.isnan(v) and not math.isinf(v) else default
            except (ValueError, TypeError):
                return default

        # --- Helper to look up element name/id from input data ---
        def _lookup_name_id(net, element_table_name, base_idx):
            """Return (display_name, id_str) for a given element base index."""
            tbl = getattr(net, element_table_name, None)
            name_val = ''
            id_val = ''
            if tbl is not None and not tbl.empty:
                try:
                    if isinstance(tbl.index, pd.MultiIndex):
                        mask = tbl.index.get_level_values(0) == base_idx
                        if mask.any():
                            row0 = tbl.loc[mask].iloc[0]
                            name_val = str(row0.get('name', '')) if 'name' in tbl.columns else ''
                            id_val = str(row0.get('id', '')) if 'id' in tbl.columns else ''
                    else:
                        if base_idx in tbl.index:
                            name_val = str(tbl.at[base_idx, 'name']) if 'name' in tbl.columns else ''
                            id_val = str(tbl.at[base_idx, 'id']) if 'id' in tbl.columns else ''
                except (KeyError, IndexError, TypeError):
                    pass
            ufn = getattr(net, 'user_friendly_names', {}).get(name_val, '')
            display = f"{ufn} ({name_val})" if ufn and ufn != name_val else (name_val or f"{element_table_name}_{base_idx}")
            return display, id_val or str(base_idx)

        # =====================================================================
        # Bus results — aggregate per-phase results into per-bus entries
        # net.res_bus has multiindex (bus_idx, phase) with columns vm_pu, va_degree, p_mw, q_mvar
        # =====================================================================
        busbarList = []
        if hasattr(net, 'res_bus') and not net.res_bus.empty:
            bus_top_indices = net.res_bus.index.get_level_values(0).unique()
            for bus_idx in bus_top_indices:
                bus_data = net.res_bus.loc[bus_idx]
                # Use phases 1,2,3 (skip neutral phase 0)
                phase_data = bus_data.loc[bus_data.index.isin([1, 2, 3])] if isinstance(bus_data.index, pd.Index) else bus_data

                if phase_data.empty:
                    continue

                # Average vm_pu across phases, take phase-1 va_degree as representative
                vm_pu_vals = phase_data['vm_pu'].values
                va_degree_vals = phase_data['va_degree'].values
                vm_pu = float(np.nanmean(vm_pu_vals))
                va_degree = float(va_degree_vals[0]) if len(va_degree_vals) > 0 else 0.0

                # Sum p_mw and q_mvar across phases
                p_mw = float(np.nansum(phase_data['p_mw'].values)) if 'p_mw' in phase_data.columns else 0.0
                q_mvar = float(np.nansum(phase_data['q_mvar'].values)) if 'q_mvar' in phase_data.columns else 0.0

                denom_pf = math.sqrt(p_mw ** 2 + q_mvar ** 2)
                pf = (p_mw / denom_pf) if denom_pf != 0 and not math.isnan(denom_pf) else 0.0
                if math.isnan(pf):
                    pf = 0.0
                q_p = (q_mvar / p_mw) if p_mw != 0 and not math.isnan(p_mw) else 0.0
                if math.isnan(q_p) or math.isinf(q_p):
                    q_p = 0.0

                display_name, id_val = _lookup_name_id(net, 'bus', bus_idx)

                # Per-phase detail
                per_phase = {}
                for ph in [1, 2, 3]:
                    if ph in phase_data.index:
                        ph_row = phase_data.loc[ph]
                        per_phase[f'phase_{ph}'] = {
                            'vm_pu': _sf(ph_row.get('vm_pu', 0)),
                            'va_degree': _sf(ph_row.get('va_degree', 0)),
                        }

                busbarList.append({
                    'name': display_name,
                    'id': id_val,
                    'vm_pu': _sf(vm_pu),
                    'va_degree': _sf(va_degree),
                    'p_mw': _sf(p_mw),
                    'q_mvar': _sf(q_mvar),
                    'pf': _sf(pf),
                    'q_p': _sf(q_p),
                    'per_phase': per_phase,
                })

        result['busbars'] = busbarList

        # =====================================================================
        # Line results — net.res_line has columns per line index
        # =====================================================================
        linesList = []
        if hasattr(net, 'res_line') and not net.res_line.empty:
            if isinstance(net.res_line.index, pd.MultiIndex):
                line_top_indices = net.res_line.index.get_level_values(0).unique()
                for lidx in line_top_indices:
                    line_data = net.res_line.loc[lidx]
                    # Aggregate across circuits
                    p_from = float(np.nansum(line_data['p_from_mw'].values)) if 'p_from_mw' in line_data.columns else 0.0
                    q_from = float(np.nansum(line_data['q_from_mvar'].values)) if 'q_from_mvar' in line_data.columns else 0.0
                    p_to = float(np.nansum(line_data['p_to_mw'].values)) if 'p_to_mw' in line_data.columns else 0.0
                    q_to = float(np.nansum(line_data['q_to_mvar'].values)) if 'q_to_mvar' in line_data.columns else 0.0
                    i_from = float(np.nanmax(line_data['i_from_ka'].values)) if 'i_from_ka' in line_data.columns else 0.0
                    i_to = float(np.nanmax(line_data['i_to_ka'].values)) if 'i_to_ka' in line_data.columns else 0.0
                    loading = float(np.nanmax(line_data['loading_percent'].values)) if 'loading_percent' in line_data.columns else 0.0

                    display_name, id_val = _lookup_name_id(net, 'line', lidx)
                    linesList.append({
                        'name': display_name, 'id': id_val,
                        'p_from_mw': _sf(p_from), 'q_from_mvar': _sf(q_from),
                        'p_to_mw': _sf(p_to), 'q_to_mvar': _sf(q_to),
                        'i_from_ka': _sf(i_from), 'i_to_ka': _sf(i_to),
                        'loading_percent': _sf(loading),
                    })
            else:
                # Simple index (non-multiindex res_line)
                for idx, row in net.res_line.iterrows():
                    display_name, id_val = _lookup_name_id(net, 'line', idx)
                    linesList.append({
                        'name': display_name, 'id': id_val,
                        'p_from_mw': _sf(row.get('p_from_mw', 0)), 'q_from_mvar': _sf(row.get('q_from_mvar', 0)),
                        'p_to_mw': _sf(row.get('p_to_mw', 0)), 'q_to_mvar': _sf(row.get('q_to_mvar', 0)),
                        'i_from_ka': _sf(row.get('i_from_ka', 0)), 'i_to_ka': _sf(row.get('i_to_ka', 0)),
                        'loading_percent': _sf(row.get('loading_percent', 0)),
                    })
        if linesList:
            result['lines'] = linesList

        # =====================================================================
        # External grid results — aggregate from res_bus at ext_grid buses
        # =====================================================================
        externalgridsList = []
        for eg_table_name in ['ext_grid', 'ext_grid_sequence']:
            eg_tbl = getattr(net, eg_table_name, None)
            if eg_tbl is None or eg_tbl.empty:
                continue
            eg_top_indices = eg_tbl.index.get_level_values(0).unique() if isinstance(eg_tbl.index, pd.MultiIndex) else eg_tbl.index
            for eg_idx in eg_top_indices:
                if isinstance(eg_tbl.index, pd.MultiIndex):
                    eg_row = eg_tbl.loc[eg_idx].iloc[0]
                else:
                    eg_row = eg_tbl.loc[eg_idx]
                bus_idx = int(eg_row['bus'])
                display_name, id_val = _lookup_name_id(net, eg_table_name, eg_idx)

                # Get power from res_bus for this bus (sum phases 1-3)
                p_mw = 0.0
                q_mvar = 0.0
                if hasattr(net, 'res_bus') and not net.res_bus.empty:
                    for ph in [1, 2, 3]:
                        if (bus_idx, ph) in net.res_bus.index:
                            p_mw += _sf(net.res_bus.loc[(bus_idx, ph), 'p_mw'])
                            q_mvar += _sf(net.res_bus.loc[(bus_idx, ph), 'q_mvar'])

                denom = math.sqrt(p_mw ** 2 + q_mvar ** 2)
                pf = (p_mw / denom) if denom > 0 else 0.0
                q_p_val = (q_mvar / p_mw) if abs(p_mw) > 1e-12 else 0.0

                externalgridsList.append({
                    'name': display_name, 'id': id_val,
                    'p_mw': _sf(p_mw), 'q_mvar': _sf(q_mvar),
                    'pf': _sf(pf), 'q_p': _sf(q_p_val),
                })
        if externalgridsList:
            result['externalgrids'] = externalgridsList

        # =====================================================================
        # Transformer results — net.res_trafo has multiindex (index, bus, circuit)
        # =====================================================================
        transformersList = []
        if hasattr(net, 'res_trafo') and not net.res_trafo.empty:
            trafo_top_indices = net.res_trafo.index.get_level_values(0).unique()
            for tidx in trafo_top_indices:
                tdata = net.res_trafo.loc[tidx]
                buses_in_trafo = tdata.index.get_level_values('bus').unique() if isinstance(tdata.index, pd.MultiIndex) else []

                display_name, id_val = _lookup_name_id(net, 'trafo1ph', tidx)

                # Aggregate per bus side
                hv_p = hv_q = hv_i = hv_vm = hv_va = 0.0
                lv_p = lv_q = lv_i = lv_vm = lv_va = 0.0
                pl_mw = ql_mvar = loading = 0.0

                if len(buses_in_trafo) >= 2:
                    hv_bus = buses_in_trafo[0]
                    lv_bus = buses_in_trafo[1]
                    hv_data = tdata.loc[hv_bus] if hv_bus in tdata.index.get_level_values(0) else pd.DataFrame()
                    lv_data = tdata.loc[lv_bus] if lv_bus in tdata.index.get_level_values(0) else pd.DataFrame()

                    if not isinstance(hv_data, pd.DataFrame):
                        hv_data = hv_data.to_frame().T
                    if not isinstance(lv_data, pd.DataFrame):
                        lv_data = lv_data.to_frame().T

                    hv_p = float(np.nansum(hv_data['p_mw'].values)) if 'p_mw' in hv_data.columns else 0.0
                    hv_q = float(np.nansum(hv_data['q_mvar'].values)) if 'q_mvar' in hv_data.columns else 0.0
                    hv_i = float(np.nanmax(hv_data['i_ka'].values)) if 'i_ka' in hv_data.columns else 0.0
                    hv_vm = float(np.nanmean(hv_data['vm_pu'].values)) if 'vm_pu' in hv_data.columns else 0.0
                    hv_va = float(hv_data['va_degree'].values[0]) if 'va_degree' in hv_data.columns and len(hv_data) > 0 else 0.0

                    lv_p = float(np.nansum(lv_data['p_mw'].values)) if 'p_mw' in lv_data.columns else 0.0
                    lv_q = float(np.nansum(lv_data['q_mvar'].values)) if 'q_mvar' in lv_data.columns else 0.0
                    lv_i = float(np.nanmax(lv_data['i_ka'].values)) if 'i_ka' in lv_data.columns else 0.0
                    lv_vm = float(np.nanmean(lv_data['vm_pu'].values)) if 'vm_pu' in lv_data.columns else 0.0
                    lv_va = float(lv_data['va_degree'].values[0]) if 'va_degree' in lv_data.columns and len(lv_data) > 0 else 0.0

                    pl_mw = float(np.nansum(tdata['pl_mw'].values)) if 'pl_mw' in tdata.columns else 0.0
                    ql_mvar = float(np.nansum(tdata['ql_mvar'].values)) if 'ql_mvar' in tdata.columns else 0.0
                    loading = float(np.nanmax(tdata['loading_percent'].values)) if 'loading_percent' in tdata.columns else 0.0

                transformersList.append({
                    'name': display_name, 'id': id_val,
                    'p_hv_mw': _sf(hv_p), 'q_hv_mvar': _sf(hv_q),
                    'p_lv_mw': _sf(lv_p), 'q_lv_mvar': _sf(lv_q),
                    'pl_mw': _sf(pl_mw), 'ql_mvar': _sf(ql_mvar),
                    'i_hv_ka': _sf(hv_i), 'i_lv_ka': _sf(lv_i),
                    'vm_hv_pu': _sf(hv_vm), 'vm_lv_pu': _sf(lv_vm),
                    'va_hv_degree': _sf(hv_va), 'va_lv_degree': _sf(lv_va),
                    'loading_percent': _sf(loading),
                })
        if transformersList:
            result['transformers'] = transformersList

        # =====================================================================
        # Asymmetric load results — per-phase from multiindex
        # =====================================================================
        asymmetricloadsList = []
        if hasattr(net, 'asymmetric_load') and not net.asymmetric_load.empty:
            load_top_indices = net.asymmetric_load.index.get_level_values(0).unique()
            for lidx in load_top_indices:
                ldata = net.asymmetric_load.loc[lidx]
                if not isinstance(ldata, pd.DataFrame):
                    ldata = ldata.to_frame().T
                display_name, id_val = _lookup_name_id(net, 'asymmetric_load', lidx)
                p_vals = ldata['p_mw'].values
                q_vals = ldata['q_mvar'].values
                p_a = _sf(p_vals[0]) if len(p_vals) > 0 else 0.0
                p_b = _sf(p_vals[1]) if len(p_vals) > 1 else 0.0
                p_c = _sf(p_vals[2]) if len(p_vals) > 2 else 0.0
                q_a = _sf(q_vals[0]) if len(q_vals) > 0 else 0.0
                q_b = _sf(q_vals[1]) if len(q_vals) > 1 else 0.0
                q_c = _sf(q_vals[2]) if len(q_vals) > 2 else 0.0
                asymmetricloadsList.append({
                    'name': display_name, 'id': id_val,
                    'p_a_mw': p_a, 'q_a_mvar': q_a,
                    'p_b_mw': p_b, 'q_b_mvar': q_b,
                    'p_c_mw': p_c, 'q_c_mvar': q_c,
                })
        if asymmetricloadsList:
            result['asymmetricloads'] = asymmetricloadsList

        # =====================================================================
        # Asymmetric sgen results — per-phase from multiindex
        # =====================================================================
        asymmetricstaticgeneratorsList = []
        if hasattr(net, 'asymmetric_sgen') and not net.asymmetric_sgen.empty:
            sgen_top_indices = net.asymmetric_sgen.index.get_level_values(0).unique()
            for sidx in sgen_top_indices:
                sdata = net.asymmetric_sgen.loc[sidx]
                if not isinstance(sdata, pd.DataFrame):
                    sdata = sdata.to_frame().T
                display_name, id_val = _lookup_name_id(net, 'asymmetric_sgen', sidx)
                p_vals = sdata['p_mw'].values
                q_vals = sdata['q_mvar'].values
                p_a = _sf(p_vals[0]) if len(p_vals) > 0 else 0.0
                p_b = _sf(p_vals[1]) if len(p_vals) > 1 else 0.0
                p_c = _sf(p_vals[2]) if len(p_vals) > 2 else 0.0
                q_a = _sf(q_vals[0]) if len(q_vals) > 0 else 0.0
                q_b = _sf(q_vals[1]) if len(q_vals) > 1 else 0.0
                q_c = _sf(q_vals[2]) if len(q_vals) > 2 else 0.0
                asymmetricstaticgeneratorsList.append({
                    'name': display_name, 'id': id_val,
                    'p_a_mw': p_a, 'q_a_mvar': q_a,
                    'p_b_mw': p_b, 'q_b_mvar': q_b,
                    'p_c_mw': p_c, 'q_c_mvar': q_c,
                })
        if asymmetricstaticgeneratorsList:
            result['asymmetricstaticgenerators'] = asymmetricstaticgeneratorsList

        # =====================================================================
        # Asymmetric shunt results (shunt reactors + capacitors)
        # =====================================================================
        shuntsList = []
        capacitorsList = []
        if hasattr(net, 'asymmetric_shunt') and not net.asymmetric_shunt.empty:
            shunt_top_indices = net.asymmetric_shunt.index.get_level_values(0).unique()
            for shidx in shunt_top_indices:
                shdata = net.asymmetric_shunt.loc[shidx]
                if not isinstance(shdata, pd.DataFrame):
                    shdata = shdata.to_frame().T
                display_name, id_val = _lookup_name_id(net, 'asymmetric_shunt', shidx)
                p_mw = float(np.nansum(shdata['p_mw'].values)) if 'p_mw' in shdata.columns else 0.0
                q_mvar = float(np.nansum(shdata['q_mvar'].values)) if 'q_mvar' in shdata.columns else 0.0
                bus_idx = int(shdata['bus'].values[0])
                vm_pu = 1.0
                if hasattr(net, 'res_bus') and not net.res_bus.empty and (bus_idx, 1) in net.res_bus.index:
                    vm_pu = _sf(net.res_bus.loc[(bus_idx, 1), 'vm_pu'], 1.0)

                entry = {'name': display_name, 'id': id_val, 'p_mw': _sf(p_mw), 'q_mvar': _sf(q_mvar), 'vm_pu': _sf(vm_pu)}
                # Classify as shunt reactor or capacitor based on q_mvar sign
                typ_val = str(shdata.iloc[0].get('typ', '')) if 'typ' in shdata.columns else ''
                if typ_val == 'capacitor' or q_mvar < 0:
                    capacitorsList.append(entry)
                else:
                    shuntsList.append(entry)
        if shuntsList:
            result['shunts'] = shuntsList
        if capacitorsList:
            result['capacitors'] = capacitorsList

        # Generate Python code if export is requested
        if export_python and in_data and Busbars:
            python_code = generate_mc_python_code(net, in_data, Busbars, algorithm, calculate_voltage_angles, init)
            result['pandapower_python'] = python_code

        # Add tap control results to the response for frontend display
        if tap_control_results:
            result['tap_control_results'] = tap_control_results

        # Add any vm_pu validation warnings to the response
        if hasattr(net, 'warnings') and net.warnings:
            result['warnings'] = net.warnings

        response = json.dumps(result, default=_json_serialize_default, separators=(',', ':'))
        return response



def analyze_shortcircuit_input_data(in_data):
    """
    Analyze input data for invalid short-circuit parameters that cause Ybus NaN.
    Returns a list of specific recommendations: [{element_type, name, param, message}, ...]
    """
    recommendations = []
    if not in_data or not isinstance(in_data, dict):
        return recommendations

    def _safe_float(val, default=None):
        if val is None or val == '' or val == 'null' or val == 'None':
            return default
        try:
            f = float(val)
            return f if f == f else default  # NaN check
        except (ValueError, TypeError):
            return default

    for key, elem in in_data.items():
        if not isinstance(elem, dict) or 'typ' not in elem:
            continue
        typ = elem.get('typ', '')
        name = elem.get('name', elem.get('id', str(key)))

        # External Grid: s_sc_max_mva must be > 0.1
        if typ and 'External Grid' in typ:
            s_sc_max = _safe_float(elem.get('s_sc_max_mva'))
            if s_sc_max is None or s_sc_max <= 0.1:
                recommendations.append({
                    'element_type': 'External Grid',
                    'name': name,
                    'param': 's_sc_max_mva',
                    'message': 'Set to a positive value (e.g. 10000 or 1000000 MVA). Right-click → Edit data → Short circuit parameters.'
                })
            s_sc_min = _safe_float(elem.get('s_sc_min_mva'))
            if s_sc_min is not None and s_sc_min <= 0:
                recommendations.append({
                    'element_type': 'External Grid',
                    'name': name,
                    'param': 's_sc_min_mva',
                    'message': 'Set to a positive value. Right-click → Edit data → Short circuit parameters.'
                })

        # Static Generator with async/async_doubly_fed: sn_mva must be > 0
        if typ and 'Static Generator' in typ:
            gen_type = (elem.get('generator_type') or '').lower()
            if gen_type in ('async', 'async_doubly_fed'):
                sn_mva = _safe_float(elem.get('sn_mva'))
                if sn_mva is None or sn_mva <= 0:
                    recommendations.append({
                        'element_type': 'Static Generator',
                        'name': name,
                        'param': 'sn_mva',
                        'message': f'Set sn_mva (rated power) to a positive value, or change generator_type to "current_source" for PV inverters. Right-click → Edit data.'
                    })

    return recommendations


def shortcircuit(net, in_data, in_data_full=None):
    """Run short circuit analysis using the multiconductor short circuit solver.

    Uses ``multiconductor.shortcircuit.calc_sc`` which handles multiindex
    networks natively (flattening internally for the IEC 60909 calculation
    and expanding results back to the original multiindex).
    """
    from multiconductor.shortcircuit import calc_sc as mc_calc_sc

    # Extract short circuit parameters with defaults
    fault_type = in_data.get('fault_type', '3ph')
    fault_location = in_data.get('fault_location', 'max')

    # Convert fault_location to bus index for bus parameter (if needed)
    if isinstance(fault_location, str) and fault_location.isdigit():
        bus = int(fault_location)
    elif isinstance(fault_location, str) and fault_location in ['max', 'min']:
        bus = None
    else:
        bus = None

    # Get other parameters
    lv_tol_percent = int(in_data.get('fault_impedance', 10))
    ip = True
    ith = True
    topology = in_data.get('topology', 'radial')
    tk_s = float(in_data.get('tk_s', 1.0))
    r_fault_ohm = float(in_data.get('r_fault_ohm', 0.0))
    x_fault_ohm = float(in_data.get('x_fault_ohm', 0.0))
    inverse_y = in_data.get('inverse_y', False)
    
    # Debug print to see what parameters are being passed
    
    # Print Pandapower version for debugging
    
    # Validate fault_type parameter
    valid_fault_types = ['3ph', '2ph', '1ph']
    if fault_type not in valid_fault_types:
        fault_type = '3ph'

    # Validate case parameter
    valid_cases = ['max', 'min']
    if fault_location not in valid_cases:
        fault_location = 'max'

    try:
        # Use multiconductor short circuit solver
        mc_calc_sc(
            net,
            fault=fault_type,
            case=fault_location,
            bus=bus,
            ip=ip,
            ith=ith,
            tk_s=tk_s,
            kappa_method='C',
            r_fault_ohm=r_fault_ohm,
            x_fault_ohm=x_fault_ohm,
            check_connectivity=False,
            branch_results=True,
            return_all_currents=False,
        )
        
        # Check if ip_ka and ith_ka calculations failed (all NaN) for single-phase faults
        if fault_type == '1ph' and net.res_bus_sc['ip_ka'].isna().all() and net.res_bus_sc['ith_ka'].isna().all():
            
            # Calculate ip_ka and ith_ka from ikss_ka using standard electrical engineering formulas
            # ip_ka = kappa * sqrt(2) * ikss_ka (peak current)
            # ith_ka = ikss_ka (for short duration faults, thermal current ≈ initial current)

            # Kappa factor for peak current calculation (typical value for medium voltage networks)
            # This can vary from 1.0 to 2.0 depending on network characteristics
            kappa_factor = 1.8  # Conservative estimate for medium voltage networks
            
            # Calculate ip_ka (peak short-circuit current)
            net.res_bus_sc['ip_ka'] = kappa_factor * np.sqrt(2) * net.res_bus_sc['ikss_ka']
            
            # Calculate ith_ka (thermal short-circuit current)
            # For short duration faults (tk_s = 1.0), ith ≈ ikss
            # For longer durations, ith would be calculated differently
            if tk_s <= 1.0:
                net.res_bus_sc['ith_ka'] = net.res_bus_sc['ikss_ka']
            else:
                # For longer fault durations, thermal current is typically lower
                # ith = ikss * sqrt(thermal_factor) where thermal_factor depends on fault duration
                thermal_factor = 1.0 / tk_s if tk_s > 1.0 else 1.0
                net.res_bus_sc['ith_ka'] = net.res_bus_sc['ikss_ka'] * np.sqrt(thermal_factor)
            
        
    except Exception as e:
        # Process error without pandapower diagnostic (not available in multiconductor)
        diagnostic_output = ""

        # Process the diagnostic output to extract structured information
        processed_diagnostic = process_short_circuit_diagnostic(diagnostic_output, net)

        # Analyze input data for invalid parameters when error suggests Ybus/NaN
        invalid_params = []
        err_str = str(e).lower()
        if ('nan' in err_str and ('ybus' in err_str or 'calculation parameters' in err_str)) and in_data_full:
            invalid_params = analyze_shortcircuit_input_data(in_data_full)

        # Count elements from multiindex DataFrames
        def _count_elements(df):
            if df.empty:
                return 0
            if isinstance(df.index, pd.MultiIndex):
                return len(df.index.get_level_values(0).unique())
            return len(df)

        # Return a diagnostic response
        diagnostic_response = {
            "error": True,
            "message": f"Short circuit calculation failed: {str(e)}",
            "exception": str(e),
            "diagnostic": {
                "raw_output": diagnostic_output,
                "processed": processed_diagnostic,
                "invalid_parameters": invalid_params,
                "fault_type": fault_type,
                "calculation_case": fault_location,
                "bus_index": bus,
                "network_elements": {
                    "buses": _count_elements(net.bus),
                    "lines": _count_elements(net.line),
                    "transformers": _count_elements(net.trafo1ph) if hasattr(net, 'trafo1ph') else 0,
                    "generators": _count_elements(net.asymmetric_sgen) if hasattr(net, 'asymmetric_sgen') else 0,
                    "loads": _count_elements(net.asymmetric_load) if hasattr(net, 'asymmetric_load') else 0,
                }
            }
        }
        return json.dumps(diagnostic_response, separators=(',', ':'))
    #print(net.res_line_sc) # nie uwzględniam ze względu na: Branch results are in beta mode and might not always be reliable, especially for transformers
                
    #wyrzuciłem skss_mw bo wyskakiwał błąd przy zwarciu jednofazowym
    class BusbarOut(object):
        def __init__(self, name: str, id: str, ikss_ka: float, ip_ka: float, ith_ka: float, rk_ohm: float, xk_ohm: float):
            self.name = name
            self.id = id
            self.ikss_ka = ikss_ka
            self.ip_ka = ip_ka
            self.ith_ka = ith_ka
            self.rk_ohm = rk_ohm
            self.xk_ohm = xk_ohm

    class BusbarsOut(object):
        def __init__(self, busbars: List[BusbarOut]):
            self.busbars = busbars

    busbarList: List[BusbarOut] = []

    # Handle multiindex res_bus_sc — group by level-0 (bus index)
    res_bus_sc = net.res_bus_sc
    if isinstance(res_bus_sc.index, pd.MultiIndex):
        res_bus_sc = res_bus_sc.groupby(level=0).first()

    for index, row in res_bus_sc.iterrows():
        # Handle ip_ka column (might not exist if ip=False)
        if 'ip_ka' in row and not math.isnan(row['ip_ka']):
            ip_ka_val = row['ip_ka']
        else:
            ip_ka_val = None

        # Handle ith_ka column (might not exist if ith=False)
        if 'ith_ka' in row and not math.isnan(row['ith_ka']):
            ith_ka_val = row['ith_ka']
        else:
            ith_ka_val = None

        # Get bus name/id from multiindex bus table
        bus_name = str(index)
        bus_id = str(index)
        if isinstance(net.bus.index, pd.MultiIndex):
            mask = net.bus.index.get_level_values(0) == index
            if mask.any():
                first_row = net.bus.loc[mask].iloc[0]
                bus_name = str(first_row.get('name', index)) if 'name' in net.bus.columns else str(index)
                bus_id = str(first_row.get('id', index)) if 'id' in net.bus.columns else str(index)
        elif index in net.bus.index:
            bus_name = str(net.bus.at[index, 'name']) if 'name' in net.bus.columns else str(index)
            bus_id = str(net.bus.at[index, 'id']) if 'id' in net.bus.columns else str(index)

        busbar = BusbarOut(
            name=bus_name,
            id=bus_id,
            ikss_ka=row['ikss_ka'],
            ip_ka=ip_ka_val,
            ith_ka=ith_ka_val,
            rk_ohm=row['rk_ohm'],
            xk_ohm=row['xk_ohm'],
        )

        busbarList.append(busbar)

    busbars = BusbarsOut(busbars=busbarList)

    def _clean_value(v):
        """Convert NaN to None and numpy scalars to python scalars for JSON."""
        if isinstance(v, (float, np.floating)):
            if math.isnan(v):
                return None
            return float(v)
        return v

    # Start result payload with busbar data (existing behaviour)
    result = {**busbars.__dict__}

    # ------------------------------------------------------------------
    # External grid short-circuit results (from bus results at ext_grid bus)
    # ------------------------------------------------------------------
    for eg_table_name in ['ext_grid', 'ext_grid_sequence']:
        eg_tbl = getattr(net, eg_table_name, None)
        if eg_tbl is None or eg_tbl.empty or res_bus_sc.empty:
            continue
        ext_grid_sc_list = []
        eg_top_indices = eg_tbl.index.get_level_values(0).unique() if isinstance(eg_tbl.index, pd.MultiIndex) else eg_tbl.index
        for idx in eg_top_indices:
            if isinstance(eg_tbl.index, pd.MultiIndex):
                ext_row = eg_tbl.loc[idx].iloc[0]
            else:
                ext_row = eg_tbl.loc[idx]
            bus_idx = ext_row['bus']
            if bus_idx not in res_bus_sc.index:
                continue
            row = res_bus_sc.loc[bus_idx]
            ip_ka_v = row['ip_ka'] if 'ip_ka' in row and not math.isnan(row['ip_ka']) else None
            ith_ka_v = row['ith_ka'] if 'ith_ka' in row and not math.isnan(row['ith_ka']) else None
            ext_entry = {
                "name": _clean_value(ext_row['name']) if 'name' in ext_row.index else str(idx),
                "id": _clean_value(ext_row.get('id', idx)),
                "ikss_ka": _clean_value(row['ikss_ka']),
                "ip_ka": ip_ka_v,
                "ith_ka": ith_ka_v,
                "rk_ohm": _clean_value(row['rk_ohm']),
                "xk_ohm": _clean_value(row['xk_ohm']),
            }
            ext_grid_sc_list.append(ext_entry)
        if ext_grid_sc_list:
            result["ext_grid_sc"] = ext_grid_sc_list

    # ------------------------------------------------------------------
    # Branch short-circuit results for lines and transformers
    # ------------------------------------------------------------------
    def _get_element_name_id(net, table_name, idx):
        """Get name and id from a multiindex or flat element table."""
        tbl = getattr(net, table_name, None)
        if tbl is None or tbl.empty:
            return str(idx), str(idx)
        if isinstance(tbl.index, pd.MultiIndex):
            mask = tbl.index.get_level_values(0) == idx
            if mask.any():
                r = tbl.loc[mask].iloc[0]
                name = _clean_value(r.get('name', idx)) if 'name' in tbl.columns else str(idx)
                eid = _clean_value(r.get('id', idx)) if 'id' in tbl.columns else str(idx)
                return str(name), str(eid)
        elif idx in tbl.index:
            name = _clean_value(tbl.at[idx, 'name']) if 'name' in tbl.columns else str(idx)
            eid = _clean_value(tbl.at[idx, 'id']) if 'id' in tbl.columns else str(idx)
            return str(name), str(eid)
        return str(idx), str(idx)

    def _process_branch_sc(net, res_table_name, element_table_name):
        """Process branch SC results, handling multiindex grouping."""
        res_tbl = getattr(net, res_table_name, None)
        if res_tbl is None or res_tbl.empty:
            return []
        # Group by level-0 if multiindex
        if isinstance(res_tbl.index, pd.MultiIndex):
            res_grouped = res_tbl.groupby(level=0).max()
        else:
            res_grouped = res_tbl
        entries = []
        for idx, row in res_grouped.iterrows():
            name, eid = _get_element_name_id(net, element_table_name, idx)
            entry = {"name": name, "id": eid}
            for col, val in row.items():
                entry[col] = _clean_value(val)
            entries.append(entry)
        return entries

    lines_sc = _process_branch_sc(net, 'res_line_sc', 'line')
    if lines_sc:
        result["lines_sc"] = lines_sc

    trafos_sc = _process_branch_sc(net, 'res_trafo_sc', 'trafo1ph')
    if trafos_sc:
        result["trafos_sc"] = trafos_sc

    trafos3w_sc = _process_branch_sc(net, 'res_trafo3w_sc', 'trafo3w')
    if trafos3w_sc:
        result["trafos3w_sc"] = trafos3w_sc

    # OPTIMIZED: Compact JSON for faster transfer
    response = json.dumps(result, default=_json_serialize_default, separators=(",", ":"))
    return response


def process_short_circuit_diagnostic(diagnostic_output, net):
    """
    Process the raw diagnostic output and extract structured information
    """
    processed = {
        "invalid_values": {},
        "overload": {},
        "nominal_voltages_dont_match": {},
        "isolated_buses": [],
        "convergence": {},
        "summary": {}
    }
    
    lines = diagnostic_output.split('\n')
    current_section = None
    
    for line in lines:
        line = line.strip()
        
        # Detect sections
        if 'Checking for invalid_values' in line:
            current_section = 'invalid_values'
        elif 'Checking for overload' in line:
            current_section = 'overload'
        elif 'Checking for nominal_voltages_dont_match' in line:
            current_section = 'nominal_voltages_dont_match'
        elif 'Checking for isolated_buses' in line:
            current_section = 'isolated_buses'
        elif 'SUMMARY:' in line:
            current_section = 'summary'
        
        # Process invalid values
        elif current_section == 'invalid_values' and ':' in line and '=' in line:
            # Parse lines like: "Invalid value found: 'trafo 0' with attribute 'vk_percent' = 0.0"
            if "Invalid value found:" in line:
                try:
                    # Extract element type and name
                    parts = line.split("'")
                    if len(parts) >= 3:
                        element_info = parts[1]  # e.g., "trafo 0"
                        element_parts = element_info.split()
                        element_type = element_parts[0]  # e.g., "trafo"
                        
                        # Extract attribute and value
                        attr_part = line.split("attribute '")[1].split("'")[0]
                        value_part = line.split("= ")[1].split(" (")[0]
                        
                        if element_type not in processed["invalid_values"]:
                            processed["invalid_values"][element_type] = []
                        
                        # Get user-friendly name if available
                        element_index = int(element_parts[1]) if len(element_parts) > 1 else 0
                        display_name = get_element_display_name(net, element_type, element_index)
                        
                        processed["invalid_values"][element_type].append(
                            f"{display_name}: {attr_part} = {value_part}"
                        )
                except:
                    # If parsing fails, add the raw line
                    if "invalid_values" not in processed:
                        processed["invalid_values"] = {}
                    if "general" not in processed["invalid_values"]:
                        processed["invalid_values"]["general"] = []
                    processed["invalid_values"]["general"].append(line)
        
        # Process summary
        elif current_section == 'summary' and 'invalid values found' in line:
            processed["summary"]["invalid_values_count"] = line
        
        # Process other error messages
        elif 'failed' in line.lower() or 'error' in line.lower():
            if "convergence" not in processed:
                processed["convergence"] = {}
            if "errors" not in processed["convergence"]:
                processed["convergence"]["errors"] = []
            processed["convergence"]["errors"].append(line)
    
    return processed 

def contingency_analysis(net, contingency_params):
    """
    Perform contingency analysis on the network using multiconductor power flow.
    """
    from multiconductor.pycci.cci_powerflow import run_pf, LoadflowNotConverged

    try:
        # Extract parameters
        contingency_type = contingency_params.get('contingency_type', 'N-1')
        element_type = contingency_params.get('element_type', 'line')
        elements_to_analyze = contingency_params.get('elements_to_analyze', 'all')
        voltage_limits = contingency_params.get('voltage_limits', 'true') == 'true'
        thermal_limits = contingency_params.get('thermal_limits', 'true') == 'true'
        min_vm_pu = float(contingency_params.get('min_vm_pu', 0.95))
        max_vm_pu = float(contingency_params.get('max_vm_pu', 1.05))
        max_loading_percent = float(contingency_params.get('max_loading_percent', 100))

        # Helper to get unique element indices from multiindex DataFrames
        def _unique_idx(df):
            if isinstance(df.index, pd.MultiIndex):
                return df.index.get_level_values(0).unique()
            return df.index

        def _get_name(df, idx):
            if isinstance(df.index, pd.MultiIndex):
                mask = df.index.get_level_values(0) == idx
                if mask.any() and 'name' in df.columns:
                    return str(df.loc[mask].iloc[0]['name'])
            elif idx in df.index and 'name' in df.columns:
                return str(df.at[idx, 'name'])
            return str(idx)

        def _get_id(df, idx):
            if isinstance(df.index, pd.MultiIndex):
                mask = df.index.get_level_values(0) == idx
                if mask.any() and 'id' in df.columns:
                    return str(df.loc[mask].iloc[0]['id'])
            elif idx in df.index and 'id' in df.columns:
                return str(df.at[idx, 'id'])
            return str(idx)

        # Run base case power flow
        run_pf(net)

        # Define contingency cases based on element type
        contingency_cases = []

        if element_type in ('line', 'all'):
            for line_idx in _unique_idx(net.line):
                if isinstance(net.line.index, pd.MultiIndex):
                    mask = net.line.index.get_level_values(0) == line_idx
                    in_svc = net.line.loc[mask].iloc[0].get('in_service', True)
                else:
                    in_svc = net.line.loc[line_idx].get('in_service', True)
                if in_svc:
                    contingency_cases.append({
                        'name': f"Line_{_get_name(net.line, line_idx)}",
                        'type': 'line',
                        'element_idx': line_idx,
                        'description': f"Outage of line {_get_name(net.line, line_idx)}"
                    })

        if element_type in ('transformer', 'all') and hasattr(net, 'trafo1ph') and not net.trafo1ph.empty:
            for tidx in _unique_idx(net.trafo1ph):
                contingency_cases.append({
                    'name': f"Trafo_{_get_name(net.trafo1ph, tidx)}",
                    'type': 'trafo',
                    'element_idx': tidx,
                    'description': f"Outage of transformer {_get_name(net.trafo1ph, tidx)}"
                })

        # Results storage
        contingency_results = []
        violations = []
        critical_contingencies = []

        # Run contingency analysis
        for i, contingency_case in enumerate(contingency_cases):
            try:
                net_cont = deepcopy(net)

                # Apply contingency by setting in_service=False
                if contingency_case['type'] == 'line':
                    eidx = contingency_case['element_idx']
                    if isinstance(net_cont.line.index, pd.MultiIndex):
                        mask = net_cont.line.index.get_level_values(0) == eidx
                        net_cont.line.loc[mask, 'in_service'] = False
                    else:
                        net_cont.line.loc[eidx, 'in_service'] = False
                elif contingency_case['type'] == 'trafo':
                    eidx = contingency_case['element_idx']
                    if isinstance(net_cont.trafo1ph.index, pd.MultiIndex):
                        mask = net_cont.trafo1ph.index.get_level_values(0) == eidx
                        net_cont.trafo1ph.loc[mask, 'in_service'] = False
                    else:
                        net_cont.trafo1ph.loc[eidx, 'in_service'] = False

                # Run power flow for contingency case
                run_pf(net_cont)

                # Check for violations
                case_violations = []

                # Check voltage violations (from multiindex res_bus, phases 1-3)
                if voltage_limits and hasattr(net_cont, 'res_bus') and not net_cont.res_bus.empty:
                    bus_top_indices = net_cont.res_bus.index.get_level_values(0).unique()
                    for bus_idx in bus_top_indices:
                        bus_data = net_cont.res_bus.loc[bus_idx]
                        if isinstance(bus_data, pd.DataFrame):
                            phase_data = bus_data.loc[bus_data.index.isin([1, 2, 3])]
                        else:
                            phase_data = bus_data
                        if hasattr(phase_data, 'empty') and phase_data.empty:
                            continue
                        vm_vals = phase_data['vm_pu'].values if isinstance(phase_data, pd.DataFrame) else [phase_data.get('vm_pu', 1.0)]
                        avg_vm = float(np.nanmean(vm_vals))
                        if avg_vm < min_vm_pu or avg_vm > max_vm_pu:
                            case_violations.append({
                                'type': 'voltage',
                                'element': f"Bus_{_get_name(net_cont.bus, bus_idx)}",
                                'description': f"Voltage violation: {avg_vm:.3f} p.u.",
                                'severity': 'high' if avg_vm < 0.9 or avg_vm > 1.1 else 'medium'
                            })

                # Check thermal violations (line loading)
                if thermal_limits and hasattr(net_cont, 'res_line') and not net_cont.res_line.empty:
                    for lidx in _unique_idx(net_cont.res_line):
                        if isinstance(net_cont.res_line.index, pd.MultiIndex):
                            ldata = net_cont.res_line.loc[lidx]
                            loading = float(np.nanmax(ldata['loading_percent'].values)) if 'loading_percent' in ldata.columns else 0.0
                        else:
                            loading = float(net_cont.res_line.at[lidx, 'loading_percent']) if 'loading_percent' in net_cont.res_line.columns else 0.0
                        if loading > max_loading_percent:
                            case_violations.append({
                                'type': 'thermal',
                                'element': f"Line_{_get_name(net_cont.line, lidx)}",
                                'description': f"Line overload: {loading:.1f}%",
                                'severity': 'high' if loading > 120 else 'medium'
                            })

                # Store results for this contingency
                contingency_result = {
                    'name': contingency_case['name'],
                    'description': contingency_case['description'],
                    'converged': True,
                    'violations': case_violations,
                    'bus_results': [],
                    'line_results': [],
                    'trafo_results': []
                }

                # Add to violations list if any violations found
                if case_violations:
                    violations.extend(case_violations)
                    if any(v['severity'] == 'high' for v in case_violations):
                        critical_contingencies.append({
                            'name': contingency_case['name'],
                            'description': contingency_case['description'],
                            'violations': len(case_violations)
                        })

                contingency_results.append(contingency_result)

            except (LoadflowNotConverged, Exception) as e:
                contingency_result = {
                    'name': contingency_case['name'],
                    'description': contingency_case['description'],
                    'converged': False,
                    'error': str(e),
                    'violations': [{'type': 'convergence', 'element': 'System', 'description': 'Power flow did not converge', 'severity': 'high'}]
                }
                contingency_results.append(contingency_result)
                critical_contingencies.append({
                    'name': contingency_case['name'],
                    'description': 'Non-convergent case',
                    'violations': 1
                })

        # Prepare summary
        summary = {
            'contingencies_analyzed': len(contingency_cases),
            'violations': violations,
            'critical_contingencies': critical_contingencies,
            'total_violations': len(violations),
            'total_critical': len(critical_contingencies)
        }

        if not contingency_cases:
            return json.dumps({'error': 'No contingency cases found.'}, separators=(',', ':'))

        # Use the worst-case scenario results for display
        worst_case = max(contingency_results, key=lambda x: len(x.get('violations', [])))

        result = {
            'bus': worst_case.get('bus_results', []),
            'line': worst_case.get('line_results', []),
            'transformer': worst_case.get('trafo_results', []),
            'summary': summary,
            'contingency_results': contingency_results
        }

        response = json.dumps(result, default=_json_serialize_default, separators=(',', ':'))
        return response

    except Exception as e:
        error_message = f"Contingency analysis failed: {str(e)}"
        return json.dumps({'error': error_message}) 


def optimalPowerFlow(net, opf_params):
    """
    Run optimal power flow. Since multiconductor may not have a direct OPF solver,
    fall back to running regular power flow and returning a warning.
    """
    from multiconductor.pycci.cci_powerflow import run_pf, LoadflowNotConverged

    try:
        opf_type = opf_params.get('opf_type', 'ac')
        cost_function = opf_params.get('cost_function', 'none')

        # Try to run regular power flow as OPF fallback
        try:
            run_pf(net)
        except LoadflowNotConverged as e:
            return {
                "error": True,
                "message": f"Power flow did not converge: {str(e)}",
                "exception": str(e),
                "diagnostic": {"general_error": str(e)}
            }

    except Exception as e:
        return {
            "error": True,
            "message": "Optimal Power Flow calculation failed",
            "exception": str(e),
            "diagnostic": {"general_error": str(e)}
        }

    # Build response from multiconductor results
    def _sf(val, default=0.0):
        try:
            v = float(val)
            return v if not math.isnan(v) and not math.isinf(v) else default
        except (ValueError, TypeError):
            return default

    def _lookup_name_id(net, table_name, base_idx):
        tbl = getattr(net, table_name, None)
        name_val = ''
        id_val = ''
        if tbl is not None and not tbl.empty:
            try:
                if isinstance(tbl.index, pd.MultiIndex):
                    mask = tbl.index.get_level_values(0) == base_idx
                    if mask.any():
                        row0 = tbl.loc[mask].iloc[0]
                        name_val = str(row0.get('name', '')) if 'name' in tbl.columns else ''
                        id_val = str(row0.get('id', '')) if 'id' in tbl.columns else ''
                else:
                    if base_idx in tbl.index:
                        name_val = str(tbl.at[base_idx, 'name']) if 'name' in tbl.columns else ''
                        id_val = str(tbl.at[base_idx, 'id']) if 'id' in tbl.columns else ''
            except (KeyError, IndexError, TypeError):
                pass
        ufn = getattr(net, 'user_friendly_names', {}).get(name_val, '')
        display = f"{ufn} ({name_val})" if ufn and ufn != name_val else (name_val or f"{table_name}_{base_idx}")
        return display, id_val or str(base_idx)

    busbarList = []
    if hasattr(net, 'res_bus') and not net.res_bus.empty:
        bus_top_indices = net.res_bus.index.get_level_values(0).unique()
        for bus_idx in bus_top_indices:
            bus_data = net.res_bus.loc[bus_idx]
            if isinstance(bus_data, pd.DataFrame):
                phase_data = bus_data.loc[bus_data.index.isin([1, 2, 3])]
            else:
                phase_data = bus_data
            if hasattr(phase_data, 'empty') and phase_data.empty:
                continue
            vm_pu = float(np.nanmean(phase_data['vm_pu'].values)) if isinstance(phase_data, pd.DataFrame) else _sf(phase_data.get('vm_pu', 1.0))
            va_degree = float(phase_data['va_degree'].values[0]) if isinstance(phase_data, pd.DataFrame) and len(phase_data) > 0 else 0.0
            p_mw = float(np.nansum(phase_data['p_mw'].values)) if isinstance(phase_data, pd.DataFrame) and 'p_mw' in phase_data.columns else 0.0
            q_mvar = float(np.nansum(phase_data['q_mvar'].values)) if isinstance(phase_data, pd.DataFrame) and 'q_mvar' in phase_data.columns else 0.0
            denom = math.sqrt(p_mw ** 2 + q_mvar ** 2)
            pf = (p_mw / denom) if denom > 0 else 0.0
            q_p = (q_mvar / p_mw) if abs(p_mw) > 1e-12 else 0.0
            display_name, id_val = _lookup_name_id(net, 'bus', bus_idx)
            busbarList.append({
                'name': display_name, 'id': id_val,
                'vm_pu': _sf(vm_pu), 'va_degree': _sf(va_degree),
                'p_mw': _sf(p_mw), 'q_mvar': _sf(q_mvar),
                'pf': _sf(pf), 'q_p': _sf(q_p),
                'lam_p': 0.0, 'lam_q': 0.0,
            })

    linesList = []
    if hasattr(net, 'res_line') and not net.res_line.empty:
        line_top_indices = net.res_line.index.get_level_values(0).unique() if isinstance(net.res_line.index, pd.MultiIndex) else net.res_line.index
        for lidx in line_top_indices:
            if isinstance(net.res_line.index, pd.MultiIndex):
                ldata = net.res_line.loc[lidx]
                p_from = float(np.nansum(ldata['p_from_mw'].values)) if 'p_from_mw' in ldata.columns else 0.0
                q_from = float(np.nansum(ldata['q_from_mvar'].values)) if 'q_from_mvar' in ldata.columns else 0.0
                p_to = float(np.nansum(ldata['p_to_mw'].values)) if 'p_to_mw' in ldata.columns else 0.0
                q_to = float(np.nansum(ldata['q_to_mvar'].values)) if 'q_to_mvar' in ldata.columns else 0.0
                i_from = float(np.nanmax(ldata['i_from_ka'].values)) if 'i_from_ka' in ldata.columns else 0.0
                i_to = float(np.nanmax(ldata['i_to_ka'].values)) if 'i_to_ka' in ldata.columns else 0.0
                loading = float(np.nanmax(ldata['loading_percent'].values)) if 'loading_percent' in ldata.columns else 0.0
            else:
                row = net.res_line.loc[lidx]
                p_from = _sf(row.get('p_from_mw', 0))
                q_from = _sf(row.get('q_from_mvar', 0))
                p_to = _sf(row.get('p_to_mw', 0))
                q_to = _sf(row.get('q_to_mvar', 0))
                i_from = _sf(row.get('i_from_ka', 0))
                i_to = _sf(row.get('i_to_ka', 0))
                loading = _sf(row.get('loading_percent', 0))
            display_name, id_val = _lookup_name_id(net, 'line', lidx)
            linesList.append({
                'name': display_name, 'id': id_val,
                'p_from_mw': _sf(p_from), 'q_from_mvar': _sf(q_from),
                'p_to_mw': _sf(p_to), 'q_to_mvar': _sf(q_to),
                'i_from_ka': _sf(i_from), 'i_to_ka': _sf(i_to),
                'loading_percent': _sf(loading),
                'mu_sf': 0.0, 'mu_st': 0.0,
            })

    response_data = {
        'busbars': busbarList,
        'lines': linesList,
        'generators': [],
        'externalgrids': [],
        'loads': [],
        'opf_converged': False,
        'opf_warning': 'Multiconductor OPF not available. Results are from regular power flow.',
    }

    return response_data


def setup_default_cost_functions(net, cost_type='polynomial'):
    """
    Set up default cost functions for generators if none exist
    
    Args:
        net: pandapower network
        cost_type: 'polynomial' or 'piecewise_linear'
    """
    
    if cost_type == 'polynomial':
        # Add polynomial costs for generators without costs
        for gen_idx in net.gen.index:
            # Check if this generator already has a cost function
            existing_costs = net.poly_cost[net.poly_cost['element'] == gen_idx]
            if existing_costs.empty:
                # Default quadratic cost function: 0.01*P^2 + 20*P + 0
                pp.create_poly_cost(net, element=gen_idx, et='gen',
                                   cp2_eur_per_mw2=0.01,    # Quadratic term
                                   cp1_eur_per_mw=20,       # Linear term  
                                   cp0_eur=0)               # Constant term
    
    elif cost_type == 'piecewise_linear':
        # Add piecewise linear costs for generators without costs
        for gen_idx in net.gen.index:
            # Check if this generator already has a cost function
            existing_costs = net.pwl_cost[net.pwl_cost['element'] == gen_idx]
            if existing_costs.empty:
                # Get generator capacity
                gen_max_p = net.gen.loc[gen_idx, 'max_p_mw'] if 'max_p_mw' in net.gen.columns else 100
                gen_min_p = net.gen.loc[gen_idx, 'min_p_mw'] if 'min_p_mw' in net.gen.columns else 0
                
                # Create simple 2-point piecewise linear cost
                # From min to max power with cost increasing from 15 to 25 $/MWh
                pp.create_pwl_cost(net, element=gen_idx, et='gen',
                                  points=[[gen_min_p, gen_min_p * 15],    # [P_min, Cost_min]
                                         [gen_max_p, gen_max_p * 25]])    # [P_max, Cost_max]


def process_diagnostic_data(net, diag_result_dict):
    """
    Process diagnostic data and convert element indices to user-friendly names
    """
    processed_diagnostic = {}
    
    # Process invalid values
    if 'invalid_values' in diag_result_dict:
        processed_invalid = {}
        invalid_data = diag_result_dict['invalid_values']
        
        # Handle different possible formats
        if isinstance(invalid_data, dict):
            for element_type, invalid_items in invalid_data.items():
                processed_items = []
                if isinstance(invalid_items, (list, tuple)):
                    for item in invalid_items:
                        if isinstance(item, (list, tuple)) and len(item) >= 4:
                            # Format: [element_index, parameter_name, current_value, constraint]
                            element_index = item[0]
                            parameter_name = item[1]
                            current_value = item[2]
                            constraint = item[3]
                            
                            # Get user-friendly name based on element type
                            element_id = get_element_display_name(net, element_type, element_index)
                            
                            # Create formatted message with element type and ID
                            element_type_display = element_type.capitalize()
                            if element_type == 'trafo':
                                element_type_display = 'Transformer'
                            elif element_type == 'trafo3w':
                                element_type_display = 'Three-Winding Transformer'
                            elif element_type == 'ext_grid':
                                element_type_display = 'External Grid'
                            elif element_type == 'gen':
                                element_type_display = 'Generator'
                            
                            formatted_item = f"{element_type_display} {element_id}: {parameter_name} = {current_value} (constraint: {constraint})"
                            processed_items.append(formatted_item)
                        else:
                            # Keep original format if not in expected format
                            processed_items.append(str(item))
                else:
                    processed_items.append(str(invalid_items))
                
                processed_invalid[element_type] = processed_items
        elif isinstance(invalid_data, (list, tuple)):
            processed_items = []
            for item in invalid_data:
                if isinstance(item, (list, tuple)) and len(item) >= 4:
                    element_index = item[0]
                    parameter_name = item[1]
                    current_value = item[2]
                    constraint = item[3]
                    element_id = get_element_display_name(net, 'unknown', element_index)
                    formatted_item = f"Element {element_id}: {parameter_name} = {current_value} (constraint: {constraint})"
                    processed_items.append(formatted_item)
                else:
                    processed_items.append(str(item))
            processed_invalid['general'] = processed_items
        else:
            processed_invalid['status'] = str(invalid_data)
        
        processed_diagnostic['invalid_values'] = processed_invalid
    
    # Process overload data
    if 'overload' in diag_result_dict:
        processed_overload = {}
        overload_data = diag_result_dict['overload']

        # Handle different possible formats of overload data
        if isinstance(overload_data, dict):
            # Expected format: dictionary with element types as keys
            for element_type, overload_items in overload_data.items():
                processed_items = []
                if isinstance(overload_items, (list, tuple)):
                    for item in overload_items:
                        if isinstance(item, (list, tuple)) and len(item) >= 2:
                            # Format: [element_index, loading_percent]
                            element_index = item[0]
                            loading_percent = item[1]

                            # Get user-friendly name
                            element_id = get_element_display_name(net, element_type, element_index)

                            # Create formatted message with element type and ID
                            element_type_display = element_type.capitalize()
                            if element_type == 'trafo':
                                element_type_display = 'Transformer'
                            elif element_type == 'trafo3w':
                                element_type_display = 'Three-Winding Transformer'
                            elif element_type == 'ext_grid':
                                element_type_display = 'External Grid'
                            elif element_type == 'gen':
                                element_type_display = 'Generator'

                            formatted_item = f"{element_type_display} {element_id}: Loading = {loading_percent}%"
                            processed_items.append(formatted_item)
                        else:
                            processed_items.append(str(item))
                else:
                    # If overload_items is not a list/tuple, just convert to string
                    processed_items.append(str(overload_items))

                processed_overload[element_type] = processed_items
        elif isinstance(overload_data, (list, tuple)):
            # Handle case where overload is a list directly
            processed_items = []
            for item in overload_data:
                if isinstance(item, (list, tuple)) and len(item) >= 2:
                    element_index = item[0]
                    loading_percent = item[1]
                    element_id = get_element_display_name(net, 'unknown', element_index)
                    formatted_item = f"Element {element_id}: Loading = {loading_percent}%"
                    processed_items.append(formatted_item)
                else:
                    processed_items.append(str(item))
            processed_overload['general'] = processed_items
        else:
            # Handle boolean or other single values
            processed_overload['status'] = str(overload_data)

        processed_diagnostic['overload'] = processed_overload
    
    # Process nominal voltage mismatches
    if 'nominal_voltages_dont_match' in diag_result_dict:
        processed_voltage = {}
        voltage_data = diag_result_dict['nominal_voltages_dont_match']

        # Handle different possible formats
        if isinstance(voltage_data, dict):
            for element_type, voltage_items in voltage_data.items():
                processed_items = []
                if isinstance(voltage_items, (list, tuple)):
                    for item in voltage_items:
                        if isinstance(item, (list, tuple)) and len(item) >= 2:
                            # Format: [element_index, voltage_info]
                            element_index = item[0]
                            voltage_info = item[1]

                            # Get user-friendly name
                            element_id = get_element_display_name(net, element_type, element_index)

                            # Create formatted message with element type and ID
                            element_type_display = element_type.capitalize()
                            if element_type == 'trafo':
                                element_type_display = 'Transformer'
                            elif element_type == 'trafo3w':
                                element_type_display = 'Three-Winding Transformer'
                            elif element_type == 'ext_grid':
                                element_type_display = 'External Grid'
                            elif element_type == 'gen':
                                element_type_display = 'Generator'

                            formatted_item = f"{element_type_display} {element_id}: {voltage_info}"
                            processed_items.append(formatted_item)
                        else:
                            processed_items.append(str(item))
                else:
                    processed_items.append(str(voltage_items))

                processed_voltage[element_type] = processed_items
        elif isinstance(voltage_data, (list, tuple)):
            processed_items = []
            for item in voltage_data:
                if isinstance(item, (list, tuple)) and len(item) >= 2:
                    element_index = item[0]
                    voltage_info = item[1]
                    element_id = get_element_display_name(net, 'unknown', element_index)
                    formatted_item = f"Element {element_id}: {voltage_info}"
                    processed_items.append(formatted_item)
                else:
                    processed_items.append(str(item))
            processed_voltage['general'] = processed_items
        else:
            processed_voltage['status'] = str(voltage_data)

        processed_diagnostic['nominal_voltages_dont_match'] = processed_voltage
    
    # Add other diagnostic data as-is
    for key, value in diag_result_dict.items():
        if key not in ['invalid_values', 'overload', 'nominal_voltages_dont_match']:
            processed_diagnostic[key] = value
    
    return processed_diagnostic

def controller_simulation(net, controller_params):
    """
    Run controller simulation using multiconductor's control framework.
    Uses run_pf with run_control=True to execute tap changer controllers.
    """
    from multiconductor.pycci.cci_powerflow import run_pf, LoadflowNotConverged

    try:
        # Run power flow with control loop
        run_pf(net, run_control=True)

        # Collect results from multiindex DataFrames
        def _sf_val(val, default=0.0):
            try:
                v = float(val)
                return v if not math.isnan(v) and not math.isinf(v) else default
            except (ValueError, TypeError):
                return default

        def _lookup(net, table_name, base_idx):
            tbl = getattr(net, table_name, None)
            name_val = ''
            if tbl is not None and not tbl.empty:
                try:
                    if isinstance(tbl.index, pd.MultiIndex):
                        mask = tbl.index.get_level_values(0) == base_idx
                        if mask.any() and 'name' in tbl.columns:
                            name_val = str(tbl.loc[mask].iloc[0]['name'])
                    elif base_idx in tbl.index and 'name' in tbl.columns:
                        name_val = str(tbl.at[base_idx, 'name'])
                except (KeyError, IndexError, TypeError):
                    pass
            ufn = getattr(net, 'user_friendly_names', {}).get(name_val, '')
            display = f"{ufn} ({name_val})" if ufn and ufn != name_val else (name_val or f"{table_name}_{base_idx}")
            return display, name_val or str(base_idx)

        busbars = []
        if hasattr(net, 'res_bus') and not net.res_bus.empty:
            for bus_idx in net.res_bus.index.get_level_values(0).unique():
                bus_data = net.res_bus.loc[bus_idx]
                if isinstance(bus_data, pd.DataFrame):
                    phase_data = bus_data.loc[bus_data.index.isin([1, 2, 3])]
                else:
                    phase_data = bus_data
                if hasattr(phase_data, 'empty') and phase_data.empty:
                    continue
                vm_pu = float(np.nanmean(phase_data['vm_pu'].values)) if isinstance(phase_data, pd.DataFrame) else _sf_val(phase_data.get('vm_pu', 1.0))
                va_degree = float(phase_data['va_degree'].values[0]) if isinstance(phase_data, pd.DataFrame) and len(phase_data) > 0 else 0.0
                p_mw = float(np.nansum(phase_data['p_mw'].values)) if isinstance(phase_data, pd.DataFrame) and 'p_mw' in phase_data.columns else 0.0
                q_mvar = float(np.nansum(phase_data['q_mvar'].values)) if isinstance(phase_data, pd.DataFrame) and 'q_mvar' in phase_data.columns else 0.0
                display_name, id_val = _lookup(net, 'bus', bus_idx)
                busbars.append({
                    'name': display_name, 'id': id_val,
                    'vm_pu': _sf_val(vm_pu), 'va_degree': _sf_val(va_degree),
                    'p_mw': _sf_val(p_mw), 'q_mvar': _sf_val(q_mvar),
                })

        lines = []
        if hasattr(net, 'res_line') and not net.res_line.empty:
            line_top = net.res_line.index.get_level_values(0).unique() if isinstance(net.res_line.index, pd.MultiIndex) else net.res_line.index
            for lidx in line_top:
                if isinstance(net.res_line.index, pd.MultiIndex):
                    ldata = net.res_line.loc[lidx]
                    p_from = float(np.nansum(ldata['p_from_mw'].values)) if 'p_from_mw' in ldata.columns else 0.0
                    q_from = float(np.nansum(ldata['q_from_mvar'].values)) if 'q_from_mvar' in ldata.columns else 0.0
                    p_to = float(np.nansum(ldata['p_to_mw'].values)) if 'p_to_mw' in ldata.columns else 0.0
                    q_to = float(np.nansum(ldata['q_to_mvar'].values)) if 'q_to_mvar' in ldata.columns else 0.0
                    i_from = float(np.nanmax(ldata['i_from_ka'].values)) if 'i_from_ka' in ldata.columns else 0.0
                    i_to = float(np.nanmax(ldata['i_to_ka'].values)) if 'i_to_ka' in ldata.columns else 0.0
                    loading = float(np.nanmax(ldata['loading_percent'].values)) if 'loading_percent' in ldata.columns else 0.0
                else:
                    row = net.res_line.loc[lidx]
                    p_from = _sf_val(row.get('p_from_mw', 0))
                    q_from = _sf_val(row.get('q_from_mvar', 0))
                    p_to = _sf_val(row.get('p_to_mw', 0))
                    q_to = _sf_val(row.get('q_to_mvar', 0))
                    i_from = _sf_val(row.get('i_from_ka', 0))
                    i_to = _sf_val(row.get('i_to_ka', 0))
                    loading = _sf_val(row.get('loading_percent', 0))
                display_name, id_val = _lookup(net, 'line', lidx)
                lines.append({
                    'name': display_name, 'id': id_val,
                    'p_from_mw': _sf_val(p_from), 'q_from_mvar': _sf_val(q_from),
                    'p_to_mw': _sf_val(p_to), 'q_to_mvar': _sf_val(q_to),
                    'i_from_ka': _sf_val(i_from), 'i_to_ka': _sf_val(i_to),
                    'loading_percent': _sf_val(loading),
                })

        converged = getattr(net, 'converged', True)
        control_steps = getattr(net, '_control_steps', 0)

        return {
            'controller_converged': bool(converged),
            'controller_status': [{'controller_type': 'MulticonductorControl', 'active': True, 'steps': control_steps}],
            'busbars': busbars,
            'lines': lines,
            'generators': [],
            'loads': [],
        }

    except Exception as e:
        return {
            "error": True,
            "message": "Controller simulation failed",
            "exception": str(e),
            "diagnostic": {"general_error": str(e)}
        }


def time_series_simulation(net, timeseries_params):
    """
    Run time series simulation using multiconductor power flow.
    Runs sequential power flows with time-varying load/generation profiles.
    """
    from multiconductor.pycci.cci_powerflow import run_pf, LoadflowNotConverged

    try:
        time_steps = int(timeseries_params.get('time_steps', 24))
        load_profile = timeseries_params.get('load_profile', 'constant')
        generation_profile = timeseries_params.get('generation_profile', 'constant')
        
        import datetime
        import random
        time_stamps = [datetime.datetime(2024, 1, 1, hour=h % 24) for h in range(time_steps)]

        # Create load profiles
        if load_profile == 'daily':
            base_lp = [0.3, 0.25, 0.2, 0.15, 0.2, 0.4, 0.7, 0.9, 1.0, 1.1, 1.05, 1.0,
                       0.95, 1.0, 1.05, 1.1, 1.0, 0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.35]
            load_profile_values = [max(0.1, min(1.3, base_lp[i % 24] + random.Random(42 + i).uniform(-0.2, 0.2))) for i in range(time_steps)]
        elif load_profile == 'industrial':
            base_lp = [0.1, 0.05, 0.05, 0.05, 0.1, 0.2, 0.6, 0.9, 1.0, 1.0, 1.0, 1.0,
                       1.0, 1.0, 1.0, 1.0, 1.0, 0.9, 0.7, 0.5, 0.3, 0.2, 0.1, 0.05]
            load_profile_values = [max(0.02, min(1.1, base_lp[i % 24] + random.Random(42 + i).uniform(-0.1, 0.1))) for i in range(time_steps)]
        else:
            load_profile_values = [max(0.7, min(1.3, 1.0 + random.Random(42 + i).uniform(-0.15, 0.15))) for i in range(time_steps)]

        # Create generation profiles
        if generation_profile == 'solar':
            base_gp = [0, 0, 0, 0, 0, 0, 0.05, 0.2, 0.5, 0.8, 0.95, 1.0,
                       1.0, 0.95, 0.8, 0.5, 0.2, 0.05, 0, 0, 0, 0, 0, 0]
            gen_profile_values = [max(0, min(1.2, base_gp[i % 24] * (random.Random(42 + i).uniform(0.7, 1.1) if base_gp[i % 24] > 0.3 else 1.0))) for i in range(time_steps)]
        elif generation_profile == 'wind':
            gen_profile_values = [max(0.1, min(1.1, (0.5 + 0.5 * math.sin(2 * math.pi * (i % 24) / 24)) * random.Random(42 + i).uniform(0.6, 1.4))) for i in range(time_steps)]
        else:
            gen_profile_values = [max(0.6, min(1.4, 1.0 + random.Random(42 + i).uniform(-0.2, 0.2))) for i in range(time_steps)]

        # Save original values from multiindex DataFrames
        orig_load_p = net.asymmetric_load['p_mw'].copy() if hasattr(net, 'asymmetric_load') and not net.asymmetric_load.empty else None
        orig_load_q = net.asymmetric_load['q_mvar'].copy() if hasattr(net, 'asymmetric_load') and not net.asymmetric_load.empty else None
        orig_sgen_p = net.asymmetric_sgen['p_mw'].copy() if hasattr(net, 'asymmetric_sgen') and not net.asymmetric_sgen.empty else None
        orig_sgen_q = net.asymmetric_sgen['q_mvar'].copy() if hasattr(net, 'asymmetric_sgen') and not net.asymmetric_sgen.empty else None

        all_results = []
        for t in range(time_steps):
            rng = random.Random(42 + t)
            load_scale = load_profile_values[t % len(load_profile_values)]
            gen_scale = gen_profile_values[t % len(gen_profile_values)]

            if orig_load_p is not None:
                pf_var = 1.0 + rng.uniform(-0.2, 0.2)
                net.asymmetric_load['p_mw'] = orig_load_p * load_scale
                net.asymmetric_load['q_mvar'] = orig_load_q * load_scale * pf_var
            if orig_sgen_p is not None:
                net.asymmetric_sgen['p_mw'] = orig_sgen_p * gen_scale
                if orig_sgen_q is not None:
                    net.asymmetric_sgen['q_mvar'] = orig_sgen_q * gen_scale

            try:
                run_pf(net)
                converged = getattr(net.model, 'solved', True) if hasattr(net, 'model') else True
            except (LoadflowNotConverged, Exception):
                converged = False

            all_results.append({
                'time_step': t,
                'converged': converged,
                'bus_results': net.res_bus.copy() if hasattr(net, 'res_bus') and not net.res_bus.empty else pd.DataFrame(),
                'line_results': net.res_line.copy() if hasattr(net, 'res_line') and not net.res_line.empty else pd.DataFrame(),
            })

        # Restore original values
        if orig_load_p is not None:
            net.asymmetric_load['p_mw'] = orig_load_p
            net.asymmetric_load['q_mvar'] = orig_load_q
        if orig_sgen_p is not None:
            net.asymmetric_sgen['p_mw'] = orig_sgen_p
            if orig_sgen_q is not None:
                net.asymmetric_sgen['q_mvar'] = orig_sgen_q

        # Collect time series results
        all_busbars = []
        all_lines = []
        for result_step in all_results:
            t_step = result_step['time_step']
            bus_res = result_step['bus_results']
            line_res = result_step['line_results']

            if not bus_res.empty:
                for bus_idx in bus_res.index.get_level_values(0).unique():
                    bus_data = bus_res.loc[bus_idx]
                    if isinstance(bus_data, pd.DataFrame):
                        phase_data = bus_data.loc[bus_data.index.isin([1, 2, 3])]
                    else:
                        phase_data = bus_data
                    if hasattr(phase_data, 'empty') and phase_data.empty:
                        continue
                    vm_pu = float(np.nanmean(phase_data['vm_pu'].values)) if isinstance(phase_data, pd.DataFrame) else safe_float(phase_data.get('vm_pu', 1.0))
                    va_degree = float(phase_data['va_degree'].values[0]) if isinstance(phase_data, pd.DataFrame) and len(phase_data) > 0 else 0.0
                    display_name = get_element_display_name(net, 'bus', bus_idx)
                    all_busbars.append({
                        'name': display_name, 'id': str(bus_idx),
                        'time_step': t_step, 'vm_pu': safe_float(vm_pu), 'va_degree': safe_float(va_degree),
                        'p_mw': 0.0, 'q_mvar': 0.0,
                    })

            if not line_res.empty:
                line_top = line_res.index.get_level_values(0).unique() if isinstance(line_res.index, pd.MultiIndex) else line_res.index
                for lidx in line_top:
                    if isinstance(line_res.index, pd.MultiIndex):
                        ldata = line_res.loc[lidx]
                        loading = float(np.nanmax(ldata['loading_percent'].values)) if 'loading_percent' in ldata.columns else 0.0
                        p_from = float(np.nansum(ldata['p_from_mw'].values)) if 'p_from_mw' in ldata.columns else 0.0
                        p_to = float(np.nansum(ldata['p_to_mw'].values)) if 'p_to_mw' in ldata.columns else 0.0
                    else:
                        row = line_res.loc[lidx]
                        loading = safe_float(row.get('loading_percent', 0))
                        p_from = safe_float(row.get('p_from_mw', 0))
                        p_to = safe_float(row.get('p_to_mw', 0))
                    display_name = get_element_display_name(net, 'line', lidx)
                    all_lines.append({
                        'name': display_name, 'id': str(lidx),
                        'time_step': t_step, 'loading_percent': safe_float(loading),
                        'p_from_mw': safe_float(p_from), 'p_to_mw': safe_float(p_to),
                    })

        timeseries_converged = all(r['converged'] for r in all_results)

        return {
            'timeseries_converged': timeseries_converged,
            'time_steps': time_steps,
            'busbars': all_busbars,
            'lines': all_lines,
            'voltage_statistics': {},
            'loading_statistics': {},
            'time_stamps': [str(ts) for ts in time_stamps]
        }

    except Exception as e:
        return {
            "error": True,
            "message": "Time series simulation failed",
            "exception": str(e),
            "diagnostic": {"general_error": str(e)}
        }


class BESSControlForTargetBus:
    """
    Controller that adjusts BESS power to achieve target P and Q at Point of Coupling (POC).
    Uses iterative approach with multiconductor power flow.
    """
    def __init__(self, net, element_index, target_p_mw, target_q_mvar, poc_bus_idx,
                 kp_p=0.5, kp_q=0.5, max_p_mw=28.0, max_q_mvar=28.0, tolerance=1e-3,
                 **kwargs):
        self.element_index = element_index
        self.target_p_mw = target_p_mw
        self.target_q_mvar = target_q_mvar
        self.poc_bus_idx = poc_bus_idx
        self.kp_p = kp_p
        self.kp_q = kp_q
        self.max_p_mw = max_p_mw
        self.max_q_mvar = max_q_mvar
        self.tolerance = tolerance

        initial_p = -target_p_mw * 1.05
        initial_q = -target_q_mvar * 1.05
        self.p_mw = np.clip(initial_p, -max_p_mw, max_p_mw)
        self.q_mvar = np.clip(initial_q, -max_q_mvar, max_q_mvar)
        self.applied = False
        self.iteration = 0
        self.converged = False

    def control_step(self, net):
        from multiconductor.pycci.cci_powerflow import run_pf, LoadflowNotConverged

        # Set BESS power on the asymmetric_sgen element (storage modeled as sgen)
        eidx = self.element_index
        if hasattr(net, 'asymmetric_sgen') and not net.asymmetric_sgen.empty:
            if isinstance(net.asymmetric_sgen.index, pd.MultiIndex):
                mask = net.asymmetric_sgen.index.get_level_values(0) == eidx
                if mask.any():
                    net.asymmetric_sgen.loc[mask, 'p_mw'] = self.p_mw / mask.sum()
                    net.asymmetric_sgen.loc[mask, 'q_mvar'] = self.q_mvar / mask.sum()
            else:
                net.asymmetric_sgen.at[eidx, 'p_mw'] = self.p_mw
                net.asymmetric_sgen.at[eidx, 'q_mvar'] = self.q_mvar

        try:
            run_pf(net)
        except (LoadflowNotConverged, Exception):
            self.applied = True
            return

        # Get current P and Q at POC from res_bus (sum phases 1-3)
        current_p = 0.0
        current_q = 0.0
        if hasattr(net, 'res_bus') and not net.res_bus.empty:
            for ph in [1, 2, 3]:
                key = (self.poc_bus_idx, ph)
                if key in net.res_bus.index:
                    current_p += float(net.res_bus.loc[key, 'p_mw'])
                    current_q += float(net.res_bus.loc[key, 'q_mvar'])
        current_p = -current_p  # Convention: positive = export
        current_q = -current_q

        error_p = self.target_p_mw - current_p
        error_q = self.target_q_mvar - current_q

        if abs(error_p) < self.tolerance and abs(error_q) < self.tolerance:
            self.converged = True
        else:
            damping = 0.5
            self.p_mw += -self.kp_p * error_p * damping
            self.q_mvar += -self.kp_q * error_q * damping
            self.p_mw = np.clip(self.p_mw, -self.max_p_mw, self.max_p_mw)
            self.q_mvar = np.clip(self.q_mvar, -self.max_q_mvar, self.max_q_mvar)

        self.iteration += 1
        self.applied = True


def bess_sizing(net, bess_params):
    """
    Calculate required BESS power using iterative controller approach.
    
    Uses pandapower's control framework with BESSControlForTargetBus controller
    that iteratively adjusts BESS power until target P/Q at POC is achieved.
    
    Parameters:
    -----------
    net : pandapower network
        The network object
    bess_params : dict
        Dictionary containing:
        - storageId: ID of the storage element (from frontend)
        - pocBusbarId: ID of the POC busbar (from frontend)
        - targetP: Target active power at POC (MW)
        - targetQ: Target reactive power at POC (Mvar)
        - tolerance: Convergence tolerance (default: 0.001)
        - maxIterations: Maximum control iterations (default: 50)
        - kpP: Proportional gain for active power control (default: 0.5)
        - kpQ: Proportional gain for reactive power control (default: 0.5)
        - frequency: Network frequency (default: 50)
        - algorithm: Power flow algorithm (default: 'nr')
        
    Returns:
    --------
    str : JSON string with results
    """
    try:
        # Extract parameters
        storage_id = bess_params.get('storageId')
        poc_busbar_id = bess_params.get('pocBusbarId')
        target_p = float(bess_params.get('targetP', 0.0))
        target_q = float(bess_params.get('targetQ', 0.0))
        tolerance = float(bess_params.get('tolerance', 0.001))
        max_iterations = int(bess_params.get('maxIterations', 50))
        kp_p = float(bess_params.get('kpP', 0.5))
        kp_q = float(bess_params.get('kpQ', 0.5))
        
        # Find storage element by ID (match with busbar name)
        storage_idx = None
        for idx in net.storage.index:
            # Try to match by name or bus
            storage_name = net.storage.at[idx, 'name'] if 'name' in net.storage.columns else None
            storage_bus = net.storage.at[idx, 'bus']
            
            # Match by storage ID (could be name or bus index)
            if str(storage_id) == str(storage_name) or str(storage_id) == str(storage_bus):
                storage_idx = idx
                break
        
        if storage_idx is None:
            # Fallback: use first storage element
            if len(net.storage) > 0:
                storage_idx = net.storage.index[0]
            else:
                return json.dumps({
                    'error': 'No storage element found in network',
                    'bess_p_mw': None,
                    'bess_q_mvar': None,
                    'bess_s_mva': None,
                    'achieved_p_mw': None,
                    'achieved_q_mvar': None,
                    'error_p_mw': None,
                    'error_q_mvar': None,
                    'converged': False,
                    'iterations': 0
                })
        
        # Find POC bus by ID (match with busbar name)
        poc_bus_idx = None
        for idx in net.bus.index:
            bus_name = net.bus.at[idx, 'name'] if 'name' in net.bus.columns else None
            
            # Match by POC busbar ID
            if str(poc_busbar_id) == str(bus_name) or str(poc_busbar_id) == str(idx):
                poc_bus_idx = idx
                break
        
        if poc_bus_idx is None:
            # Fallback: use first bus (usually external grid bus)
            if len(net.bus) > 0:
                poc_bus_idx = net.bus.index[0]
            else:
                return json.dumps({
                    'error': 'No POC bus found in network',
                    'bess_p_mw': None,
                    'bess_q_mvar': None,
                    'bess_s_mva': None,
                    'achieved_p_mw': None,
                    'achieved_q_mvar': None,
                    'error_p_mw': None,
                    'error_q_mvar': None,
                    'converged': False,
                    'iterations': 0
                })
        
        # Get storage bus index
        bess_bus_idx = net.storage.at[storage_idx, 'bus']
        
        # Validate network configuration
        # Check if POC bus has an external grid
        ext_grid_at_poc = False
        for idx in net.ext_grid.index:
            if net.ext_grid.at[idx, 'bus'] == poc_bus_idx:
                ext_grid_at_poc = True
                break
        
        if not ext_grid_at_poc:
            print(f"WARNING: POC bus {poc_bus_idx} does not have an external grid!")
            print(f"External grid is at bus {net.ext_grid.at[net.ext_grid.index[0], 'bus']}")
        
        # Get storage limits from network
        max_p_mw = abs(net.storage.at[storage_idx, 'sn_mva']) if 'sn_mva' in net.storage.columns else 28.0
        max_q_mvar = abs(net.storage.at[storage_idx, 'sn_mva']) if 'sn_mva' in net.storage.columns else 28.0
        
        print(f"=== BESS SIZING STARTED ===")
        print(f"Storage: idx={storage_idx}, bus={bess_bus_idx}, max_P={max_p_mw:.1f} MW, max_Q={max_q_mvar:.1f} Mvar")
        print(f"POC: bus_idx={poc_bus_idx}, has_ext_grid={ext_grid_at_poc}")
        print(f"Target: P={target_p:.3f} MW, Q={target_q:.3f} Mvar")
        print(f"Control gains: kp_P={kp_p}, kp_Q={kp_q}, max_iter={max_iterations}, tolerance={tolerance}")
        
        # Create a copy of the network
        net_ctrl = deepcopy(net)
        
        # Create controller (using EXACT notebook algorithm)
        bess_ctrl = BESSControlForTargetBus(
            net_ctrl, storage_idx, target_p, target_q, poc_bus_idx,
            kp_p=kp_p, kp_q=kp_q, max_p_mw=max_p_mw, max_q_mvar=max_q_mvar,
            tolerance=tolerance
        )
        
        # Run iterative control loop
        for iteration in range(max_iterations):
            bess_ctrl.applied = False
            # Call control_step which will run power flow and adjust BESS power
            bess_ctrl.control_step(net_ctrl)
            if bess_ctrl.converged:
                break
        
        # Get final results
        ext_grid_idx = net_ctrl.ext_grid.index[0]
        achieved_p = -net_ctrl.res_ext_grid.at[ext_grid_idx, 'p_mw']
        achieved_q = -net_ctrl.res_ext_grid.at[ext_grid_idx, 'q_mvar']
        
        # Calculate apparent power
        bess_s_mva = np.sqrt(bess_ctrl.p_mw**2 + bess_ctrl.q_mvar**2)
        
        error_p_final = achieved_p - target_p
        error_q_final = achieved_q - target_q
        
        print(f"\n=== BESS SIZING RESULTS ===")
        print(f"Converged: {'YES' if bess_ctrl.converged else 'NO'}")
        print(f"Iterations: {bess_ctrl.iteration}")
        print(f"Final BESS: P={bess_ctrl.p_mw:.3f} MW, Q={bess_ctrl.q_mvar:.3f} Mvar, S={bess_s_mva:.3f} MVA")
        print(f"Achieved POC: P={achieved_p:.3f} MW, Q={achieved_q:.3f} Mvar")
        print(f"Final errors: P={error_p_final:.6f} MW, Q={error_q_final:.6f} Mvar")
        
        if not bess_ctrl.converged:
            print("\nPossible reasons for non-convergence:")
            print("1. Network might be too complex or have numerical issues")
            print("2. Target might be outside BESS capability")
            print("3. POC bus might not be properly connected to external grid")
            print("4. Try increasing maxIterations or adjusting gains (kpP, kpQ)")
        
        # Prepare response
        result = {
            'bess_p_mw': float(bess_ctrl.p_mw),
            'bess_q_mvar': float(bess_ctrl.q_mvar),
            'bess_s_mva': float(bess_s_mva),
            'achieved_p_mw': float(achieved_p),
            'achieved_q_mvar': float(achieved_q),
            'error_p_mw': float(error_p_final),
            'error_q_mvar': float(error_q_final),
            'converged': bool(bess_ctrl.converged),
            'iterations': int(bess_ctrl.iteration)
        }
        
        return json.dumps(result)
        
    except Exception as e:
        import traceback
        error_msg = f"BESS sizing calculation failed: {str(e)}"
        print(error_msg)
        print(traceback.format_exc())
        
        return json.dumps({
            'error': error_msg,
            'bess_p_mw': None,
            'bess_q_mvar': None,
            'bess_s_mva': None,
            'achieved_p_mw': None,
            'achieved_q_mvar': None,
            'error_p_mw': None,
            'error_q_mvar': None,
            'converged': False,
            'iterations': 0
        })


def _economic_get_month_index(time_steps):
    """Return month index (0=Jan .. 11=Dec) for each hour. Assumes hour 0 = Jan 1 00:00."""
    days_per_month = np.array([31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31])
    cumulative_days = np.cumsum(np.concatenate([[0], days_per_month]))
    t_arr = np.arange(time_steps)
    day_of_year = t_arr // 24
    day_of_year = np.minimum(day_of_year, 365)
    month_idx = np.searchsorted(cumulative_days[1:], day_of_year, side='right')
    return np.minimum(month_idx, 11)


def _economic_get_load_profile(load_profile, time_steps):
    """Return load scaling factors for each hour (0..time_steps-1). Yearly profiles with daily + monthly variation."""
    base_24 = {
        'daily': np.array([0.3, 0.25, 0.2, 0.15, 0.2, 0.4, 0.7, 0.9, 1.0, 1.1, 1.05, 1.0,
                          0.95, 1.0, 1.05, 1.1, 1.0, 0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.35]),
        'industrial': np.array([0.1, 0.05, 0.05, 0.05, 0.1, 0.2, 0.6, 0.9, 1.0, 1.0, 1.0, 1.0,
                               1.0, 1.0, 1.0, 1.0, 1.0, 0.9, 0.7, 0.5, 0.3, 0.2, 0.1, 0.05]),
    }
    t_arr = np.arange(time_steps)
    hour_arr = t_arr % 24
    month_idx = _economic_get_month_index(time_steps)
    if load_profile == 'daily':
        base = base_24['daily']
        month_factor = np.array([1.15, 1.1, 1.0, 0.85, 0.8, 0.9, 1.0, 0.95, 0.9, 0.95, 1.05, 1.1])
    elif load_profile == 'industrial':
        base = base_24['industrial']
        month_factor = np.array([1.02, 0.98, 1.0, 1.0, 1.0, 0.98, 0.95, 0.96, 1.0, 1.02, 1.0, 0.99])
    else:
        base = np.ones(24)
        month_factor = np.ones(12)
    daily_val = base[hour_arr]
    monthly_val = month_factor[month_idx]
    val = daily_val * monthly_val
    rng = np.random.RandomState(42)
    variation = rng.uniform(-0.1, 0.1, size=time_steps)
    out = np.clip(val + variation, 0.1, 1.3)
    return out


def _economic_get_generation_profile(generation_profile, time_steps):
    """Return generation scaling factors. Yearly profiles: daily pattern × monthly seasonal factor."""
    t_arr = np.arange(time_steps)
    hour_arr = t_arr % 24
    month_idx = _economic_get_month_index(time_steps)
    rng = np.random.RandomState(42)

    if generation_profile == 'solar':
        base_24 = np.array([0, 0, 0, 0, 0, 0, 0.05, 0.2, 0.5, 0.8, 0.95, 1.0,
                            1.0, 0.95, 0.8, 0.5, 0.2, 0.05, 0, 0, 0, 0, 0, 0])
        daily_val = base_24[hour_arr]
        month_factor = np.array([0.25, 0.35, 0.55, 0.75, 0.9, 1.0, 0.95, 0.85, 0.65, 0.45, 0.3, 0.22])
        monthly_val = month_factor[month_idx]
        val = daily_val * monthly_val
        mult = rng.uniform(0.85, 1.0, size=time_steps)
        val = np.where(val > 0.2, val * mult, val)
        out = np.clip(val, 0, 1.0)
    elif generation_profile == 'onshore_wind':
        base_24 = 0.5 + 0.4 * np.sin(2 * np.pi * (hour_arr - 6) / 24)
        month_factor = np.array([1.15, 1.1, 1.0, 0.85, 0.7, 0.6, 0.55, 0.6, 0.75, 0.95, 1.05, 1.15])
        val = base_24 * month_factor[month_idx]
        variation = rng.uniform(0.7, 1.25, size=time_steps)
        out = np.clip(val * variation, 0.05, 1.15)
    elif generation_profile == 'offshore_wind':
        base_24 = 0.7 + 0.2 * np.sin(2 * np.pi * (hour_arr - 4) / 24)
        month_factor = np.array([1.0, 0.96, 0.88, 0.75, 0.63, 0.54, 0.5, 0.54, 0.67, 0.83, 0.92, 1.0])
        val = base_24 * month_factor[month_idx]
        variation = rng.uniform(0.9, 1.0, size=time_steps)
        out = np.clip(val * variation, 0.25, 1.0)
    elif generation_profile == 'wind':
        base_24 = 0.55 + 0.4 * np.sin(2 * np.pi * (hour_arr - 5) / 24)
        month_factor = np.array([1.12, 1.08, 1.0, 0.88, 0.72, 0.62, 0.58, 0.62, 0.78, 0.98, 1.05, 1.12])
        val = base_24 * month_factor[month_idx]
        variation = rng.uniform(0.7, 1.3, size=time_steps)
        out = np.clip(val * variation, 0.08, 1.12)
    elif generation_profile == 'constant':
        out = np.ones(time_steps, dtype=float)
    else:
        variation = rng.uniform(-0.15, 0.15, size=time_steps)
        out = np.clip(1.0 + variation, 0.8, 1.0)
    return out


def _economic_get_loss_mw(net):
    """Return total active power loss (MW) from pandapower results."""
    loss = 0.0
    if hasattr(net, 'res_line') and not net.res_line.empty:
        loss += float(net.res_line['pl_mw'].sum())
    if hasattr(net, 'res_trafo') and not net.res_trafo.empty:
        loss += float(net.res_trafo['pl_mw'].sum())
    if hasattr(net, 'res_trafo3w') and not net.res_trafo3w.empty:
        loss += float(net.res_trafo3w['pl_mw'].sum())
    if hasattr(net, 'res_impedance') and not net.res_impedance.empty:
        loss += float(net.res_impedance['pl_mw'].sum())
    if hasattr(net, 'res_dcline') and not net.res_dcline.empty:
        loss += float(net.res_dcline['pl_mw'].sum())
    return loss


def economic_analysis(net, in_data, params):
    """
    Calculate CAPEX (total capital expenditure), power losses, and electrical energy losses.
    
    Parameters:
    -----------
    net : pandapower network
        The network object (after create_busbars and create_other_elements)
    in_data : dict
        Full request data with all elements (keys 0, 1, 2, ...)
    params : dict
        Economic analysis parameters: frequency, currency, algorithm, init,
        include_energy_loss, use_generation_profile, time_steps, load_profile,
        generation_profile, energy_price_per_mwh.
        
    Returns:
    --------
    dict : Results with total_capex, total_power_losses_mw, total_energy_losses_mwh (optional),
           energy_loss_cost (optional), capex_breakdown, power_losses_breakdown, currency
    """
    try:
        currency = params.get('currency', 'EUR').upper()
        
        algorithm = params.get('algorithm', 'nr')
        calculate_voltage_angles = params.get('calculate_voltage_angles', 'auto')
        init = params.get('init', 'dc')
        use_generation_profile = params.get('use_generation_profile', False)
        time_steps = max(1, min(8760, int(params.get('time_steps', 8760))))
        calculation_mode = params.get('calculation_mode', 'full')
        load_profile = params.get('load_profile', 'constant')
        generation_profile = params.get('generation_profile', 'constant')
        energy_price = params.get('energy_price_per_mwh')
        energy_price_currency = params.get('energy_price_currency', 'EUR')
        if energy_price is not None:
            try:
                energy_price = float(energy_price)
            except (TypeError, ValueError):
                energy_price = None
        
        from multiconductor.pycci.cci_powerflow import run_pf as _econ_run_pf
        try:
            _econ_run_pf(net)
        except Exception as pf_err:
            return {
                'error': f'Power flow failed: {str(pf_err)}',
                'total_capex': 0,
                'total_power_losses_mw': 0,
                'total_energy_losses_mwh': None,
                'energy_loss_cost': None,
                'capex_breakdown': [],
                'power_losses_breakdown': [],
                'currency': currency
            }
        
        # Collect CAPEX from in_data - iterate over all elements
        capex_breakdown = []
        total_capex = 0.0
        for x in in_data:
            elem = in_data[x]
            if not isinstance(elem, dict):
                continue
            typ = elem.get('typ', '')
            if 'Parameters' in typ or typ == 'simulationParameters':
                continue
            
            cost_per_unit = 0.0
            if elem.get('cost_per_unit_by_currency'):
                try:
                    import json
                    by_curr = elem.get('cost_per_unit_by_currency')
                    if isinstance(by_curr, str):
                        by_curr = json.loads(by_curr)
                    if isinstance(by_curr, dict) and currency in by_curr:
                        cost_per_unit = float(by_curr.get(currency, 0) or 0)
                    elif isinstance(by_curr, (int, float)) and not isinstance(by_curr, bool):
                        cost_per_unit = float(by_curr)
                except (ValueError, TypeError, Exception):
                    pass
            
            if cost_per_unit > 0:
                # Multiply by quantity for elements where cost is per unit (e.g. per km for lines)
                quantity = 1.0
                if 'Line' in typ or 'line' in typ.lower():
                    length_km = float(elem.get('length_km', 1) or 1)
                    parallel = float(elem.get('parallel', 1) or 1)
                    quantity = length_km * parallel
                elif 'Transformer' in typ or 'trafo' in typ.lower():
                    parallel = float(elem.get('parallel', 1) or 1)
                    quantity = parallel
                cost_val = cost_per_unit * quantity
                name = elem.get('userFriendlyName', elem.get('name', elem.get('id', str(x))))
                capex_breakdown.append({
                    'element_type': typ,
                    'name': name,
                    'id': elem.get('id', str(x)),
                    'cost': round(cost_val, 2),
                    'currency': currency
                })
                total_capex += cost_val
        
        # Helper to resolve user-friendly name
        def _friendly_name(net, internal_name):
            return getattr(net, 'user_friendly_names', {}).get(str(internal_name), str(internal_name))

        # Collect power losses from multiconductor result DataFrames (multiindex)
        power_losses_breakdown = []
        total_power_losses_mw = 0.0

        def _extract_losses(net, res_table_name, elem_table_name, display_type):
            nonlocal total_power_losses_mw
            res_tbl = getattr(net, res_table_name, None)
            elem_tbl = getattr(net, elem_table_name, None)
            if res_tbl is None or res_tbl.empty:
                return
            # Group by level-0 for multiindex
            if isinstance(res_tbl.index, pd.MultiIndex):
                top_indices = res_tbl.index.get_level_values(0).unique()
            else:
                top_indices = res_tbl.index
            for idx in top_indices:
                if isinstance(res_tbl.index, pd.MultiIndex):
                    rdata = res_tbl.loc[idx]
                    pl_mw = float(np.nansum(rdata['pl_mw'].values)) if 'pl_mw' in rdata.columns else 0.0
                else:
                    pl_mw = float(res_tbl.at[idx, 'pl_mw']) if 'pl_mw' in res_tbl.columns else 0.0
                if pl_mw > 0:
                    internal = str(idx)
                    if elem_tbl is not None and not elem_tbl.empty:
                        if isinstance(elem_tbl.index, pd.MultiIndex):
                            mask = elem_tbl.index.get_level_values(0) == idx
                            if mask.any() and 'name' in elem_tbl.columns:
                                internal = str(elem_tbl.loc[mask].iloc[0]['name'])
                        elif idx in elem_tbl.index and 'name' in elem_tbl.columns:
                            internal = str(elem_tbl.at[idx, 'name'])
                    name = _friendly_name(net, internal)
                    power_losses_breakdown.append({'element_type': display_type, 'name': name, 'id': str(idx), 'pl_mw': pl_mw})
                    total_power_losses_mw += pl_mw

        _extract_losses(net, 'res_line', 'line', 'Line')
        _extract_losses(net, 'res_trafo', 'trafo1ph', 'Transformer')
        
        total_energy_losses_mwh = None
        energy_loss_cost = None
        energy_loss_period_hours = None
        
        if use_generation_profile:
            load_scale = _economic_get_load_profile(load_profile, time_steps)
            gen_scale = _economic_get_generation_profile(generation_profile, time_steps)
            orig_load_p = net.asymmetric_load['p_mw'].copy() if hasattr(net, 'asymmetric_load') and not net.asymmetric_load.empty else None
            orig_load_q = net.asymmetric_load['q_mvar'].copy() if hasattr(net, 'asymmetric_load') and not net.asymmetric_load.empty else None
            orig_sgen_p = net.asymmetric_sgen['p_mw'].copy() if hasattr(net, 'asymmetric_sgen') and not net.asymmetric_sgen.empty else None
            orig_sgen_q = net.asymmetric_sgen['q_mvar'].copy() if hasattr(net, 'asymmetric_sgen') and not net.asymmetric_sgen.empty and 'q_mvar' in net.asymmetric_sgen.columns else None

            # Simple approach: run power flow at sampled operating points
            gen_vals = np.linspace(0, 1, 21)
            loss_vals = np.zeros(21)
            for i, gs in enumerate(gen_vals):
                if orig_load_p is not None:
                    net.asymmetric_load['p_mw'] = orig_load_p
                    net.asymmetric_load['q_mvar'] = orig_load_q
                if orig_sgen_p is not None:
                    net.asymmetric_sgen['p_mw'] = orig_sgen_p * gs
                    if orig_sgen_q is not None:
                        net.asymmetric_sgen['q_mvar'] = orig_sgen_q * gs
                try:
                    _econ_run_pf(net)
                    loss_vals[i] = _economic_get_loss_mw(net)
                except Exception:
                    loss_vals[i] = 0.0
            losses_per_hour = np.interp(gen_scale, gen_vals, loss_vals)
            total_energy_mwh = float(np.sum(np.maximum(losses_per_hour, 0)))

            if orig_load_p is not None:
                net.asymmetric_load['p_mw'] = orig_load_p
                net.asymmetric_load['q_mvar'] = orig_load_q
            if orig_sgen_p is not None:
                net.asymmetric_sgen['p_mw'] = orig_sgen_p
                if orig_sgen_q is not None:
                    net.asymmetric_sgen['q_mvar'] = orig_sgen_q
            total_energy_losses_mwh = round(total_energy_mwh, 4)
            energy_loss_period_hours = time_steps
            if energy_price is not None and energy_price > 0:
                energy_loss_cost = round(total_energy_losses_mwh * energy_price, 2)
        
        result = {
            'total_capex': round(total_capex, 2),
            'total_power_losses_mw': round(total_power_losses_mw, 6),
            'capex_breakdown': capex_breakdown,
            'power_losses_breakdown': power_losses_breakdown,
            'currency': currency
        }
        if total_energy_losses_mwh is not None:
            lifetime_years = max(1, min(100, int(params.get('lifetime_years', 30))))
            result['total_energy_losses_mwh'] = total_energy_losses_mwh
            result['energy_loss_cost'] = energy_loss_cost
            result['energy_loss_cost_currency'] = energy_price_currency
            result['energy_loss_period_hours'] = energy_loss_period_hours
            result['time_steps'] = energy_loss_period_hours
            result['lifetime_years'] = lifetime_years
            result['generation_profile'] = generation_profile
            result['load_profile'] = load_profile
            result['calculation_mode'] = calculation_mode
            result['load_profile_values'] = load_scale.tolist()
            result['generation_profile_values'] = gen_scale.tolist()
        return result
        
    except Exception as e:
        import traceback
        error_msg = f"Economic analysis failed: {str(e)}"
        print(error_msg)
        print(traceback.format_exc())
        return {
            'error': error_msg,
            'total_capex': 0,
            'total_power_losses_mw': 0,
            'total_energy_losses_mwh': None,
            'energy_loss_cost': None,
            'capex_breakdown': [],
            'power_losses_breakdown': [],
            'currency': params.get('currency', 'EUR')
        }


def _rpc_q_curve_table_subset(qtbl, cid):
    """Rows matching id_q_capability_curve == cid (tolerant int/float/numpy types)."""
    try:
        cnum = int(np.floor(float(cid)))
    except (TypeError, ValueError):
        return qtbl.iloc[0:0]
    col = pd.to_numeric(qtbl['id_q_capability_curve'], errors='coerce')
    return qtbl.loc[col == cnum]


def _rpc_interp_sgen_pq_limits(net, sgen_idx, p_mw):
    """
    Interpolate (q_min_mvar, q_max_mvar) at p_mw from net.q_capability_curve_table for the
    characteristic linked to net.sgen row sgen_idx. Returns None if unavailable.
    """
    try:
        if not hasattr(net, 'sgen') or net.sgen.empty:
            return None
        if 'id_q_capability_characteristic' not in net.sgen.columns:
            return None
        cid = net.sgen.at[sgen_idx, 'id_q_capability_characteristic']
        if cid is None or (isinstance(cid, float) and pd.isna(cid)):
            return None
        qtbl = net.get('q_capability_curve_table', None)
        if qtbl is None or (hasattr(qtbl, 'empty') and qtbl.empty):
            return None
        if 'id_q_capability_curve' not in qtbl.columns:
            return None
        sub = _rpc_q_curve_table_subset(qtbl, cid)
        if len(sub) < 2:
            return None
        sub = sub.sort_values('p_mw')
        p = sub['p_mw'].astype(float).values
        qmin = sub['q_min_mvar'].astype(float).values
        qmax = sub['q_max_mvar'].astype(float).values
        p_m = float(p_mw)
        q_mi = float(np.interp(p_m, p, qmin))
        q_ma = float(np.interp(p_m, p, qmax))
        return (q_mi, q_ma)
    except Exception:
        return None


def _rpc_sgen_has_q_curve(net, sgen_idx):
    """True if this sgen row is linked to at least two points in q_capability_curve_table."""
    try:
        if not hasattr(net, 'sgen') or net.sgen.empty:
            return False
        if 'id_q_capability_characteristic' not in net.sgen.columns:
            return False
        cid = net.sgen.at[sgen_idx, 'id_q_capability_characteristic']
        if cid is None or (isinstance(cid, float) and pd.isna(cid)):
            return False
        qtbl = net.get('q_capability_curve_table', None)
        if qtbl is None or (hasattr(qtbl, 'empty') and qtbl.empty):
            return False
        if 'id_q_capability_curve' not in qtbl.columns:
            return False
        sub = _rpc_q_curve_table_subset(qtbl, cid)
        return len(sub) >= 2
    except Exception:
        return False


def _rpc_sgen_q_caps(net, sgen_idx, p_gen, sn, mode):
    """
    (q_pos_cap, q_neg_cap) for RPC sweeps: positive Q uses q_pos_cap * fraction;
    negative Q uses -q_neg_cap * fraction. For symmetric modes both are equal.
    """
    if mode == 'from_sgen_curve':
        lim = _rpc_interp_sgen_pq_limits(net, sgen_idx, p_gen)
        if lim is not None:
            q_mi, q_ma = lim
            q_pos = max(0.0, float(q_ma))
            q_neg = max(0.0, float(-q_mi))
            return q_pos, q_neg
        if sn > 0:
            fr = math.sqrt(max(sn ** 2 - p_gen ** 2, 0))
            return fr, fr
        return 0.0, 0.0
    if mode == 'from_rating':
        if sn <= 0:
            return 0.0, 0.0
        fr = math.sqrt(max(sn ** 2 - p_gen ** 2, 0))
        return fr, fr
    half = sn * 0.5 if sn > 0 else 0.0
    return half, half


def _rpc_masked_q_interp_clip(p_target, p_list, q_list):
    """
    Interpolate Q at p_target using only finite (p, q) pairs (skip None q from failed PF).
    Outside the span of valid P, clip to endpoint values (matches line chart behavior).
    Returns None if there are no valid pairs.
    """
    pairs = []
    for p, q in zip(p_list, q_list):
        if q is None:
            continue
        try:
            pairs.append((float(p), float(q)))
        except (TypeError, ValueError):
            continue
    if not pairs:
        return None
    pairs.sort(key=lambda t: t[0])
    px = np.array([t[0] for t in pairs], dtype=float)
    qy = np.array([t[1] for t in pairs], dtype=float)
    pt = float(p_target)
    if len(px) == 1:
        return float(qy[0])
    return float(np.interp(pt, px, qy, left=float(qy[0]), right=float(qy[-1])))


def reactive_power_capability(net, rpc_params):
    """
    Perform Reactive Power Capability (RPC) analysis for a wind farm.
    Sweeps active power and determines Q_min/Q_max at the PCC bus for
    each requested voltage level. Compares against grid code requirements.

    rpc_params['q_capability_mode']:
      - 'from_rating': circular limit sqrt(S_n^2 - P^2) per unit
      - 'fixed_fraction': 0.5 * S_n
      - 'from_sgen_curve': interpolate q_min/q_max vs P from net.q_capability_curve_table
        (after apply_sgen_q_capability_curves); units without a curve fall back to from_rating

    rpc_params may include verbose_iwamoto (default False): when True, pandapower's
    per-iteration Iwamoto multiplier lines are printed; otherwise they are suppressed.
    """
    import traceback

    try:
        pcc_bus_name = rpc_params.get('pcc_bus_name')
        ext_grid_name = rpc_params.get('ext_grid_name')
        generator_names = rpc_params.get('generator_names', [])
        voltage_levels = rpc_params.get('voltage_levels', [1.0])
        p_min_mw = float(rpc_params.get('p_min_mw', 0))
        p_max_mw = float(rpc_params.get('p_max_mw', 0))
        p_steps = int(rpc_params.get('p_steps', 10))
        q_capability_mode = rpc_params.get('q_capability_mode', 'from_rating')
        limit_overloads = rpc_params.get('limit_overloads', False)
        max_loading_percent = float(rpc_params.get('max_loading_percent', 100))
        requirements = rpc_params.get('requirements', None)
        grid_code_template_name = rpc_params.get('grid_code_template_name')
        verbose_iwamoto = bool(rpc_params.get('verbose_iwamoto', False))
        progress_cb = rpc_params.get('_progress_callback')

        print(f"=== RPC Analysis ===")
        print(f"  PCC bus: {pcc_bus_name}")
        print(f"  Ext grid: {ext_grid_name}")
        print(f"  Generators: {generator_names}")
        print(f"  Voltage levels: {voltage_levels}")
        print(f"  P range: {p_min_mw} - {p_max_mw} MW, {p_steps} steps")
        print(f"  Q capability mode: {q_capability_mode}")
        print(f"  Limit overloads: {limit_overloads}")
        if verbose_iwamoto:
            print(f"  verbose_iwamoto: True (pandapower will print each Iwamoto multiplier line)")

        # Resolve PCC bus index
        pcc_bus_idx = None
        for idx in net.bus.index:
            if net.bus.at[idx, 'name'] == pcc_bus_name:
                pcc_bus_idx = idx
                break
        if pcc_bus_idx is None:
            return json.dumps({'error': f'PCC bus "{pcc_bus_name}" not found in network'}, separators=(',', ':'))

        # Resolve external grid index (check both ext_grid and ext_grid_sequence)
        ext_grid_idx = None
        eg_table = None
        for tbl_name in ['ext_grid', 'ext_grid_sequence']:
            tbl = getattr(net, tbl_name, None)
            if tbl is None or tbl.empty:
                continue
            top_indices = tbl.index.get_level_values(0).unique() if isinstance(tbl.index, pd.MultiIndex) else tbl.index
            for idx in top_indices:
                if isinstance(tbl.index, pd.MultiIndex):
                    row = tbl.loc[idx].iloc[0] if isinstance(tbl.loc[idx], pd.DataFrame) else tbl.loc[idx]
                else:
                    row = tbl.loc[idx]
                if row.get('name', '') == ext_grid_name:
                    ext_grid_idx = idx
                    eg_table = tbl_name
                    break
            if ext_grid_idx is not None:
                break
        if ext_grid_idx is None:
            return json.dumps({'error': f'External grid "{ext_grid_name}" not found in network'}, separators=(',', ':'))

        # Resolve generator (asymmetric_sgen) indices
        sgen_indices = []
        sgen_tbl = getattr(net, 'asymmetric_sgen', None)
        if sgen_tbl is not None and not sgen_tbl.empty:
            top_indices = sgen_tbl.index.get_level_values(0).unique() if isinstance(sgen_tbl.index, pd.MultiIndex) else sgen_tbl.index
            for idx in top_indices:
                if isinstance(sgen_tbl.index, pd.MultiIndex):
                    row = sgen_tbl.loc[idx].iloc[0] if isinstance(sgen_tbl.loc[idx], pd.DataFrame) else sgen_tbl.loc[idx]
                else:
                    row = sgen_tbl.loc[idx]
                if row.get('name', '') in generator_names:
                    sgen_indices.append(idx)

        # Also check gen table
        gen_indices = []
        if hasattr(net, 'gen') and not net.gen.empty:
            for idx in net.gen.index:
                if net.gen.at[idx, 'name'] in generator_names:
                    gen_indices.append(idx)

        if not sgen_indices and not gen_indices:
            return json.dumps({'error': 'No matching generators found in the network'}, separators=(',', ':'))

        print(f"  Resolved: PCC bus idx={pcc_bus_idx}, ext_grid idx={ext_grid_idx}")
        print(f"  sgen indices: {sgen_indices}, gen indices: {gen_indices}")

        # Resolve user-friendly PCC bus name for display
        pcc_bus_friendly = pcc_bus_name
        if hasattr(net, 'user_friendly_names') and pcc_bus_name in net.user_friendly_names:
            pcc_bus_friendly = net.user_friendly_names[pcc_bus_name]

        # Compute installed capacity for each generator
        gen_info = []
        for idx in sgen_indices:
            if isinstance(sgen_tbl.index, pd.MultiIndex):
                sgen_row = sgen_tbl.loc[idx].iloc[0] if isinstance(sgen_tbl.loc[idx], pd.DataFrame) else sgen_tbl.loc[idx]
            else:
                sgen_row = sgen_tbl.loc[idx]
            sn = sgen_row.get('sn_mva', 0)
            if pd.isna(sn):
                sn = 0
            name = sgen_row.get('name', f'sgen_{idx}')
            p_mw_val = sgen_row.get('p_mw', 0)
            gen_info.append({
                'type': 'sgen',
                'idx': idx,
                'name': name,
                'sn_mva': float(sn) if sn > 0 else float(p_mw_val),
            })

        total_installed_mw = sum(g['sn_mva'] for g in gen_info)
        if total_installed_mw <= 0:
            total_installed_mw = sum(g['sn_mva'] for g in gen_info)
        if total_installed_mw <= 0:
            return json.dumps({'error': 'Total installed capacity is zero. Set sn_mva on generators.'}, separators=(',', ':'))

        if p_max_mw <= 0:
            p_max_mw = total_installed_mw

        p_points = np.linspace(p_min_mw, p_max_mw, max(p_steps + 1, 2))

        curves = {}
        warnings_list = []
        try:
            eg_bus = int(net.ext_grid.at[ext_grid_idx, 'bus'])
            if int(pcc_bus_idx) != eg_bus:
                warnings_list.append(
                    'Named PCC bus differs from External Grid bus — red curves show net Q at the named PCC '
                    '(res_bus after PF); ensure grid-code blue curves refer to the same node.'
                )
        except Exception:
            pass
        if q_capability_mode == 'from_sgen_curve':
            if not any(_rpc_sgen_has_q_curve(net, g['idx']) for g in gen_info):
                warnings_list.append(
                    'Q mode "from_sgen_curve": no selected static generator has an active P–Q curve '
                    '(enable reactive capability on the unit). Using circular √(S_n²−P²) fallback for all.'
                )
        compliance = {}

        for v_pu in voltage_levels:
            v_key = f"{float(v_pu):.4f}"
            _vl_msg = f"\n  --- Voltage level: {v_pu} pu ---"
            print(_vl_msg)
            if progress_cb:
                progress_cb(_vl_msg)

            p_result = []
            q_max_result = []
            q_min_result = []

            for p_total in p_points:
                p_val = float(p_total)

                # --- Q_max sweep (overexcited, positive Q) ---
                q_max_pcc = None
                for q_frac in [1.0, 0.9, 0.8, 0.7, 0.5, 0.3, 0.0]:
                    net_copy = deepcopy(net)
                    _rpc_set_ext_grid_vm(net_copy, ext_grid_idx, float(v_pu))
                    for g in gen_info:
                        share = g['sn_mva'] / total_installed_mw
                        p_gen = p_val * share
                        q_pos_cap, q_neg_cap = _rpc_sgen_q_caps(
                            net, g['idx'], p_gen, g['sn_mva'], q_capability_mode)
                        _rpc_set_sgen_value(net_copy, g['idx'], 'p_mw', p_gen)
                        _rpc_set_sgen_value(net_copy, g['idx'], 'q_mvar', q_pos_cap * q_frac)

                    if _rpc_run_pf_robust(net_copy, verbose_iwamoto):
                        q_max_pcc = _rpc_pcc_q_for_chart(net_copy, pcc_bus_idx, ext_grid_idx)
                        if limit_overloads:
                            overloaded = False
                            if not net_copy.res_trafo.empty and net_copy.res_trafo.loading_percent.max() > max_loading_percent:
                                overloaded = True
                            if not net_copy.res_line.empty and net_copy.res_line.loading_percent.max() > max_loading_percent:
                                overloaded = True
                            if overloaded:
                                q_max_pcc = _rpc_binary_search_q(
                                    net, ext_grid_idx, float(v_pu), gen_info,
                                    total_installed_mw, p_val, q_capability_mode,
                                    'max', max_loading_percent, pcc_bus_idx,
                                    verbose_iwamoto=verbose_iwamoto
                                )
                                warnings_list.append(
                                    f"V={v_pu}pu, P={p_val:.1f}MW: Q_max limited due to overload"
                                )
                        if q_frac < 1.0:
                            warnings_list.append(
                                f"V={v_pu}pu, P={p_val:.1f}MW: Q_max converged at {q_frac*100:.0f}% capability"
                            )
                        break
                    else:
                        continue

                if q_max_pcc is None:
                    print(f"    Q_max PF failed at P={p_val:.1f}MW, V={v_pu}pu (all strategies)")

                # --- Q_min sweep (underexcited, negative Q) ---
                q_min_pcc = None
                for q_frac in [1.0, 0.9, 0.8, 0.7, 0.5, 0.3, 0.0]:
                    net_copy2 = deepcopy(net)
                    _rpc_set_ext_grid_vm(net_copy2, ext_grid_idx, float(v_pu))
                    for g in gen_info:
                        share = g['sn_mva'] / total_installed_mw
                        p_gen = p_val * share
                        q_pos_cap, q_neg_cap = _rpc_sgen_q_caps(
                            net, g['idx'], p_gen, g['sn_mva'], q_capability_mode)
                        _rpc_set_sgen_value(net_copy2, g['idx'], 'p_mw', p_gen)
                        _rpc_set_sgen_value(net_copy2, g['idx'], 'q_mvar', -q_neg_cap * q_frac)

                    if _rpc_run_pf_robust(net_copy2, verbose_iwamoto):
                        q_min_pcc = _rpc_pcc_q_for_chart(net_copy2, pcc_bus_idx, ext_grid_idx)
                        if limit_overloads:
                            overloaded = False
                            if not net_copy2.res_trafo.empty and net_copy2.res_trafo.loading_percent.max() > max_loading_percent:
                                overloaded = True
                            if not net_copy2.res_line.empty and net_copy2.res_line.loading_percent.max() > max_loading_percent:
                                overloaded = True
                            if overloaded:
                                q_min_pcc = _rpc_binary_search_q(
                                    net, ext_grid_idx, float(v_pu), gen_info,
                                    total_installed_mw, p_val, q_capability_mode,
                                    'min', max_loading_percent, pcc_bus_idx,
                                    verbose_iwamoto=verbose_iwamoto
                                )
                                warnings_list.append(
                                    f"V={v_pu}pu, P={p_val:.1f}MW: Q_min limited due to overload"
                                )
                        if q_frac < 1.0:
                            warnings_list.append(
                                f"V={v_pu}pu, P={p_val:.1f}MW: Q_min converged at {q_frac*100:.0f}% capability"
                            )
                        break
                    else:
                        continue

                if q_min_pcc is None:
                    print(f"    Q_min PF failed at P={p_val:.1f}MW, V={v_pu}pu (all strategies)")

                p_result.append(round(p_val, 4))
                q_max_result.append(round(q_max_pcc, 4) if q_max_pcc is not None else None)
                q_min_result.append(round(q_min_pcc, 4) if q_min_pcc is not None else None)

            curves[v_key] = {
                'p_mw': p_result,
                'q_max_mvar': q_max_result,
                'q_min_mvar': q_min_result
            }

            # Check compliance against requirements for this voltage level
            if requirements:
                v_req = requirements.get(v_key, None)
                if v_req:
                    req_p = v_req.get('p_mw', [])
                    req_q_max = v_req.get('q_req_max_mvar', [])
                    req_q_min = v_req.get('q_req_min_mvar', [])
                    is_compliant = True
                    tol_mvar = 1e-4

                    n = min(len(req_p), len(req_q_max), len(req_q_min))
                    if n < 1:
                        is_compliant = False
                    else:
                        try:
                            order = np.argsort([float(req_p[i]) for i in range(n)])
                            rp = np.array([float(req_p[i]) for i in order], dtype=float)
                            rmax = np.array([float(req_q_max[i]) for i in order], dtype=float)
                            rmin = np.array([float(req_q_min[i]) for i in order], dtype=float)
                        except (TypeError, ValueError):
                            is_compliant = False
                            rp = rmax = rmin = None

                        if rp is not None:
                            p_lo = float(rp[0])
                            p_hi = float(rp[-1])
                            p_check = set(float(x) for x in rp.tolist())
                            for p_val in p_result:
                                try:
                                    pf = float(p_val)
                                except (TypeError, ValueError):
                                    continue
                                if p_lo <= pf <= p_hi:
                                    p_check.add(pf)
                            for p_s in sorted(p_check):
                                req_max_v = float(np.interp(p_s, rp, rmax, left=float(rmax[0]), right=float(rmax[-1])))
                                req_min_v = float(np.interp(p_s, rp, rmin, left=float(rmin[0]), right=float(rmin[-1])))
                                cap_max_v = _rpc_masked_q_interp_clip(p_s, p_result, q_max_result)
                                cap_min_v = _rpc_masked_q_interp_clip(p_s, p_result, q_min_result)
                                if cap_max_v is None or cap_min_v is None:
                                    is_compliant = False
                                    break
                                if cap_max_v < req_max_v - tol_mvar or cap_min_v > req_min_v + tol_mvar:
                                    is_compliant = False
                                    break

                    compliance[v_key] = is_compliant
                else:
                    compliance[v_key] = None
            else:
                compliance[v_key] = None

        result = {
            'rpc_results': {
                'voltage_levels': [round(float(v), 4) for v in voltage_levels],
                'curves': curves,
                'requirements': requirements if requirements else {},
                'compliance': compliance,
                'warnings': warnings_list,
                'total_installed_mw': round(total_installed_mw, 4),
                'pcc_bus_name': pcc_bus_friendly,
                'generator_count': len(gen_info),
                'grid_code_template_name': grid_code_template_name,
                'q_capability_mode': q_capability_mode,
                'pcc_q_convention': (
                    'Red curves: net reactive power at the selected PCC bus after power flow '
                    '(res_bus.q_mvar), including all shunts, lines, transformers, and injections at that bus. '
                    'Sign for the chart: if PCC is the External Grid bus, use res_bus.q_mvar as plotted; '
                    'if PCC is another bus, use −res_bus.q_mvar so +Q matches overexcited / −Q underexcited '
                    'relative to the usual grid-connection frame. Blue curves are grid-code PCC requirements.'
                ),
            }
        }

        return json.dumps(result, default=_json_serialize_default, separators=(',', ':'))

    except Exception as e:
        traceback.print_exc()
        return json.dumps({'error': f'RPC analysis failed: {str(e)}'}, separators=(',', ':'))


def _rpc_set_sgen_value(net, sgen_idx, col, value):
    """Set a value on asymmetric_sgen for a given top-level index, handling multiindex."""
    tbl = net.asymmetric_sgen
    if isinstance(tbl.index, pd.MultiIndex):
        mask = tbl.index.get_level_values(0) == sgen_idx
        if mask.any():
            # Distribute value equally across circuits
            n_circuits = mask.sum()
            tbl.loc[mask, col] = value / n_circuits
    else:
        tbl.at[sgen_idx, col] = value


def _rpc_set_ext_grid_vm(net, eg_idx, vm_pu):
    """Set vm_pu on ext_grid or ext_grid_sequence, handling multiindex."""
    for tbl_name in ['ext_grid', 'ext_grid_sequence']:
        tbl = getattr(net, tbl_name, None)
        if tbl is None or tbl.empty:
            continue
        if isinstance(tbl.index, pd.MultiIndex):
            mask = tbl.index.get_level_values(0) == eg_idx
            if mask.any():
                tbl.loc[mask, 'vm_pu'] = vm_pu
                return
        elif eg_idx in tbl.index:
            tbl.at[eg_idx, 'vm_pu'] = vm_pu
            return


def _rpc_pcc_q_for_chart(net_pf, pcc_bus_idx, ext_grid_idx):
    """
    Net reactive power (Mvar) at the PCC for RPC red curves.
    Handles multiconductor multiindex res_bus (sum phases 1-3).
    """
    q_raw = 0.0
    if hasattr(net_pf, 'res_bus') and not net_pf.res_bus.empty:
        for ph in [1, 2, 3]:
            key = (pcc_bus_idx, ph)
            if key in net_pf.res_bus.index:
                q_raw += float(net_pf.res_bus.loc[key, 'q_mvar'])
    # Sign convention
    try:
        if ext_grid_idx is not None:
            eg_tbl = net_pf.ext_grid if hasattr(net_pf, 'ext_grid') and not net_pf.ext_grid.empty else None
            if eg_tbl is None:
                eg_tbl = net_pf.ext_grid_sequence if hasattr(net_pf, 'ext_grid_sequence') and not net_pf.ext_grid_sequence.empty else None
            if eg_tbl is not None:
                if isinstance(eg_tbl.index, pd.MultiIndex):
                    mask = eg_tbl.index.get_level_values(0) == ext_grid_idx
                    if mask.any():
                        eg_bus = int(eg_tbl.loc[mask].iloc[0]['bus'])
                    else:
                        eg_bus = -1
                else:
                    eg_bus = int(eg_tbl.at[ext_grid_idx, 'bus'])
                if int(pcc_bus_idx) == eg_bus:
                    return q_raw
    except Exception:
        pass
    return -q_raw


def _rpc_run_pf_robust(net_pf, verbose_iwamoto=False):
    """
    Run power flow for RPC with multiconductor solver.
    Falls back gracefully on failure.
    """
    from multiconductor.pycci.cci_powerflow import run_pf, LoadflowNotConverged
    try:
        run_pf(net_pf)
        return True
    except (LoadflowNotConverged, Exception):
        return False


def _rpc_binary_search_q(net, ext_grid_idx, v_pu, gen_info,
                          total_installed_mw, p_val, q_capability_mode,
                          direction, max_loading_percent, pcc_bus_idx,
                          iterations=12, verbose_iwamoto=False):
    """
    Binary search to find the maximum (or minimum) Q at PCC that keeps
    all branch loadings within max_loading_percent.
    direction: 'max' for overexcited, 'min' for underexcited.
    """
    lo, hi = 0.0, 1.0

    best_q_pcc = 0.0

    for _ in range(iterations):
        mid = (lo + hi) / 2.0
        net_try = deepcopy(net)
        _rpc_set_ext_grid_vm(net_try, ext_grid_idx, v_pu)

        for g in gen_info:
            share = g['sn_mva'] / total_installed_mw
            p_gen = p_val * share
            sn = g['sn_mva']
            q_pos_cap, q_neg_cap = _rpc_sgen_q_caps(net, g['idx'], p_gen, sn, q_capability_mode)
            q_full = q_pos_cap if direction == 'max' else q_neg_cap
            q_gen = q_full * mid * (1 if direction == 'max' else -1)
            _rpc_set_sgen_value(net_try, g['idx'], 'p_mw', p_gen)
            _rpc_set_sgen_value(net_try, g['idx'], 'q_mvar', q_gen)

        converged = _rpc_run_pf_robust(net_try, verbose_iwamoto)

        if not converged:
            hi = mid
            continue

        overloaded = False
        if not net_try.res_trafo.empty and net_try.res_trafo.loading_percent.max() > max_loading_percent:
            overloaded = True
        if not net_try.res_line.empty and net_try.res_line.loading_percent.max() > max_loading_percent:
            overloaded = True

        if overloaded:
            hi = mid
        else:
            lo = mid
            best_q_pcc = _rpc_pcc_q_for_chart(net_try, pcc_bus_idx, ext_grid_idx)

    return best_q_pcc
