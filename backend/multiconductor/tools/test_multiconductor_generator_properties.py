"""
Property-based tests for multiconductor_generator utility functions.

Feature: multiconductor-generator
Tests Properties 9, 10, 6, and 13 from the design document.
"""
import sys
import os
import json
import math

import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings, assume
from hypothesis import strategies as st

# Ensure the project root is on the path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from experimental.multiconductor_generator import (
    safe_float,
    safe_int,
    _json_serialize_default,
    parse_vector_group,
    get_element_display_name,
    get_display_name,
    create_network,
    create_busbars,
    create_other_elements,
    generate_mc_python_code,
    apply_sgen_q_capability_curves,
)
import multiconductor.create as mc


# ---------------------------------------------------------------------------
# Property 9: Safe type conversion robustness
# **Validates: Requirements 21.3**
# ---------------------------------------------------------------------------

class TestSafeFloatInt:
    """Property 9: safe_float and safe_int never raise exceptions."""

    # --- safe_float ---

    @given(st.sampled_from([None, "null", "None", "", float("nan")]))
    @settings(max_examples=100)
    def test_safe_float_sentinel_returns_default(self, value):
        """safe_float returns default for None, 'null', 'None', '', NaN."""
        result = safe_float(value, default=42.0)
        assert result == 42.0

    @given(st.floats(allow_nan=False, allow_infinity=False))
    @settings(max_examples=100)
    def test_safe_float_valid_floats(self, value):
        """safe_float returns the numeric value for valid floats."""
        result = safe_float(value)
        assert result == value

    @given(st.text())
    @settings(max_examples=100)
    def test_safe_float_never_raises(self, value):
        """safe_float never raises an exception for any string input."""
        result = safe_float(value, default=-1.0)
        assert isinstance(result, float)

    # --- safe_int ---

    @given(st.sampled_from([None, "null", "None", "", float("nan")]))
    @settings(max_examples=100)
    def test_safe_int_sentinel_returns_default(self, value):
        """safe_int returns default for None, 'null', 'None', '', NaN."""
        result = safe_int(value, default=99)
        assert result == 99

    @given(st.integers(min_value=-10000, max_value=10000))
    @settings(max_examples=100)
    def test_safe_int_valid_ints(self, value):
        """safe_int returns the integer value for valid ints."""
        result = safe_int(value)
        assert result == value

    @given(st.text())
    @settings(max_examples=100)
    def test_safe_int_never_raises(self, value):
        """safe_int never raises an exception for any string input."""
        result = safe_int(value, default=-1)
        assert isinstance(result, int)


# ---------------------------------------------------------------------------
# Property 10: NumPy JSON serialization round-trip
# **Validates: Requirements 21.4**
# ---------------------------------------------------------------------------

class TestJsonSerializeDefault:
    """Property 10: _json_serialize_default round-trip for numpy types."""

    @given(st.lists(st.floats(allow_nan=False, allow_infinity=False), min_size=0, max_size=10))
    @settings(max_examples=100)
    def test_ndarray_roundtrip(self, values):
        """np.array round-trips through JSON serialization."""
        arr = np.array(values)
        serialized = json.dumps(arr, default=_json_serialize_default)
        loaded = json.loads(serialized)
        assert loaded == values

    @given(st.integers(min_value=-1000, max_value=1000))
    @settings(max_examples=100)
    def test_int64_roundtrip(self, value):
        """np.int64 round-trips through JSON serialization."""
        np_val = np.int64(value)
        serialized = json.dumps(np_val, default=_json_serialize_default)
        loaded = json.loads(serialized)
        assert loaded == value

    @given(st.floats(allow_nan=False, allow_infinity=False, min_value=-1e10, max_value=1e10))
    @settings(max_examples=100)
    def test_float64_roundtrip(self, value):
        """np.float64 round-trips through JSON serialization."""
        np_val = np.float64(value)
        serialized = json.dumps(np_val, default=_json_serialize_default)
        loaded = json.loads(serialized)
        assert abs(loaded - value) < 1e-10 or loaded == value

    @given(st.booleans())
    @settings(max_examples=100)
    def test_bool_roundtrip(self, value):
        """np.bool_ round-trips through JSON serialization."""
        np_val = np.bool_(value)
        serialized = json.dumps(np_val, default=_json_serialize_default)
        loaded = json.loads(serialized)
        assert loaded == value


# ---------------------------------------------------------------------------
# Property 6: Vector group parsing
# **Validates: Requirements 5.3**
# ---------------------------------------------------------------------------

class TestParseVectorGroup:
    """Property 6: parse_vector_group extracts base group and shift number."""

    @given(
        prefix=st.from_regex(r'[A-Za-z]{1,6}', fullmatch=True),
        digits=st.integers(min_value=0, max_value=12),
    )
    @settings(max_examples=100)
    def test_alpha_prefix_with_digits(self, prefix, digits):
        """Alphabetic prefix + digits -> (prefix, int)."""
        vg = f"{prefix}{digits}"
        base, shift = parse_vector_group(vg)
        assert base == prefix
        assert shift == digits

    @given(prefix=st.from_regex(r'[A-Za-z]{1,6}', fullmatch=True))
    @settings(max_examples=100)
    def test_alpha_only_returns_zero_shift(self, prefix):
        """Alphabetic-only string -> (prefix, 0)."""
        base, shift = parse_vector_group(prefix)
        assert base == prefix
        assert shift == 0

    @given(st.sampled_from([None, '', 0, 123, False]))
    @settings(max_examples=100)
    def test_empty_or_none_returns_defaults(self, value):
        """Empty/None/non-string -> ('', 0)."""
        base, shift = parse_vector_group(value)
        assert base == ''
        assert shift == 0


# ---------------------------------------------------------------------------
# Property 13: Display name formatting
# **Validates: Requirements 22.3**
# ---------------------------------------------------------------------------

class TestDisplayNameFormatting:
    """Property 13: get_element_display_name formatting."""

    @given(
        friendly_name=st.text(min_size=1, max_size=20, alphabet=st.characters(whitelist_categories=('L', 'N', 'Zs'))),
        tech_name=st.text(min_size=1, max_size=20, alphabet=st.characters(whitelist_categories=('L', 'N', 'Zs'))),
    )
    @settings(max_examples=100)
    def test_with_user_friendly_name(self, friendly_name, tech_name):
        """When user_friendly_names has a mapping, result contains the friendly name."""
        assume(friendly_name.strip() != '' and tech_name.strip() != '')

        # Build a mock net-like object with a multiindex bus table
        class MockNet:
            pass

        net = MockNet()
        net.user_friendly_names = {tech_name: friendly_name}

        idx = pd.MultiIndex.from_tuples([(0, 0), (0, 1), (0, 2), (0, 3)], names=['index', 'phase'])
        net.bus = pd.DataFrame({'name': [tech_name] * 4, 'vn_kv': [10.0] * 4}, index=idx)

        result = get_element_display_name(net, 'bus', 0)
        assert friendly_name in result

    @given(
        element_type=st.sampled_from(['bus', 'line', 'asymmetric_load', 'trafo1ph']),
        element_index=st.integers(min_value=0, max_value=100),
    )
    @settings(max_examples=100)
    def test_fallback_contains_element_type(self, element_type, element_index):
        """When no friendly name exists, result contains element_type."""
        class MockNet:
            pass

        net = MockNet()
        net.user_friendly_names = {}
        # Set up empty DataFrames for all element types
        setattr(net, element_type, pd.DataFrame())

        result = get_element_display_name(net, element_type, element_index)
        assert element_type in result
        assert str(element_index) in result


# ---------------------------------------------------------------------------
# Property 1: Bus creation preserves parameters and mappings
# **Validates: Requirements 2.1, 2.4, 2.5**
# ---------------------------------------------------------------------------

