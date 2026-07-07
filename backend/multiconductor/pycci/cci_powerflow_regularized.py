import numpy as np
from scipy.sparse import csc_matrix, eye, linalg, coo_matrix, diags

from .cci_powerflow import (
    LoadflowNotConverged,
    correct_trafo_vnkv,
    set_controllers_in_service,
)
from .model import _initialize_model, find_islands
from .pf_results import _bus_results_pf, _line_results_pf, _trafo_results_pf, _shunt_results_pf

# Reuse the pandapower.control monkeypatch applied by cci_powerflow on import.
import pandapower.control


def _resolve_alpha(alpha, matrix):
    if alpha is not None:
        return float(alpha)
    norm_inf = abs(matrix).sum(axis=1).A.max() if matrix.shape[0] else 0.0
    return max(1e-8, 1e-6 * float(norm_inf))


def _init_pf_tikhonov(net, alpha=None):
    net.model.solved = False
    model = net.model

    Y_pass = (
        model.Y_tran
        + model.Y_center_tap_trafo
        + model.Y_network
        + model.Y_ground
        + model.Y_source
        + model.Y_shunt
        + model.Y_switch
    )

    if net.ext_grid.shape[0] > 0:
        slack = net.ext_grid
        Vslack = slack["vm_pu"].values * np.exp(1j * slack["va_degree"].values * np.pi / 180)
    elif net.ext_grid_sequence.shape[0] > 0:
        alpha_seq = np.exp(1j * np.pi * 2 / 3)
        T = np.array([[1, 1, 1], [1, alpha_seq ** 2, alpha_seq], [1, alpha_seq, alpha_seq ** 2]])
        slack = net.ext_grid_sequence
        Vslack = T @ (slack["vm_pu"] * np.exp(1j * slack["va_degree"] * np.pi / 180))
    else:
        raise LoadflowNotConverged("No slack source found for regularized power flow.")

    y_slack = model.terminal_to_y_lookup[model.terminal_is_slack]
    model.y_fixed_voltage[y_slack] = Vslack.reshape(-1, 1)

    C = Y_pass.copy()
    for tname in ["asymmetric_load", "asymmetric_sgen"]:
        shunt = net[tname]
        buses = shunt["bus"].values
        from_phases = shunt["from_phase"].values
        to_phases = shunt["to_phase"].values
        y_from = net.model.terminal_to_y_lookup[buses * 4 + from_phases]
        y_to = net.model.terminal_to_y_lookup[buses * 4 + to_phases]
        C += coo_matrix(
            (np.ones(2 * len(y_from)), (np.hstack([y_from, y_to]), np.hstack([y_to, y_from]))),
            shape=(model.y_size, model.y_size),
        ).tocsr()

    y_connected = find_islands(net.model.y_size, y_slack, C.indptr, C.indices)
    y_isolated = np.where(y_connected == -1)[0]
    # Keep the original sentinel semantics consistent for fixed/non-fixed selection.
    net.model.y_fixed_voltage[y_isolated] = -1

    y_fix = np.where(net.model.y_fixed_voltage != -1)[0]
    y_nonslack = np.where(net.model.y_fixed_voltage == -1)[0]
    E_fix = net.model.y_fixed_voltage[y_fix]

    Ytot_0 = Y_pass + eye(net.model.y_size, format="csc") * 1e-6
    Y_from_nonslack = Ytot_0[y_nonslack, :]
    Yna = Y_from_nonslack[:, y_fix]
    Ynn = Y_from_nonslack[:, y_nonslack]
    rhs = Yna @ E_fix

    alpha_eff = _resolve_alpha(alpha, Ynn)
    Ynn_reg = csc_matrix(Ynn) + eye(Ynn.shape[0], format="csc") * alpha_eff
    Ynn_solver = linalg.splu(Ynn_reg)
    En = -Ynn_solver.solve(rhs)

    E0 = np.zeros((net.model.y_size, 1), dtype=complex)
    E0[y_fix] = E_fix
    E0[y_nonslack] = En

    net.model.E0 = E0
    net.model.E_fix = E_fix
    net.model.Y_tot = Y_pass
    net.model.y_fix = y_fix
    net.model.y_nonslack = y_nonslack
    net.model.y_isolated = y_isolated
    net.model.tikhonov_alpha = alpha_eff


