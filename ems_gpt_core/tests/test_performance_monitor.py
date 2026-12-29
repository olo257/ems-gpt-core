import json
import logging
import threading
import unittest
from dataclasses import fields
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen
from api_service import ApiAdapters, build_handler
from performance_monitor import PerformanceMonitor
from scheduler_service import update_latched_module_health, ppd_status_after_rce


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.t, self.cpu, self.rss, self.total, self.idle = 1000000, 0, 42, 100, 50
        self.monitor = PerformanceMonitor({"name": "cython_v2", "reason": "NATIVE_VALIDATED"},
            wall=lambda: self.t, monotonic=lambda: self.t, cpu=lambda: self.cpu,
            rss=lambda: self.rss, system_cpu=lambda: (self.total, self.idle), system_ram=lambda: 60)

    def test_idle_first_sample_and_actual_process_and_system(self):
        self.monitor.sample()
        self.assertIsNone(self.monitor.snapshot()["latest"]["cpu_pct"])
        self.t += 5; self.cpu += 8; self.rss = 55; self.total += 400; self.idle += 300
        self.monitor.sample()
        result = self.monitor.snapshot()
        self.assertEqual(result["backend"]["name"], "cython_v2")
        self.assertEqual(result["latest"]["cpu_pct"], 160)
        self.assertEqual(result["latest"]["system_cpu_pct"], 25)
        self.assertEqual(result["latest"]["rss_mib"], 55)
        self.assertEqual(result["latest"]["system_ram_pct"], 60)
        self.monitor.record_plan(0.54321, "PUBLISHED")
        self.assertEqual(self.monitor.snapshot()["last_plan"]["duration_s"], 0.543)

    def test_missing_data_is_not_zero_and_history_expires(self):
        self.rss = None
        self.monitor.sample()
        self.assertIsNone(self.monitor.snapshot()["points"][0]["rss_mib"])
        self.t += 48*3600 + 1
        self.monitor.sample()
        self.assertEqual(self.monitor.snapshot(48)["sample_count"], 1)

    def test_history_bounded_preserves_peak(self):
        self.monitor.sample()
        for i in range(3000):
            self.t += 5
            self.cpu += 20 if i == 1500 else 0
            self.rss = 90 if i == 1500 else 42
            self.monitor.sample()
        result = self.monitor.snapshot(6)
        self.assertLessEqual(len(result["points"]), 240)
        self.assertEqual(max(p["cpu_pct"] for p in result["points"] if p["cpu_pct"] is not None), 400)
        self.assertEqual(max(p["rss_mib"] for p in result["points"]), 90)
        self.assertEqual(result["sample_count"], 3001)
        with self.assertRaises(ValueError):
            self.monitor.snapshot(12)

    def test_endpoint_no_db_and_invalid_range(self):
        values = {f.name: lambda *a, **k: self.fail("unexpected dependency")
                  for f in fields(ApiAdapters)}
        values.update(app_name="test", app_version="0.41.1", state={},
            lock=threading.Lock(), log=logging.getLogger("test"), html="",
            performance_snapshot=self.monitor.snapshot)
        handler_cls = build_handler(ApiAdapters(**values))
        class Capture(handler_cls):
            def __init__(self, path): self.path = path
            def json(self, payload, status=200):
                self.status, self.payload = status, payload
        h = Capture("/ingress/api/performance?hours=48")
        h.do_GET()
        self.assertEqual(h.status, 200)
        self.assertEqual(h.payload["range_hours"], 48)
        h = Capture("/api/performance?hours=99")
        h.do_GET()
        self.assertEqual(h.status, 400)


    def test_temperature_view_route_only_uses_read_adapter(self):
        values = {f.name: lambda *a, **k: self.fail("unexpected dependency")
                  for f in fields(ApiAdapters)}
        values.update(app_name="test", app_version="0.41.10", state={},
            lock=threading.Lock(), log=logging.getLogger("test"), html="",
            temperature_view=lambda: {"contract":"CORE_TEMPERATURE_VIEW_V1","status":"OK"})
        handler_cls = build_handler(ApiAdapters(**values))
        class Capture(handler_cls):
            def __init__(self, path): self.path = path
            def json(self, payload, status=200):
                self.status, self.payload = status, payload
        h = Capture("/ingress/api/temperatures")
        h.do_GET()
        self.assertEqual(h.status, 200)
        self.assertEqual(h.payload["contract"], "CORE_TEMPERATURE_VIEW_V1")
        h = Capture("/api/temperatures?hours=96")
        h.do_GET()
        self.assertEqual(h.status, 400)

    def test_http_ingress_serves_webui_and_performance_without_db(self):
        self.monitor.sample()
        self.monitor.record_plan(0.543, "PUBLISHED")
        html = (Path(__file__).resolve().parents[1] / "webui.html").read_text(encoding="utf-8")
        values = {f.name: lambda *a, **k: self.fail("unexpected dependency")
                  for f in fields(ApiAdapters)}
        values.update(app_name="test", app_version="0.41.1", state={},
            lock=threading.Lock(), log=logging.getLogger("test"), html=html,
            performance_snapshot=self.monitor.snapshot)
        server = ThreadingHTTPServer(("127.0.0.1", 0), build_handler(ApiAdapters(**values)))
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        root = f"http://127.0.0.1:{server.server_port}/ingress/"
        try:
            with urlopen(root, timeout=3) as response:
                self.assertIn("id='performancePanel'", response.read().decode())
                self.assertEqual(response.headers["Cache-Control"], "no-store")
            for hours in (1, 6, 24, 48):
                with self.subTest(hours=hours), urlopen(
                        root + f"api/performance?hours={hours}", timeout=3) as response:
                    self.assertEqual(response.status, 200)
                    self.assertEqual(response.headers["Cache-Control"], "no-store")
                    result = json.load(response)
                    self.assertEqual(result["backend"]["name"], "cython_v2")
                    self.assertEqual(result["range_hours"], hours)
                    self.assertEqual(result["last_plan"]["duration_s"], 0.543)
                    self.assertIsNone(result["latest"]["cpu_pct"])
                    self.assertEqual(result["latest"]["rss_mib"], 42)
            with self.assertRaises(HTTPError) as error:
                urlopen(root + "api/performance?hours=99", timeout=3)
            self.assertEqual(error.exception.code, 400)
            error.exception.close()
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=3)


class PpdStatusTests(unittest.TestCase):
    def test_scheduler_does_not_restore_stale_waiting_after_success(self):
        state = {"modules": {"planner":"RUNNING", "ppd":"RUNNING"},
                 "planner_failure_latched":None,"ppd_failure_latched":None}
        update_latched_module_health(state)
        self.assertEqual(state["modules"]["ppd"], "RUNNING")
        state["ppd_failure_latched"] = "WAITING_FOR_VALID_PLAN"
        update_latched_module_health(state)
        self.assertEqual(state["modules"]["ppd"], "WAITING")
        state["ppd_failure_latched"] = "PPD_FAILED"
        state["planner_failure_latched"] = "FAILED"
        update_latched_module_health(state)
        self.assertEqual(state["modules"], {"planner":"DEGRADED", "ppd":"DEGRADED"})

    def test_rce_ppd_status(self):
        for status, expected in (("COMPLETED", "RUNNING"), ("WAITING_FOR_PLAN", "WAITING"), ("ERROR", "DEGRADED")):
            self.assertEqual(ppd_status_after_rce({"ppd":{"status":status}})[0], expected)
        self.assertEqual(ppd_status_after_rce({}), (None, None))