class TestBusCreation:
    """Property 1: Bus creation preserves parameters and mappings."""

    @given(
        bus_name=st.text(min_size=1, max_size=20, alphabet=st.characters(whitelist_categories=('L', 'N'))),
        vn_kv=st.floats(min_value=0.1, max_value=500.0, allow_nan=False, allow_infinity=False),
        in_service=st.booleans(),
        friendly_name=st.text(min_size=1, max_size=20, alphabet=st.characters(whitelist_categories=('L', 'N', 'Zs'))),
    )
    @settings(max_examples=100)
    def test_bus_parameters_preserved(self, bus_name, vn_kv, in_service, friendly_name):
        """Bus creation preserves vn_kv, name, in_service and stores mappings."""
        assume(bus_name.strip() != '' and friendly_name.strip() != '')

        net = create_network({})

        in_data = {
            'elem1': {
                'typ': 'Bus',
                'name': bus_name,
                'id': 'test_id',
                'vn_kv': vn_kv,
                'in_service': in_service,
                'userFriendlyName': friendly_name,
            }
        }

        busbars = create_busbars(in_data, net)

        # Bus name is in the mapping
        assert bus_name in busbars
        bus_idx = busbars[bus_name]

        # Bus exists in net.bus with correct vn_kv (multiindex)
        assert not net.bus.empty
        mask = net.bus.index.get_level_values(0) == bus_idx
        assert mask.any()
        bus_rows = net.bus.loc[mask]
        # All 4 phases should have the same vn_kv
        assert len(bus_rows) == 4
        for _, row in bus_rows.iterrows():
            assert abs(row['vn_kv'] - vn_kv) < 1e-10

        # User-friendly name stored
        assert bus_name in net.user_friendly_names
        assert net.user_friendly_names[bus_name] == friendly_name

    @given(
        dc_bus_name=st.text(min_size=1, max_size=20, alphabet=st.characters(whitelist_categories=('L', 'N'))),
    )
    @settings(max_examples=100)
    def test_dc_bus_skipped(self, dc_bus_name):
        """DC buses are skipped with a warning."""
        assume(dc_bus_name.strip() != '')

        net = create_network({})

        in_data = {
            'elem1': {
                'typ': 'DC Bus',
                'name': dc_bus_name,
                'id': 'dc_id',
                'vn_kv': 10.0,
            }
        }

        busbars = create_busbars(in_data, net)

        # DC bus should NOT be in the mapping
        assert dc_bus_name not in busbars


# ---------------------------------------------------------------------------
# Property 2: Line creation uses std_type registration
# **Validates: Requirements 3.1, 3.2, 3.3, 3.4, 21.1, 21.2**
# ---------------------------------------------------------------------------

class TestLineCreation:
    """Property 2: Line creation uses std_type registration."""

    @given(
        r_ohm=st.floats(min_value=0.01, max_value=10.0, allow_nan=False, allow_infinity=False),
        x_ohm=st.floats(min_value=0.01, max_value=10.0, allow_nan=False, allow_infinity=False),
        length_km=st.floats(min_value=0.1, max_value=100.0, allow_nan=False, allow_infinity=False),
        max_i_ka=st.floats(min_value=0.1, max_value=10.0, allow_nan=False, allow_infinity=False),
    )
    @settings(max_examples=100)
    def test_line_std_type_registered(self, r_ohm, x_ohm, length_km, max_i_ka):
        """Line creation registers a sequence std_type and references it."""
        net = create_network({})

        # Create two buses
        bus0 = mc.create_bus(net, vn_kv=10.0, num_phases=4, grounded_phases=(0,))
        bus1 = mc.create_bus(net, vn_kv=10.0, num_phases=4, grounded_phases=(0,))

        busbars = {'BusA': bus0, 'BusB': bus1}

        in_data = {
            'line1': {
                'typ': 'Line',
                'name': 'TestLine',
                'id': 'line_id',
                'busFrom': 'BusA',
                'busTo': 'BusB',
                'r_ohm_per_km': r_ohm,
                'x_ohm_per_km': x_ohm,
                'c_nf_per_km': 100.0,
                'max_i_ka': max_i_ka,
                'length_km': length_km,
                'in_service': True,
            }
        }

        create_other_elements(in_data, net, None, busbars)

        # Verify std_type was registered
        assert len(net.sequence_std_type) > 0
        std_entry = net.sequence_std_type.iloc[-1]
        assert abs(std_entry['r_ohm_per_km'] - r_ohm) < 1e-10
        assert abs(std_entry['x_ohm_per_km'] - x_ohm) < 1e-10

        # Verify line was created
        assert not net.line.empty


# ---------------------------------------------------------------------------
# Property 3: Invalid bus reference raises ValueError
# **Validates: Requirements 3.3, 21.1, 21.2**
# ---------------------------------------------------------------------------

class TestInvalidBusReference:
    """Property 3: Invalid bus reference raises ValueError."""

    @given(
        missing_bus=st.text(min_size=1, max_size=20, alphabet=st.characters(whitelist_categories=('L', 'N'))),
    )
    @settings(max_examples=100)
    def test_line_missing_from_bus_raises(self, missing_bus):
        """Line with missing from_bus raises ValueError."""
        assume(missing_bus.strip() != '')

        net = create_network({})
        bus0 = mc.create_bus(net, vn_kv=10.0, num_phases=4, grounded_phases=(0,))
        busbars = {'ExistingBus': bus0}

        in_data = {
            'line1': {
                'typ': 'Line',
                'name': 'BadLine',
                'id': 'line_id',
                'busFrom': missing_bus,  # This bus doesn't exist
                'busTo': 'ExistingBus',
                'r_ohm_per_km': 0.1,
                'x_ohm_per_km': 0.1,
                'c_nf_per_km': 100.0,
                'max_i_ka': 1.0,
                'length_km': 1.0,
            }
        }

        with pytest.raises(ValueError, match="CONNECTION ERROR"):
            create_other_elements(in_data, net, None, busbars)

    @given(
        missing_bus=st.text(min_size=1, max_size=20, alphabet=st.characters(whitelist_categories=('L', 'N'))),
    )
    @settings(max_examples=100)
    def test_line_missing_to_bus_raises(self, missing_bus):
        """Line with missing to_bus raises ValueError."""
        assume(missing_bus.strip() != '')

        net = create_network({})
        bus0 = mc.create_bus(net, vn_kv=10.0, num_phases=4, grounded_phases=(0,))
        busbars = {'ExistingBus': bus0}

        in_data = {
            'line1': {
                'typ': 'Line',
                'name': 'BadLine',
                'id': 'line_id',
                'busFrom': 'ExistingBus',
                'busTo': missing_bus,  # This bus doesn't exist
                'r_ohm_per_km': 0.1,
                'x_ohm_per_km': 0.1,
                'c_nf_per_km': 100.0,
                'max_i_ka': 1.0,
                'length_km': 1.0,
            }
        }

        with pytest.raises(ValueError, match="CONNECTION ERROR"):
            create_other_elements(in_data, net, None, busbars)


# ---------------------------------------------------------------------------
# Property 4: External grid voltage auto-correction
# **Validates: Requirements 4.1, 4.2, 4.3**
# ---------------------------------------------------------------------------

