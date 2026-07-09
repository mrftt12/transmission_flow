"""
=============================================================================
4-Phase (3-Phase + Neutral) Forward/Backward Sweep (FBSW) Load Flow Solver
=============================================================================
Structure:
  Phase 1 – Network Data Structures  (buses, branches, loads as dicts/DataFrames)
  Phase 2 – Radial Tree Topology     (parent-child adjacency, traversal order)
  Phase 3 – Backward Sweep           (KCL leaf→root, accumulate branch currents)
  Phase 4 – Forward Sweep            (V_child = V_parent - Z @ I, root→leaf)

Convergence criterion: max |ΔV| per phase < 1e-4 pu across all buses.

Formulation notes
-----------------
All quantities are in PER-UNIT (pu).  Bases are defined at the top.
The 4-phase (A, B, C, N) system uses 4×4 complex branch impedance matrices
expressed in pu.  Kirchhoff's current law is applied per-phase:
    I_branch[k] = I_load[k] + Σ I_branch[children(k)]    ← backward
    V[child]    = V[parent] - Z4x4 @ I_branch[child]      ← forward
Load current injection:
    I_load[ph] = conj( S_ph_pu / V[ph] )

To substitute real network data, replace only the block labelled
  ── NETWORK DATA (swap here for real data) ──

=============================================================================
"""

import json
import logging
import sqlite3
import sys
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Dict, Iterable, List, Optional

import numpy as np
import pandas as pd

logger = logging.getLogger("fbsw_solver")


def load_multiconductor_network(db_path: str, network_id: str):
    """
    Load network data from multiconductor SQLite database.

    Returns (buses_df, branches_df, loads_df, n_phases)
    where loads_df has net S_pu = S_load - S_sgen + S_shunt (constant power model)
    """
    conn = sqlite3.connect(db_path)

    # Load buses
    buses_df = pd.read_sql_query("SELECT * FROM bus WHERE network_id = ?", conn, params=(network_id,))
    buses_df = buses_df.set_index(['index', 'phase'])
    buses_df = buses_df.reset_index()
    buses_df['bus_id'] = buses_df['index'].astype(str) + '_' + buses_df['phase'].astype(str)
    buses_df['is_slack'] = buses_df['type'] == 'ext_grid'  # assume ext_grid is slack
    buses_df['vbase'] = buses_df['vn_kv'] * 1000  # kV to V

    # Determine n_phases from max phase
    n_phases = int(buses_df['phase'].max()) + 1

    # Load lines
    lines_df = pd.read_sql_query("SELECT * FROM line WHERE network_id = ?", conn, params=(network_id,))
    branches_df = []
    for _, row in lines_df.iterrows():
        # Assume diagonal impedance for simplicity, or load from matrix_std_type
        # For now, use r_ohm, x_ohm as diagonal
        Z = np.zeros((n_phases, n_phases), dtype=complex)
        for p in range(n_phases):
            Z[p, p] = complex(row['r_ohm'], row['x_ohm'])
        branches_df.append({
            'from_bus': str(row['from_bus']) + '_' + str(row['from_phase']),
            'to_bus': str(row['to_bus']) + '_' + str(row['to_phase']),
            'length_km': 1.0,  # assume 1 km, or load length
            'Z_pu': Z / Z_BASE
        })
    branches_df = pd.DataFrame(branches_df)

    # Aggregate net loads: S_net = S_load - S_sgen + S_shunt
    net_loads = {}

    # Loads (consumption)
    loads_df = pd.read_sql_query("SELECT * FROM asymmetric_load WHERE network_id = ?", conn, params=(network_id,))
    for _, row in loads_df.iterrows():
        bus_id = str(row['bus']) + '_' + str(row['from_phase'])
        S = complex(row['p_mw'], row['q_mvar']) / S_BASE
        if bus_id not in net_loads:
            net_loads[bus_id] = np.zeros(n_phases, dtype=complex)
        net_loads[bus_id][row['from_phase']] += S  # assume single phase per load

    # Sgen (generation, subtract)
    sgen_df = pd.read_sql_query("SELECT * FROM asymmetric_sgen WHERE network_id = ?", conn, params=(network_id,))
    for _, row in sgen_df.iterrows():
        bus_id = str(row['bus']) + '_' + str(row['from_phase'])
        S = complex(row['p_mw'], row['q_mvar']) / S_BASE
        if bus_id not in net_loads:
            net_loads[bus_id] = np.zeros(n_phases, dtype=complex)
        net_loads[bus_id][row['from_phase']] -= S  # generation is negative load

    # Shunts (injection)
    shunt_df = pd.read_sql_query("SELECT * FROM asymmetric_shunt WHERE network_id = ?", conn, params=(network_id,))
    for _, row in shunt_df.iterrows():
        bus_id = str(row['bus']) + '_' + str(row['from_phase'])
        S = complex(row['p_mw'], row['q_mvar']) / S_BASE
        if bus_id not in net_loads:
            net_loads[bus_id] = np.zeros(n_phases, dtype=complex)
        net_loads[bus_id][row['from_phase']] += S

    load_rows = [{'bus_id': bus, 'S_pu': S} for bus, S in net_loads.items()]
    loads_df = pd.DataFrame(load_rows)

    conn.close()
    return buses_df, branches_df, loads_df, n_phases

