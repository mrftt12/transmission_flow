from __future__ import annotations

import time

import numpy as np
from scipy.sparse import coo_matrix, csc_matrix

from .cci_powerflow import correct_trafo_vnkv, LoadflowNotConverged
from .model import _initialize_model, find_islands
from .pf_formulation_template import McPowerFlowMethodResult, PfFormulationTemplate
from .pf_results import _bus_results_pf, _line_results_pf, _trafo_results_pf, _shunt_results_pf


def initialize_mc_pf_state(net, init_diagonal_shift: float = 1e-6):
    correct_trafo_vnkv(net)
    _initialize_model(net)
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
        alpha = np.exp(1j * np.pi * 2 / 3)
        T = np.array([[1, 1, 1], [1, alpha ** 2, alpha], [1, alpha, alpha ** 2]])
        slack = net.ext_grid_sequence
        Vslack = T @ (slack["vm_pu"] * np.exp(1j * slack["va_degree"] * np.pi / 180))
    else:
        raise LoadflowNotConverged("No slack source found for alternative power flow.")

    y_slack = model.terminal_to_y_lookup[model.terminal_is_slack]
    model.y_fixed_voltage[y_slack] = Vslack.reshape(-1, 1)

    C = Y_pass.copy()
    for tname in ["asymmetric_load", "asymmetric_sgen"]:
        shunt = net[tname]
        buses = shunt["bus"].values
        from_phases = shunt["from_phase"].values
        to_phases = shunt["to_phase"].values
        y_from = model.terminal_to_y_lookup[buses * 4 + from_phases]
        y_to = model.terminal_to_y_lookup[buses * 4 + to_phases]
        C += coo_matrix(
            (np.ones(2 * len(y_from)), (np.hstack([y_from, y_to]), np.hstack([y_to, y_from]))),
            shape=(model.y_size, model.y_size),
        ).tocsr()

    y_connected = find_islands(model.y_size, y_slack, C.indptr, C.indices)
    y_isolated = np.where(y_connected == -1)[0]
    model.y_fixed_voltage[y_isolated] = -1

    y_fix = np.where(model.y_fixed_voltage != -1)[0]
    y_nonslack = np.where(model.y_fixed_voltage == -1)[0]
    E_fix = model.y_fixed_voltage[y_fix]

    Ytot_0 = Y_pass + csc_matrix(np.eye(model.y_size) * init_diagonal_shift)
    Y_from_nonslack = Ytot_0[y_nonslack, :]
    Yna = Y_from_nonslack[:, y_fix]
    Ynn = Y_from_nonslack[:, y_nonslack]
    rhs = Yna @ E_fix

    Ynn_solver = csc_matrix(Ynn + csc_matrix(np.eye(Ynn.shape[0]) * init_diagonal_shift))
    En = -np.linalg.lstsq(Ynn_solver.toarray(), rhs, rcond=None)[0]

    E0 = np.zeros((model.y_size, 1), dtype=complex)
    E0[y_fix] = E_fix
    E0[y_nonslack] = En

    model.E0 = E0
    model.E_fix = E_fix
    model.Y_tot = Y_pass
    model.y_fix = y_fix
    model.y_nonslack = y_nonslack
    model.y_isolated = y_isolated