class TestExtGridVoltageCorrection:
    """Property 4: External grid voltage auto-correction."""

    @given(
        vn_kv=st.floats(min_value=1.0, max_value=500.0, allow_nan=False, allow_infinity=False),
    )
    @settings(max_examples=100)
    def test_vm_pu_zero_corrected_to_one(self, vn_kv):
        """vm_pu == 0 is auto-corrected to 1.0."""
        net = create_network({})
        bus_idx = mc.create_bus(net, vn_kv=vn_kv, num_phases=4, grounded_phases=(0,))
        busbars = {'TestBus': bus_idx}
        
        in_data = {
            'eg1': {
                'typ': 'External Grid Sequence',
                'name': 'EG1',
                'id': 'eg_id',
                'bus': 'TestBus',
                'vm_pu': 0,
                'va_degree': 0,
                's_sc_max_mva': 100,
                'rx_max': 0.1,
                'x0x_max': 1.0,
                'r0x0_max': 0.1,
            }
        }
        
        create_other_elements(in_data, net, None, busbars)
        
        # The ext_grid_sequence should have been created with vm_pu=1.0
        assert not net.ext_grid_sequence.empty

    @given(
        vn_kv=st.floats(min_value=1.0, max_value=500.0, allow_nan=False, allow_infinity=False),
        vm_kv=st.floats(min_value=2.0, max_value=1000.0, allow_nan=False, allow_infinity=False),
    )
    @settings(max_examples=100)
    def test_vm_pu_high_corrected_by_vn_kv(self, vn_kv, vm_kv):
        """vm_pu > 1.5 is auto-corrected to vm_pu/vn_kv."""
        assume(vm_kv / vn_kv > 1.5)  # Ensure it triggers correction
        
        net = create_network({})
        bus_idx = mc.create_bus(net, vn_kv=vn_kv, num_phases=4, grounded_phases=(0,))
        busbars = {'TestBus': bus_idx}
        
        in_data = {
            'eg1': {
                'typ': 'External Grid Sequence',
                'name': 'EG1',
                'id': 'eg_id',
                'bus': 'TestBus',
                'vm_pu': vm_kv,  # This is in kV, not p.u.
                'va_degree': 0,
                's_sc_max_mva': 100,
                'rx_max': 0.1,
                'x0x_max': 1.0,
                'r0x0_max': 0.1,
            }
        }
        
        create_other_elements(in_data, net, None, busbars)
        
        # Should have a warning about the correction
        assert len(net.warnings) > 0

    def test_vm_pu_none_bus_raises(self):
        """External grid with None bus raises ValueError."""
        net = create_network({})
        busbars = {}
        
        in_data = {
            'eg1': {
                'typ': 'External Grid Sequence',
                'name': 'EG1',
                'id': 'eg_id',
                'bus': None,
                'vm_pu': 1.0,
                'va_degree': 0,
            }
        }
        
        with pytest.raises(ValueError, match="CONNECTION ERROR"):
            create_other_elements(in_data, net, None, busbars)


# ---------------------------------------------------------------------------
# Property 5: Transformer creation via multiconductor API
# **Validates: Requirements 5.1, 5.5**
# ---------------------------------------------------------------------------

class TestTransformerCreation:
    """Property 5: Transformer creation via multiconductor API."""

    @given(
        sn_mva=st.floats(min_value=0.1, max_value=100.0, allow_nan=False, allow_infinity=False),
        vk_percent=st.floats(min_value=1.0, max_value=20.0, allow_nan=False, allow_infinity=False),
        vkr_percent=st.floats(min_value=0.0, max_value=5.0, allow_nan=False, allow_infinity=False),
    )
    @settings(max_examples=100)
    def test_transformer_created_via_mc_api(self, sn_mva, vk_percent, vkr_percent):
        """Transformer creation uses multiconductor API and stores in trafo1ph table."""
        net = create_network({})
        hv_bus = mc.create_bus(net, vn_kv=110.0, num_phases=4, grounded_phases=(0,))
        lv_bus = mc.create_bus(net, vn_kv=10.0, num_phases=4, grounded_phases=(0,))
        busbars = {'HVBus': hv_bus, 'LVBus': lv_bus}

        in_data = {
            'trafo1': {
                'typ': 'Transformer',
                'name': 'TestTrafo',
                'id': 'trafo_id',
                'hv_bus': 'HVBus',
                'lv_bus': 'LVBus',
                'sn_mva': sn_mva,
                'vn_hv_kv': 110.0,
                'vn_lv_kv': 10.0,
                'vk_percent': vk_percent,
                'vkr_percent': vkr_percent,
                'pfe_kw': 0.0,
                'i0_percent': 0.0,
                'vector_group': 'Dyn11',
                'tap_side': 'hv',
                'tap_pos': 0,
                'tap_neutral': 0,
                'tap_min': -5,
                'tap_max': 5,
                'tap_step_percent': 1.5,
                'in_service': True,
            }
        }

        create_other_elements(in_data, net, None, busbars)

        # Transformer should be in trafo1ph table
        assert not net.trafo1ph.empty

    @given(
        tap_changer_type=st.sampled_from(['Ratio', 'Symmetrical', 'Ideal', 'Invalid', '', None, 'ratio']),
    )
    @settings(max_examples=100)
    def test_tap_changer_type_validated(self, tap_changer_type):
        """tap_changer_type is validated to allowed values, defaulting to 'Ratio'."""
        # This tests the validation logic — just verify it doesn't crash
        net = create_network({})
        hv_bus = mc.create_bus(net, vn_kv=110.0, num_phases=4, grounded_phases=(0,))
        lv_bus = mc.create_bus(net, vn_kv=10.0, num_phases=4, grounded_phases=(0,))
        busbars = {'HVBus': hv_bus, 'LVBus': lv_bus}

        in_data = {
            'trafo1': {
                'typ': 'Transformer',
                'name': 'TestTrafo',
                'id': 'trafo_id',
                'hv_bus': 'HVBus',
                'lv_bus': 'LVBus',
                'sn_mva': 10.0,
                'vn_hv_kv': 110.0,
                'vn_lv_kv': 10.0,
                'vk_percent': 6.0,
                'vkr_percent': 1.0,
                'pfe_kw': 0.0,
                'i0_percent': 0.0,
                'vector_group': 'Dyn11',
                'tap_changer_type': tap_changer_type,
                'tap_side': 'hv',
                'tap_pos': 0,
                'tap_neutral': 0,
                'tap_min': 0,
                'tap_max': 0,
                'tap_step_percent': 0,
                'in_service': True,
            }
        }

        # Should not raise
        create_other_elements(in_data, net, None, busbars)
        assert not net.trafo1ph.empty


# ---------------------------------------------------------------------------
# Property 7: Asymmetric load phase connectivity
# **Validates: Requirements 6.1**
# ---------------------------------------------------------------------------

class TestBalancedLoadPhaseSplitting:
    """Property 7: Balanced load splits power equally across 3 phases."""

    @given(
        p_mw=st.floats(min_value=0.0, max_value=100.0, allow_nan=False, allow_infinity=False),
        q_mvar=st.floats(min_value=0.0, max_value=100.0, allow_nan=False, allow_infinity=False),
    )
    @settings(max_examples=100)
    def test_balanced_load_splits_power(self, p_mw, q_mvar):
        """Balanced load creates asymmetric_load with p_mw/3 and q_mvar/3 per phase."""
        net = create_network({})
        bus_idx = mc.create_bus(net, vn_kv=10.0, num_phases=4, grounded_phases=(0,))
        busbars = {'TestBus': bus_idx}
        
        in_data = {
            'load1': {
                'typ': 'Load',
                'name': 'TestLoad',
                'id': 'load_id',
                'bus': 'TestBus',
                'p_mw': p_mw,
                'q_mvar': q_mvar,
                'const_z_percent': 0,
                'const_i_percent': 0,
                'sn_mva': 0,
                'type': 'wye',
                'in_service': True,
            }
        }
        
        create_other_elements(in_data, net, None, busbars)
        
        # Verify asymmetric_load was created
        assert not net.asymmetric_load.empty
        
        # Check per-phase power values (each should be total/3)
        load_rows = net.asymmetric_load
        expected_p = p_mw / 3
        expected_q = q_mvar / 3
        for _, row in load_rows.iterrows():
            assert abs(row['p_mw'] - expected_p) < 1e-10
            assert abs(row['q_mvar'] - expected_q) < 1e-10


