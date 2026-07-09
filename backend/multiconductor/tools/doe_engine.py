"""
Dynamic Operating Envelopes (DOE) for multi-conductor distribution networks.

Implements the decentralised AIMD-based DOE calculation following the methodology in:
Barzegar et al., "Decentralised Calculation of Dynamic Operating Envelopes for
Distributed Energy Resources Management in Distribution Grids" (2023).

For each DER connection point (bus, phase), computes:
  - max_export_mw: maximum allowable active power export (generation, p > 0)
  - max_import_mw: maximum allowable active power import (load, p < 0)

Subject to:
  - Per-phase voltage magnitude bounds: [v_min, v_max] p.u.
  - Line thermal limits: loading_percent <= thermal_limit

Algorithm outline:
  1. Run base-case multi-conductor power flow.
  2. Build radial network tree from the slack bus.
  3. Extract 3x3 phase-domain impedance matrices for every line via the
     sequence-to-phase transformation R_φ = T * diag(R0, R1, R1) * T^H / 3.
  4. Compute per-phase voltage sensitivity matrices (LinDistFlow for multi-conductor):
       S_VP[3i+φ, 3j+ψ] = -Σ_{e ∈ path(root→i) ∩ path(root→j)} R_e[φ,ψ] / V_nom
  5. Run AIMD iterations:
       - All DERs at current DOE export → predict worst-case voltage.
       - Buses/phases where export causes overvoltage: DOE *= β  (multiplicative decrease).
       - Buses/phases within bounds:                   DOE += α  (additive increase).
  6. Repeat for import DOEs (DERs consuming, checking undervoltage).
"""

from __future__ import annotations

import datetime
import logging
import math
from collections import deque
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
_PHASES = [1, 2, 3]  # phase labels: 1=A, 2=B, 3=C
_PHASE_LABEL = {1: "a", 2: "b", 3: "c"}
_SN_MVA_DEFAULT = 100.0
_DOE_DEFAULT_TIME_STEPS = 24


def _coerce_time_steps(value: Any, default: int = _DOE_DEFAULT_TIME_STEPS) -> int:
    """Normalize DOE horizon input while keeping the API bounded."""
    try:
        count = int(value)
    except (TypeError, ValueError):
        count = default
    return max(1, min(count, 8760))


def _build_time_step_axis(time_steps: int) -> List[Dict[str, Any]]:
    count = _coerce_time_steps(time_steps)
    return [
        {
            "timeStep": step,
            "label": f"{step:02d}:00" if count <= 24 else f"T{step + 1}",
        }
        for step in range(count)
    ]


def _as_finite_float(value: Any, fallback: float = 0.0) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return fallback
    return parsed if math.isfinite(parsed) else fallback


def _attach_bus_time_series(
    bus_results: List[Dict[str, Any]],
    time_steps: int,
    *,
    phase_site_export_limit_mw: Optional[float] = None,
    phase_site_import_limit_mw: Optional[float] = None,
    site_export_limit_mw: Optional[float] = None,
    site_import_limit_mw: Optional[float] = None,
) -> None:
    """Attach a bus-level DOE series for popup import/export charts.

    The current algorithms compute one envelope against the base network.
    When no forecast/profile table is supplied, each time step carries that
    computed limit. This preserves the static API contract while making the
    24-hour DOE horizon explicit for visualisation.
    """
    axis = _build_time_step_axis(time_steps)
    for bus in bus_results:
        phases = bus.get("phases")
        phase_count = len(phases) if isinstance(phases, list) and phases else 3
        total_export = _as_finite_float(bus.get("totalExportMw"))
        total_import = _as_finite_float(bus.get("totalImportMw"))

        export_cap = site_export_limit_mw
        if export_cap is None and phase_site_export_limit_mw is not None:
            export_cap = phase_site_export_limit_mw * phase_count
        import_cap = site_import_limit_mw
        if import_cap is None and phase_site_import_limit_mw is not None:
            import_cap = phase_site_import_limit_mw * phase_count

        site_export = max(total_export, _as_finite_float(export_cap, total_export))
        site_import = max(total_import, _as_finite_float(import_cap, total_import))

        bus["timeSeries"] = [
            {
                **point,
                "maxExportMw": round(total_export, 4),
                "maxImportMw": round(total_import, 4),
                "siteExportLimitMw": round(site_export, 4),
                "siteImportLimitMw": round(site_import, 4),
            }
            for point in axis
        ]


def _is_multiconductor_like(net) -> bool:
    for table_name in ("bus", "line", "ext_grid", "asymmetric_load", "asymmetric_sgen"):
        table = getattr(net, table_name, None)
        index = getattr(table, "index", None)
        if getattr(index, "nlevels", 1) > 1:
            return True
    return False


def _run_base_powerflow(net) -> None:
    """Populate base-case result tables when the selected engine can solve them."""
    if _is_multiconductor_like(net):
        try:
            from multiconductor.pycci import cci_powerflow
            cci_powerflow.run_pf(net)
            return
        except ImportError:
            logger.warning("multiconductor not available; trying pandapower base power flow.")
        except Exception as exc:
            logger.warning(f"Multiconductor base power flow failed: {exc}")

    try:
        import pandapower as pp
        pp.runpp(net, numba=False)
    except Exception as exc:
        logger.warning(f"Pandapower base power flow failed: {exc}")


# ---------------------------------------------------------------------------
# Network tree helpers
# ---------------------------------------------------------------------------

def _build_tree(
    net,
) -> Tuple[int, Dict[int, List[int]], Dict[Tuple[int, int], int]]:
    """Return (root_bus_idx, adjacency, edge_to_line_idx).

    root_bus_idx: index of the slack (external-grid) bus.
    adjacency: {bus: [neighbours]}.
    edge_to_line_idx: {(from_bus, to_bus): line_idx} — both orderings stored.
    """
    import pandas as pd

    # --- find root (ext_grid bus) ---
    root = 0
    if hasattr(net, "ext_grid") and not net.ext_grid.empty:
        eg = net.ext_grid
        if isinstance(eg.index, pd.MultiIndex):
            bus_col = eg["bus"] if "bus" in eg.columns else None
            if bus_col is not None and not bus_col.empty:
                root = int(bus_col.iloc[0])
        else:
            if "bus" in eg.columns:
                root = int(eg["bus"].iloc[0])

    # --- build adjacency from lines ---
    adj: Dict[int, List[int]] = {}
    edge_map: Dict[Tuple[int, int], int] = {}

    if hasattr(net, "line") and not net.line.empty:
        line_df = net.line
        for raw_idx, row in line_df.iterrows():
            line_idx = int(raw_idx[0]) if isinstance(raw_idx, tuple) else int(raw_idx)
            fb = int(row["from_bus"])
            tb = int(row["to_bus"])
            adj.setdefault(fb, []).append(tb)
            adj.setdefault(tb, []).append(fb)
            edge_map.setdefault((fb, tb), line_idx)
            edge_map.setdefault((tb, fb), line_idx)

    # transformers treated as zero-impedance connections for tree
    for tbl in ("trafo", "trafo1ph"):
        df = getattr(net, tbl, None)
        if df is None or (hasattr(df, "empty") and df.empty):
            continue
        for raw_idx, row in df.iterrows():
            line_idx = -(int(raw_idx[0]) if isinstance(raw_idx, tuple) else int(raw_idx)) - 1
            for hv_col, lv_col in [("hv_bus", "lv_bus"), ("lv_bus", "hv_bus")]:
                if hv_col in row and lv_col in row:
                    fb = int(row[hv_col])
                    tb = int(row[lv_col])
                    adj.setdefault(fb, []).append(tb)
                    adj.setdefault(tb, []).append(fb)
                    edge_map.setdefault((fb, tb), line_idx)
                    edge_map.setdefault((tb, fb), line_idx)
                    break

    return root, adj, edge_map


def _bfs_paths(
    root: int,
    adj: Dict[int, List[int]],
    edge_map: Dict[Tuple[int, int], int],
) -> Tuple[Dict[int, List[int]], List[int]]:
    """BFS from root. Returns (path_lines_to_bus, bus_order).

    path_lines_to_bus[bus] = list of line indices on the unique path from root to bus.
    bus_order = BFS traversal order (root first).
    """
    path_lines: Dict[int, List[int]] = {root: []}
    visited = {root}
    queue: deque = deque([root])
    order: List[int] = [root]

    while queue:
        curr = queue.popleft()
        for nb in adj.get(curr, []):
            if nb not in visited:
                visited.add(nb)
                line_idx = edge_map.get((curr, nb))
                parent_path = path_lines[curr][:]
                if line_idx is not None:
                    parent_path.append(line_idx)
                path_lines[nb] = parent_path
                queue.append(nb)
                order.append(nb)

    return path_lines, order