class McPfFormulation(PfFormulationTemplate):
    def __init__(self, net, tol: float = 1e-8, fd_step: float = 1e-6):
        super().__init__()
        self.net = net
        self.tol = tol
        self.fd_step = fd_step
        self.model = net.model
        self._prep = self._prepare_terms()
        self._x = self.var2x()
        self.update(self._x)

    def _prepare_terms(self):
        model = self.model
        E0 = model.E0.copy()
        y_fix = model.y_fix
        E_fix = model.E_fix
        y_nonslack = model.y_nonslack
        Ytot = model.Y_tot

        Eph = abs(E0) > 0.2
        E0[Eph] = E0[Eph] / abs(E0[Eph])
        E0[y_fix] = E_fix

        Y1 = Ytot[y_nonslack, :]
        Ylg = Y1[:, y_fix]
        Yll = Y1[:, y_nonslack]
        IFIX = Ylg @ E_fix
        sbase = self.net.sn_mva * 1e6

        def ding(tname):
            shunt = self.net[tname]
            buses = shunt["bus"].values
            from_phases = shunt["from_phase"].values
            to_phases = shunt["to_phase"].values
            y_from = model.terminal_to_y_lookup[buses * 4 + from_phases]
            connected_y = ~np.isin(y_from, model.y_isolated)
            y_to = model.terminal_to_y_lookup[buses * 4 + to_phases]
            absEsh0 = np.abs(E0[y_from] - E0[y_to]).flatten()
            absEsh0 = np.where(absEsh0 > 1e-12, absEsh0, 1.0)
            S = (shunt["p_mw"].values + 1j * shunt["q_mvar"].values) * 1e6 * shunt["in_service"]
            kIp = shunt["const_i_percent_p"].values / 100.0
            kZp = shunt["const_z_percent_p"].values / 100.0
            kPp = 1 - (kIp + kZp)
            kIq = shunt["const_i_percent_q"].values / 100.0
            kZq = shunt["const_z_percent_q"].values / 100.0
            kPq = 1 - (kIq + kZq)
            S_const_power = kPp * np.real(S) + kPq * 1j * np.imag(S)
            S_const_current = kIp * np.real(S) + kIq * 1j * np.imag(S)
            S_const_impedance = kZp * np.real(S) + kZq * 1j * np.imag(S)
            return (
                y_from[connected_y],
                y_to[connected_y],
                absEsh0[connected_y],
                S_const_power[connected_y],
                S_const_current[connected_y],
                S_const_impedance[connected_y],
            )

        load_terms = ding("asymmetric_load")
        sgen_terms = ding("asymmetric_sgen")
        return {
            "Yll": Yll,
            "IFIX": IFIX,
            "y_from": np.hstack([load_terms[0], sgen_terms[0]]),
            "y_to": np.hstack([load_terms[1], sgen_terms[1]]),
            "absEsh0": np.hstack([load_terms[2], sgen_terms[2]]),
            "S_const_power": np.hstack([load_terms[3], -sgen_terms[3]]),
            "S_const_current": np.hstack([load_terms[4], -sgen_terms[4]]),
            "S_const_impedance": np.hstack([load_terms[5], -sgen_terms[5]]),
            "sbase": sbase,
            "E_template": E0,
        }

    def var2x(self) -> np.ndarray:
        y_nonslack = self.model.y_nonslack.astype(int)
        En0 = self.model.E0[y_nonslack, 0]
        return np.hstack([np.real(En0), np.imag(En0)]).astype(float)

    def _state_to_voltage(self, x: np.ndarray):
        y_nonslack = self.model.y_nonslack.astype(int)
        E = self._prep["E_template"].copy()
        n = len(y_nonslack)
        E[y_nonslack, 0] = x[:n] + 1j * x[n:]
        return E

    def _sum_currents(self, i_corr_sh):
        Icorr = np.zeros((self.model.y_size, 1), dtype=np.complex128)
        np.add.at(Icorr[:, 0], self._prep["y_from"], i_corr_sh)
        np.add.at(Icorr[:, 0], self._prep["y_to"], -i_corr_sh)
        return Icorr

    def update(self, x: np.ndarray, update_controls: bool = False):
        E = self._state_to_voltage(x)
        y_nonslack = self.model.y_nonslack.astype(int)
        En = E[y_nonslack]

        E_shunt = E[self._prep["y_from"]] - E[self._prep["y_to"]]
        E_shunt = E_shunt.flatten()
        E_shunt[np.abs(E_shunt) < 1e-12] = 1.0 + 0j

        absEsh = np.abs(E_shunt)
        S_act = (
            self._prep["S_const_power"]
            + self._prep["S_const_current"] * absEsh / self._prep["absEsh0"]
            + self._prep["S_const_impedance"] * absEsh ** 2 / self._prep["absEsh0"] ** 2
        )
        I_corr_sh = -np.conj(S_act / self._prep["sbase"] / E_shunt)
        I = self._sum_currents(I_corr_sh)
        Il = I[y_nonslack]

        residual_complex = (self._prep["Yll"] @ En) - (Il - self._prep["IFIX"])
        residual = np.hstack([np.real(residual_complex).flatten(), np.imag(residual_complex).flatten()])
        if not np.all(np.isfinite(residual)):
            residual = np.full_like(residual, 1e12, dtype=float)

        self._x = x
        self._f = residual
        self.error = float(np.max(np.abs(residual))) if residual.size else 0.0
        self.converged = self.error <= self.tol
        self.model.E = E
        self.model.iterations = getattr(self.model, "iterations", 0)
        self.model.solved = self.converged
        return residual, self.converged, self.error

    def Jacobian(self):
        if self._x is None or self._f is None:
            raise RuntimeError("Formulation must be updated before computing the Jacobian.")
        x0 = self._x.copy()
        f0 = self._f.copy()
        J = np.zeros((len(f0), len(x0)), dtype=float)
        for j in range(len(x0)):
            dx = self.fd_step * (1.0 + abs(x0[j]))
            x1 = x0.copy()
            x1[j] += dx
            f1, _, _ = self.update(x1)
            J[:, j] = (f1 - f0) / dx
        self.update(x0)
        return J

    def get_solution(self, elapsed: float, iterations: int) -> McPowerFlowMethodResult:
        _bus_results_pf(self.net)
        _shunt_results_pf(self.net)
        _line_results_pf(self.net)
        _trafo_results_pf(self.net)
        self.model.iterations = iterations
        self.model.solved = self.converged
        self.net["converged"] = self.converged
        return McPowerFlowMethodResult(
            elapsed=elapsed,
            iterations=iterations,
            converged=self.converged,
            error=self.error,
            x=self._x.copy() if self._x is not None else np.array([]),
            residual=self._f.copy() if self._f is not None else np.array([]),
            net=self.net,
        )


def create_mc_pf_formulation(net, tol: float = 1e-8, fd_step: float = 1e-6) -> McPfFormulation:
    initialize_mc_pf_state(net)
    return McPfFormulation(net=net, tol=tol, fd_step=fd_step)


def finalize_mc_pf_result(formulation: McPfFormulation, elapsed: float, iterations: int):
    return formulation.get_solution(elapsed=elapsed, iterations=iterations)