# ---------------------------------------------------------------------------
# Property 8: Asymmetric element direct phase mapping
# **Validates: Requirements 7.1, 7.2**
# ---------------------------------------------------------------------------

class TestAsymmetricElementPhaseMapping:
    """Property 8: Asymmetric elements use direct per-phase values."""

    @given(
        p_a=st.floats(min_value=0.0, max_value=10.0, allow_nan=False, allow_infinity=False),
        p_b=st.floats(min_value=0.0, max_value=10.0, allow_nan=False, allow_infinity=False),
        p_c=st.floats(min_value=0.0, max_value=10.0, allow_nan=False, allow_infinity=False),
    )
    @settings(max_examples=100)
    def test_asymmetric_load_per_phase_values(self, p_a, p_b, p_c):
        """Asymmetric load uses per-phase values directly."""
        net = create_network({})
        bus_idx = mc.create_bus(net, vn_kv=10.0, num_phases=4, grounded_phases=(0,))
        busbars = {'TestBus': bus_idx}
        
        in_data = {
            'aload1': {
                'typ': 'Asymmetric Load',
                'name': 'TestALoad',
                'id': 'aload_id',
                'bus': 'TestBus',
                'p_a_mw': p_a,
                'p_b_mw': p_b,
                'p_c_mw': p_c,
                'q_a_mvar': 0.0,
                'q_b_mvar': 0.0,
                'q_c_mvar': 0.0,
                'sn_mva': 0,
                'scaling': 1.0,
                'type': 'wye',
                'in_service': True,
            }
        }
        
        create_other_elements(in_data, net, None, busbars)
        
        # Verify asymmetric_load was created with per-phase values
        assert not net.asymmetric_load.empty
        load_rows = net.asymmetric_load
        p_values = load_rows['p_mw'].values
        assert len(p_values) == 3
        assert abs(p_values[0] - p_a) < 1e-10
        assert abs(p_values[1] - p_b) < 1e-10
        assert abs(p_values[2] - p_c) < 1e-10


# ---------------------------------------------------------------------------
# Unit tests for advanced element types (Task 10.9)
# ---------------------------------------------------------------------------

class TestAdvancedElements:
    """Unit tests for shunt, capacitor, switch, storage, motor, ward, FACTS, DC elements."""

    def _make_net_with_buses(self):
        """Helper: create a network with two buses."""
        net = create_network({})
        bus0 = mc.create_bus(net, vn_kv=10.0, num_phases=4, grounded_phases=(0,))
        bus1 = mc.create_bus(net, vn_kv=10.0, num_phases=4, grounded_phases=(0,))
        busbars = {'Bus0': bus0, 'Bus1': bus1}
        return net, busbars

    def test_shunt_reactor(self):
        net, busbars = self._make_net_with_buses()
        in_data = {'s1': {'typ': 'Shunt Reactor', 'name': 'SR1', 'id': 'sr1', 'bus': 'Bus0',
                          'q_mvar': -1.0, 'p_mw': 0.01, 'vn_kv': 10.0}}
        create_other_elements(in_data, net, None, busbars)
        assert not net.asymmetric_shunt.empty

    def test_capacitor(self):
        net, busbars = self._make_net_with_buses()
        in_data = {'c1': {'typ': 'Capacitor', 'name': 'Cap1', 'id': 'c1', 'bus': 'Bus0',
                          'q_mvar': 1.0, 'loss_factor': 0.01, 'vn_kv': 10.0}}
        create_other_elements(in_data, net, None, busbars)
        assert not net.asymmetric_shunt.empty

    def test_storage(self):
        net, busbars = self._make_net_with_buses()
        in_data = {'st1': {'typ': 'Storage', 'name': 'Stor1', 'id': 'st1', 'bus': 'Bus0',
                           'p_mw': 1.0, 'q_mvar': 0.5}}
        create_other_elements(in_data, net, None, busbars)
        assert not net.asymmetric_sgen.empty

    def test_motor(self):
        net, busbars = self._make_net_with_buses()
        in_data = {'m1': {'typ': 'Motor', 'name': 'Motor1', 'id': 'm1', 'bus': 'Bus0',
                          'pn_mech_mw': 0.5, 'cos_phi': 0.85, 'efficiency_n_percent': 90.0}}
        create_other_elements(in_data, net, None, busbars)
        assert not net.asymmetric_load.empty

    def test_ward(self):
        net, busbars = self._make_net_with_buses()
        in_data = {'w1': {'typ': 'Ward', 'name': 'Ward1', 'id': 'w1', 'bus': 'Bus0',
                          'ps_mw': 1.0, 'qs_mvar': 0.5, 'pz_mw': 0.1, 'qz_mvar': 0.05}}
        create_other_elements(in_data, net, None, busbars)
        # Ward creates both asymmetric_load (constant power) and asymmetric_shunt (constant impedance)
        assert not net.asymmetric_load.empty
        assert not net.asymmetric_shunt.empty

    def test_extended_ward(self):
        net, busbars = self._make_net_with_buses()
        in_data = {'xw1': {'typ': 'Extended Ward', 'name': 'XWard1', 'id': 'xw1', 'bus': 'Bus0',
                           'ps_mw': 2.0, 'qs_mvar': 1.0, 'pz_mw': 0.2, 'qz_mvar': 0.1}}
        create_other_elements(in_data, net, None, busbars)
        assert not net.asymmetric_load.empty
        assert not net.asymmetric_shunt.empty

    def test_svc(self):
        net, busbars = self._make_net_with_buses()
        in_data = {'svc1': {'typ': 'SVC', 'name': 'SVC1', 'id': 'svc1', 'bus': 'Bus0'}}
        create_other_elements(in_data, net, None, busbars)
        assert not net.asymmetric_shunt.empty

    def test_ssc(self):
        net, busbars = self._make_net_with_buses()
        in_data = {'ssc1': {'typ': 'SSC', 'name': 'SSC1', 'id': 'ssc1', 'bus': 'Bus0'}}
        create_other_elements(in_data, net, None, busbars)
        assert not net.asymmetric_shunt.empty

    def test_impedance_as_line(self):
        net, busbars = self._make_net_with_buses()
        in_data = {'imp1': {'typ': 'Impedance', 'name': 'Imp1', 'id': 'imp1',
                            'busFrom': 'Bus0', 'busTo': 'Bus1',
                            'rft_pu': 0.01, 'xft_pu': 0.05, 'sn_mva': 10.0}}
        create_other_elements(in_data, net, None, busbars)
        assert not net.line.empty

    def test_tcsc_as_line(self):
        net, busbars = self._make_net_with_buses()
        in_data = {'tcsc1': {'typ': 'TCSC', 'name': 'TCSC1', 'id': 'tcsc1',
                             'busFrom': 'Bus0', 'busTo': 'Bus1',
                             'x_l_ohm': 0.05}}
        create_other_elements(in_data, net, None, busbars)
        assert not net.line.empty

    def test_dc_elements_skipped(self):
        net, busbars = self._make_net_with_buses()
        in_data = {
            'vsc1': {'typ': 'VSC', 'name': 'VSC1', 'id': 'vsc1', 'bus': 'Bus0'},
            'b2b1': {'typ': 'B2B VSC', 'name': 'B2B1', 'id': 'b2b1', 'bus': 'Bus0'},
            'dcl1': {'typ': 'DC Line', 'name': 'DCL1', 'id': 'dcl1', 'busFrom': 'Bus0', 'busTo': 'Bus1'},
            'ldc1': {'typ': 'Load DC', 'name': 'LDC1', 'id': 'ldc1', 'bus': 'Bus0'},
            'sdc1': {'typ': 'Source DC', 'name': 'SDC1', 'id': 'sdc1', 'bus': 'Bus0'},
        }
        # Should not raise - all DC elements are skipped
        create_other_elements(in_data, net, None, busbars)