# ---------------------------------------------------------------------------
# Impedance extraction
# ---------------------------------------------------------------------------

def _phase_impedance_3x3(r1: float, x1: float, r0: float, x0: float) -> Tuple[np.ndarray, np.ndarray]:
    """Convert positive/zero sequence impedances to 3x3 phase-domain R, X.

    Using the symmetrical-component transformation:
      Z_phase = (1/3) * [[2Z1+Z0, Z0-Z1, Z0-Z1],
                          [Z0-Z1, 2Z1+Z0, Z0-Z1],
                          [Z0-Z1, Z0-Z1, 2Z1+Z0]]
    """
    R = np.array([
        [2 * r1 + r0, r0 - r1, r0 - r1],
        [r0 - r1, 2 * r1 + r0, r0 - r1],
        [r0 - r1, r0 - r1, 2 * r1 + r0],
    ]) / 3.0
    X = np.array([
        [2 * x1 + x0, x0 - x1, x0 - x1],
        [x0 - x1, 2 * x1 + x0, x0 - x1],
        [x0 - x1, x0 - x1, 2 * x1 + x0],
    ]) / 3.0
    return R, X


def _get_line_impedances(net) -> Dict[int, Tuple[np.ndarray, np.ndarray]]:
    """Return {line_idx: (R_3x3_ohm, X_3x3_ohm)} for all lines."""
    result: Dict[int, Tuple[np.ndarray, np.ndarray]] = {}

    if not hasattr(net, "line") or net.line.empty:
        return result

    for raw_idx, row in net.line.iterrows():
        line_idx = int(raw_idx[0]) if isinstance(raw_idx, tuple) else int(raw_idx)
        if line_idx in result:
            continue

        length_km = float(row.get("length_km", 1.0) or 1.0)

        # Try to read per-km values directly from the row
        r1_per_km = float(row.get("r_ohm_per_km", 0.0) or 0.0)
        x1_per_km = float(row.get("x_ohm_per_km", 0.0) or 0.0)
        r0_per_km = float(row.get("r0_ohm_per_km", 0.0) or 0.0)
        x0_per_km = float(row.get("x0_ohm_per_km", 0.0) or 0.0)

        # If not found in row, try std_types
        if r1_per_km == 0 and x1_per_km == 0:
            std_type = row.get("std_type", "")
            if std_type and hasattr(net, "std_types") and isinstance(net.std_types, dict):
                type_data = net.std_types.get("line", {}).get(std_type, {})
                r1_per_km = float(type_data.get("r_ohm_per_km", 0.1))
                x1_per_km = float(type_data.get("x_ohm_per_km", 0.4))
                r0_per_km = float(type_data.get("r0_ohm_per_km", r1_per_km * 3))
                x0_per_km = float(type_data.get("x0_ohm_per_km", x1_per_km * 3))
            else:
                r1_per_km, x1_per_km = 0.1, 0.4
                r0_per_km, x0_per_km = 0.3, 1.2

        if r0_per_km == 0:
            r0_per_km = r1_per_km * 3.0
        if x0_per_km == 0:
            x0_per_km = x1_per_km * 3.0

        r1 = r1_per_km * length_km
        x1 = x1_per_km * length_km
        r0 = r0_per_km * length_km
        x0 = x0_per_km * length_km

        R, X = _phase_impedance_3x3(r1, x1, r0, x0)
        result[line_idx] = (R, X)

    # Transformers: approximate as small series impedance
    for tbl in ("trafo", "trafo1ph"):
        df = getattr(net, tbl, None)
        if df is None or (hasattr(df, "empty") and df.empty):
            continue
        for raw_idx, row in df.iterrows():
            tidx = -(int(raw_idx[0]) if isinstance(raw_idx, tuple) else int(raw_idx)) - 1
            if tidx in result:
                continue
            sn_mva = float(row.get("sn_mva", 1.0) or 1.0)
            vn_hv = float(row.get("vn_hv_kv", 1.0) or 1.0)
            vk_pct = float(row.get("vk_percent", 5.75) or 5.75)
            vkr_pct = float(row.get("vkr_percent", 0.5) or 0.5)
            z_base = (vn_hv ** 2) / sn_mva if sn_mva > 0 else 1.0
            r1 = (vkr_pct / 100.0) * z_base
            x1 = (vk_pct / 100.0) * z_base
            R, X = _phase_impedance_3x3(r1, x1, r1, x1)
            result[tidx] = (R, X)

    return result


# ---------------------------------------------------------------------------
# Sensitivity matrix computation (LinDistFlow — multi-conductor)
# ---------------------------------------------------------------------------

def _compute_sensitivity(
    bus_order: List[int],
    path_lines: Dict[int, List[int]],
    line_impedances: Dict[int, Tuple[np.ndarray, np.ndarray]],
    v_nom: float = 1.0,
) -> Tuple[np.ndarray, np.ndarray]:
    """Compute voltage sensitivity matrices for a radial multi-conductor network.

    LinDistFlow linearization extended to 3-phase mutual coupling:
      ΔV_i^φ ≈ Σ_{j} Σ_{ψ} S_VP[3i+φ, 3j+ψ] * ΔP_j^ψ
                         + S_VQ[3i+φ, 3j+ψ] * ΔQ_j^ψ

    S_VP[3i+φ, 3j+ψ] = -(1/V_nom) * Σ_{e ∈ path(root→i) ∩ path(root→j)} R_e[φ,ψ]
    S_VQ[3i+φ, 3j+ψ] = -(1/V_nom) * Σ_{e ∈ path(root→i) ∩ path(root→j)} X_e[φ,ψ]

    The common-path accumulation is O(N² L) in the worst case but for typical
    radial feeders N is bounded, and we cache path sets.
    """
    n = len(bus_order)
    S_VP = np.zeros((3 * n, 3 * n))
    S_VQ = np.zeros((3 * n, 3 * n))

    bus_to_idx = {b: i for i, b in enumerate(bus_order)}

    # Pre-convert path lists to sets for O(1) intersection tests
    path_sets = {b: set(path_lines.get(b, [])) for b in bus_order}

    for j, bus_j in enumerate(bus_order):
        pj = path_lines.get(bus_j, [])
        if not pj:
            continue
        pj_set = path_sets[bus_j]

        for i, bus_i in enumerate(bus_order):
            pi_set = path_sets[bus_i]
            common = pi_set & pj_set
            if not common:
                continue

            # Accumulate R, X along common path (using j's ordered list to get correct order)
            R_acc = np.zeros((3, 3))
            X_acc = np.zeros((3, 3))
            for e in pj:
                if e in common:
                    if e in line_impedances:
                        R_e, X_e = line_impedances[e]
                        R_acc += R_e
                        X_acc += X_e

            # Export (generation) increases voltage: sensitivity is positive
            # (increase P at j → voltage at i rises)
            S_VP[i * 3:(i + 1) * 3, j * 3:(j + 1) * 3] = R_acc / v_nom
            S_VQ[i * 3:(i + 1) * 3, j * 3:(j + 1) * 3] = X_acc / v_nom

    return S_VP, S_VQ


# ---------------------------------------------------------------------------
# Base-case voltage extraction
# ---------------------------------------------------------------------------

def _extract_base_voltages(
    net, bus_order: List[int]
) -> np.ndarray:
    """Return (3N,) array of per-phase base voltage magnitudes (p.u.)."""
    n = len(bus_order)
    v_base = np.ones(3 * n)  # default: 1 p.u.

    res_bus_3ph = getattr(net, "res_bus_3ph", None)
    if res_bus_3ph is not None and not getattr(res_bus_3ph, "empty", True):
        phase_cols = ["vm_a_pu", "vm_b_pu", "vm_c_pu"]
        for i, bus_idx in enumerate(bus_order):
            if bus_idx not in res_bus_3ph.index:
                continue
            row = res_bus_3ph.loc[bus_idx]
            for ph_i, col in enumerate(phase_cols):
                if col not in row:
                    continue
                try:
                    vm = float(row[col])
                    if math.isfinite(vm) and vm > 0:
                        v_base[i * 3 + ph_i] = vm
                except (TypeError, ValueError):
                    pass
        return v_base

    if not hasattr(net, "res_bus") or net.res_bus.empty:
        return v_base

    for i, bus_idx in enumerate(bus_order):
        if getattr(net.res_bus.index, "nlevels", 1) > 1:
            for ph_i, ph_label in enumerate([1, 2, 3]):
                try:
                    vm = float(net.res_bus.loc[(bus_idx, ph_label), "vm_pu"])
                    if math.isfinite(vm) and vm > 0:
                        v_base[i * 3 + ph_i] = vm
                except (KeyError, TypeError, ValueError):
                    pass
        elif "vm_pu" in net.res_bus.columns and bus_idx in net.res_bus.index:
            try:
                vm = float(net.res_bus.loc[bus_idx, "vm_pu"])
                if math.isfinite(vm) and vm > 0:
                    v_base[i * 3:(i + 1) * 3] = vm
            except (KeyError, TypeError, ValueError):
                pass

    return v_base


