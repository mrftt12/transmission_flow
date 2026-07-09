from __future__ import annotations

import time

import numpy as np
import pandapower.control
from scipy.sparse import csc_matrix
from scipy.sparse.linalg import splu

from .cci_powerflow import LoadflowNotConverged, correct_trafo_vnkv, set_controllers_in_service
from .pf_formulation_mc import create_mc_pf_formulation, finalize_mc_pf_result


def fast_decoupled_pf(formulation, max_it: int = 100):
    start = time.time()
    x = formulation.var2x()
    f, converged, error = formulation.update(x, update_controls=False)

    n = len(x) // 2
    Yll = csc_matrix(formulation._prep["Yll"])
    B = -Yll.imag
    if B.shape[0] == 0:
        result = finalize_mc_pf_result(formulation, elapsed=time.time() - start, iterations=0)
        return result

    B1 = B + csc_matrix(np.eye(B.shape[0]) * 1e-8)
    B2 = B + csc_matrix(np.eye(B.shape[0]) * 1e-8)
    B1_fac = splu(B1)
    B2_fac = splu(B2)

    iter_ = 0
    while not converged and iter_ < max_it:
        iter_ += 1
        dP = f[:n]
        dQ = f[n:]

        E = formulation.model.E[formulation.model.y_nonslack.astype(int), 0]
        Vm = np.maximum(np.abs(E), 1e-6)

        dVa = B1_fac.solve(dP / Vm)
        dVm = B2_fac.solve(dQ / Vm)

        E_new = E * np.exp(-1j * dVa)
        E_new = (np.abs(E_new) - dVm) * np.exp(1j * np.angle(E_new))

        x[:n] = np.real(E_new)
        x[n:] = np.imag(E_new)
        f, converged, error = formulation.update(x, update_controls=False)

    result = finalize_mc_pf_result(formulation, elapsed=time.time() - start, iterations=iter_)
    if not result.converged:
        raise LoadflowNotConverged(f"Fast-decoupled power flow did not converge after {max_it} iterations!")
    return result


def run_pf_fdlf(net, tol_vmag_pu=1e-5, tol_vang_rad=1e-5, MaxIter=100, run_control=False, debug_level=0, **kwargs):
    if net.switch.closed.dtype != np.dtype("bool"):
        net.switch.closed = net.switch.closed.astype(bool)

    if run_control and any(
        flag in kwargs.keys()
        for flag in ["run_capacitor_control", "run_ltc_control", "run_ldc_control", "run_voltvar_control"]
    ):
        set_controllers_in_service(net, "BinaryShuntController", kwargs.get("run_capacitor_control", True))
        set_controllers_in_service(net, "LoadTapChangerControl", kwargs.get("run_ltc_control", True))
        set_controllers_in_service(net, "LineDropControl", kwargs.get("run_ldc_control", True))
        set_controllers_in_service(net, "VoltVarController", kwargs.get("run_voltvar_control", True))

    correct_trafo_vnkv(net)

    if run_control and net.controller.in_service.any():
        def f(net, **_kwargs):
            formulation = create_mc_pf_formulation(net=net, tol=tol_vmag_pu)
            fast_decoupled_pf(formulation=formulation, max_it=MaxIter)
            net["_control_steps"] += 1
            net["converged"] = True

        net["_control_steps"] = 0
        pandapower.control.run_control(net, run=f, max_iter=60)
        return net

    formulation = create_mc_pf_formulation(net=net, tol=tol_vmag_pu)
    fast_decoupled_pf(formulation=formulation, max_it=MaxIter)
    return net


run_pf_fast_decoupled = run_pf_fdlf