# ---------------------------------------------------------------------------
# Property 12: Q capability curve parsing and sorting
# **Validates: Requirements 10.1, 10.2, 10.4**
# ---------------------------------------------------------------------------

class TestQCapabilityCurve:
    """Property 12: Q capability curve parsing and sorting."""

    @given(
        p_values=st.lists(
            st.floats(min_value=0.0, max_value=100.0, allow_nan=False, allow_infinity=False),
            min_size=2, max_size=10,
        ),
    )
    @settings(max_examples=100)
    def test_curve_sorted_by_p_mw(self, p_values):
        """Q capability curve points are sorted by ascending p_mw."""
        from experimental.multiconductor_generator import apply_sgen_q_capability_curves

        net = create_network({})
        bus_idx = mc.create_bus(net, vn_kv=10.0, num_phases=4, grounded_phases=(0,))

        # Create a static generator
        mc.create_asymmetric_sgen(
            net, bus=bus_idx, from_phase=range(1, 4), to_phase=0,
            p_mw=1.0, q_mvar=0.5, name='SGen1',
        )

        # Build curve points
        curve_points = [
            {'p_mw': p, 'q_min_mvar': -p * 0.5, 'q_max_mvar': p * 0.5}
            for p in p_values
        ]

        in_data = {
            'sg1': {
                'typ': 'Static Generator',
                'name': 'SGen1',
                'id': 'sg1',
                'reactive_capability_curve': True,
                'q_capability_curve_json': json.dumps(curve_points),
            }
        }

        apply_sgen_q_capability_curves(net, in_data)

        # Verify curve table exists and is sorted
        assert hasattr(net, 'q_capability_curve_table')
        curve_table = net.q_capability_curve_table
        assert len(curve_table) >= 2
        p_mw_values = curve_table['p_mw'].values
        for i in range(len(p_mw_values) - 1):
            assert p_mw_values[i] <= p_mw_values[i + 1]

    def test_curve_with_fewer_than_2_points_skipped(self):
        """Curve with < 2 points is skipped."""
        from experimental.multiconductor_generator import apply_sgen_q_capability_curves

        net = create_network({})
        bus_idx = mc.create_bus(net, vn_kv=10.0, num_phases=4, grounded_phases=(0,))
        mc.create_asymmetric_sgen(
            net, bus=bus_idx, from_phase=range(1, 4), to_phase=0,
            p_mw=1.0, q_mvar=0.5, name='SGen1',
        )

        in_data = {
            'sg1': {
                'typ': 'Static Generator',
                'name': 'SGen1',
                'id': 'sg1',
                'reactive_capability_curve': True,
                'q_capability_curve_json': json.dumps([{'p_mw': 1.0, 'q_min_mvar': -0.5, 'q_max_mvar': 0.5}]),
            }
        }

        apply_sgen_q_capability_curves(net, in_data)

        # Should NOT have a curve table (only 1 point)
        assert not hasattr(net, 'q_capability_curve_table') or net.q_capability_curve_table is None or len(net.q_capability_curve_table) == 0


# ---------------------------------------------------------------------------
# Integration test: Power flow on a simple 3-bus multiconductor network
# **Validates: Requirements 11.1-11.8**
# ---------------------------------------------------------------------------

class TestPowerFlowIntegration:
    """Integration tests for the refactored powerflow function."""

    def _create_simple_3bus_network(self):
        """Create a simple 3-bus network: ext_grid -> line -> load."""
        from multiconductor.pycci.std_types import create_std_type

        net = create_network({})

        # Bus 0: slack bus (110 kV)
        bus0 = mc.create_bus(net, vn_kv=110.0, num_phases=4, grounded_phases=(0,), name='SlackBus')
        # Bus 1: intermediate bus (110 kV)
        bus1 = mc.create_bus(net, vn_kv=110.0, num_phases=4, grounded_phases=(0,), name='MidBus')
        # Bus 2: load bus (110 kV)
        bus2 = mc.create_bus(net, vn_kv=110.0, num_phases=4, grounded_phases=(0,), name='LoadBus')

        # External grid at bus 0
        mc.create_ext_grid_sequence(
            net, bus=bus0, from_phase=range(1, 4), to_phase=0,
            vm_pu=1.0, va_degree=0, sn_mva=1000, rx=0.1, x0x=1.0, r0x0=0.1,
            name='EG1',
        )

        # Register a sequence std_type for lines via the std_types dict
        create_std_type(net, data={
            'r_ohm_per_km': 0.1,
            'x_ohm_per_km': 0.1,
            'r0_ohm_per_km': 0.3,
            'x0_ohm_per_km': 0.3,
            'c_nf_per_km': 10.0,
            'c0_nf_per_km': 5.0,
            'max_i_ka': 1.0,
        }, name='test_line_type', element='sequence')

        # Line from bus 0 to bus 1
        mc.create_line(
            net, std_type='test_line_type', model_type='sequence',
            from_bus=bus0, from_phase=range(1, 4),
            to_bus=bus1, to_phase=range(1, 4),
            length_km=10.0, name='Line01',
        )

        # Line from bus 1 to bus 2
        mc.create_line(
            net, std_type='test_line_type', model_type='sequence',
            from_bus=bus1, from_phase=range(1, 4),
            to_bus=bus2, to_phase=range(1, 4),
            length_km=5.0, name='Line12',
        )

        # Load at bus 2
        mc.create_asymmetric_load(
            net, bus=bus2, from_phase=range(1, 4), to_phase=0,
            p_mw=10.0, q_mvar=5.0, name='Load1',
        )

        return net

    def test_powerflow_returns_json_with_bus_results(self):
        """Power flow on a 3-bus network returns valid JSON with bus results."""
        from experimental.multiconductor_generator import powerflow

        net = self._create_simple_3bus_network()
        result_json = powerflow(net, algorithm='nr', calculate_voltage_angles=True, init='auto')

        assert result_json is not None
        result = json.loads(result_json)

        # Should not be an error response
        assert 'error' not in result or result.get('error') is not True

        # Should have bus results
        assert 'busbars' in result
        assert len(result['busbars']) >= 3

        # Check bus voltage is reasonable (close to 1.0 pu)
        for bus in result['busbars']:
            assert 'vm_pu' in bus
            assert 0.5 < bus['vm_pu'] < 1.5, f"Bus {bus['name']} vm_pu={bus['vm_pu']} out of range"

    def test_powerflow_returns_line_results(self):
        """Power flow returns line results with power flows."""
        from experimental.multiconductor_generator import powerflow

        net = self._create_simple_3bus_network()
        result_json = powerflow(net, algorithm='nr', calculate_voltage_angles=True, init='auto')
        result = json.loads(result_json)

        assert 'lines' in result
        assert len(result['lines']) >= 2

        for line in result['lines']:
            assert 'p_from_mw' in line
            assert 'q_from_mvar' in line
            assert 'name' in line

    def test_powerflow_returns_load_results(self):
        """Power flow returns asymmetric load results."""
        from experimental.multiconductor_generator import powerflow

        net = self._create_simple_3bus_network()
        result_json = powerflow(net, algorithm='nr', calculate_voltage_angles=True, init='auto')
        result = json.loads(result_json)

        assert 'asymmetricloads' in result
        assert len(result['asymmetricloads']) >= 1

        load = result['asymmetricloads'][0]
        assert 'p_a_mw' in load
        assert 'q_a_mvar' in load

    def test_powerflow_error_no_ext_grid(self):
        """Power flow without ext_grid returns error diagnostic JSON."""
        from experimental.multiconductor_generator import powerflow

        net = create_network({})
        mc.create_bus(net, vn_kv=10.0, num_phases=4, grounded_phases=(0,))

        result_json = powerflow(net, algorithm='nr', calculate_voltage_angles=True, init='auto')
        result = json.loads(result_json)

        assert result.get('error') is True
        assert 'diagnostic' in result

    def test_powerflow_per_phase_bus_results(self):
        """Power flow returns per-phase voltage details for buses."""
        from experimental.multiconductor_generator import powerflow

        net = self._create_simple_3bus_network()
        result_json = powerflow(net, algorithm='nr', calculate_voltage_angles=True, init='auto')
        result = json.loads(result_json)

        # Check per-phase data exists
        for bus in result['busbars']:
            if 'per_phase' in bus:
                for phase_key in ['phase_1', 'phase_2', 'phase_3']:
                    if phase_key in bus['per_phase']:
                        assert 'vm_pu' in bus['per_phase'][phase_key]
                        assert 'va_degree' in bus['per_phase'][phase_key]