# ── BASES ─────────────────────────────────────────────────────────────────────
MAX_ITER  = 50
TOL       = 1e-4          # pu voltage convergence tolerance
V_BASE_LL = 12.47e3       # line-to-line base voltage (V)
V_BASE_LN = V_BASE_LL / np.sqrt(3)   # ~7199.6 V  (per-phase base)
S_BASE    = 1e6           # VA base (1 MVA)
Z_BASE    = V_BASE_LN**2 / S_BASE    # impedance base (Ω)
I_BASE    = S_BASE / (np.sqrt(3) * V_BASE_LL)  # current base (~46.3 A)
# PHASE_LBLS will be set dynamically based on n_phases


# ── HELPER: build n×n branch impedance matrix (in PU) ────────────────────────
def build_z_pu(n_phases, r_ohm_per_km, x_ohm_per_km, length_km, r_n_ohm_per_km=None, x_n_ohm_per_km=None):
    """
    Build an n×n complex impedance matrix in pu.
    For n=4 (A,B,C,N), uses symmetrical components.
    For other n, assumes diagonal matrix with r and x for each phase, and neutral if present.
    Parameters in Ohms per km; length in km; returns matrix in pu.
    """
    if n_phases == 4:
        # Use symmetrical components for 3-phase + neutral
        Z1 = complex(r_ohm_per_km * length_km, x_ohm_per_km * length_km)
        Z0 = complex(r_ohm_per_km * length_km, x_ohm_per_km * length_km)  # assuming same for simplicity
        Zs = (Z0 + 2*Z1) / 3
        Zm = (Z0 -   Z1) / 3
        if r_n_ohm_per_km is None:
            r_n_ohm_per_km, x_n_ohm_per_km = r_ohm_per_km, x_ohm_per_km
        Zn = complex(r_n_ohm_per_km * length_km, x_n_ohm_per_km * length_km)

        Z = np.array([
            [Zs, Zm, Zm, Zm],
            [Zm, Zs, Zm, Zm],
            [Zm, Zm, Zs, Zm],
            [Zm, Zm, Zm, Zn],
        ], dtype=complex)
    else:
        # For general n, diagonal matrix
        Z = np.zeros((n_phases, n_phases), dtype=complex)
        for i in range(n_phases):
            if i == n_phases - 1 and r_n_ohm_per_km is not None:
                Z[i, i] = complex(r_n_ohm_per_km * length_km, x_n_ohm_per_km * length_km)
            else:
                Z[i, i] = complex(r_ohm_per_km * length_km, x_ohm_per_km * length_km)
    return Z / Z_BASE   # → pu