# ---------------------------------------------------------------------------
# DER bus discovery
# ---------------------------------------------------------------------------

def _find_der_buses(net) -> Dict[int, Dict[str, bool]]:
    """Return {bus_idx: {phase_label: True}} for buses that can host DERs.

    Any bus with an asymmetric_load, asymmetric_sgen, load, or sgen qualifies.
    Phases are inferred from the MultiIndex or a phase column.
    """
    der_buses: Dict[int, Dict[str, bool]] = {}

    def _add(bus_idx: int, phase: Optional[int] = None) -> None:
        entry = der_buses.setdefault(int(bus_idx), {})
        if phase is None:
            for ph in [1, 2, 3]:
                entry[_PHASE_LABEL[ph]] = True
        elif phase in _PHASE_LABEL:
            entry[_PHASE_LABEL[phase]] = True

    for tbl in ("asymmetric_load", "asymmetric_sgen", "load", "sgen"):
        df = getattr(net, tbl, None)
        if df is None or (hasattr(df, "empty") and df.empty):
            continue
        for raw_idx, row in df.iterrows():
            bus = row.get("bus")
            if bus is None:
                continue
            if isinstance(raw_idx, tuple) and len(raw_idx) >= 2:
                _add(int(bus), int(raw_idx[1]))
            else:
                _add(int(bus))

    return der_buses


# ---------------------------------------------------------------------------
# AIMD algorithm
# ---------------------------------------------------------------------------

def _run_aimd(
    S_VP: np.ndarray,
    S_VQ: np.ndarray,
    v_base: np.ndarray,
    bus_order: List[int],
    der_mask: np.ndarray,
    v_min: float = 0.95,
    v_max: float = 1.05,
    alpha_mw: float = 0.005,
    beta: float = 0.5,
    max_iter: int = 100,
    init_export_mw: float = 0.1,
    init_import_mw: float = 0.1,
    pf_export: float = 1.0,
    pf_import: float = 0.95,
) -> Tuple[np.ndarray, np.ndarray]:
    """Run the AIMD iterations for export and import DOEs.

    Parameters
    ----------
    S_VP, S_VQ : (3N, 3N) voltage sensitivity matrices (MW, MVAR → p.u.)
    v_base     : (3N,) base-case voltage magnitudes (p.u.)
    bus_order  : list of bus indices, length N
    der_mask   : (3N,) boolean — True where a DER is present
    v_min/max  : per-phase voltage limits (p.u.)
    alpha_mw   : additive increase per iteration (MW)
    beta       : multiplicative decrease factor
    max_iter   : AIMD iteration count
    init_export_mw : initial DOE export value (MW per phase)
    init_import_mw : initial DOE import value (MW per phase)
    pf_export  : power factor for export DERs (Q = P * tan(arccos(pf)))
    pf_import  : power factor for import DERs

    Returns
    -------
    doe_export, doe_import : (3N,) arrays of MW limits
    """
    sn_mva = float(getattr(getattr(net, "__dict__", {}), "sn_mva", _SN_MVA_DEFAULT) if False else _SN_MVA_DEFAULT)

    doe_export = np.where(der_mask, init_export_mw, 0.0)
    doe_import = np.where(der_mask, init_import_mw, 0.0)

    tan_phi_exp = math.tan(math.acos(max(pf_export, 1e-6)))
    tan_phi_imp = math.tan(math.acos(max(pf_import, 1e-6)))

    # Physical ceiling: keep DOEs from growing without bound on unconstrained feeders.
    max_doe_export = init_export_mw * 20
    max_doe_import = init_import_mw * 20

    # --- Export DOE: DERs inject P > 0, may cause overvoltage ---
    # AIMD: keep iterating until DOEs are stable (max change < tol) — not just
    # until one iteration passes without a violation, which would under-allocate
    # capacity on feeders that have headroom.
    _tol = 1e-6
    for _it in range(max_iter):
        prev_export = doe_export.copy()

        p_exp = doe_export.copy()
        q_exp = p_exp * tan_phi_exp
        v_pred = v_base + S_VP @ p_exp + S_VQ @ q_exp

        overvoltage = v_pred > v_max  # (3N,)

        for j in range(len(bus_order) * 3):
            if not der_mask[j]:
                continue
            # Column j of S_VP shows which buses are affected by DER at j
            col = S_VP[:, j]
            if np.any(overvoltage & (col > 1e-9)):
                doe_export[j] = max(doe_export[j] * beta, 1e-4)
            else:
                doe_export[j] = min(doe_export[j] + alpha_mw, max_doe_export)

        # Converged only when DOEs are fully stable
        if np.max(np.abs(doe_export - prev_export)) < _tol:
            break

    # --- Import DOE: DERs consume P > 0 (modelled as loads), may cause undervoltage ---
    for _it in range(max_iter):
        prev_import = doe_import.copy()

        p_imp = doe_import.copy()
        q_imp = p_imp * tan_phi_imp
        # Loads decrease voltage (negative injection relative to base)
        v_pred = v_base - S_VP @ p_imp - S_VQ @ q_imp

        undervoltage = v_pred < v_min  # (3N,)

        for j in range(len(bus_order) * 3):
            if not der_mask[j]:
                continue
            col = S_VP[:, j]
            if np.any(undervoltage & (col > 1e-9)):
                doe_import[j] = max(doe_import[j] * beta, 1e-4)
            else:
                doe_import[j] = min(doe_import[j] + alpha_mw, max_doe_import)

        if np.max(np.abs(doe_import - prev_import)) < _tol:
            break

    return doe_export, doe_import


# ---------------------------------------------------------------------------
# Thermal limit check helper
# ---------------------------------------------------------------------------

def _apply_thermal_limits(
    doe_export: np.ndarray,
    doe_import: np.ndarray,
    S_IP: np.ndarray,
    thermal_limit_mw: np.ndarray,
    der_mask: np.ndarray,
) -> Tuple[np.ndarray, np.ndarray]:
    """Scale DOEs down to satisfy branch thermal limits.

    S_IP[3l+φ, 3j+ψ] = ∂|I_l^φ| / ∂P_j^ψ  (positive sensitivity)
    thermal_limit_mw: (3L,) maximum allowable power per phase per line (MW).
    """
    if S_IP is None or S_IP.size == 0:
        return doe_export, doe_import

    # Worst-case branch currents under full export
    i_pred_exp = S_IP @ doe_export  # (3L,)
    i_pred_imp = S_IP @ doe_import

    # Find scaling required to stay within thermal limits
    for l_ph in range(len(thermal_limit_mw)):
        limit = thermal_limit_mw[l_ph]
        if limit <= 0:
            continue
        if i_pred_exp[l_ph] > limit:
            scale = limit / i_pred_exp[l_ph]
            col_exp = S_IP[l_ph, :]
            for j in range(len(doe_export)):
                if der_mask[j] and col_exp[j] > 1e-9:
                    doe_export[j] *= scale
        if i_pred_imp[l_ph] > limit:
            scale = limit / i_pred_imp[l_ph]
            col_imp = S_IP[l_ph, :]
            for j in range(len(doe_import)):
                if der_mask[j] and col_imp[j] > 1e-9:
                    doe_import[j] *= scale

    return doe_export, doe_import


# ---------------------------------------------------------------------------
# Thermal limit extraction
# ---------------------------------------------------------------------------

