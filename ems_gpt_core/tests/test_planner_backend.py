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
from planner_backend_fingerprint import BACKEND_ABI, DENSE_BACKEND_ABI, source_fingerprint
from planner_dispatch_service import optimize_energy_horizon
from planner_diagnostics_service import PlannerTrace

V1="planner_dispatch_cython"
V2="planner_dispatch_cython_v2"

def valid_module(fn=optimize_energy_horizon, *, abi=BACKEND_ABI, **overrides):
    args=dict(BACKEND_ABI=abi, SOURCE_SHA256=source_fingerprint(ROOT),
              optimize_energy_horizon=fn)
    args.update(overrides)
    return SimpleNamespace(**args)

def available(v1=None, v2=None):
    def importer(name):
        module={V1:v1,V2:v2}[name]
        if module is None: raise ModuleNotFoundError(name)
        return module
    return Mock(side_effect=importer)


class BackendSelectionTests(unittest.TestCase):
    def test_force_python_never_imports_native(self):
        importer=Mock(side_effect=AssertionError("must not import"))
        backend=select_optimizer("python", importer=importer)
        self.assertEqual((backend.name,backend.reason),("python","FORCED_PYTHON"))
        self.assertIs(backend.solver,optimize_energy_horizon)
        importer.assert_not_called()

    def test_auto_prefers_valid_v2_and_explicit_v2(self):
        for requested in ("auto","cython_v2"):
            importer=available(valid_module(),valid_module(abi=DENSE_BACKEND_ABI))
            backend=select_optimizer(requested,importer=importer)
            self.assertEqual((backend.name,backend.reason),("cython_v2","NATIVE_VALIDATED"))
            importer.assert_called_once_with(V2)

    def test_force_v1_never_imports_v2(self):
        importer=available(valid_module(),valid_module(abi=DENSE_BACKEND_ABI))
        backend=select_optimizer("cython_v1",importer=importer)
        self.assertEqual((backend.name,backend.reason),("cython_v1","NATIVE_VALIDATED"))
        importer.assert_called_once_with(V1)

    def test_absent_or_broken_native_falls_back(self):
        for error in (ModuleNotFoundError("missing"), ImportError("wrong arch"), OSError("ABI")):
            with self.subTest(error=type(error).__name__):
                importer=Mock(side_effect=error)
                backend=select_optimizer("auto",importer=importer)
                self.assertEqual(backend.name,"python")
                self.assertIn(type(error).__name__,backend.reason)
                self.assertIn("cython_v2=",backend.reason)
                self.assertIn("cython_v1=",backend.reason)
                self.assertEqual([x.args[0] for x in importer.call_args_list],[V2,V1])

    def test_missing_v2_falls_back_to_v1(self):
        backend=select_optimizer("auto",importer=available(valid_module()))
        self.assertEqual(backend.name,"cython_v1")
        self.assertIn("FALLBACK_cython_v2=NATIVE_UNAVAILABLE:ModuleNotFoundError",backend.reason)

    def test_stale_source_or_abi_v2_falls_back_to_v1(self):
        for module,reason in (
            (valid_module(abi=DENSE_BACKEND_ABI,SOURCE_SHA256="stale"),"NATIVE_SOURCE_MISMATCH"),
            (valid_module(abi=-1),"NATIVE_ABI_MISMATCH"),
            (valid_module(lambda:None,abi=DENSE_BACKEND_ABI),"NATIVE_SIGNATURE_MISMATCH"),
        ):
            with self.subTest(reason=reason):
                backend=select_optimizer("auto",importer=available(valid_module(),module))
                self.assertEqual((backend.name,backend.reason),("cython_v1","FALLBACK_cython_v2="+reason))

    def test_stale_v1_falls_back_to_python(self):
        importer=available(valid_module(SOURCE_SHA256="stale"))
        backend=select_optimizer("cython_v1",importer=importer)
        self.assertEqual((backend.name,backend.reason),("python","FALLBACK_cython_v1=NATIVE_SOURCE_MISMATCH"))
        importer.assert_called_once_with(V1)

    def test_invalid_option_falls_back_without_import(self):
        importer=Mock()
        backend=select_optimizer("unknown",importer=importer)
        self.assertEqual((backend.name,backend.reason),("python","INVALID_BACKEND_OPTION"))
        importer.assert_not_called()

    def test_startup_result_mismatch_rejected(self):
        @wraps(optimize_energy_horizon)
        def wrong(*a,**kw):
            return {"flows": [], "objective_pln": -1}
        backend=select_optimizer("auto",importer=available(valid_module(),valid_module(wrong,abi=DENSE_BACKEND_ABI)))
        self.assertEqual((backend.name,backend.reason),("cython_v1","FALLBACK_cython_v2=NATIVE_SELF_TEST_MISMATCH"))

    def test_runtime_errors_never_retry_on_v1_or_python(self):
        @wraps(optimize_energy_horizon)
        def bad(*a,**kw):
            raise RuntimeError("PLANNER_DEADLINE_EXCEEDED")
        importer=available(valid_module(),valid_module(bad,abi=DENSE_BACKEND_ABI))
        with patch("planner_backend_service._smoke_test", return_value=True):
            backend=select_optimizer("auto",importer=importer)
        self.assertEqual(backend.name,"cython_v2")
        with self.assertRaisesRegex(RuntimeError,"PLANNER_DEADLINE_EXCEEDED"):
            backend.solver()
        importer.assert_called_once_with(V2)

    def test_runtime_settings_cannot_override_addon_rollback(self):
        import json
        import tempfile
        from config_service import load_options
        with tempfile.TemporaryDirectory() as td:
            addon=pathlib.Path(td)/"options.json"
            runtime=pathlib.Path(td)/"runtime.json"
            for requested in ("python","cython_v1","cython_v2"):
                addon.write_text(json.dumps({"planner_optimizer_backend":requested}))
                runtime.write_text(json.dumps({"planner_optimizer_backend":"auto"}))
                self.assertEqual(load_options(addon,runtime)["planner_optimizer_backend"],requested)

    def test_trace_has_backend_identity(self):
        payload=PlannerTrace("x").payload({"started_at":"now","run_type":"test",
            "optimizer_backend":{"name":"cython_v2","reason":"NATIVE_VALIDATED"}},"PUBLISHED")
        self.assertEqual(payload["optimizer_backend"]["name"],"cython_v2")

    def test_actual_v1_when_present(self):
        try:
            import planner_dispatch_cython as compiled
        except ImportError:
            self.skipTest("V1 extension not installed")
        backend=select_optimizer("cython_v1")
        self.assertEqual((backend.name,backend.reason),("cython_v1","NATIVE_VALIDATED"))
        self.assertEqual(inspect.signature(compiled.optimize_energy_horizon),inspect.signature(optimize_energy_horizon))

    def test_actual_v2_when_present(self):
        try:
            import planner_dispatch_cython_v2 as compiled
            import planner_dense_kernel_v2 as kernel
        except ImportError:
            self.skipTest("V2 extension not installed")
        backend=select_optimizer("auto")
        self.assertEqual((backend.name,backend.reason),("cython_v2","NATIVE_VALIDATED"))
        self.assertEqual(inspect.signature(compiled.optimize_energy_horizon),inspect.signature(optimize_energy_horizon))
        self.assertEqual(compiled.BUILD_ID,kernel.BUILD_ID)
        self.assertEqual(compiled.BACKEND_ABI,DENSE_BACKEND_ABI)