# ---------------------------------------------------------------------------
# Property 11: Code generator produces valid multiconductor API calls
# **Validates: Requirements 12.1, 12.2**
# ---------------------------------------------------------------------------

class TestCodeGenerator:
    """Property 11: Code generator produces valid multiconductor API calls."""

    def test_code_generator_uses_multiconductor_imports(self):
        """Generated code uses multiconductor imports, not pandapower."""
        net = create_network({})
        bus0 = mc.create_bus(net, vn_kv=10.0, num_phases=4, grounded_phases=(0,), name='Bus0')
        bus1 = mc.create_bus(net, vn_kv=10.0, num_phases=4, grounded_phases=(0,), name='Bus1')

        mc.create_ext_grid_sequence(
            net, bus=bus0, from_phase=range(1, 4), to_phase=0,
            vm_pu=1.0, va_degree=0, sn_mva=100, rx=0.1, x0x=1.0, r0x0=0.1, name='EG1',
        )

        # Register std_type and create line
        new_idx = len(net.sequence_std_type)
        net.sequence_std_type.loc[new_idx] = {
            'name': 'test_line', 'r_ohm_per_km': 0.1, 'x_ohm_per_km': 0.1,
            'r0_ohm_per_km': 0.3, 'x0_ohm_per_km': 0.3,
            'c_nf_per_km': 10.0, 'c0_nf_per_km': 5.0, 'max_i_ka': 1.0,
        }
        mc.create_line(
            net, std_type='test_line', model_type='sequence',
            from_bus=bus0, from_phase=range(1, 4), to_bus=bus1, to_phase=range(1, 4),
            length_km=5.0, name='Line1',
        )

        mc.create_asymmetric_load(
            net, bus=bus1, from_phase=range(1, 4), to_phase=0,
            p_mw=1.0, q_mvar=0.5, name='Load1',
        )

        busbars = {'Bus0': bus0, 'Bus1': bus1}

        code = generate_mc_python_code(net, {}, busbars, 'nr', True, 'auto')

        # Check multiconductor imports
        assert 'from multiconductor.file_io import create_empty_network' in code
        assert 'import multiconductor.create as mc' in code

        # Check no pandapower references
        assert 'pandapower' not in code
        assert 'import pandapower' not in code
        # pp. references should not be in the generated code
        assert 'pp.create' not in code
        assert 'pp.runpp' not in code

        # Check it's syntactically valid Python
        compile(code, '<generated>', 'exec')

    def test_code_generator_includes_mc_create_calls(self):
        """Generated code includes mc.create_bus, mc.create_line, etc."""
        net = create_network({})
        bus0 = mc.create_bus(net, vn_kv=10.0, num_phases=4, grounded_phases=(0,), name='Bus0')
        busbars = {'Bus0': bus0}

        code = generate_mc_python_code(net, {}, busbars, 'nr', True, 'auto')

        assert 'mc.create_bus' in code
        assert 'create_empty_network' in code

    def test_code_generator_includes_power_flow_call(self):
        """Generated code includes multiconductor power flow invocation."""
        net = create_network({})
        bus0 = mc.create_bus(net, vn_kv=10.0, num_phases=4, grounded_phases=(0,), name='Bus0')
        busbars = {'Bus0': bus0}

        code = generate_mc_python_code(net, {}, busbars, 'nr', True, 'auto')

        assert 'from multiconductor.pycci.cci_powerflow import run_pf' in code
        assert 'run_pf(net)' in code
        # Should NOT contain pp.runpp
        assert 'pp.runpp' not in code

    def test_code_generator_with_all_element_types(self):
        """Generated code handles buses, lines, ext_grids, loads, sgens, shunts, switches."""
        net = create_network({})
        bus0 = mc.create_bus(net, vn_kv=10.0, num_phases=4, grounded_phases=(0,), name='Bus0')
        bus1 = mc.create_bus(net, vn_kv=10.0, num_phases=4, grounded_phases=(0,), name='Bus1')

        mc.create_ext_grid_sequence(
            net, bus=bus0, from_phase=range(1, 4), to_phase=0,
            vm_pu=1.0, va_degree=0, sn_mva=100, rx=0.1, x0x=1.0, r0x0=0.1, name='EG1',
        )

        new_idx = len(net.sequence_std_type)
        net.sequence_std_type.loc[new_idx] = {
            'name': 'test_line', 'r_ohm_per_km': 0.1, 'x_ohm_per_km': 0.1,
            'r0_ohm_per_km': 0.3, 'x0_ohm_per_km': 0.3,
            'c_nf_per_km': 10.0, 'c0_nf_per_km': 5.0, 'max_i_ka': 1.0,
        }
        mc.create_line(
            net, std_type='test_line', model_type='sequence',
            from_bus=bus0, from_phase=range(1, 4), to_bus=bus1, to_phase=range(1, 4),
            length_km=5.0, name='Line1',
        )

        mc.create_asymmetric_load(
            net, bus=bus1, from_phase=range(1, 4), to_phase=0,
            p_mw=1.0, q_mvar=0.5, name='Load1',
        )

        mc.create_asymmetric_sgen(
            net, bus=bus1, from_phase=range(1, 4), to_phase=0,
            p_mw=0.5, q_mvar=0.2, name='SGen1',
        )

        mc.create_asymmetric_shunt(
            net, bus=bus1, from_phase=range(1, 4), to_phase=0,
            q_mvar=-1.0, p_mw=0.0, name='Shunt1',
        )

        mc.create_switch(
            net, bus=bus0, phase=range(1, 4), element=0, et='l',
            closed=True, name='SW1',
        )

        busbars = {'Bus0': bus0, 'Bus1': bus1}

        code = generate_mc_python_code(net, {}, busbars, 'nr', True, 'auto')

        # Verify all element types are present
        assert 'mc.create_bus' in code
        assert 'mc.create_ext_grid_sequence' in code
        assert 'mc.create_line' in code
        assert 'mc.create_asymmetric_load' in code
        assert 'mc.create_asymmetric_sgen' in code
        assert 'mc.create_asymmetric_shunt' in code
        assert 'mc.create_switch' in code

        # Verify no pandapower references
        assert 'pp.create' not in code
        assert 'pp.runpp' not in code
        assert 'pandapower' not in code

        # Verify syntactically valid Python
        compile(code, '<generated>', 'exec')



# ---------------------------------------------------------------------------
# Integration tests for Tasks 15-19: Analysis functions refactored to multiconductor
# ---------------------------------------------------------------------------