# =============================================================================
# ── NETWORK DATA (swap here for real data) ──
# =============================================================================
#
# buses_df columns
# ----------------
#   bus_id    str   unique bus identifier
#   is_slack  bool  True only for the substation / reference bus
#   vbase     float line-to-neutral base voltage (V)
#
# branches_df columns
# -------------------
#   from_bus  str
#   to_bus    str
#   length_km float
#   Z_pu      ndarray(n_phases, n_phases) complex   branch impedance in pu
#
# loads_df columns
# ----------------
#   bus_id  str
#   S_pu    ndarray(n_phases,) complex   per-phase complex power in pu
#                                  S_N = 0 for neutral loads if applicable
#
# Test network – 11-bus radial feeder with 4 phases
# ===================================================

def build_test_network(n_phases=4):
    """Returns (buses_df, branches_df, loads_df, n_phases)."""

    # ── Buses ─────────────────────────────────────────────────────────────────
    buses_df = pd.DataFrame([
        {'bus_id': 'SRC', 'is_slack': True },
        {'bus_id': 'B1',  'is_slack': False},
        {'bus_id': 'B2',  'is_slack': False},
        {'bus_id': 'B3',  'is_slack': False},
        {'bus_id': 'B4',  'is_slack': False},
        {'bus_id': 'B5',  'is_slack': False},
        {'bus_id': 'B6',  'is_slack': False},
        {'bus_id': 'B7',  'is_slack': False},
        {'bus_id': 'B8',  'is_slack': False},
        {'bus_id': 'B9',  'is_slack': False},
        {'bus_id': 'B10', 'is_slack': False},
    ])
    buses_df['vbase'] = V_BASE_LN

    # ── Branches – 4/0 ACSR overhead line parameters ─────────────────────────
    #   r1=0.592 Ω/km, x1=0.354 Ω/km, r0=0.8 Ω/km, x0=1.0 Ω/km
    r1, x1, r0, x0 = 0.592, 0.354, 0.800, 1.000
    branch_defs = [          # (from, to, length km)
        ('SRC', 'B1',  0.50),
        ('B1',  'B2',  0.75),
        ('B2',  'B3',  0.40),
        ('B3',  'B4',  0.60),
        ('B2',  'B5',  0.80),
        ('B5',  'B6',  0.50),
        ('B6',  'B7',  0.70),
        ('B5',  'B8',  0.45),
        ('B8',  'B9',  0.55),
        ('B9',  'B10', 0.65),
    ]
    branch_rows = []
    for fb, tb, km in branch_defs:
        Z = build_z_pu(n_phases, r1, x1, km, r0, x0)
        branch_rows.append({'from_bus': fb, 'to_bus': tb,
                            'length_km': km, 'Z_pu': Z})
    branches_df = pd.DataFrame(branch_rows)

    # ── Loads  (S in kVA → pu; neutral load = 0) ─────────────────────────────
    loads_raw = {             # bus : [Sa, Sb, Sc] in kVA
        'B1':  [100+30j,  90+25j,  95+28j],
        'B3':  [120+40j, 110+35j, 115+38j],
        'B4':  [ 80+20j,  75+18j,  85+22j],
        'B5':  [ 60+15j,  55+12j,  65+18j],
        'B6':  [150+50j, 140+45j, 145+48j],
        'B7':  [200+70j, 190+65j, 195+68j],
        'B8':  [ 70+20j,  65+18j,  75+22j],
        'B9':  [130+45j, 125+42j, 135+48j],
        'B10': [180+60j, 175+55j, 185+62j],
    }
    load_rows = []
    for bus, s3 in loads_raw.items():
        # Convert kVA → pu (S_BASE = 1 MVA)
        if n_phases == 4:
            S_pu = np.array(s3 + [0+0j], dtype=complex) * 1e3 / S_BASE
        else:
            S_pu = np.array(s3[:n_phases], dtype=complex) * 1e3 / S_BASE  # truncate or pad as needed
        load_rows.append({'bus_id': bus, 'S_pu': S_pu})
    loads_df = pd.DataFrame(load_rows)

    return buses_df, branches_df, loads_df, n_phases


