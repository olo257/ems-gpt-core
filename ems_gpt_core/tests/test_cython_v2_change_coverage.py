import importlib.util
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "classifier", Path(__file__).resolve().parents[1] / "build" / "classify_cython_v2_changes.py")
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)

class Coverage(unittest.TestCase):
    def test_battery(self): self.assertTrue(c.requires_parity(["ems_gpt_core/battery_supply_policy.py"]))
    def test_benchmark(self): self.assertTrue(c.requires_parity(["benchmarks/planner_performance.py"]))
    def test_shadow(self): self.assertTrue(c.requires_parity(["ems_gpt_core/economic_shadow.py"]))
    def test_policy(self): self.assertTrue(c.requires_parity(["ems_gpt_core/planner_policy_service.py"]))
    def test_soc(self): self.assertTrue(c.requires_parity(["ems_gpt_core/planner_soc_service.py"]))
    def test_new_module(self): self.assertTrue(c.requires_parity(["ems_gpt_core/new.py"]))
    def test_v1(self): self.assertTrue(c.requires_parity(["experimental/cython/benchmark.py"]))
    def test_v2(self): self.assertTrue(c.requires_parity(["experimental/cython_v2/solvers.py"]))
    def test_ui(self): self.assertTrue(c.requires_parity(["tests/test_performance_ui.cjs"]))
    def test_docker(self): self.assertTrue(c.requires_parity(["ems_gpt_core/Dockerfile"]))
    def test_config(self): self.assertTrue(c.requires_parity(["ems_gpt_core/config.yaml"]))
    def test_workflow(self): self.assertTrue(c.requires_parity([".github/workflows/planner-cython-v2-migration.yml"]))
    def test_fingerprint(self): self.assertTrue(c.requires_parity(["ems_gpt_core/planner_backend_fingerprint.py"]))
    def test_manifest(self): self.assertTrue(c.requires_parity(["ems_gpt_core/build/planner_cython_v2_manifest.json"]))
    def test_driver(self): self.assertTrue(c.requires_parity(["ems_gpt_core/build/planner_dense_driver_v2.py"]))
    def test_docs(self): self.assertFalse(c.requires_parity(["README.md", "ems_gpt_core/DOCS.md"]))
    def test_icon(self): self.assertFalse(c.requires_parity(["ems_gpt_core/icon.png"]))
    def test_mixed(self): self.assertTrue(c.requires_parity(["README.md", "benchmarks/planner_performance.py"]))
    def test_unknown(self): self.assertTrue(c.requires_parity(["unknown.md"]))
    def test_empty(self): self.assertTrue(c.requires_parity([]))
    def test_push(self): self.assertTrue(c.classify("push", "", ""))
    def test_dispatch(self): self.assertTrue(c.classify("workflow_dispatch", "", ""))
    def test_bad_revision(self):
        with self.assertRaises(ValueError): c.changed_paths("bad", "a"*40)
    @patch.object(c.subprocess, "run")
    @patch.object(c.subprocess, "check_output", return_value=b"ems_gpt_core/battery_supply_policy.py\0README.md\0")
    def test_rename_or_delete(self, output, run):
        self.assertTrue(c.requires_parity(c.changed_paths("a"*40, "b"*40)))
        self.assertIn("--no-renames", output.call_args.args[0])
    @patch.object(c.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "git"))
    def test_git_failure(self, run):
        with self.assertRaises(subprocess.CalledProcessError): c.changed_paths("a"*40, "b"*40)
    def test_full_pass(self): self.assertTrue(c.gate_ok("success","true","success","success"))
    def test_neutral_pass(self): self.assertTrue(c.gate_ok("success","false","success","skipped"))
    def test_missing_matrix(self): self.assertFalse(c.gate_ok("success","true","success","skipped"))
    def test_failed_matrix(self): self.assertFalse(c.gate_ok("success","true","success","failure"))
    def test_cancelled(self): self.assertFalse(c.gate_ok("success","true","success","cancelled"))
    def test_preflight_failure(self): self.assertFalse(c.gate_ok("success","false","failure","skipped"))
    def test_classification_failure(self): self.assertFalse(c.gate_ok("failure","","success","skipped"))
    def test_missing_output(self): self.assertFalse(c.gate_ok("success","","success","skipped"))
    def test_unexpected_matrix(self): self.assertFalse(c.gate_ok("success","false","success","success"))
