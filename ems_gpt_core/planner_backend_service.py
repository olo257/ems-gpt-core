"""Select a compatible native optimizer at startup, or the Python reference.

Fallback applies only to discovery and startup validation. Runtime optimizer
errors, physical infeasibility and deadline exceptions are never caught or
retried here; the existing planner policy and deadline remain authoritative.
"""
from __future__ import annotations

from dataclasses import dataclass
import importlib
import inspect
from pathlib import Path
from typing import Callable

from planner_backend_fingerprint import BACKEND_ABI, DENSE_BACKEND_ABI, source_fingerprint
from planner_dispatch_service import optimize_energy_horizon


@dataclass(frozen=True)
class OptimizerBackend:
    solver: Callable
    name: str
    reason: str


def _smoke_test(candidate, reference):
    # A small deterministic load/PV/BUY/SELL horizon. No I/O or live controls.
    rows = [
        dict(buy_window=True, sale_window=False, price_buy_pln_kwh=.59,
             price_sell_pln_kwh=.10, forecast_load_kwh=.3,
             forecast_pv_total_kwh=0.),
        dict(buy_window=False, sale_window=False, price_buy_pln_kwh=1.1,
             price_sell_pln_kwh=.30, forecast_load_kwh=.2,
             forecast_pv_total_kwh=.6),
        dict(buy_window=False, sale_window=True, price_buy_pln_kwh=1.8,
             price_sell_pln_kwh=1.21, forecast_load_kwh=.3,
             forecast_pv_total_kwh=0.),
    ]
    args = dict(initial_soc_pct=40., capacity_kwh=15., reserve_pct=15.,
                eta_c=.9, eta_d=.9, degradation=.08, min_margin=.05,
                max_power_kw=5., slot_minutes=15, sale_floor_pct=[15.]*3,
                terminal_soc_pct=15., soc_step_pct=.1)
    return candidate(rows, **args) == reference(rows, **args)


def _validate_native(importer, module_name, abi, python_solver):
    """Return a callable or an explicit startup failure; never wrap dispatch."""
    try:
        native = importer(module_name)
        if getattr(native, "BACKEND_ABI", None) != abi:
            return None, "NATIVE_ABI_MISMATCH"
        if getattr(native, "SOURCE_SHA256", None) != source_fingerprint(Path(__file__).resolve().parent):
            return None, "NATIVE_SOURCE_MISMATCH"
        candidate = native.optimize_energy_horizon
        if inspect.signature(candidate) != inspect.signature(python_solver):
            return None, "NATIVE_SIGNATURE_MISMATCH"
        if not _smoke_test(candidate, python_solver):
            return None, "NATIVE_SELF_TEST_MISMATCH"
    except Exception as exc:
        return None, f"NATIVE_UNAVAILABLE:{type(exc).__name__}"
    return candidate, "NATIVE_VALIDATED"


def select_optimizer(requested="auto", *, python_solver=optimize_energy_horizon,
                     importer=importlib.import_module) -> OptimizerBackend:
    if requested == "python":
        return OptimizerBackend(python_solver, "python", "FORCED_PYTHON")
    if requested not in ("auto", "cython_v1", "cython_v2"):
        return OptimizerBackend(python_solver, "python", "INVALID_BACKEND_OPTION")
    choices = [("cython_v1", "planner_dispatch_cython", BACKEND_ABI)]
    if requested in ("auto", "cython_v2"):
        choices.insert(0, ("cython_v2", "planner_dispatch_cython_v2", DENSE_BACKEND_ABI))
    failures = []
    for name, module, abi in choices:
        candidate, reason = _validate_native(importer, module, abi, python_solver)
        if candidate is not None:
            detail = "NATIVE_VALIDATED" if not failures else "FALLBACK_" + ";".join(failures)
            return OptimizerBackend(candidate, name, detail)
        failures.append(name + "=" + reason)
    return OptimizerBackend(python_solver, "python", "FALLBACK_" + ";".join(failures))
