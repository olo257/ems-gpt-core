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

from planner_backend_fingerprint import BACKEND_ABI, source_fingerprint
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


def select_optimizer(requested="auto", *, python_solver=optimize_energy_horizon,
                     importer=importlib.import_module) -> OptimizerBackend:
    if requested == "python":
        return OptimizerBackend(python_solver, "python", "FORCED_PYTHON")
    if requested != "auto":
        return OptimizerBackend(python_solver, "python", "INVALID_BACKEND_OPTION")
    try:
        # Import discovery must not touch the live planner state.
        native = importer("planner_dispatch_cython")
        if getattr(native, "BACKEND_ABI", None) != BACKEND_ABI:
            return OptimizerBackend(python_solver, "python", "NATIVE_ABI_MISMATCH")
        if getattr(native, "SOURCE_SHA256", None) != source_fingerprint(Path(__file__).resolve().parent):
            return OptimizerBackend(python_solver, "python", "NATIVE_SOURCE_MISMATCH")
        candidate = native.optimize_energy_horizon
        if inspect.signature(candidate) != inspect.signature(python_solver):
            return OptimizerBackend(python_solver, "python", "NATIVE_SIGNATURE_MISMATCH")
        if not _smoke_test(candidate, python_solver):
            return OptimizerBackend(python_solver, "python", "NATIVE_SELF_TEST_MISMATCH")
    except Exception as exc:
        # No fallback inside actual dispatch; this handles only startup checks.
        return OptimizerBackend(python_solver, "python", f"NATIVE_UNAVAILABLE:{type(exc).__name__}")
    return OptimizerBackend(candidate, "cython", "NATIVE_VALIDATED")