def _cci_pf_tikhonov(net, Tol_EM, Tol_EA, MaxIter, alpha=None):
    model = net["model"]
    E0 = model.E0
    E_fix = model.E_fix
    y_fix = model.y_fix
    y_nonslack = net.model.y_nonslack
    Ytot = model.Y_tot

    if len(y_fix) == model.y_size:
        model.E = E0
        return

    En = E0[y_nonslack.astype(int)]

    Eph = abs(E0) > 0.2
    E0[Eph] = E0[Eph] / abs(E0[Eph])
    E0[y_fix] = E_fix

    Y1 = Ytot[y_nonslack, :]
    Ylg = Y1[:, y_fix]
    Yll = Y1[:, y_nonslack]
    model.Yll = Yll

    d = np.abs(Yll.diagonal())
    d_safe = np.where(np.isfinite(d) & (d > 1e-12), d, 1e-12)
    D_inv = 1.0 / np.sqrt(d_safe)
    D_inv_mat = diags(D_inv)
    Yll_scaled = D_inv_mat @ Yll @ D_inv_mat

    alpha_eff = _resolve_alpha(alpha if alpha is not None else getattr(model, "tikhonov_alpha", None), Yll_scaled)
    Yll_reg = csc_matrix(Yll_scaled) + eye(Yll_scaled.shape[0], format="csc") * alpha_eff
    Yll_1 = linalg.splu(Yll_reg)

    it = 0
    solved = False
    sbase = net.sn_mva * 1e6

    def ding(tname):
        shunt = net[tname]
        buses = shunt["bus"].values
        from_phases = shunt["from_phase"].values
        to_phases = shunt["to_phase"].values
        y_from = model.terminal_to_y_lookup[buses * 4 + from_phases]
        connected_y = ~np.isin(y_from, net.model.y_isolated)
        y_to = model.terminal_to_y_lookup[buses * 4 + to_phases]
        absEsh0 = np.abs(E0[y_from] - E0[y_to]).flatten()
        S = (shunt["p_mw"].values + 1j * shunt["q_mvar"].values) * 1e6 * shunt["in_service"]
        kIp = shunt["const_i_percent_p"].values / 100.0
        kZp = shunt["const_z_percent_p"].values / 100.0
        kPp = 1 - (kIp + kZp)
        kIq = shunt["const_i_percent_q"].values / 100.0
        kZq = shunt["const_z_percent_q"].values / 100.0
        kPq = 1 - (kIq + kZq)
        S_const_power = kPp * np.real(S) + kPq * 1j * np.imag(S)
        S_const_current = kIp * np.real(S) + kIq * 1j * np.imag(S)
        S_const_impediance = kZp * np.real(S) + kZq * 1j * np.imag(S)
        return (
            y_from[connected_y],
            y_to[connected_y],
            absEsh0[connected_y],
            S_const_power[connected_y],
            S_const_current[connected_y],
            S_const_impediance[connected_y],
        )

    load_y_from, load_y_to, load_absEsh0, load_S_const_power, load_S_const_current, load_S_const_impediance = ding("asymmetric_load")
    sgen_y_from, sgen_y_to, sgen_absEsh0, sgen_S_const_power, sgen_S_const_current, sgen_S_const_impediance = ding("asymmetric_sgen")

    y_from = np.hstack([load_y_from, sgen_y_from])
    y_to = np.hstack([load_y_to, sgen_y_to])
    absEsh0 = np.hstack([load_absEsh0, sgen_absEsh0])
    S_const_power = np.hstack([load_S_const_power, -sgen_S_const_power])
    S_const_current = np.hstack([load_S_const_current, -sgen_S_const_current])
    S_const_impediance = np.hstack([load_S_const_impediance, -sgen_S_const_impediance])

    def sum_currents(y_from, y_to, I_corr_sh):
        Icorr = np.zeros((model.y_size, 1), dtype=np.complex128)
        np.add.at(Icorr[:, 0], y_from, I_corr_sh)
        np.add.at(Icorr[:, 0], y_to, -I_corr_sh)
        return Icorr

    En_old = np.zeros((len(En), 1), dtype=complex)
    E = E0.copy()
    IFIX = Ylg @ E_fix
    while True:
        solved = np.max(np.abs(np.abs(En) - np.abs(En_old))) <= Tol_EM
        if solved:
            significant = np.abs(En) > 0.01
            if np.any(significant) and np.max(np.abs(np.angle(En[significant]) - np.angle(En_old[significant]))) > Tol_EA:
                solved = False

        if solved or it == MaxIter:
            break

        En_old = En.copy()
        E_shunt = E[y_from] - E[y_to]
        E_shunt[E_shunt == 0] = 1

        absEsh = np.abs(E_shunt).flatten()
        S_act = (
            S_const_power
            + S_const_current * absEsh / absEsh0
            + S_const_impediance * absEsh ** 2 / absEsh0 ** 2
        )
        I_corr_sh = -np.conj(S_act / sbase / E_shunt.flatten())
        I = sum_currents(y_from, y_to, I_corr_sh)
        Il = I[y_nonslack]
        Il_scaled = D_inv.reshape(-1, 1) * (Il - IFIX)
        En = D_inv.reshape(-1, 1) * Yll_1.solve(Il_scaled)
        E[y_nonslack] = En
        it += 1

    net.model.E = E
    net.model.iterations = it
    net.model.solved = solved

    if it == MaxIter:
        raise LoadflowNotConverged(
            "Regularized power flow did not converge after {0} iterations!".format(MaxIter)
        )