# =============================================================================
# Phase 2 – Build Radial Tree Topology
# =============================================================================

def build_tree(buses_df, branches_df):
    """
    Constructs the parent/child structure and BFS traversal order.

    Returns
    -------
    children   : dict  bus → [child buses]
    parent     : dict  bus → parent bus  (None for root)
    bfs_order  : list  root-first BFS sequence
    branch_map : dict  to_bus → branch row (Series/dict with Z_pu)
    root       : str
    """
    root = buses_df.loc[buses_df['is_slack'], 'bus_id'].iloc[0]
    children   = defaultdict(list)
    parent     = {root: None}
    branch_map = {}

    for _, row in branches_df.iterrows():
        children[row['from_bus']].append(row['to_bus'])
        parent[row['to_bus']] = row['from_bus']
        branch_map[row['to_bus']] = row

    queue     = deque([root])
    bfs_order = []
    while queue:
        node = queue.popleft()
        bfs_order.append(node)
        for child in children[node]:
            queue.append(child)

    return dict(children), parent, bfs_order, branch_map, root


# =============================================================================
# Phase 3 – Backward Sweep  (leaves → root, KCL current accumulation)
# =============================================================================

def backward_sweep(bfs_order, children, V_pu, loads_by_bus, n_phases):
    """
    Compute branch currents by sweeping leaves → root.

    For each non-root bus k (in reverse BFS order):
        I_load[ph] = conj( S_pu[ph] / V_pu[ph] )    [KCL injection]
        I_branch[k] = I_load[k] + Σ I_branch[children(k)]

    All quantities in pu.

    Returns
    -------
    I_branch : dict  bus → ndarray(n_phases,) complex  (pu)
    """
    I_branch = {bus: np.zeros(n_phases, dtype=complex) for bus in bfs_order}

    for bus in reversed(bfs_order[1:]):          # skip root
        S_ph = loads_by_bus.get(bus, np.zeros(n_phases, dtype=complex))
        V_ph = V_pu[bus]
        # Constant-power load current (KCL injection): I = conj(S / V)
        # Protect against near-zero voltage (flat-start first iteration)
        with np.errstate(divide='ignore', invalid='ignore'):
            I_load = np.where(
                np.abs(V_ph) > 1e-9,
                np.conj(S_ph / V_ph),
                np.zeros(n_phases, dtype=complex)
            )
        I_down = sum(I_branch[child] for child in children.get(bus, []))
        I_branch[bus] = I_load + I_down

    return I_branch


# =============================================================================
# Phase 4 – Forward Sweep  (root → leaves, voltage propagation)
# =============================================================================

def forward_sweep(bfs_order, branch_map, I_branch, V_root_pu, n_phases):
    """
    Propagate voltages from root to leaves:
        V[child] = V[parent] - Z_pu @ I_branch[child]

    Returns
    -------
    V_pu : dict  bus → ndarray(n_phases,) complex  (pu)
    """
    V_pu = {}
    V_pu[bfs_order[0]] = V_root_pu.copy()

    for bus in bfs_order[1:]:
        par = branch_map[bus]['from_bus']
        Z   = branch_map[bus]['Z_pu']
        V_pu[bus] = V_pu[par] - Z @ I_branch[bus]

    return V_pu


# =============================================================================
# Main Iterative FBSW Solver
# =============================================================================

