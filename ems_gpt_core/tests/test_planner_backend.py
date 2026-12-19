"""Backend availability and startup parity are separated from dispatch errors."""
import inspect
import pathlib
import sys
import unittest
from functools import wraps
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from planner_backend_service import select_optimizer
from planner_backend_fingerprint import BACKEND_ABI, source_fingerprint
from planner_dispatch_service import optimize_energy_horizon
from planner_diagnostics_service import PlannerTrace

def valid_module(fn=optimize_energy_horizon, **overrides):
    args=dict(BACKEND_ABI=BACKEND_ABI, SOURCE_SHA256=source_fingerprint(ROOT),
              optimize_energy_horizon=fn)
    args.update(overrides)
    return SimpleNamespace(**args)


class BackendSelectionTests(unittest.TestCase):
    def test_force_python_never_imports_native(self):
        importer=Mock(side_effect=AssertionError("must not import"))
        backend=select_optimizer("python", importer=importer)
        self.assertEqual((backend.name,backend.reason),("python","FORCED_PYTHON"))
        self.assertIs(backend.solver,optimize_energy_horizon)
        importer.assert_not_called()

    def test_absent_or_broken_native_falls_back(self):
        for error in (ModuleNotFoundError("missing"), ImportError("wrong arch"), OSError("ABI")):
            with self.subTest(error=type(error).__name__):
                backend=select_optimizer("auto",importer=Mock(side_effect=error))
                self.assertEqual(backend.name,"python")
                self.assertIn(type(error).__name__,backend.reason)

    def test_stale_source_or_abi_rejected(self):
        for module,reason in (
            (valid_module(SOURCE_SHA256="stale"),"NATIVE_SOURCE_MISMATCH"),
            (valid_module(BACKEND_ABI=-1),"NATIVE_ABI_MISMATCH"),
            (valid_module(lambda:None),"NATIVE_SIGNATURE_MISMATCH"),
        ):
            with self.subTest(reason=reason):
                backend=select_optimizer("auto",importer=lambda _:module)
                self.assertEqual((backend.name,backend.reason),("python",reason))

    def test_invalid_option_falls_back_without_import(self):
        importer=Mock()
        backend=select_optimizer("unknown",importer=importer)
        self.assertEqual((backend.name,backend.reason),("python","INVALID_BACKEND_OPTION"))
        importer.assert_not_called()

    def test_startup_result_mismatch_rejected(self):
        @wraps(optimize_energy_horizon)
        def wrong(*a,**kw):
            return {"flows": [], "objective_pln": -1}
        backend=select_optimizer("auto",importer=lambda _:valid_module(wrong))
        self.assertEqual((backend.name,backend.reason),("python","NATIVE_SELF_TEST_MISMATCH"))

    def test_runtime_errors_never_retry_on_python(self):
        @wraps(optimize_energy_horizon)
        def bad(*a,**kw):
            raise RuntimeError("PLANNER_DEADLINE_EXCEEDED")
        # A successful startup probe followed by a runtime error must not
        # run another backend or weaken the scheduler deadline.
        with patch("planner_backend_service._smoke_test", return_value=True):
            backend=select_optimizer("auto",importer=lambda _:valid_module(bad))
        self.assertEqual(backend.name,"cython")
        with self.assertRaisesRegex(RuntimeError,"PLANNER_DEADLINE_EXCEEDED"):
            backend.solver()

    def test_runtime_settings_cannot_override_addon_rollback(self):
        import json
        import tempfile
        from config_service import load_options
        with tempfile.TemporaryDirectory() as td:
            addon=pathlib.Path(td)/"options.json"
            runtime=pathlib.Path(td)/"runtime.json"
            addon.write_text(json.dumps({"planner_optimizer_backend":"python"}))
            runtime.write_text(json.dumps({"planner_optimizer_backend":"auto"}))
            self.assertEqual(load_options(addon,runtime)["planner_optimizer_backend"],"python")

    def test_trace_has_backend_identity(self):
        payload=PlannerTrace("x").payload({"started_at":"now","run_type":"test",
            "optimizer_backend":{"name":"python","reason":"FORCED_PYTHON"}},"REJECTED")
        self.assertEqual(payload["optimizer_backend"]["name"],"python")

    def test_actual_native_when_present(self):
        try:
            import planner_dispatch_cython as compiled
        except ImportError:
            self.skipTest("native extension not installed")
        backend=select_optimizer("auto")
        self.assertEqual((backend.name,backend.reason),("cython","NATIVE_VALIDATED"))
        self.assertEqual(inspect.signature(compiled.optimize_energy_horizon),
                         inspect.signature(optimize_energy_horizon))