def snap_pf_tikhonov(net, tol_vmag_pu=1e-5, tol_vang_rad=1e-5, MaxIter=100, alpha=None, **kwargs):
    _cci_pf_tikhonov(net, tol_vmag_pu, tol_vang_rad, MaxIter, alpha=alpha)
    _bus_results_pf(net)
    _shunt_results_pf(net)
    _line_results_pf(net)
    _trafo_results_pf(net)
    return net


def run_pf_tikhonov(
    net,
    tol_vmag_pu=1e-5,
    tol_vang_rad=1e-5,
    MaxIter=100,
    run_control=False,
    debug_level=0,
    alpha=None,
    **kwargs,
):
    if net.switch.closed.dtype != np.dtype("bool"):
        net.switch.closed = net.switch.closed.astype(bool)
    if run_control and any(
        [
            flag in kwargs.keys()
            for flag in ["run_capacitor_control", "run_ltc_control", "run_ldc_control", "run_voltvar_control"]
        ]
    ):
        set_controllers_in_service(net, "BinaryShuntController", kwargs.get("run_capacitor_control", True))
        set_controllers_in_service(net, "LoadTapChangerControl", kwargs.get("run_ltc_control", True))
        set_controllers_in_service(net, "LineDropControl", kwargs.get("run_ldc_control", True))
        set_controllers_in_service(net, "VoltVarController", kwargs.get("run_voltvar_control", True))

    correct_trafo_vnkv(net)

    if run_control and net.controller.in_service.any():
        def f(net, **kwargs):
            _initialize_model(net)
            _init_pf_tikhonov(net, alpha=alpha)
            snap_pf_tikhonov(net, tol_vmag_pu, tol_vang_rad, MaxIter, alpha=alpha, **kwargs)
            net["_control_steps"] += 1
            net["converged"] = True

        net["_control_steps"] = 0
        pandapower.control.run_control(net, run=f, max_iter=60)
    else:
        _initialize_model(net, debug_level=debug_level)
        _init_pf_tikhonov(net, alpha=alpha)
        snap_pf_tikhonov(net, tol_vmag_pu, tol_vang_rad, MaxIter, alpha=alpha)

    return net


# Friendly alias when callers want a generic name.
run_pf_regularized = run_pf_tikhonov