def fbsw_solver(buses_df, branches_df, loads_df, n_phases, sgen_df=None, shunt_df=None,
                verbose=True):
    """
    Iterative FBSW until max per-phase voltage mismatch < TOL (pu).

    Parameters
    ----------
    buses_df    : DataFrame with columns bus_id, is_slack, vbase
    branches_df : DataFrame with columns from_bus, to_bus, length_km, Z_pu
    loads_df    : DataFrame with columns bus_id, S_pu  (consumption)
    n_phases    : int
    sgen_df     : DataFrame with columns bus_id, S_pu  (generation, optional)
    shunt_df    : DataFrame with columns bus_id, S_pu  (shunt injection, optional)
    verbose     : bool  — enable per-iteration and pre/post diagnostic output

    Net injection: S_net = loads - sgen + shunt

    Returns
    -------
    V_pu, I_branch, conv_history, branch_map, bfs_order, converged
    """
    try:
        from .pf_diagnostics import fbsw_pre_solve_report, fbsw_iteration_report, fbsw_post_solve_report
    except ImportError:
        try:
            from pf_diagnostics import fbsw_pre_solve_report, fbsw_iteration_report, fbsw_post_solve_report
        except ImportError:
            fbsw_pre_solve_report = fbsw_iteration_report = fbsw_post_solve_report = None

    children, parent, bfs_order, branch_map, root = build_tree(buses_df, branches_df)

    # Aggregate net loads
    net_loads_by_bus = {row['bus_id']: row['S_pu'] for _, row in loads_df.iterrows()}

    if sgen_df is not None:
        for _, row in sgen_df.iterrows():
            bus = row['bus_id']
            if bus in net_loads_by_bus:
                net_loads_by_bus[bus] -= row['S_pu']
            else:
                net_loads_by_bus[bus] = -row['S_pu']

    if shunt_df is not None:
        for _, row in shunt_df.iterrows():
            bus = row['bus_id']
            if bus in net_loads_by_bus:
                net_loads_by_bus[bus] += row['S_pu']
            else:
                net_loads_by_bus[bus] = row['S_pu']

    # Loads lookup: bus_id → n_phases-element complex S (pu)
    loads_by_bus = net_loads_by_bus

    # Flat-start voltages: 1 pu balanced
    alpha = np.exp(1j * 2*np.pi/3)
    if n_phases == 4:
        V_root_pu = np.array([1.0+0j, alpha**2, alpha, 0.0+0j], dtype=complex)
    else:
        V_root_pu = np.ones(n_phases, dtype=complex)
    V_pu = {bus: V_root_pu.copy() for bus in bfs_order}

    conv_history = []

    # ── Pre-solve diagnostics ─────────────────────────────────────────────────
    if fbsw_pre_solve_report is not None:
        fbsw_pre_solve_report(
            buses_df, branches_df, loads_by_bus, n_phases,
            V_BASE_LN, S_BASE, Z_BASE, I_BASE, MAX_ITER, TOL,
            verbose=verbose,
        )
    else:
        if verbose:
            print("="*62)
            print(f"  {n_phases}-Phase FBSW Load Flow Solver")
            print(f"  Network : {len(bfs_order)} buses, {len(branches_df)} branches")
            print(f"  Vbase   : {V_BASE_LN:.2f} V (LN)  |  {V_BASE_LL/1e3:.3f} kV (LL)")
            print(f"  Sbase   : {S_BASE/1e6:.1f} MVA  |  Ibase : {I_BASE:.2f} A")
            print(f"  Zbase   : {Z_BASE:.4f} Ω")
            print(f"  Tol     : {TOL} pu  |  Max iter : {MAX_ITER}")
            print("="*62)

    t_start = time.perf_counter()
    converged = False
    I_branch  = None

    for iteration in range(1, MAX_ITER + 1):
        V_prev = {bus: V_pu[bus].copy() for bus in bfs_order}

        # ── Backward sweep ────────────────────────────────────────────────────
        I_branch = backward_sweep(bfs_order, children, V_pu, loads_by_bus, n_phases)

        # ── Forward sweep ─────────────────────────────────────────────────────
        V_pu = forward_sweep(bfs_order, branch_map, I_branch, V_root_pu, n_phases)

        # ── Convergence check and per-iteration diagnostics ───────────────────
        if fbsw_iteration_report is not None:
            max_dv = fbsw_iteration_report(
                iteration, bfs_order, V_pu, V_prev, I_branch,
                loads_by_bus, n_phases, I_BASE, verbose=verbose,
            )
        else:
            max_dv = max(
                np.max(np.abs(V_pu[bus] - V_prev[bus]))
                for bus in bfs_order[1:]
            )
            if verbose:
                print(f"  Iter {iteration:3d}  |  max |ΔV| = {max_dv:.6e} pu")

        conv_history.append(max_dv)
        logger.debug("iter=%d  max_dv=%.6e", iteration, max_dv)

        if max_dv < TOL:
            elapsed = time.perf_counter() - t_start
            msg = (f"\n  ✓ Converged in {iteration} iterations  "
                   f"(|ΔV|_max = {max_dv:.3e} pu,  {elapsed:.2f}s)")
            if verbose:
                print(msg)
            logger.info(msg.strip())
            converged = True
            break

    if not converged:
        elapsed = time.perf_counter() - t_start
        msg = (f"\n  ✗ Did NOT converge after {MAX_ITER} iterations  "
               f"(final |ΔV|_max = {conv_history[-1]:.3e} pu,  {elapsed:.2f}s)")
        if verbose:
            print(msg)
        logger.warning(msg.strip())

    # ── Post-solve diagnostics ────────────────────────────────────────────────
    if fbsw_post_solve_report is not None:
        fbsw_post_solve_report(
            V_pu, I_branch, branch_map, bfs_order, conv_history,
            n_phases, I_BASE, S_BASE, converged, verbose=verbose,
        )

    return V_pu, I_branch, conv_history, branch_map, bfs_order, converged


