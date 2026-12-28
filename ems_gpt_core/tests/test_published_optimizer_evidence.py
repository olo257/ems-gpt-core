"""Synthetic diagnostics tests. No production database or equipment."""
import copy
from datetime import datetime, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import subprocess
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from planner_diagnostics_service import PlannerTrace, encode_evidence, optimizer_evidence_sha256, runtime_provenance
from planner_backend_service import select_optimizer
from planner_policy_service import solve_buy_policy


RUN="0c2e7ad6-184b-428d-b75d-1e8c15e6efac"
ATTEMPT="99d5c6e8-e29b-4cdd-81f1-8d4399be43e5"
ROW=dict(slot_start_utc=datetime(2026,12,28,12),slot_start=datetime(2026,12,28,13))

def solve(rows, price=1):
    return dict(flows=[dict(soc_start_pct=40,soc_end_pct=40,grid_charge_kwh=0) for _ in rows],
                objective_pln=price)

def payload(trace,status="PUBLISHED",run=RUN,n=1):
    return trace.payload(dict(planner_run_id=RUN,started_at="now",run_type="test"),
                         status,dict(run_id=run,rows=n))
class PublicationTest(unittest.TestCase):
    def setUp(self):
        self.trace=PlannerTrace(ATTEMPT)
    def mark(self,result,n=1,expected=1):
        self.trace.record_publication(result,RUN,n,expected)
        return payload(self.trace)["publication_evidence"]
    def test_select_earlier_not_last_or_cheapest(self):
        a=self.trace.optimizer(solve,"BASE",[ROW],price=2)
        self.trace.optimizer(solve,"CHEAPER_BUT_NOT_SELECTED",[ROW],price=1)
        self.trace.optimizer(solve,"LAST",[ROW],price=3)
        m=self.mark(a)
        self.assertEqual((m["status"],m["optimizer_sequence"],m["optimizer_stage"]),("LINKED",1,"BASE"))
        self.assertEqual(m["optimizer_sha256"],optimizer_evidence_sha256(self.trace.entries[0]))
        self.assertEqual(self.trace._optimizer_objects,[])
    def test_identical_values_different_identity(self):
        a=self.trace.optimizer(solve,"FIRST",[ROW])
        self.trace.optimizer(solve,"SECOND",[ROW])
        self.assertEqual(self.mark(a)["optimizer_sequence"],1)
    def test_untracked_equal_copy_rejected(self):
        a=self.trace.optimizer(solve,"FIRST",[ROW])
        self.assertEqual(self.mark(copy.deepcopy(a))["reason"],"SELECTED_RESULT_NOT_UNIQUE")
    def test_same_object_returned_twice_rejected(self):
        shared=solve([ROW])
        def reused(rows):return shared
        self.trace.optimizer(reused,"FIRST",[ROW]);self.trace.optimizer(reused,"SECOND",[ROW])
        self.assertEqual(self.mark(shared)["reason"],"SELECTED_RESULT_NOT_UNIQUE")
    def test_partial_publication_rejected(self):
        a=self.trace.optimizer(solve,"FIRST",[ROW])
        self.assertEqual(self.mark(a,0,1)["reason"],"PARTIAL_PUBLICATION")
    def test_changed_result_rejected(self):
        a=self.trace.optimizer(solve,"FIRST",[ROW]);a["objective_pln"]=99
        self.assertEqual(self.mark(a)["reason"],"SELECTED_RESULT_CHANGED")
    def test_wrong_policy_augmentation_rejected(self):
        def solver(rows,required_soc_pcts=None):return solve(rows)
        a=self.trace.optimizer(solver,"FIRST",[ROW],required_soc_pcts=[25])
        a["effective_required_soc_pcts"]=[15]
        self.assertEqual(self.mark(a)["reason"],"SELECTED_REQUIRED_SOC_CHANGED")
    def test_rollback_removes_link(self):
        a=self.trace.optimizer(solve,"FIRST",[ROW]);self.mark(a)
        self.assertEqual(payload(self.trace,"REJECTED")["publication_evidence"]["status"],"NOT_PUBLISHED")
    def test_waiting_has_no_link(self):
        self.assertEqual(payload(self.trace,"WAITING")["publication_evidence"]["status"],"NOT_PUBLISHED")
    def test_publication_output_mismatch(self):
        a=self.trace.optimizer(solve,"FIRST",[ROW]);self.mark(a)
        self.assertEqual(payload(self.trace,run="other")["publication_evidence"]["reason"],"PUBLISHED_RESULT_MISMATCH")
    def test_diagnostic_failure_does_not_raise(self):
        a=self.trace.optimizer(solve,"FIRST",[ROW])
        with patch("planner_diagnostics_service.optimizer_evidence_sha256",side_effect=RuntimeError("test")):
            self.assertEqual(self.mark(a)["reason"],"PUBLICATION_EVIDENCE_ERROR")
    def test_json_roundtrip_digest(self):
        a=self.trace.optimizer(solve,"FIRST",[ROW]);m=self.mark(a)
        saved=json.loads(encode_evidence(payload(self.trace)))
        self.assertEqual(m["optimizer_sha256"],optimizer_evidence_sha256(saved["stages"][0]))
    def test_policy_actual_object_and_no_changes_to_result(self):
        rows=[dict(ROW,price_buy_pln_kwh=1.5,price_sell_pln_kwh=0,buy_window=True,
                   sale_window=False,market_window="BUY",forecast_load_kwh=0,forecast_pv_total_kwh=0)]
        options=dict(initial_soc_pct=15,terminal_soc_pct=20,capacity_kwh=10,reserve_pct=15,
                     eta_c=.9,eta_d=.9,degradation=.08,min_margin=.03,max_power_kw=5,
                     slot_minutes=15,required_soc_pcts=[20],sale_floor_pcts=[15])
        before=solve_buy_policy(rows,**options)
        after=solve_buy_policy(rows,trace=self.trace,**options)
        self.assertEqual(before,after)
        record=self.mark(after["optimization"])
        self.assertEqual(record["status"],"LINKED",record)
        self.assertEqual({k:v for k,v in after["optimization"].items() if k!="effective_required_soc_pcts"},
                         self.trace.entries[record["optimizer_sequence"]-1]["optimizer_result"])
    def test_postcommit_row_read_binds_exact_data(self):
        from unittest.mock import MagicMock
        a=self.trace.optimizer(solve,"FIRST",[ROW]); self.trace.record_publication(a,RUN,1,1)
        db=MagicMock()
        cur=db.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
        row=dict(slot_start_utc=ROW["slot_start_utc"],soc_start_plan_pct="40.00",
                 soc_end_plan_pct="40.00",planned_buy_kwh="0.000000")
        cur.fetchall.return_value=[row]
        self.trace.record_published_rows(db,RUN)
        evidence=payload(self.trace)["published_flow_rows"]
        self.assertEqual(evidence["status"],"AVAILABLE")
        self.assertEqual(evidence["rows"][0]["soc_start_plan_pct"],"40.00")
        self.assertEqual(evidence["rows_sha256"],sha256(json.dumps(
            {k:evidence[k] for k in ("run_id","optimizer_sha256","rows")},
            ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest())
        self.assertIn("FROM ems_gpt_slots",cur.execute.call_args.args[0])
        self.assertEqual(cur.execute.call_args.args[1],(RUN,))
        self.assertEqual(payload(self.trace,"REJECTED")["published_flow_rows"]["status"],"UNAVAILABLE")
    def test_partial_or_failed_postcommit_read_never_changes_selected_result(self):
        from unittest.mock import MagicMock
        a=self.trace.optimizer(solve,"FIRST",[ROW]);self.trace.record_publication(a,RUN,1,1)
        db=MagicMock()
        cur=db.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[]
        self.trace.record_published_rows(db,RUN)
        self.assertEqual(payload(self.trace)["published_flow_rows"]["reason"],"COMMITTED_ROW_COUNT_MISMATCH")
        cur.execute.side_effect=RuntimeError("test")
        self.trace.record_published_rows(db,RUN)
        self.assertEqual(payload(self.trace)["published_flow_rows"]["reason"],"COMMITTED_ROW_READ_UNAVAILABLE")
        self.assertEqual(payload(self.trace)["publication_evidence"]["status"],"LINKED")
    def test_unlinked_read_never_queries_database(self):
        from unittest.mock import Mock
        db=Mock(); self.trace.record_published_rows(db,RUN)
        db.assert_not_called()
    def test_no_provenance_changes_solver(self):
        # The ARM64 suite mounts /repo tests beside /app runtime modules.
        # Earlier tests can populate sys.modules from either tree; provenance
        # deliberately rejects mixed roots. Use one coherent runtime in a
        # fresh interpreter, just as the real add-on does at startup.
        root = Path(sys.modules[runtime_provenance.__module__].__file__).resolve().parent
        check = """
from hashlib import sha256
from pathlib import Path
import sys
from planner_backend_service import select_optimizer
from planner_diagnostics_service import runtime_provenance
backend = select_optimizer("python")
info = runtime_provenance(backend, "0.41.7", "CORE_TEST")
assert info["status"] == "AVAILABLE", info
assert info["solver_artifact_sha256"] == sha256(Path(sys.modules[backend.solver.__module__].__file__).read_bytes()).hexdigest(), info
assert info["backend"] == "python"
assert len(info["python_source_sha256"]) == 64
assert "options" not in info
"""
        completed = subprocess.run([sys.executable, "-c", check], cwd=root,
                                   env=dict(os.environ, PYTHONPATH=str(root)),
                                   capture_output=True, text=True, timeout=30)
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
    def test_v2_requires_and_hashes_native_kernel(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);driver=root/"planner_dispatch_cython_v2.py"
            driver.write_text("synthetic driver")
            kernel=root/"planner_dense_kernel_v2.so";kernel.write_bytes(b"synthetic kernel")
            def solver():pass
            solver.__module__="planner_dispatch_cython_v2"
            backend=SimpleNamespace(name="cython_v2",solver=solver)
            with patch.dict(sys.modules,{"planner_dispatch_cython_v2":SimpleNamespace(__file__=str(driver)),
                    "planner_dense_kernel_v2":SimpleNamespace(__file__=str(kernel))}):
                info=runtime_provenance(backend,"0.41.7","test",root=root)
                self.assertEqual(info["status"],"AVAILABLE")
                self.assertEqual(info["native_kernel_sha256"],sha256(b"synthetic kernel").hexdigest())
                kernel.unlink()
                self.assertEqual(runtime_provenance(backend,"0.41.7","test",root=root)["status"],"UNAVAILABLE")
    def test_unavailable_provenance(self):
        backend=select_optimizer("python")
        self.assertEqual(runtime_provenance(backend,None,"test")["status"],"UNAVAILABLE")
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(runtime_provenance(backend,"test","test",root=d)["status"],"UNAVAILABLE")
