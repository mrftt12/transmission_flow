"""
Multiconductor Weighted-Least-Squares State Estimator
======================================================
Solves the SE problem for networks with an arbitrary number of conductors
per bus (single-phase, 3-phase, 4-wire, etc.) by treating each conductor
as an independent network node.

Node ordering convention
    node index = bus * nc + conductor
    e.g., 3-phase, bus 0 → nodes [0,1,2]; bus 1 → nodes [3,4,5]; ...

Branch-row ordering in Yf / Yt
    row index = branch * nc + conductor
"""

from scipy.sparse import hstack as sphs, vstack as spvs, csc_matrix, csr_matrix
from scipy.sparse.linalg import spsolve
import numpy as np
from numpy import conj, arange


# ──────────────────────────────────────────────────────────────────────────────
# Measurement container
# ──────────────────────────────────────────────────────────────────────────────

class Measurement:
    """A scalar measurement with its standard deviation."""
    def __init__(self, value: float, sigma: float):
        self.value = value
        self.sigma = sigma


class StateEstimationInput:
    """
    Container for all WLS measurements.

    All index arguments reference *node* indices in the expanded node space
    (n_buses × nc), so this class works for both single-phase and
    multiconductor networks without modification.
    """

    def __init__(self):
        self._p_flow: list[tuple[int, Measurement]] = []
        self._q_flow: list[tuple[int, Measurement]] = []
        self._p_inj:  list[tuple[int, Measurement]] = []
        self._q_inj:  list[tuple[int, Measurement]] = []
        self._i_flow: list[tuple[int, Measurement]] = []
        self._vm:     list[tuple[int, Measurement]] = []

    def add_p_flow(self, branch_row: int, value: float, sigma: float):
        self._p_flow.append((branch_row, Measurement(value, sigma)))

    def add_q_flow(self, branch_row: int, value: float, sigma: float):
        self._q_flow.append((branch_row, Measurement(value, sigma)))

    def add_p_inj(self, node: int, value: float, sigma: float):
        self._p_inj.append((node, Measurement(value, sigma)))

    def add_q_inj(self, node: int, value: float, sigma: float):
        self._q_inj.append((node, Measurement(value, sigma)))

    def add_i_flow(self, branch_row: int, value: float, sigma: float):
        self._i_flow.append((branch_row, Measurement(value, sigma)))

    def add_vm(self, node: int, value: float, sigma: float):
        self._vm.append((node, Measurement(value, sigma)))

    # ── index arrays consumed by Jacobian_SE ──────────────────────────────────

    @property
    def p_flow_idx(self): return np.array([i for i, _ in self._p_flow], dtype=int)
    @property
    def q_flow_idx(self): return np.array([i for i, _ in self._q_flow], dtype=int)
    @property
    def p_inj_idx(self):  return np.array([i for i, _ in self._p_inj],  dtype=int)
    @property
    def q_inj_idx(self):  return np.array([i for i, _ in self._q_inj],  dtype=int)
    @property
    def i_flow_idx(self): return np.array([i for i, _ in self._i_flow], dtype=int)
    @property
    def vm_m_idx(self):   return np.array([i for i, _ in self._vm],     dtype=int)

    def consolidate(self):
        """
        Return (z, sigma) stacked in the same order as Jacobian rows:
            [p_flow, p_inj, q_flow, q_inj, i_flow, vm]
        """
        rows = (self._p_flow + self._p_inj +
                self._q_flow + self._q_inj +
                self._i_flow + self._vm)
        if not rows:
            raise ValueError("No measurements added to StateEstimationInput.")
        z     = np.array([m.value for _, m in rows])
        sigma = np.array([m.sigma for _, m in rows])
        return z, sigma


# ──────────────────────────────────────────────────────────────────────────────
# Derivative functions – operate on any N-node admittance matrix
# ──────────────────────────────────────────────────────────────────────────────