def _get_thermal_limits_mw(
    net,
    line_order: List[int],
    thermal_limit_percent: float = 100.0,
) -> np.ndarray:
    """Return (3L,) array of per-phase thermal power limits (MW).

    Limit = (thermal_limit_percent / 100) * I_max_ka * V_phase_kv
    where V_phase_kv = V_line_kv / sqrt(3).

    Lines with no ampacity data in std_types are treated as unconstrained
    (set to a very large value so they don't clip DOEs).
    """
    _UNCONSTRAINED = 1e9
    scale = thermal_limit_percent / 100.0
    sqrt3 = math.sqrt(3)

    line_df = getattr(net, "line", None)
    if line_df is None or (hasattr(line_df, "empty") and line_df.empty):
        return np.full(3 * len(line_order), _UNCONSTRAINED)

    # Build {line_idx: row} lookup, deduplicated by first occurrence
    line_rows: Dict[int, object] = {}
    for raw_idx, row in line_df.iterrows():
        lidx = int(raw_idx[0]) if isinstance(raw_idx, tuple) else int(raw_idx)
        if lidx not in line_rows:
            line_rows[lidx] = row

    result = np.full(3 * len(line_order), _UNCONSTRAINED)
    std_types_line = {}
    if hasattr(net, "std_types") and isinstance(net.std_types, dict):
        std_types_line = net.std_types.get("line", {})

    bus_vn: Dict[int, float] = {}
    bus_df = getattr(net, "bus", None)
    if bus_df is not None and not getattr(bus_df, "empty", True):
        for raw_idx, row in bus_df.iterrows():
            bidx = int(raw_idx[0]) if isinstance(raw_idx, tuple) else int(raw_idx)
            if bidx not in bus_vn:
                vn = row.get("vn_kv")
                if vn is not None:
                    try:
                        bus_vn[bidx] = float(vn)
                    except (TypeError, ValueError):
                        pass

    for l, line_idx in enumerate(line_order):
        row = line_rows.get(line_idx)
        if row is None:
            continue

        # Try to get max_i_ka
        max_i_ka: Optional[float] = None
        std_type = row.get("std_type", "")
        if std_type and std_type in std_types_line:
            raw = std_types_line[std_type].get("max_i_ka")
            if raw is not None:
                try:
                    max_i_ka = float(raw)
                except (TypeError, ValueError):
                    pass
        if max_i_ka is None:
            raw = row.get("max_i_ka")
            if raw is not None:
                try:
                    max_i_ka = float(raw)
                except (TypeError, ValueError):
                    pass

        if max_i_ka is None or max_i_ka <= 0:
            continue  # leave as unconstrained

        # V_phase = V_line / sqrt(3); P_max_phase = V_phase * I_max
        from_bus = row.get("from_bus")
        v_line_kv = bus_vn.get(int(from_bus), 1.0) if from_bus is not None else 1.0
        v_phase_kv = v_line_kv / sqrt3
        p_max_phase_mw = scale * max_i_ka * v_phase_kv

        result[l * 3:(l + 1) * 3] = p_max_phase_mw

    return result


# ---------------------------------------------------------------------------
# Branch current sensitivity (thermal constraints)
# ---------------------------------------------------------------------------

def _compute_current_sensitivity(
    bus_order: List[int],
    path_lines: Dict[int, List[int]],
    line_impedances: Dict[int, Tuple[np.ndarray, np.ndarray]],
    line_order: List[int],
    v_nom: float = 1.0,
) -> np.ndarray:
    """Approximate branch current sensitivity: S_IP[3l+φ, 3j+ψ].

    For line l carrying power from bus i downstream:
      ΔI_l^φ ≈ Σ_{j downstream of l} ΔP_j^ψ * R_l^{-1}[φ,ψ] / V_nom  (simplified)

    Here we use a cruder but safe over-estimate: the sensitivity of branch l to
    DER at bus j is non-zero iff j is downstream of l.
    """
    n_bus = len(bus_order)
    n_line = len(line_order)
    if n_line == 0:
        return np.zeros((0, 3 * n_bus))

    # Determine which buses are downstream of each line
    # A bus j is downstream of line l if l is on the path from root to j
    bus_to_idx = {b: i for i, b in enumerate(bus_order)}
    S_IP = np.zeros((3 * n_line, 3 * n_bus))

    for l, line_idx in enumerate(line_order):
        # For each bus, check if this line is on the path to it
        for j, bus_j in enumerate(bus_order):
            pj = path_lines.get(bus_j, [])
            if line_idx in pj:
                # Approximate sensitivity as 1/V_nom (simplified linear model)
                for ph in range(3):
                    S_IP[l * 3 + ph, j * 3 + ph] = 1.0 / v_nom

    return S_IP


def _build_linearized_context(net, thermal_limit_percent: float) -> Dict[str, Any]:
    _run_base_powerflow(net)

    root, adj, edge_map = _build_tree(net)
    path_lines, bus_order = _bfs_paths(root, adj, edge_map)
    if not bus_order:
        raise ValueError("Empty network — no buses found.")

    line_impedances = _get_line_impedances(net)
    v_nom = 1.0
    s_vp, s_vq = _compute_sensitivity(bus_order, path_lines, line_impedances, v_nom)
    v_base = _extract_base_voltages(net, bus_order)
    der_buses = _find_der_buses(net)

    n = len(bus_order)
    der_mask = np.zeros(3 * n, dtype=bool)
    bus_to_idx = {b: i for i, b in enumerate(bus_order)}
    for bus_idx, phase_map in der_buses.items():
        if bus_idx not in bus_to_idx:
            continue
        i = bus_to_idx[bus_idx]
        for ph_i, ph_label in enumerate(["a", "b", "c"]):
            if phase_map.get(ph_label):
                der_mask[i * 3 + ph_i] = True

    if not np.any(der_mask):
        for i in range(1, n):
            der_mask[i * 3:(i + 1) * 3] = True

    line_order = sorted({idx for idx in line_impedances if idx >= 0})
    thermal_mw = _get_thermal_limits_mw(net, line_order, thermal_limit_percent)
    s_ip = _compute_current_sensitivity(
        bus_order, path_lines, line_impedances, line_order, v_nom
    )

    bus_names = _build_bus_name_map(net)

    return {
        "root": root,
        "bus_order": bus_order,
        "s_vp": s_vp,
        "s_vq": s_vq,
        "s_ip": s_ip,
        "thermal_mw": thermal_mw,
        "v_base": v_base,
        "der_mask": der_mask,
        "bus_names": bus_names,
    }


def _build_bus_name_map(net) -> Dict[int, str]:
    bus_names: Dict[int, str] = {}
    if hasattr(net, "bus") and not net.bus.empty:
        for raw_idx, row in net.bus.iterrows():
            bidx = int(raw_idx[0]) if isinstance(raw_idx, tuple) else int(raw_idx)
            name = row.get("name")
            bus_names[bidx] = name if isinstance(name, str) and name.strip() else f"Bus {bidx}"
    return bus_names


def _reporting_bus_indices(net, root: int, fallback: Optional[List[int]] = None) -> List[int]:
    buses: List[int] = []
    seen: set[int] = set()

    bus_df = getattr(net, "bus", None)
    if bus_df is not None and not getattr(bus_df, "empty", True):
        for raw_idx in bus_df.index:
            bus_idx = int(raw_idx[0]) if isinstance(raw_idx, tuple) else int(raw_idx)
            if bus_idx == root or bus_idx in seen:
                continue
            seen.add(bus_idx)
            buses.append(bus_idx)
        if buses:
            return buses

    for bus_idx in fallback or []:
        if bus_idx == root or bus_idx in seen:
            continue
        seen.add(bus_idx)
        buses.append(bus_idx)
    return buses


def _fallback_bus_phase_vm(net, bus_idx: int) -> List[float]:
    return [float(value) for value in _extract_base_voltages(net, [bus_idx])]


def _bounded_linear_limit(
    base_values: np.ndarray,
    sensitivity: np.ndarray,
    *,
    upper: float | None,
    lower: float | None,
    ceiling_mw: float,
) -> float:
    limit = max(float(ceiling_mw), 0.0)
    for base, coeff in zip(base_values, sensitivity):
        if coeff <= 1e-12:
            continue
        if upper is not None:
            headroom = upper - base
        else:
            headroom = base - float(lower)
        if headroom <= 0:
            return 0.0
        limit = min(limit, headroom / coeff)
    return max(limit, 0.0)


def _thermal_linear_limit(s_ip: np.ndarray, thermal_mw: np.ndarray, column: int, ceiling_mw: float) -> float:
    if s_ip is None or s_ip.size == 0:
        return max(float(ceiling_mw), 0.0)
    return _bounded_linear_limit(
        thermal_mw,
        s_ip[:, column],
        upper=None,
        lower=0.0,
        ceiling_mw=ceiling_mw,
    )