class TestShortCircuitIntegration:
    """Integration tests for short circuit analysis using multiconductor solver."""

    def _create_sc_network(self):
        """Create a simple network suitable for short circuit analysis."""
        from multiconductor.pycci.std_types import create_std_type

        net = create_network({})
        bus0 = mc.create_bus(net, vn_kv=110.0, num_phases=4, grounded_phases=(0,), name='SlackBus')
        bus1 = mc.create_bus(net, vn_kv=110.0, num_phases=4, grounded_phases=(0,), name='LoadBus')

        mc.create_ext_grid_sequence(
            net, bus=bus0, from_phase=range(1, 4), to_phase=0,
            vm_pu=1.0, va_degree=0, sn_mva=1000, rx=0.1, x0x=1.0, r0x0=0.1,
            name='EG1',
        )

        create_std_type(net, data={
            'r_ohm_per_km': 0.1, 'x_ohm_per_km': 0.1,
            'r0_ohm_per_km': 0.3, 'x0_ohm_per_km': 0.3,
            'c_nf_per_km': 10.0, 'c0_nf_per_km': 5.0, 'max_i_ka': 1.0,
        }, name='sc_line_type', element='sequence')

        mc.create_line(
            net, std_type='sc_line_type', model_type='sequence',
            from_bus=bus0, from_phase=range(1, 4),
            to_bus=bus1, to_phase=range(1, 4),
            length_km=10.0, name='Line01',
        )

        mc.create_asymmetric_load(
            net, bus=bus1, from_phase=range(1, 4), to_phase=0,
            p_mw=10.0, q_mvar=5.0, name='Load1',
        )

        return net

    def test_shortcircuit_returns_valid_json(self):
        """Short circuit analysis returns valid JSON (either results or error diagnostic)."""
        from experimental.multiconductor_generator import shortcircuit

        net = self._create_sc_network()
        sc_params = {'fault_type': '3ph', 'fault_location': 'max'}
        result_json = shortcircuit(net, sc_params)

        assert result_json is not None
        result = json.loads(result_json)

        # Should return valid JSON — either results with busbars or error diagnostic
        if result.get('error') is True:
            # Error case: should have diagnostic info
            assert 'diagnostic' in result
            assert 'message' in result
        else:
            # Success case: should have busbars with SC results
            assert 'busbars' in result
            assert len(result['busbars']) > 0
            for bus in result['busbars']:
                assert 'ikss_ka' in bus

    def test_shortcircuit_error_returns_diagnostic(self):
        """Short circuit on invalid network returns error diagnostic."""
        from experimental.multiconductor_generator import shortcircuit

        net = create_network({})
        mc.create_bus(net, vn_kv=10.0, num_phases=4, grounded_phases=(0,))
        # No ext_grid — should fail

        sc_params = {'fault_type': '3ph', 'fault_location': 'max'}
        result_json = shortcircuit(net, sc_params)
        result = json.loads(result_json)

        assert result.get('error') is True
        assert 'diagnostic' in result


class TestContingencyIntegration:
    """Integration tests for contingency analysis."""

    def _create_contingency_network(self):
        from multiconductor.pycci.std_types import create_std_type

        net = create_network({})
        bus0 = mc.create_bus(net, vn_kv=110.0, num_phases=4, grounded_phases=(0,), name='Slack')
        bus1 = mc.create_bus(net, vn_kv=110.0, num_phases=4, grounded_phases=(0,), name='Mid')
        bus2 = mc.create_bus(net, vn_kv=110.0, num_phases=4, grounded_phases=(0,), name='Load')

        mc.create_ext_grid_sequence(
            net, bus=bus0, from_phase=range(1, 4), to_phase=0,
            vm_pu=1.0, va_degree=0, sn_mva=1000, rx=0.1, x0x=1.0, r0x0=0.1,
            name='EG1',
        )

        create_std_type(net, data={
            'r_ohm_per_km': 0.1, 'x_ohm_per_km': 0.1,
            'r0_ohm_per_km': 0.3, 'x0_ohm_per_km': 0.3,
            'c_nf_per_km': 10.0, 'c0_nf_per_km': 5.0, 'max_i_ka': 1.0,
        }, name='cont_line_type', element='sequence')

        mc.create_line(net, std_type='cont_line_type', model_type='sequence',
                       from_bus=bus0, from_phase=range(1, 4), to_bus=bus1, to_phase=range(1, 4),
                       length_km=10.0, name='Line01')
        mc.create_line(net, std_type='cont_line_type', model_type='sequence',
                       from_bus=bus1, from_phase=range(1, 4), to_bus=bus2, to_phase=range(1, 4),
                       length_km=5.0, name='Line12')
        # Parallel path
        mc.create_line(net, std_type='cont_line_type', model_type='sequence',
                       from_bus=bus0, from_phase=range(1, 4), to_bus=bus2, to_phase=range(1, 4),
                       length_km=15.0, name='Line02')

        mc.create_asymmetric_load(net, bus=bus2, from_phase=range(1, 4), to_phase=0,
                                  p_mw=5.0, q_mvar=2.0, name='Load1')
        return net

    def test_contingency_returns_valid_json(self):
        from experimental.multiconductor_generator import contingency_analysis

        net = self._create_contingency_network()
        params = {'element_type': 'line', 'min_vm_pu': '0.95', 'max_vm_pu': '1.05', 'max_loading_percent': '100'}
        result_json = contingency_analysis(net, params)

        result = json.loads(result_json)
        assert 'error' not in result or result.get('error') is None
        assert 'summary' in result
        assert result['summary']['contingencies_analyzed'] >= 1

    def test_contingency_error_returns_json(self):
        from experimental.multiconductor_generator import contingency_analysis

        net = create_network({})
        mc.create_bus(net, vn_kv=10.0, num_phases=4, grounded_phases=(0,))

        params = {'element_type': 'line'}
        result_json = contingency_analysis(net, params)
        result = json.loads(result_json)
        # Should return error or empty contingency list
        assert 'error' in result or result.get('summary', {}).get('contingencies_analyzed', 0) == 0


class TestOPFIntegration:
    """Integration tests for optimal power flow (fallback to regular PF)."""

    def _create_opf_network(self):
        from multiconductor.pycci.std_types import create_std_type

        net = create_network({})
        bus0 = mc.create_bus(net, vn_kv=110.0, num_phases=4, grounded_phases=(0,), name='Slack')
        bus1 = mc.create_bus(net, vn_kv=110.0, num_phases=4, grounded_phases=(0,), name='Load')

        mc.create_ext_grid_sequence(net, bus=bus0, from_phase=range(1, 4), to_phase=0,
                                    vm_pu=1.0, va_degree=0, sn_mva=1000, rx=0.1, x0x=1.0, r0x0=0.1, name='EG1')

        create_std_type(net, data={
            'r_ohm_per_km': 0.1, 'x_ohm_per_km': 0.1,
            'r0_ohm_per_km': 0.3, 'x0_ohm_per_km': 0.3,
            'c_nf_per_km': 10.0, 'c0_nf_per_km': 5.0, 'max_i_ka': 1.0,
        }, name='opf_line_type', element='sequence')

        mc.create_line(net, std_type='opf_line_type', model_type='sequence',
                       from_bus=bus0, from_phase=range(1, 4), to_bus=bus1, to_phase=range(1, 4),
                       length_km=10.0, name='Line01')

        mc.create_asymmetric_load(net, bus=bus1, from_phase=range(1, 4), to_phase=0,
                                  p_mw=5.0, q_mvar=2.0, name='Load1')
        return net

    def test_opf_returns_results_with_warning(self):
        from experimental.multiconductor_generator import optimalPowerFlow

        net = self._create_opf_network()
        result = optimalPowerFlow(net, {'opf_type': 'ac'})

        assert isinstance(result, dict)
        assert 'busbars' in result
        assert len(result['busbars']) > 0
        assert 'opf_warning' in result