def dSbus_dV(Ybus, V):
    """Partial derivatives of complex bus power injections w.r.t. V."""
    nb = len(V)
    ib = arange(nb)
    Ibus      = Ybus * V
    diagV     = csr_matrix((V,         (ib, ib)))
    diagIbus  = csr_matrix((Ibus,       (ib, ib)))
    diagVnorm = csr_matrix((V / abs(V), (ib, ib)))
    dS_dVm = diagV * conj(Ybus * diagVnorm) + conj(diagIbus) * diagVnorm
    dS_dVa = 1j * diagV * conj(diagIbus - Ybus * diagV)
    return dS_dVm, dS_dVa


def dSbr_dV(Yf, Yt, V, f, t):
    """Partial derivatives of branch complex power flows w.r.t. V."""
    nl = len(f)
    nb = len(V)
    il = arange(nl)
    ib = arange(nb)
    Vnorm = V / abs(V)
    If = Yf * V
    It = Yt * V
    diagVf    = csr_matrix((V[f],    (il, il)))
    diagIf    = csr_matrix((If,      (il, il)))
    diagVt    = csr_matrix((V[t],    (il, il)))
    diagIt    = csr_matrix((It,      (il, il)))
    diagV     = csr_matrix((V,       (ib, ib)))
    diagVnorm = csr_matrix((Vnorm,   (ib, ib)))
    shape = (nl, nb)
    dSf_dVa = 1j * (conj(diagIf) * csr_matrix((V[f],    (il, f)), shape)
                    - diagVf * conj(Yf * diagV))
    dSt_dVa = 1j * (conj(diagIt) * csr_matrix((V[t],    (il, t)), shape)
                    - diagVt * conj(Yt * diagV))
    dSf_dVm = (diagVf * conj(Yf * diagVnorm)
               + conj(diagIf) * csr_matrix((Vnorm[f], (il, f)), shape))
    dSt_dVm = (diagVt * conj(Yt * diagVnorm)
               + conj(diagIt) * csr_matrix((Vnorm[t], (il, t)), shape))
    Sf = V[f] * conj(If)
    St = V[t] * conj(It)
    return dSf_dVa, dSf_dVm, dSt_dVa, dSt_dVm, Sf, St


def dIbr_dV(Yf, Yt, V):
    """Partial derivatives of branch complex currents w.r.t. V."""
    nb = len(V)
    ib = arange(nb)
    Vnorm     = V / np.abs(V)
    diagV     = csr_matrix((V,     (ib, ib)))
    diagVnorm = csr_matrix((Vnorm, (ib, ib)))
    dIf_dVa = Yf * 1j * diagV
    dIf_dVm = Yf * diagVnorm
    dIt_dVa = Yt * 1j * diagV
    dIt_dVm = Yt * diagVnorm
    If = Yf * V
    It = Yt * V
    return dIf_dVa, dIf_dVm, dIt_dVa, dIt_dVm, If, It


# ──────────────────────────────────────────────────────────────────────────────
# Jacobian assembly
# ──────────────────────────────────────────────────────────────────────────────