class _InputConvexDoeSurrogate:
    """One-hidden-layer ICNN used as a convex feasibility oracle.

    Each hidden unit is ``relu(a_k @ p + b_k)`` for one linearized power-flow
    constraint. The output layer has non-negative weights, so the network is
    convex in the input DER vector. Output is zero exactly when every encoded
    voltage and thermal constraint is satisfied.
    """

    def __init__(
        self,
        constraint_matrix: np.ndarray,
        constraint_bias: np.ndarray,
        der_mask: np.ndarray,
        input_scale_mw: float,
    ) -> None:
        self._active_idx = np.flatnonzero(der_mask)
        self._input_scale_mw = max(float(input_scale_mw), 1e-9)
        self._weights = (
            constraint_matrix[:, self._active_idx] * self._input_scale_mw
            if constraint_matrix.size and len(self._active_idx)
            else np.zeros((len(constraint_bias), 0))
        )
        self._bias = constraint_bias
        self._output_weights = np.ones(len(constraint_bias))

    @property
    def hidden_units(self) -> int:
        return int(len(self._bias))

    def stress(self, p_mw: np.ndarray) -> float:
        if self.hidden_units == 0 or len(self._active_idx) == 0:
            return 0.0
        x = p_mw[self._active_idx] / self._input_scale_mw
        hidden = np.maximum(self._weights @ x + self._bias, 0.0)
        return float(self._output_weights @ hidden)


def _build_icnn_surrogate(
    s_vp: np.ndarray,
    s_vq: np.ndarray,
    s_ip: np.ndarray,
    thermal_mw: np.ndarray,
    v_base: np.ndarray,
    der_mask: np.ndarray,
    *,
    mode: str,
    power_factor: float,
    v_min: float,
    v_max: float,
    input_scale_mw: float,
) -> _InputConvexDoeSurrogate:
    tan_phi = math.tan(math.acos(max(min(power_factor, 1.0), 1e-6)))
    voltage_sensitivity = s_vp + tan_phi * s_vq

    if mode == "export":
        voltage_bias = v_base - v_max
    elif mode == "import":
        # Import is modeled as positive load. Voltage falls as import grows, so
        # undervoltage stress is v_min - (v_base - A @ p).
        voltage_bias = v_min - v_base
    else:
        raise ValueError(f"Unsupported ICNN DOE mode: {mode}")

    matrices = [voltage_sensitivity]
    biases = [voltage_bias]

    if s_ip is not None and s_ip.size:
        constrained_rows = np.isfinite(thermal_mw) & (thermal_mw < 1e8)
        if np.any(constrained_rows):
            matrices.append(s_ip[constrained_rows, :])
            biases.append(-thermal_mw[constrained_rows])

    constraint_matrix = np.vstack(matrices)
    constraint_bias = np.concatenate(biases)
    return _InputConvexDoeSurrogate(
        constraint_matrix,
        constraint_bias,
        der_mask,
        input_scale_mw,
    )


def _solve_icnn_single_der_limits(
    surrogate: _InputConvexDoeSurrogate,
    der_mask: np.ndarray,
    ceiling_mw: float,
    *,
    tolerance: float,
    max_search_iter: int,
) -> np.ndarray:
    limits = np.zeros(len(der_mask))
    ceiling = max(float(ceiling_mw), 0.0)
    if ceiling <= 0:
        return limits

    base = np.zeros(len(der_mask))
    if surrogate.stress(base) > tolerance:
        return limits

    for flat in np.flatnonzero(der_mask):
        lo = 0.0
        hi = ceiling
        candidate = np.zeros(len(der_mask))
        candidate[flat] = hi
        if surrogate.stress(candidate) <= tolerance:
            limits[flat] = hi
            continue
        for _ in range(max_search_iter):
            mid = (lo + hi) / 2.0
            candidate[flat] = mid
            if surrogate.stress(candidate) <= tolerance:
                lo = mid
            else:
                hi = mid
        limits[flat] = lo

    return limits


def _derate_icnn_vector(
    surrogate: _InputConvexDoeSurrogate,
    candidate: np.ndarray,
    *,
    tolerance: float,
    max_search_iter: int,
) -> Tuple[np.ndarray, float]:
    if surrogate.stress(np.zeros_like(candidate)) > tolerance:
        return np.zeros_like(candidate), 0.0
    if surrogate.stress(candidate) <= tolerance:
        return candidate, 1.0

    lo = 0.0
    hi = 1.0
    for _ in range(max_search_iter):
        mid = (lo + hi) / 2.0
        scaled = candidate * mid
        if surrogate.stress(scaled) <= tolerance:
            lo = mid
        else:
            hi = mid
    return candidate * lo, lo


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def compute_doe(
    net,
    v_min: float = 0.95,
    v_max: float = 1.05,
    thermal_limit_percent: float = 100.0,
    alpha_mw: float = 0.005,
    beta: float = 0.5,
    max_iter: int = 100,
    init_export_mw: float = 0.1,
    init_import_mw: float = 0.1,
    pf_export: float = 1.0,
    pf_import: float = 0.95,
    time_steps: int = _DOE_DEFAULT_TIME_STEPS,
) -> Dict:
    """
    Compute Dynamic Operating Envelopes for all DER connection points.

    Parameters
    ----------
    net : multiconductor pandapower network (after base power flow).
    v_min, v_max : per-phase voltage bounds (p.u.).
    thermal_limit_percent : line loading limit (%).
    alpha_mw : additive increase per AIMD iteration (MW/phase).
    beta : multiplicative decrease factor (0 < β < 1).
    max_iter : maximum AIMD iterations.
    init_export_mw : initial maximum export power per phase (MW).
    init_import_mw : initial maximum import power per phase (MW).
    pf_export : export power factor (for reactive power coupling).
    pf_import : import power factor.

    Returns
    -------
    dict with keys:
      success, busResults (per bus per phase DOE), summary, timestamp
    """
    time_step_count = _coerce_time_steps(time_steps)
    try:
        context = _build_linearized_context(net, thermal_limit_percent)
    except ValueError:
        return {"success": False, "error": "Empty network — no buses found."}
    root = context["root"]
    bus_order = context["bus_order"]
    S_VP = context["s_vp"]
    S_VQ = context["s_vq"]
    S_IP = context["s_ip"]
    thermal_mw = context["thermal_mw"]
    v_base = context["v_base"]
    der_mask = context["der_mask"]
    bus_names = context["bus_names"]

    # Run AIMD
    doe_export, doe_import = _run_aimd(
        S_VP, S_VQ, v_base, bus_order, der_mask,
        v_min=v_min, v_max=v_max,
        alpha_mw=alpha_mw, beta=beta,
        max_iter=max_iter,
        init_export_mw=init_export_mw,
        init_import_mw=init_import_mw,
        pf_export=pf_export, pf_import=pf_import,
    )

    # Apply thermal limits (scales down DOEs where branch ampacity is binding)
    doe_export, doe_import = _apply_thermal_limits(
        doe_export, doe_import, S_IP, thermal_mw, der_mask
    )

    # Aggregate results
    reporting_buses = _reporting_bus_indices(net, root, bus_order)
    bus_results = []
    total_export = 0.0
    total_import = 0.0
    bus_to_idx = {b: i for i, b in enumerate(bus_order)}

    for bus_idx in reporting_buses:
        bus_name = bus_names.get(bus_idx, f"Bus {bus_idx}")
        order_idx = bus_to_idx.get(bus_idx)
        base_vm = (
            [float(v_base[order_idx * 3 + ph_i]) for ph_i in range(3)]
            if order_idx is not None
            else _fallback_bus_phase_vm(net, bus_idx)
        )

        per_phase = []
        for ph_i, ph_label in enumerate(["a", "b", "c"]):
            if order_idx is not None:
                flat = order_idx * 3 + ph_i
                exp_mw = float(doe_export[flat]) if der_mask[flat] else 0.0
                imp_mw = float(doe_import[flat]) if der_mask[flat] else 0.0
            else:
                exp_mw = 0.0
                imp_mw = 0.0
            vm_pu = float(base_vm[ph_i])
            per_phase.append({
                "phase": ph_label.upper(),
                "vmBasePu": round(vm_pu, 4),
                "maxExportMw": round(exp_mw, 4),
                "maxImportMw": round(imp_mw, 4),
            })

        total_exp = sum(p["maxExportMw"] for p in per_phase)
        total_imp = sum(p["maxImportMw"] for p in per_phase)
        total_export += total_exp
        total_import += total_imp

        bus_results.append({
            "busIdx": bus_idx,
            "name": bus_name,
            "phases": per_phase,
            "totalExportMw": round(total_exp, 4),
            "totalImportMw": round(total_imp, 4),
        })

    _attach_bus_time_series(bus_results, time_step_count)

    # Compute predicted worst-case violation margin
    p_at_doe = doe_export.copy()
    q_at_doe = p_at_doe * math.tan(math.acos(max(pf_export, 1e-6)))
    v_check = v_base + S_VP @ p_at_doe + S_VQ @ q_at_doe
    max_v = float(np.max(v_check))
    min_v = float(np.min(v_check))
    violations = int(np.sum(v_check > v_max) + np.sum(v_check < v_min))

    return {
        "success": True,
        "networkId": None,
        "timestamp": datetime.datetime.now().isoformat(),
        "algorithm": "aimd",
        "params": {
            "vMin": v_min,
            "vMax": v_max,
            "thermalLimitPercent": thermal_limit_percent,
            "alphaMw": alpha_mw,
            "beta": beta,
            "maxIter": max_iter,
            "initExportMw": init_export_mw,
            "initImportMw": init_import_mw,
            "timeSteps": time_step_count,
        },
        "summary": {
            "totalExportMw": round(total_export, 4),
            "totalImportMw": round(total_import, 4),
            "derBusCount": len([b for b in bus_results if b["totalExportMw"] > 0 or b["totalImportMw"] > 0]),
            "busCount": len(bus_results),
            "maxVoltPu": round(max_v, 4),
            "minVoltPu": round(min_v, 4),
            "voltageViolations": violations,
        },
        "timeSteps": _build_time_step_axis(time_step_count),
        "busResults": bus_results,
    }


