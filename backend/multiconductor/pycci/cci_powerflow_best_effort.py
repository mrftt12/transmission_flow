from __future__ import annotations

import copy
import pickle
from pathlib import Path

import pandas as pd

from .cci_powerflow import run_pf
from .cci_powerflow_fdlf import run_pf_fdlf
from .cci_powerflow_lm import run_pf_lm


def _copy_results_back(source_net, target_net):
    for attr in [
        "res_bus",
        "res_line",
        "res_trafo",
        "res_shunt",
        "converged",
        "controller",
        "model",
    ]:
        if hasattr(source_net, attr):
            setattr(target_net, attr, getattr(source_net, attr))

    target_net["converged"] = bool(getattr(source_net, "converged", False))


def run_pf_best_effort(net, tol_vmag_pu=1e-5, tol_vang_rad=1e-5, MaxIter=100, debug_level=0, **kwargs):
    """
    Try the available MC power-flow solvers from cheapest to most robust.

    Order:
    1. default CCI solver
    2. fast-decoupled
    3. Levenberg-Marquardt

    Returns a metadata dict describing the solver that converged.
    Raises the last exception if all methods fail.
    """
    attempts = [
        ("cci", run_pf),
        ("fdlf", run_pf_fdlf),
        ("lm", run_pf_lm),
    ]

    errors = []
    for method_name, method in attempts:
        candidate = copy.deepcopy(net)
        try:
            method(
                candidate,
                tol_vmag_pu=tol_vmag_pu,
                tol_vang_rad=tol_vang_rad,
                MaxIter=MaxIter,
                debug_level=debug_level,
                **kwargs,
            )
            if bool(getattr(candidate, "converged", False)):
                _copy_results_back(candidate, net)
                return {
                    "method": method_name,
                    "converged": True,
                    "iterations": int(getattr(candidate.model, "iterations", 0)) if hasattr(candidate, "model") else None,
                }
        except Exception as exc:
            errors.append((method_name, exc))

    if errors:
        method_name, exc = errors[-1]
        raise type(exc)(f"run_pf_best_effort failed after trying {[name for name, _ in attempts]}. Last failure ({method_name}): {exc}")

    raise RuntimeError("run_pf_best_effort failed without recording a solver error.")


def run_pf_best_effort_df(
    ill_cond_df: pd.DataFrame,
    *,
    networks_dir: str | Path = "networks",
    circuit_key_col: str = "CIRCUIT_KEY",
    migrate_center_taps=None,
    tol_vmag_pu: float = 1e-5,
    tol_vang_rad: float = 1e-5,
    MaxIter: int = 100,
    debug_level: int = 0,
    **kwargs,
) -> pd.DataFrame:
    """
    Batch helper for dataframe-driven network recovery attempts.

    Adds/updates these columns:
    - `pf_best_effort_status`
    - `pf_best_effort_method`
    - `pf_best_effort_iterations`
    - `pf_best_effort_error`
    - `net`
    """
    result_df = ill_cond_df.copy()
    networks_dir = Path(networks_dir)

    for column, default in [
        ("pf_best_effort_status", None),
        ("pf_best_effort_method", None),
        ("pf_best_effort_iterations", None),
        ("pf_best_effort_error", None),
        ("net", None),
    ]:
        if column not in result_df.columns:
            result_df[column] = default

    for idx, row in result_df.iterrows():
        circuit_key = row[circuit_key_col]
        file_path = networks_dir / f"{circuit_key}.pkl"

        try:
            with open(file_path, "rb") as handle:
                net = pickle.load(handle)

            if migrate_center_taps is not None:
                migrate_center_taps(net)

            meta = run_pf_best_effort(
                net,
                tol_vmag_pu=tol_vmag_pu,
                tol_vang_rad=tol_vang_rad,
                MaxIter=MaxIter,
                debug_level=debug_level,
                **kwargs,
            )

            result_df.at[idx, "pf_best_effort_status"] = "converged"
            result_df.at[idx, "pf_best_effort_method"] = meta.get("method")
            result_df.at[idx, "pf_best_effort_iterations"] = meta.get("iterations")
            result_df.at[idx, "pf_best_effort_error"] = None
            result_df.at[idx, "net"] = net

        except Exception as exc:
            result_df.at[idx, "pf_best_effort_status"] = "failed"
            result_df.at[idx, "pf_best_effort_method"] = None
            result_df.at[idx, "pf_best_effort_iterations"] = None
            result_df.at[idx, "pf_best_effort_error"] = str(exc)
            result_df.at[idx, "net"] = None

    return result_df