def Jacobian_SE(Ybus, Yf, Yt, V, f, t,
                inputs: StateEstimationInput, pvpq):
    """
    Assemble the WLS measurement Jacobian H and computed measurement vector h.

    Columns: [Va[pvpq] | Vm[all nodes]]  →  size 2N - n_ref per row.
    Works identically for single-phase and multiconductor networks.
    """
    n = Ybus.shape[0]
    I = Ybus * V
    S = V * np.conj(I)

    dS_dVm, dS_dVa       = dSbus_dV(Ybus, V)
    dSf_dVa, dSf_dVm, \
    _, _,                \
    Sf, _                = dSbr_dV(Yf, Yt, V, f, t)
    dIf_dVa, dIf_dVm, \
    _, _,                \
    If, _                = dIbr_dV(Yf, Yt, V)

    H11 = dSf_dVa[inputs.p_flow_idx, :][:, pvpq].real
    H12 = dSf_dVm[inputs.p_flow_idx, :].real

    H21 = dS_dVa[inputs.p_inj_idx, :][:, pvpq].real
    H22 = dS_dVm[inputs.p_inj_idx, :].real

    H31 = dSf_dVa[inputs.q_flow_idx, :][:, pvpq].imag
    H32 = dSf_dVm[inputs.q_flow_idx, :].imag

    H41 = dS_dVa[inputs.q_inj_idx, :][:, pvpq].imag
    H42 = dS_dVm[inputs.q_inj_idx, :].imag

    H51 = np.abs(dIf_dVa[inputs.i_flow_idx, :][:, pvpq])
    H52 = np.abs(dIf_dVm[inputs.i_flow_idx, :])

    n_vm = len(inputs.vm_m_idx)
    H61 = csc_matrix((n_vm, len(pvpq)))
    H62 = csc_matrix(np.eye(n)[inputs.vm_m_idx, :] if n_vm else np.zeros((0, n)))

    H = spvs([sphs([H11, H12]),
              sphs([H21, H22]),
              sphs([H31, H32]),
              sphs([H41, H42]),
              sphs([H51, H52]),
              sphs([H61, H62])])

    h = np.r_[
        Sf[inputs.p_flow_idx].real,
        S[inputs.p_inj_idx].real,
        Sf[inputs.q_flow_idx].imag,
        S[inputs.q_inj_idx].imag,
        np.abs(If[inputs.i_flow_idx]),
        np.abs(V[inputs.vm_m_idx]),
    ]
    return H, h


# ──────────────────────────────────────────────────────────────────────────────
# Levenberg-Marquardt solver
# ──────────────────────────────────────────────────────────────────────────────

def solve_se_lm(Ybus, Yf, Yt, f, t, se_input: StateEstimationInput,
                ref, pq, pv, tol=1e-9, max_iter=100, V0=None):
    """
    Solve the WLS state estimation problem using Levenberg-Marquardt.

    Parameters
    ----------
    Ybus : sparse (N×N)   full nodal admittance matrix
    Yf   : sparse (nl×N)  "from" branch admittance rows
    Yt   : sparse (nl×N)  "to"   branch admittance rows
    f    : int array (nl,) from-node indices
    t    : int array (nl,) to-node   indices
    se_input : StateEstimationInput
    ref  : int array  reference (slack) node indices  — angles held fixed
    pq   : int array  PQ node indices
    pv   : int array  PV node indices
    tol  : float
    max_iter : int

    Returns
    -------
    V         : complex ndarray (N,)
    err       : float   final ||dx||_inf
    converged : bool

    Notes
    -----
    State vector:  x = [Va[pvpq], Vm[all nodes]]   (size 2N - len(ref))
    This formulation is valid for single-phase and multiconductor networks;
    for the multiconductor case ref / pq / pv contain *node* indices, not
    bus indices (e.g., a 3-phase slack bus contributes three ref entries).
    """
    pvpq  = np.r_[pv, pq]
    npvpq = len(pvpq)
    nvd   = len(ref)
    n     = Ybus.shape[0]

    V  = np.ones(n, dtype=complex) if V0 is None else np.array(V0, dtype=complex)
    Va = np.angle(V)
    Vm = np.abs(V)

    z, sigma = se_input.consolidate()
    W   = csc_matrix(np.diag(1.0 / sigma ** 2))
    Idn = csc_matrix(np.eye(2 * n - nvd))

    lbmda      = 0.0
    f_obj_prev = 1e9
    nu         = 2.0
    err        = 1e20
    converged  = False
    iter_      = 0

    H, h = Jacobian_SE(Ybus, Yf, Yt, V, f, t, se_input, pvpq)

    while not converged and iter_ < max_iter:
        dz  = z - h
        H1  = H.T.dot(W)
        H2  = H1.dot(H)

        if iter_ == 0:
            lbmda = 1e-3 * H2.diagonal().max()

        A   = H2 + lbmda * Idn
        rhs = H1.dot(dz)
        dx  = spsolve(A, rhs)

        f_obj = 0.5 * dz.dot(W * dz)
        rho   = (f_obj_prev - f_obj) / (0.5 * dx.dot(lbmda * dx + rhs))

        if rho > 0:
            lbmda = lbmda * max(1.0 / 3.0, 1.0 - (2.0 * rho - 1.0) ** 3)
            nu    = 2.0

            Va[pvpq] += dx[:npvpq]
            Vm       += dx[npvpq:]        # all n nodes; ref Vm updated by measurement
            V = Vm * np.exp(1j * Va)

            H, h = Jacobian_SE(Ybus, Yf, Yt, V, f, t, se_input, pvpq)
        else:
            lbmda *= nu
            nu    *= 2.0

        err       = np.linalg.norm(dx, np.inf)
        converged = err < tol
        f_obj_prev = f_obj
        iter_     += 1

    return V, err, converged