def compute_doe_linearized_power_flow(
    net,
    v_min: float = 0.95,
    v_max: float = 1.05,
    thermal_limit_percent: float = 100.0,
    max_export_mw: float = 0.01,
    max_import_mw: float = 0.014,
    pf_export: float = 1.0,
    pf_import: float = 0.95,
    time_steps: int = _DOE_DEFAULT_TIME_STEPS,
) -> Dict:
    """Compute DOE limits directly from linearized power-flow sensitivities."""
    time_step_count = _coerce_time_steps(time_steps)
    try:
        context = _build_linearized_context(net, thermal_limit_percent)
    except ValueError:
        return {"success": False, "error": "Empty network — no buses found."}

    root = context["root"]
    bus_order = context["bus_order"]
    s_vp = context["s_vp"]
    s_vq = context["s_vq"]
    s_ip = context["s_ip"]
    thermal_mw = context["thermal_mw"]
    v_base = context["v_base"]
    der_mask = context["der_mask"]
    bus_names = context["bus_names"]

    tan_phi_exp = math.tan(math.acos(max(min(pf_export, 1.0), 1e-6)))
    tan_phi_imp = math.tan(math.acos(max(min(pf_import, 1.0), 1e-6)))

    doe_export = np.zeros_like(v_base)
    doe_import = np.zeros_like(v_base)
    for flat in range(len(v_base)):
        if not der_mask[flat]:
            continue

        export_sensitivity = s_vp[:, flat] + tan_phi_exp * s_vq[:, flat]
        import_sensitivity = s_vp[:, flat] + tan_phi_imp * s_vq[:, flat]
        voltage_export = _bounded_linear_limit(
            v_base,
            export_sensitivity,
            upper=v_max,
            lower=None,
            ceiling_mw=max_export_mw,
        )
        voltage_import = _bounded_linear_limit(
            v_base,
            import_sensitivity,
            upper=None,
            lower=v_min,
            ceiling_mw=max_import_mw,
        )
        doe_export[flat] = min(
            voltage_export,
            _thermal_linear_limit(s_ip, thermal_mw, flat, max_export_mw),
        )
        doe_import[flat] = min(
            voltage_import,
            _thermal_linear_limit(s_ip, thermal_mw, flat, max_import_mw),
        )

    reporting_buses = _reporting_bus_indices(net, root, bus_order)
    bus_results = []
    total_export = 0.0
    total_import = 0.0
    bus_to_idx = {b: i for i, b in enumerate(bus_order)}
    for bus_idx in reporting_buses:
        order_idx = bus_to_idx.get(bus_idx)
        base_vm = (
            [float(v_base[order_idx * 3 + ph_i]) for ph_i in range(3)]
            if order_idx is not None
            else _fallback_bus_phase_vm(net, bus_idx)
        )

        per_phase = []
        for ph_i, ph_label in enumerate(["a", "b", "c"]):
            if order_idx is not None:
                flat = order_idx * 3 + ph_i
                exp_mw = float(doe_export[flat])
                imp_mw = float(doe_import[flat])
            else:
                exp_mw = 0.0
                imp_mw = 0.0
            per_phase.append({
                "phase": ph_label.upper(),
                "vmBasePu": round(float(base_vm[ph_i]), 4),
                "maxExportMw": round(exp_mw, 4),
                "maxImportMw": round(imp_mw, 4),
            })

        total_exp = sum(p["maxExportMw"] for p in per_phase)
        total_imp = sum(p["maxImportMw"] for p in per_phase)
        total_export += total_exp
        total_import += total_imp
        bus_results.append({
            "busIdx": bus_idx,
            "name": bus_names.get(bus_idx, f"Bus {bus_idx}"),
            "phases": per_phase,
            "totalExportMw": round(total_exp, 4),
            "totalImportMw": round(total_imp, 4),
        })

    _attach_bus_time_series(
        bus_results,
        time_step_count,
        phase_site_export_limit_mw=max_export_mw,
        phase_site_import_limit_mw=max_import_mw,
    )

    q_export = doe_export * tan_phi_exp
    q_import = doe_import * tan_phi_imp
    v_export_check = v_base + s_vp @ doe_export + s_vq @ q_export
    v_import_check = v_base - s_vp @ doe_import - s_vq @ q_import
    max_v = float(np.max(v_export_check)) if len(v_export_check) else 0.0
    min_v = float(np.min(v_import_check)) if len(v_import_check) else 0.0
    violations = int(np.sum(v_export_check > v_max) + np.sum(v_import_check < v_min))

    return {
        "success": True,
        "networkId": None,
        "timestamp": datetime.datetime.now().isoformat(),
        "algorithm": "linearized_power_flow",
        "params": {
            "vMin": v_min,
            "vMax": v_max,
            "thermalLimitPercent": thermal_limit_percent,
            "maxExportMw": max_export_mw,
            "maxImportMw": max_import_mw,
            "pfExport": pf_export,
            "pfImport": pf_import,
            "timeSteps": time_step_count,
        },
        "summary": {
            "totalExportMw": round(total_export, 4),
            "totalImportMw": round(total_import, 4),
            "derBusCount": len([b for b in bus_results if b["totalExportMw"] > 0 or b["totalImportMw"] > 0]),
            "busCount": len(bus_results),
            "maxVoltPu": round(max_v, 4),
            "minVoltPu": round(min_v, 4),
            "voltageViolations": violations,
        },
        "timeSteps": _build_time_step_axis(time_step_count),
        "busResults": bus_results,
    }