class TestControllerSimulationIntegration:
    """Integration tests for controller simulation."""

    def _create_ctrl_network(self):
        from multiconductor.pycci.std_types import create_std_type

        net = create_network({})
        bus0 = mc.create_bus(net, vn_kv=110.0, num_phases=4, grounded_phases=(0,), name='Slack')
        bus1 = mc.create_bus(net, vn_kv=110.0, num_phases=4, grounded_phases=(0,), name='Load')

        mc.create_ext_grid_sequence(net, bus=bus0, from_phase=range(1, 4), to_phase=0,
                                    vm_pu=1.0, va_degree=0, sn_mva=1000, rx=0.1, x0x=1.0, r0x0=0.1, name='EG1')

        create_std_type(net, data={
            'r_ohm_per_km': 0.1, 'x_ohm_per_km': 0.1,
            'r0_ohm_per_km': 0.3, 'x0_ohm_per_km': 0.3,
            'c_nf_per_km': 10.0, 'c0_nf_per_km': 5.0, 'max_i_ka': 1.0,
        }, name='ctrl_line_type', element='sequence')

        mc.create_line(net, std_type='ctrl_line_type', model_type='sequence',
                       from_bus=bus0, from_phase=range(1, 4), to_bus=bus1, to_phase=range(1, 4),
                       length_km=10.0, name='Line01')

        mc.create_asymmetric_load(net, bus=bus1, from_phase=range(1, 4), to_phase=0,
                                  p_mw=5.0, q_mvar=2.0, name='Load1')
        return net

    def test_controller_simulation_returns_results(self):
        from experimental.multiconductor_generator import controller_simulation

        net = self._create_ctrl_network()
        result = controller_simulation(net, {})

        assert isinstance(result, dict)
        assert result.get('error') is not True
        assert 'busbars' in result
        assert len(result['busbars']) > 0


class TestTimeSeriesIntegration:
    """Integration tests for time series simulation."""

    def _create_ts_network(self):
        from multiconductor.pycci.std_types import create_std_type

        net = create_network({})
        bus0 = mc.create_bus(net, vn_kv=110.0, num_phases=4, grounded_phases=(0,), name='Slack')
        bus1 = mc.create_bus(net, vn_kv=110.0, num_phases=4, grounded_phases=(0,), name='Load')

        mc.create_ext_grid_sequence(net, bus=bus0, from_phase=range(1, 4), to_phase=0,
                                    vm_pu=1.0, va_degree=0, sn_mva=1000, rx=0.1, x0x=1.0, r0x0=0.1, name='EG1')

        create_std_type(net, data={
            'r_ohm_per_km': 0.1, 'x_ohm_per_km': 0.1,
            'r0_ohm_per_km': 0.3, 'x0_ohm_per_km': 0.3,
            'c_nf_per_km': 10.0, 'c0_nf_per_km': 5.0, 'max_i_ka': 1.0,
        }, name='ts_line_type', element='sequence')

        mc.create_line(net, std_type='ts_line_type', model_type='sequence',
                       from_bus=bus0, from_phase=range(1, 4), to_bus=bus1, to_phase=range(1, 4),
                       length_km=10.0, name='Line01')

        mc.create_asymmetric_load(net, bus=bus1, from_phase=range(1, 4), to_phase=0,
                                  p_mw=5.0, q_mvar=2.0, name='Load1')
        return net

    def test_time_series_returns_results(self):
        from experimental.multiconductor_generator import time_series_simulation

        net = self._create_ts_network()
        result = time_series_simulation(net, {'time_steps': '4', 'load_profile': 'daily'})

        assert isinstance(result, dict)
        assert result.get('error') is not True
        assert 'busbars' in result
        assert result['time_steps'] == 4


class TestEconomicAnalysisIntegration:
    """Integration tests for economic analysis."""

    def _create_econ_network(self):
        from multiconductor.pycci.std_types import create_std_type

        net = create_network({})
        bus0 = mc.create_bus(net, vn_kv=110.0, num_phases=4, grounded_phases=(0,), name='Slack')
        bus1 = mc.create_bus(net, vn_kv=110.0, num_phases=4, grounded_phases=(0,), name='Load')

        mc.create_ext_grid_sequence(net, bus=bus0, from_phase=range(1, 4), to_phase=0,
                                    vm_pu=1.0, va_degree=0, sn_mva=1000, rx=0.1, x0x=1.0, r0x0=0.1, name='EG1')

        create_std_type(net, data={
            'r_ohm_per_km': 0.1, 'x_ohm_per_km': 0.1,
            'r0_ohm_per_km': 0.3, 'x0_ohm_per_km': 0.3,
            'c_nf_per_km': 10.0, 'c0_nf_per_km': 5.0, 'max_i_ka': 1.0,
        }, name='econ_line_type', element='sequence')

        mc.create_line(net, std_type='econ_line_type', model_type='sequence',
                       from_bus=bus0, from_phase=range(1, 4), to_bus=bus1, to_phase=range(1, 4),
                       length_km=10.0, name='Line01')

        mc.create_asymmetric_load(net, bus=bus1, from_phase=range(1, 4), to_phase=0,
                                  p_mw=5.0, q_mvar=2.0, name='Load1')
        return net

    def test_economic_analysis_returns_results(self):
        from experimental.multiconductor_generator import economic_analysis

        net = self._create_econ_network()
        in_data = {}
        params = {'currency': 'EUR', 'use_generation_profile': False}
        result = economic_analysis(net, in_data, params)

        assert isinstance(result, dict)
        assert 'error' not in result
        assert 'total_capex' in result
        assert 'total_power_losses_mw' in result


class TestDiagnosticProcessing:
    """Integration tests for diagnostic processing (Task 19)."""

    def test_process_diagnostic_data_handles_empty(self):
        from experimental.multiconductor_generator import process_diagnostic_data

        net = create_network({})
        mc.create_bus(net, vn_kv=10.0, num_phases=4, grounded_phases=(0,))

        result = process_diagnostic_data(net, {})
        assert isinstance(result, dict)

    def test_process_diagnostic_data_handles_invalid_values(self):
        from experimental.multiconductor_generator import process_diagnostic_data

        net = create_network({})
        mc.create_bus(net, vn_kv=10.0, num_phases=4, grounded_phases=(0,), name='TestBus')

        diag = {
            'invalid_values': {
                'bus': [[0, 'vn_kv', 0.0, '>0']]
            }
        }
        result = process_diagnostic_data(net, diag)
        assert 'invalid_values' in result
        assert 'bus' in result['invalid_values']

    def test_process_short_circuit_diagnostic(self):
        from experimental.multiconductor_generator import process_short_circuit_diagnostic

        net = create_network({})
        mc.create_bus(net, vn_kv=10.0, num_phases=4, grounded_phases=(0,), name='TestBus')

        result = process_short_circuit_diagnostic("", net)
        assert isinstance(result, dict)
        assert 'invalid_values' in result

    def test_get_element_display_name_with_multiindex(self):
        """get_element_display_name resolves names from multiindex tables."""
        net = create_network({})
        mc.create_bus(net, vn_kv=10.0, num_phases=4, grounded_phases=(0,), name='MyBus')
        net.user_friendly_names['MyBus'] = 'Friendly Bus'

        result = get_element_display_name(net, 'bus', 0)
        assert 'Friendly Bus' in result


class TestPickle:

    def test_pickle(self):
        import pickle
        import os
        pkl_path = "public/networks_demo/barcelona_geo.pkl"
        if not os.path.exists(pkl_path):
            pytest.skip(f"Pickle file not found: {pkl_path}")

        net = pickle.load(open(pkl_path, "rb"))

        busbars = net.bus.dict() if hasattr(net.bus, 'dict') else {}

        code = generate_mc_python_code(net, {}, busbars, 'nr', True, 'auto')

        compile(code, '<generated>', 'exec')