# ──────────────────────────────────────────────────────────────────────────────
# Multiconductor network helpers
# ──────────────────────────────────────────────────────────────────────────────

def node_index(bus: int, conductor: int, nc: int) -> int:
    """Flat node index for the given bus and conductor."""
    return bus * nc + conductor


def build_mc_Ybus(nb: int, nc: int, branch_list: list[dict]):
    """
    Assemble the expanded Ybus, Yf, Yt and from/to node arrays for a
    multiconductor network.

    Each dict in branch_list must contain:
        from_bus  : int
        to_bus    : int
        Y_series  : (nc×nc) complex ndarray – series primitive admittance
        Y_shunt_f : (nc×nc) complex ndarray – from-end shunt  (optional)
        Y_shunt_t : (nc×nc) complex ndarray – to-end   shunt  (optional)

    Branch-row ordering: branch i, conductor c → row  i*nc + c.

    Returns
    -------
    Ybus : csc_matrix (nb*nc × nb*nc)
    Yf   : csc_matrix (len(branch_list)*nc × nb*nc)
    Yt   : csc_matrix (len(branch_list)*nc × nb*nc)
    f    : int array  (len(branch_list)*nc,)  from-node indices
    t    : int array  (len(branch_list)*nc,)  to-node   indices
    """
    N  = nb * nc
    Ybus_d = np.zeros((N, N), dtype=complex)
    Yf_rows, Yt_rows = [], []

    for br in branch_list:
        fb  = br['from_bus']
        tb  = br['to_bus']
        Ys  = np.asarray(br['Y_series'],                         dtype=complex)
        Yshf = np.asarray(br.get('Y_shunt_f', np.zeros((nc, nc))), dtype=complex)
        Ysht = np.asarray(br.get('Y_shunt_t', np.zeros((nc, nc))), dtype=complex)

        fn = [node_index(fb, c, nc) for c in range(nc)]
        tn = [node_index(tb, c, nc) for c in range(nc)]

        for i in range(nc):
            for j in range(nc):
                Ybus_d[fn[i], fn[j]] += Ys[i, j] + Yshf[i, j]
                Ybus_d[tn[i], tn[j]] += Ys[i, j] + Ysht[i, j]
                Ybus_d[fn[i], tn[j]] -= Ys[i, j]
                Ybus_d[tn[i], fn[j]] -= Ys[i, j]

        Yf_b = np.zeros((nc, N), dtype=complex)
        Yt_b = np.zeros((nc, N), dtype=complex)
        for i in range(nc):
            for j in range(nc):
                Yf_b[i, fn[j]] =  Ys[i, j] + Yshf[i, j]
                Yf_b[i, tn[j]] = -Ys[i, j]
                Yt_b[i, fn[j]] = -Ys[i, j]
                Yt_b[i, tn[j]] =  Ys[i, j] + Ysht[i, j]
        Yf_rows.append(Yf_b)
        Yt_rows.append(Yt_b)

    f_arr = np.array([node_index(br['from_bus'], c, nc)
                      for br in branch_list for c in range(nc)], dtype=int)
    t_arr = np.array([node_index(br['to_bus'],   c, nc)
                      for br in branch_list for c in range(nc)], dtype=int)

    return (csc_matrix(Ybus_d),
            csc_matrix(np.vstack(Yf_rows)),
            csc_matrix(np.vstack(Yt_rows)),
            f_arr, t_arr)