def compute_doe_icnn(
    net,
    v_min: float = 0.95,
    v_max: float = 1.05,
    thermal_limit_percent: float = 100.0,
    max_export_mw: float = 0.01,
    max_import_mw: float = 0.014,
    pf_export: float = 1.0,
    pf_import: float = 0.95,
    tolerance: float = 1e-8,
    max_search_iter: int = 60,
    time_steps: int = _DOE_DEFAULT_TIME_STEPS,
) -> Dict:
    """Compute DOE with a physics-informed Input Convex Neural Network.

    The ICNN hidden units encode linearized power-flow voltage and thermal
    constraints. Per-DER limits are first found independently with the convex
    network as a feasibility oracle, then globally derated so the reported DOE
    vector is feasible when all DERs operate at their envelope simultaneously.
    """
    time_step_count = _coerce_time_steps(time_steps)
    try:
        context = _build_linearized_context(net, thermal_limit_percent)
    except ValueError:
        return {"success": False, "error": "Empty network — no buses found."}

    root = context["root"]
    bus_order = context["bus_order"]
    s_vp = context["s_vp"]
    s_vq = context["s_vq"]
    s_ip = context["s_ip"]
    thermal_mw = context["thermal_mw"]
    v_base = context["v_base"]
    der_mask = context["der_mask"]
    bus_names = context["bus_names"]

    search_iter = max(int(max_search_iter), 1)
    stress_tolerance = max(float(tolerance), 0.0)

    export_surrogate = _build_icnn_surrogate(
        s_vp,
        s_vq,
        s_ip,
        thermal_mw,
        v_base,
        der_mask,
        mode="export",
        power_factor=pf_export,
        v_min=v_min,
        v_max=v_max,
        input_scale_mw=max_export_mw,
    )
    import_surrogate = _build_icnn_surrogate(
        s_vp,
        s_vq,
        s_ip,
        thermal_mw,
        v_base,
        der_mask,
        mode="import",
        power_factor=pf_import,
        v_min=v_min,
        v_max=v_max,
        input_scale_mw=max_import_mw,
    )

    independent_export = _solve_icnn_single_der_limits(
        export_surrogate,
        der_mask,
        max_export_mw,
        tolerance=stress_tolerance,
        max_search_iter=search_iter,
    )
    independent_import = _solve_icnn_single_der_limits(
        import_surrogate,
        der_mask,
        max_import_mw,
        tolerance=stress_tolerance,
        max_search_iter=search_iter,
    )
    doe_export, export_scale = _derate_icnn_vector(
        export_surrogate,
        independent_export,
        tolerance=stress_tolerance,
        max_search_iter=search_iter,
    )
    doe_import, import_scale = _derate_icnn_vector(
        import_surrogate,
        independent_import,
        tolerance=stress_tolerance,
        max_search_iter=search_iter,
    )

    reporting_buses = _reporting_bus_indices(net, root, bus_order)
    bus_results = []
    total_export = 0.0
    total_import = 0.0
    bus_to_idx = {b: i for i, b in enumerate(bus_order)}
    for bus_idx in reporting_buses:
        order_idx = bus_to_idx.get(bus_idx)
        base_vm = (
            [float(v_base[order_idx * 3 + ph_i]) for ph_i in range(3)]
            if order_idx is not None
            else _fallback_bus_phase_vm(net, bus_idx)
        )

        per_phase = []
        for ph_i, ph_label in enumerate(["a", "b", "c"]):
            if order_idx is not None:
                flat = order_idx * 3 + ph_i
                exp_mw = float(doe_export[flat])
                imp_mw = float(doe_import[flat])
            else:
                exp_mw = 0.0
                imp_mw = 0.0
            per_phase.append({
                "phase": ph_label.upper(),
                "vmBasePu": round(float(base_vm[ph_i]), 4),
                "maxExportMw": round(exp_mw, 4),
                "maxImportMw": round(imp_mw, 4),
            })

        total_exp = sum(p["maxExportMw"] for p in per_phase)
        total_imp = sum(p["maxImportMw"] for p in per_phase)
        total_export += total_exp
        total_import += total_imp
        bus_results.append({
            "busIdx": bus_idx,
            "name": bus_names.get(bus_idx, f"Bus {bus_idx}"),
            "phases": per_phase,
            "totalExportMw": round(total_exp, 4),
            "totalImportMw": round(total_imp, 4),
        })

    _attach_bus_time_series(
        bus_results,
        time_step_count,
        phase_site_export_limit_mw=max_export_mw,
        phase_site_import_limit_mw=max_import_mw,
    )

    tan_phi_exp = math.tan(math.acos(max(min(pf_export, 1.0), 1e-6)))
    tan_phi_imp = math.tan(math.acos(max(min(pf_import, 1.0), 1e-6)))
    v_export_check = v_base + s_vp @ doe_export + s_vq @ (doe_export * tan_phi_exp)
    v_import_check = v_base - s_vp @ doe_import - s_vq @ (doe_import * tan_phi_imp)
    max_v = float(np.max(v_export_check)) if len(v_export_check) else 0.0
    min_v = float(np.min(v_import_check)) if len(v_import_check) else 0.0
    violation_eps = max(stress_tolerance, 1e-9)
    violations = int(
        np.sum(v_export_check > (v_max + violation_eps))
        + np.sum(v_import_check < (v_min - violation_eps))
    )

    return {
        "success": True,
        "networkId": None,
        "timestamp": datetime.datetime.now().isoformat(),
        "algorithm": "icnn",
        "params": {
            "vMin": v_min,
            "vMax": v_max,
            "thermalLimitPercent": thermal_limit_percent,
            "maxExportMw": max_export_mw,
            "maxImportMw": max_import_mw,
            "pfExport": pf_export,
            "pfImport": pf_import,
            "icnnHiddenUnits": float(export_surrogate.hidden_units + import_surrogate.hidden_units),
            "icnnExportScale": round(float(export_scale), 8),
            "icnnImportScale": round(float(import_scale), 8),
            "timeSteps": time_step_count,
        },
        "summary": {
            "totalExportMw": round(total_export, 4),
            "totalImportMw": round(total_import, 4),
            "derBusCount": len([b for b in bus_results if b["totalExportMw"] > 0 or b["totalImportMw"] > 0]),
            "busCount": len(bus_results),
            "maxVoltPu": round(max_v, 4),
            "minVoltPu": round(min_v, 4),
            "voltageViolations": violations,
        },
        "timeSteps": _build_time_step_axis(time_step_count),
        "busResults": bus_results,
    }


# ---------------------------------------------------------------------------
# Traditional DOE — Proportional Allocation (Team-Nando OE1-Ideal)
# ---------------------------------------------------------------------------