# =============================================================================
# Results Reporting
# =============================================================================

def print_results(V_pu, I_branch, branch_map, bfs_order, n_phases):

    PHASE_LBLS = [f'Ph{i}' for i in range(n_phases)] if n_phases != 4 else ['A', 'B', 'C', 'N']

    # ── Per-bus voltages ──────────────────────────────────────────────────────
    print("\n" + "="*(14 + 25*n_phases))
    print(f"  PER-BUS {n_phases}-PHASE VOLTAGE RESULTS")
    print("="*(14 + 25*n_phases))
    hdr = f"{'Bus':<7}" + "".join(
        f"{'|V_'+ph+'| (pu)':>14}{'∠'+ph+' (°)':>11}" for ph in PHASE_LBLS
    )
    print(hdr)
    print("-"*(14 + 25*n_phases))

    bus_rows = []
    for bus in bfs_order:
        Vph = V_pu[bus]
        row = {'Bus': bus}
        line_str = f"{bus:<7}"
        for idx, ph in enumerate(PHASE_LBLS):
            mag = abs(Vph[idx])
            ang = np.degrees(np.angle(Vph[idx]))
            row[f'|V_{ph}|_pu']  = round(mag, 6)
            row[f'ang_{ph}_deg'] = round(ang, 4)
            line_str += f"{mag:>14.6f}{ang:>11.3f}"
        print(line_str)
        bus_rows.append(row)
    fbsw_voltage_df = pd.DataFrame(bus_rows)

    # ── Per-branch currents ───────────────────────────────────────────────────
    print("\n" + "="*(19 + 14*n_phases))
    print(f"  PER-BRANCH {n_phases}-PHASE CURRENT MAGNITUDES  (A)")
    print("="*(19 + 14*n_phases))
    hdr2 = f"{'Branch':<14}" + "".join(f"{'|I_'+ph+'| (A)':>13}" for ph in PHASE_LBLS)
    print(hdr2)
    print("-"*(19 + 14*n_phases))

    branch_rows = []
    for bus in bfs_order[1:]:
        fb    = branch_map[bus]['from_bus']
        I_act = I_branch[bus] * I_BASE          # pu → actual A
        label = f"{fb}→{bus}"
        mags  = [abs(I_act[i]) for i in range(n_phases)]
        row   = {'Branch': label}
        row.update({f'|I_{ph}|_A': round(mags[i], 4) for i, ph in enumerate(PHASE_LBLS)})
        branch_rows.append(row)
        print(f"{label:<14}" + "".join(f"{mags[i]:>13.4f}" for i in range(n_phases)))
    fbsw_branch_df = pd.DataFrame(branch_rows)

    # ── Line losses ───────────────────────────────────────────────────────────
    print("\n" + "="*(14 + 23*n_phases))
    print("  SYSTEM LOSSES  (kW / kVAR per phase per branch)")
    print("="*(14 + 23*n_phases))
    loss_hdr = f"{'Branch':<14}" + "".join(
        f"{'P_'+ph+' (kW)':>11}{'Q_'+ph+' (kVAR)':>12}" for ph in PHASE_LBLS
    )
    print(loss_hdr)
    print("-"*(14 + 23*n_phases))

    total_loss_pu = np.zeros(n_phases, dtype=complex)
    for bus in bfs_order[1:]:
        fb     = branch_map[bus]['from_bus']
        Z      = branch_map[bus]['Z_pu']
        I_pu_b = I_branch[bus]
        # Self-impedance line losses: S_loss_i = Z_ii * |I_i|²
        S_loss_pu = np.array([Z[i, i] * np.abs(I_pu_b[i])**2 for i in range(n_phases)])
        S_loss_VA = S_loss_pu * S_BASE
        total_loss_pu += S_loss_pu
        label = f"{fb}→{bus}"
        row_s = f"{label:<14}"
        for i in range(n_phases):
            row_s += f"{S_loss_VA[i].real/1e3:>11.4f}{S_loss_VA[i].imag/1e3:>12.4f}"
        print(row_s)

    total_loss_VA = total_loss_pu * S_BASE
    print("-"*(14 + 23*n_phases))
    tot_s = f"{'TOTAL':<14}"
    for i in range(n_phases):
        tot_s += f"{total_loss_VA[i].real/1e3:>11.4f}{total_loss_VA[i].imag/1e3:>12.4f}"
    print(tot_s)

    P_total = sum(total_loss_VA[i].real for i in range(n_phases))
    Q_total = sum(total_loss_VA[i].imag for i in range(n_phases))

    print(f"\n  TOTAL active loss     : {P_total/1e3:>9.4f} kW")
    print(f"  TOTAL reactive loss   : {Q_total/1e3:>9.4f} kVAR")
    print("="*(14 + 23*n_phases))

    return fbsw_voltage_df, fbsw_branch_df


