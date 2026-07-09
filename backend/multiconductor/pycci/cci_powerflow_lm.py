from __future__ import annotations

import time

import numpy as np
import pandapower.control

from .cci_powerflow import LoadflowNotConverged, correct_trafo_vnkv, set_controllers_in_service
from .pf_formulation_mc import create_mc_pf_formulation, finalize_mc_pf_result


def levenberg_marquardt_pf(
    formulation,
    max_it: int = 100,
    lambda_0: float = 1e-2,
    lambda_up: float = 11.0,
    lambda_down: float = 9.0,
    epsilon_grad: float = 1e-3,
    epsilon_step: float = 1e-3,
    epsilon_accept: float = 1e-1,
):
    start = time.time()
    x = formulation.var2x()
    f, converged, error = formulation.update(x, update_controls=False)

    J = formulation.Jacobian()
    X2 = float(f @ f)
    X2_old = X2
    lambda_ = float(lambda_0)
    iter_ = 0

    while not converged and iter_ < max_it:
        iter_ += 1
        H = J.T @ J
        g = J.T @ f

        if np.max(np.abs(g)) < epsilon_grad:
            converged = True
            break

        A = H + lambda_ * np.diag(np.diag(H))
        try:
            h = np.linalg.solve(A, g)
        except np.linalg.LinAlgError:
            A = H + (lambda_ + 1e-6) * np.eye(H.shape[0])
            h = np.linalg.lstsq(A, g, rcond=None)[0]

        if np.linalg.norm(h) < epsilon_step * (np.linalg.norm(x) + epsilon_step):
            converged = True
            break

        x_try = x + h
        f_try, _, _ = formulation.update(x_try, update_controls=False)
        X2_try = float(f_try @ f_try)

        denom = float(X2 - X2_try)
        rho_num = float(h.T @ (lambda_ * h + g))
        rho = (rho_num / denom) if abs(denom) > 1e-18 else -np.inf

        if rho > epsilon_accept and X2_try < X2:
            x_old = x.copy()
            f_old = f.copy()
            x = x_try
            f = f_try
            error = float(np.max(np.abs(f))) if f.size else 0.0
            converged = error <= formulation.tol
            dX2 = X2 - X2_old
            X2_old = X2
            X2 = X2_try
            lambda_ = max(lambda_ / lambda_down, 1e-7)

            if iter_ % max(2 * len(x), 8) == 0 or dX2 > 0:
                J = formulation.Jacobian()
            else:
                hcol = (x - x_old).reshape(-1, 1)
                denom_h = float(hcol.T @ hcol)
                if denom_h > 1e-18:
                    a = (f - f_old).reshape(-1, 1) - J @ hcol
                    J = J + (a @ hcol.T) / denom_h
        else:
            formulation.update(x, update_controls=False)
            lambda_ = min(lambda_ * lambda_up, 1e7)
            J = formulation.Jacobian()

    formulation.update(x, update_controls=False)
    result = finalize_mc_pf_result(formulation, elapsed=time.time() - start, iterations=iter_)
    if not result.converged:
        raise LoadflowNotConverged(f"LM power flow did not converge after {max_it} iterations!")
    return result


def run_pf_lm(net, tol_vmag_pu=1e-5, tol_vang_rad=1e-5, MaxIter=100, run_control=False, debug_level=0, **kwargs):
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
            levenberg_marquardt_pf(
                formulation=formulation,
                max_it=MaxIter,
                lambda_0=kwargs.get("lambda_0", 1e-2),
                lambda_up=kwargs.get("lambda_up", 11.0),
                lambda_down=kwargs.get("lambda_down", 9.0),
                epsilon_grad=kwargs.get("epsilon_grad", 1e-3),
                epsilon_step=kwargs.get("epsilon_step", 1e-3),
                epsilon_accept=kwargs.get("epsilon_accept", 1e-1),
            )
            net["_control_steps"] += 1
            net["converged"] = True

        net["_control_steps"] = 0
        pandapower.control.run_control(net, run=f, max_iter=60)
        return net

    formulation = create_mc_pf_formulation(net=net, tol=tol_vmag_pu)
    levenberg_marquardt_pf(
        formulation=formulation,
        max_it=MaxIter,
        lambda_0=kwargs.get("lambda_0", 1e-2),
        lambda_up=kwargs.get("lambda_up", 11.0),
        lambda_down=kwargs.get("lambda_down", 9.0),
        epsilon_grad=kwargs.get("epsilon_grad", 1e-3),
        epsilon_step=kwargs.get("epsilon_step", 1e-3),
        epsilon_accept=kwargs.get("epsilon_accept", 1e-1),
    )
    return net


run_pf_levenberg_marquardt = run_pf_lm