def compute_doe_traditional(
    net,
    v_min: float = 0.95,
    v_max: float = 1.05,
    thermal_limit_percent: float = 100.0,
    max_export_mw: float = 0.01,
    max_import_mw: float = 0.014,
    step_size_mw: float = 0.0005,
    pf_export: float = 1.0,
    pf_import: float = 0.95,
    time_steps: int = _DOE_DEFAULT_TIME_STEPS,
) -> Dict:
    """
    Traditional OE proportional allocation algorithm ported from Team-Nando/OE1-Ideal.

    Reference: https://github.com/Team-Nando/OE1-Ideal
    University of Melbourne — Assessing the Benefits of Using Operating Envelopes
    to Orchestrate DERs Across Australia.

    All active DER buses share the same OE value (proportional allocation).
    The algorithm iteratively runs power flow, reducing the common OE by
    ``step_size_mw`` whenever any voltage or thermal constraint is violated.

    Parameters
    ----------
    net : pandapower network (standard or multiconductor).
    v_min, v_max : per-bus voltage magnitude limits (p.u.).
    thermal_limit_percent : maximum allowable line loading (%).
    max_export_mw : initial (maximum) export OE per DER bus (MW).
    max_import_mw : initial (maximum) import OE per DER bus (MW).
    step_size_mw : OE reduction step when a violation is detected (MW).
    pf_export : export power factor (DER generation).
    pf_import : import power factor (customer load).

    Returns
    -------
    dict compatible with the existing DOE result schema.
    """
    import math
    import copy
    import datetime

    time_step_count = _coerce_time_steps(time_steps)
    tan_phi_exp = math.tan(math.acos(max(min(pf_export, 1.0), 1e-6)))
    tan_phi_imp = math.tan(math.acos(max(min(pf_import, 1.0), 1e-6)))

    # -----------------------------------------------------------------------
    # Determine whether to use multiconductor or standard pandapower runpp
    # -----------------------------------------------------------------------
    def _run_powerflow(working_net):
        """Run power flow on the network; return True if converged."""
        try:
            from multiconductor.pycci import cci_powerflow
            cci_powerflow.run_pf(working_net)
            return True
        except ImportError:
            pass
        except Exception:
            pass
        # Fallback to standard pandapower
        try:
            import pandapower as pp
            pp.runpp(working_net, numba=False)
            return True
        except Exception:
            return False

    # -----------------------------------------------------------------------
    # Find DER buses (buses with sgen or asymmetric_sgen)
    # -----------------------------------------------------------------------
    _OE_ROUND_DECIMALS = 10  # decimal places used when reducing OE by step_size
    der_bus_set: set[int] = set()
    root = 0
    if hasattr(net, "ext_grid") and not net.ext_grid.empty:
        try:
            root = int(net.ext_grid["bus"].iloc[0])
        except Exception:
            pass

    for tbl in ("sgen", "asymmetric_sgen"):
        df = getattr(net, tbl, None)
        if df is None or (hasattr(df, "empty") and df.empty):
            continue
        for raw_idx, row in df.iterrows():
            bus = row.get("bus")
            if bus is None:
                continue
            der_bus_set.add(int(bus))

    # If no sgen, fall back to all non-root load buses
    if not der_bus_set:
        for tbl in ("load", "asymmetric_load"):
            df = getattr(net, tbl, None)
            if df is None or (hasattr(df, "empty") and df.empty):
                continue
            for raw_idx, row in df.iterrows():
                bus = row.get("bus")
                if bus is not None and int(bus) != root:
                    der_bus_set.add(int(bus))

    der_buses = list(der_bus_set)

    if not der_buses:
        return {
            "success": False,
            "error": "No DER buses found in the network.",
            "timestamp": datetime.datetime.now().isoformat(),
            "algorithm": "traditional",
        }

    # -----------------------------------------------------------------------
    # Helper: check violations on result tables
    # -----------------------------------------------------------------------
    def _has_voltage_overvoltage(working_net) -> bool:
        res_bus = getattr(working_net, "res_bus", None)
        if res_bus is None or (hasattr(res_bus, "empty") and res_bus.empty):
            return False
        if "vm_pu" in res_bus.columns:
            try:
                return bool((res_bus["vm_pu"] > v_max).any())
            except Exception:
                pass
        return False

    def _has_voltage_undervoltage(working_net) -> bool:
        res_bus = getattr(working_net, "res_bus", None)
        if res_bus is None or (hasattr(res_bus, "empty") and res_bus.empty):
            return False
        if "vm_pu" in res_bus.columns:
            try:
                return bool((res_bus["vm_pu"] < v_min).any())
            except Exception:
                pass
        return False

    def _has_thermal_violation(working_net) -> bool:
        res_line = getattr(working_net, "res_line", None)
        if res_line is None or (hasattr(res_line, "empty") and res_line.empty):
            return False
        if "loading_percent" in res_line.columns:
            try:
                return bool((res_line["loading_percent"] > thermal_limit_percent).any())
            except Exception:
                pass
        return False

    # -----------------------------------------------------------------------
    # Helper: apply OE value to all DER buses as sgen injections
    # -----------------------------------------------------------------------
    def _set_der_power_export(working_net, oe_mw: float) -> None:
        """Set all DER sgen buses to oe_mw export."""
        q_mvar = oe_mw * tan_phi_exp

        for tbl in ("sgen", "asymmetric_sgen"):
            df = getattr(working_net, tbl, None)
            if df is None or (hasattr(df, "empty") and df.empty):
                continue
            for raw_idx, row in df.iterrows():
                bus = row.get("bus")
                if bus is not None and int(bus) in der_bus_set:
                    try:
                        df.at[raw_idx, "p_mw"] = oe_mw
                        if "q_mvar" in df.columns:
                            df.at[raw_idx, "q_mvar"] = q_mvar
                    except Exception:
                        pass

    def _set_der_power_import(working_net, oe_mw: float) -> None:
        """Set all DER buses to oe_mw import (as loads)."""
        q_mvar = oe_mw * tan_phi_imp

        # Set existing loads at DER buses
        for tbl in ("load", "asymmetric_load"):
            df = getattr(working_net, tbl, None)
            if df is None or (hasattr(df, "empty") and df.empty):
                continue
            for raw_idx, row in df.iterrows():
                bus = row.get("bus")
                if bus is not None and int(bus) in der_bus_set:
                    try:
                        df.at[raw_idx, "p_mw"] = oe_mw
                        if "q_mvar" in df.columns:
                            df.at[raw_idx, "q_mvar"] = q_mvar
                    except Exception:
                        pass

    # -----------------------------------------------------------------------
    # Export OE calculation (proportional allocation, from Team-Nando OE1-Ideal)
    # -----------------------------------------------------------------------
    net_exp = copy.deepcopy(net)
    oe_export_mw = max_export_mw

    converged_export = False
    while oe_export_mw >= 0:
        _set_der_power_export(net_exp, oe_export_mw)
        if _run_powerflow(net_exp):
            voltage_ok = not _has_voltage_overvoltage(net_exp)
            thermal_ok = not _has_thermal_violation(net_exp)
            if voltage_ok and thermal_ok:
                converged_export = True
                break
        # Reduce OE and retry
        oe_export_mw = round(oe_export_mw - step_size_mw, _OE_ROUND_DECIMALS)
        if oe_export_mw < 0:
            oe_export_mw = 0.0
            break

    # -----------------------------------------------------------------------
    # Import OE calculation (proportional allocation)
    # -----------------------------------------------------------------------
    net_imp = copy.deepcopy(net)
    oe_import_mw = max_import_mw

    converged_import = False
    while oe_import_mw >= 0:
        _set_der_power_import(net_imp, oe_import_mw)
        if _run_powerflow(net_imp):
            voltage_ok = not _has_voltage_undervoltage(net_imp)
            thermal_ok = not _has_thermal_violation(net_imp)
            if voltage_ok and thermal_ok:
                converged_import = True
                break
        oe_import_mw = round(oe_import_mw - step_size_mw, _OE_ROUND_DECIMALS)
        if oe_import_mw < 0:
            oe_import_mw = 0.0
            break

    # -----------------------------------------------------------------------
    # Extract final bus-level results (same OE for all DER buses)
    # -----------------------------------------------------------------------
    bus_names = _build_bus_name_map(net)

    # Extract base voltages from last export power flow result
    base_vm: Dict[int, float] = {}
    if hasattr(net_exp, "res_bus") and not net_exp.res_bus.empty:
        res_bus = net_exp.res_bus
        if "vm_pu" in res_bus.columns:
            for raw_idx, row in res_bus.iterrows():
                bidx = int(raw_idx[0]) if isinstance(raw_idx, tuple) else int(raw_idx)
                try:
                    vm = float(row["vm_pu"])
                    if math.isfinite(vm) and vm > 0:
                        base_vm[bidx] = vm
                except Exception:
                    pass

    reporting_buses = _reporting_bus_indices(net, root, der_buses)
    bus_results = []
    total_export = 0.0
    total_import = 0.0
    max_v = 0.0
    min_v = float("inf")

    for bus_idx in reporting_buses:
        bus_name = bus_names.get(bus_idx, f"Bus {bus_idx}")
        vm_pu = base_vm.get(bus_idx, 1.0)
        max_v = max(max_v, vm_pu)
        min_v = min(min_v, vm_pu)
        is_der_bus = bus_idx in der_bus_set
        bus_exp = oe_export_mw if is_der_bus else 0.0
        bus_imp = oe_import_mw if is_der_bus else 0.0

        # Three phases — all get the same OE value (proportional allocation)
        per_phase = [
            {
                "phase": ph,
                "vmBasePu": round(vm_pu, 4),
                "maxExportMw": round(bus_exp / 3, 4),
                "maxImportMw": round(bus_imp / 3, 4),
            }
            for ph in ("A", "B", "C")
        ]
        total_export += bus_exp
        total_import += bus_imp

        bus_results.append({
            "busIdx": bus_idx,
            "name": bus_name,
            "phases": per_phase,
            "totalExportMw": round(bus_exp, 4),
            "totalImportMw": round(bus_imp, 4),
        })

    if min_v == float("inf"):
        min_v = 0.0

    _attach_bus_time_series(
        bus_results,
        time_step_count,
        site_export_limit_mw=max_export_mw,
        site_import_limit_mw=max_import_mw,
    )

    return {
        "success": True,
        "timestamp": datetime.datetime.now().isoformat(),
        "algorithm": "traditional",
        "params": {
            "vMin": v_min,
            "vMax": v_max,
            "thermalLimitPercent": thermal_limit_percent,
            "maxExportMw": max_export_mw,
            "maxImportMw": max_import_mw,
            "stepSizeMw": step_size_mw,
            "oeExportMw": round(oe_export_mw, 6),
            "oeImportMw": round(oe_import_mw, 6),
            "timeSteps": time_step_count,
        },
        "summary": {
            "totalExportMw": round(total_export, 4),
            "totalImportMw": round(total_import, 4),
            "derBusCount": len(der_buses),
            "busCount": len(bus_results),
            "maxVoltPu": round(max_v, 4),
            "minVoltPu": round(min_v, 4),
            "voltageViolations": 0,
        },
        "timeSteps": _build_time_step_axis(time_step_count),
        "busResults": bus_results,
    }


def run_doe_from_ui(
    elements: List[Dict],
    connections: List[Dict],
    network_id: str,
    options: Optional[Dict] = None,
) -> Dict:
    """Build a multiconductor network from UI elements and compute DOE.

    This is the entry point called from the FastAPI endpoint.
    """
    opts = options or {}
    try:
        from backend.network_converters import build_mc_from_ui
    except ImportError:
        try:
            from scripts.network_converters import build_mc_from_ui
        except ImportError:
            try:
                from network_converters import build_mc_from_ui  # type: ignore
            except ImportError:
                return {
                    "success": False,
                    "error": "network_converters module not found",
                }

    try:
        net = build_mc_from_ui(elements, connections)
    except Exception as exc:
        logger.error(f"Failed to build network for DOE: {exc}")
        return {"success": False, "error": str(exc)}

    result = compute_doe(
        net,
        v_min=float(opts.get("vMin", 0.95)),
        v_max=float(opts.get("vMax", 1.05)),
        thermal_limit_percent=float(opts.get("thermalLimitPercent", 100.0)),
        alpha_mw=float(opts.get("alphaMw", 0.005)),
        beta=float(opts.get("beta", 0.5)),
        max_iter=int(opts.get("maxIter", 100)),
        init_export_mw=float(opts.get("initExportMw", 0.1)),
        init_import_mw=float(opts.get("initImportMw", 0.1)),
        pf_export=float(opts.get("pfExport", 1.0)),
        pf_import=float(opts.get("pfImport", 0.95)),
        time_steps=opts.get("timeSteps", opts.get("time_steps", _DOE_DEFAULT_TIME_STEPS)),
    )
    result["networkId"] = network_id
    return result