# =============================================================================
# ENTRY POINT
# =============================================================================

# ── Step 1: Build (or load) network data ─────────────────────────────────────
#    Replace build_test_network() with your own loader to use real data.
buses_df, branches_df, loads_df, n_phases = build_test_network()

# ── Step 2: Print network summary ────────────────────────────────────────────
total_load_pu = loads_df['S_pu'].apply(lambda s: s[:n_phases].sum()).sum()
print(f"Network loaded:  {len(buses_df)} buses  |  {len(branches_df)} branches  |  "
      f"Total load: {total_load_pu.real*S_BASE/1e3:.1f} kW + j{total_load_pu.imag*S_BASE/1e3:.1f} kVAR\n")

# ── Step 3: Run FBSW solver ───────────────────────────────────────────────────
V_final, I_branch_final, conv_history, branch_map_out, bfs_order_out, fbsw_converged = \
    fbsw_solver(buses_df, branches_df, loads_df, n_phases)

# ── Step 4: Print results ─────────────────────────────────────────────────────
if I_branch_final is not None:
    fbsw_voltage_df, fbsw_branch_df = print_results(
        V_final, I_branch_final, branch_map_out, bfs_order_out, n_phases
    )
    # Quick sanity check: source bus voltages
    print(f"\n  Source bus (SRC) voltage magnitudes (pu): "
          f"{[round(abs(V_final['SRC'][i]),4) for i in range(n_phases)]}")
    print(f"  Solver converged: {fbsw_converged}")