# ──────────────────────────────────────────────────────────────────────────────
# Demo – 3-bus, 3-phase balanced network (no external dependencies)
# ──────────────────────────────────────────────────────────────────────────────

if __name__ == '__main__':
    np.set_printoptions(linewidth=10000, precision=6)

    # ── Network definition ────────────────────────────────────────────────────
    nb = 3   # buses
    nc = 3   # conductors per bus  (phases A, B, C)
    N  = nb * nc  # total nodes = 9

    # Balanced diagonal series admittance for each branch  (nc × nc)
    def diag_Y(r, x):
        return np.diag([1 / (r + 1j*x)] * nc)

    branches = [
        {'from_bus': 0, 'to_bus': 1, 'Y_series': diag_Y(0.01, 0.03)},  # Br0
        {'from_bus': 0, 'to_bus': 2, 'Y_series': diag_Y(0.02, 0.05)},  # Br1
        {'from_bus': 1, 'to_bus': 2, 'Y_series': diag_Y(0.03, 0.08)},  # Br2
    ]
    nl = len(branches)

    Ybus, Yf, Yt, f, t = build_mc_Ybus(nb, nc, branches)

    # ── Reference / PQ classification ────────────────────────────────────────
    # Bus 0 is the 3-phase slack: all 3 conductor nodes are reference nodes.
    ref = np.array([node_index(0, c, nc) for c in range(nc)], dtype=int)   # [0,1,2]
    pq  = np.array([node_index(b, c, nc)
                    for b in range(1, nb) for c in range(nc)], dtype=int)  # [3..8]
    pv  = np.array([], dtype=int)

    # ── Measurements (same values as MATPOWER 3-bus example, per phase) ──────
    # True solution for each phase (single-phase result replicated):
    #   Vm:  [0.99963, 0.97416, 0.94389]
    #   Va:  [0,       -0.0218, -0.0479]  (rad)
    # Measurements have small Gaussian noise baked in.
    #
    # Branch-row index for branch b, conductor c:  b*nc + c
    # Node index for bus b, conductor c:           b*nc + c

    se = StateEstimationInput()

    for c in range(nc):
        br0_row = 0 * nc + c   # branch 0, conductor c
        br1_row = 1 * nc + c   # branch 1, conductor c

        bus0_node = node_index(0, c, nc)
        bus1_node = node_index(1, c, nc)

        # Active power flows
        se.add_p_flow(br0_row, 0.888, 0.008)
        se.add_p_flow(br1_row, 1.173, 0.008)
        # Active power injection at bus 1
        se.add_p_inj(bus1_node, -0.501, 0.01)
        # Reactive power flows
        se.add_q_flow(br0_row, 0.568, 0.008)
        se.add_q_flow(br1_row, 0.663, 0.008)
        # Reactive power injection at bus 1
        se.add_q_inj(bus1_node, -0.286, 0.01)
        # Voltage magnitudes at bus 0 and bus 1
        se.add_vm(bus0_node, 1.006, 0.004)
        se.add_vm(bus1_node, 0.968, 0.004)

    # ── Run estimator ─────────────────────────────────────────────────────────
    V_est, err, converged = solve_se_lm(Ybus, Yf, Yt, f, t, se,
                                        ref=ref, pq=pq, pv=pv)

    print(f"Converged: {converged}   ||dx||_inf = {err:.2e}\n")

    for b in range(nb):
        print(f"Bus {b}:")
        for c in range(nc):
            nd = node_index(b, c, nc)
            print(f"  phase {chr(65+c)}: "
                  f"Vm = {np.abs(V_est[nd]):.6f}  "
                  f"Va = {np.degrees(np.angle(V_est[nd])):+.4f}°")

    # Expected (per phase, identical for all three due to balanced network):
    #   Bus 0: Vm ≈ 0.9996  Va ≈   0.00°
    #   Bus 1: Vm ≈ 0.9742  Va ≈  −1.25°  (−121.25°, −238.75° for B,C)
    #   Bus 2: Vm ≈ 0.9439  Va ≈  −2.75°  (−122.75°, −237.25° for B,C)
