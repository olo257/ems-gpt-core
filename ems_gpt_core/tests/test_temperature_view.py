from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import MagicMock
from temperature_view import read_temperature_view, SOURCE, BRIDGED_SOURCE, TABLE

AT = datetime(2026, 12, 29, 22, tzinfo=timezone.utc)
Q = timedelta(minutes=15)
IDS = {"room": "sensor.room", "outdoor": "sensor.outdoor"}


def row(key, slot, value, delay=2):
    return {"entity_id": IDS[key], "slot_start_utc": slot.replace(tzinfo=None),
            "temperature_c": value, "source":SOURCE, "recorded_at_utc": (slot+Q+timedelta(minutes=delay)).replace(tzinfo=None)}


def database(rows=(), *, fail=False):
    db = MagicMock()
    cur = db.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
    cur.fetchall.return_value = rows
    if fail:
        cur.execute.side_effect = PermissionError("SELECT denied")
    return db, cur


class TemperatureViewTests(TestCase):
    def run_view(self, rows, at=AT+timedelta(hours=1, minutes=2), cutover=AT, fail=False):
        db, cur = database(rows, fail=fail)
        out = read_temperature_view(db, cutover, IDS, at)
        return out, db, cur

    def test_legacy_and_wait_before_first_due_no_sql(self):
        for start, at, status in [(None, AT+Q, "LEGACY"), (AT, AT-timedelta(minutes=1), "WAITING"),
                                  (AT, AT+Q+timedelta(minutes=1), "WAITING")]:
            p, db, _ = self.run_view([], at, start)
            self.assertEqual(p["status"], status)
            self.assertEqual(p["expected_quarters"], 0)
            db.assert_not_called()

    def test_four_quarters_constant_are_complete_and_zero_is_numeric(self):
        rows = [row(key, AT+i*Q, val) for i in range(4) for key,val in (("room", 21.3), ("outdoor", 0))]
        p, _, cur = self.run_view(rows)
        self.assertEqual(p["status"], "OK")
        self.assertEqual(p["recovery_status"], "NO_GAPS")
        self.assertEqual(p["expected_quarters"], 4)
        self.assertEqual([x["room"]["value_c"] for x in p["quarters"]], [21.3]*4)
        self.assertEqual(p["channels"]["outdoor"]["latest"]["value_c"], 0)
        self.assertEqual(p["channels"]["room"]["missing"], 0)
        self.assertEqual(p["expected_slot_start_utc"], (AT+3*Q).isoformat())
        sql, params = cur.execute.call_args.args
        self.assertTrue(sql.startswith("SELECT "))
        self.assertIn(TABLE, sql)
        self.assertEqual(params, (IDS["room"], IDS["outdoor"], SOURCE, BRIDGED_SOURCE,
                                   AT.replace(tzinfo=None), (AT+4*Q).replace(tzinfo=None)))
        self.assertEqual(cur.execute.call_count, 1)

    def test_gaps_and_misaligned_latest_no_false_fallback(self):
        rows = [row("room", AT+3*Q, 23), row("outdoor", AT, 4)]
        p, _, _ = self.run_view(rows)
        self.assertEqual(p["status"], "GAPS")
        self.assertEqual(p["channels"]["room"]["missing"], 3)
        self.assertEqual(p["channels"]["outdoor"]["latest"]["slot_start_utc"], AT.isoformat())
        self.assertIsNone(p["quarters"][-1]["outdoor"])
        self.assertEqual(p["recovery_status"], "GAPS_REMAIN")

    def test_late_publication_and_due_cutoff(self):
        rows = [row("room", AT, 21, delay=16), row("outdoor", AT, 4, delay=15),
                row("room", AT+4*Q, 99)]
        p, _, _ = self.run_view(rows)
        self.assertEqual(p["channels"]["room"]["late"], 1)
        self.assertEqual(p["channels"]["outdoor"]["late"], 0)
        self.assertEqual(len(p["quarters"]), 4)
        self.assertTrue(p["quarters"][0]["room"]["late"])

    def test_unavailable_is_not_known_absence(self):
        p, _, _ = self.run_view([], fail=True)
        self.assertEqual(p["status"], "UNAVAILABLE")
        self.assertEqual(p["recovery_status"], "UNKNOWN")
        self.assertEqual(p["expected_quarters"], 4)
        self.assertIsNone(p["channels"]["room"]["available"])
        self.assertIsNone(p["channels"]["room"]["missing"])
        self.assertEqual(p["quarters"], [])

    def test_invalid_noncanonical_or_future_rows_never_shown(self):
        rows = [row("room", AT, float("nan")), row("outdoor", AT, 100),
                row("room", AT+Q, 21, delay=60), row("outdoor", AT+timedelta(minutes=1), 4)]
        rows.append(dict(row("room", AT+2*Q, 21), entity_id="sensor.unrelated"))
        p, _, _ = self.run_view(rows)
        self.assertIsNone(p["channels"]["room"]["latest"])
        self.assertIsNone(p["channels"]["outdoor"]["latest"])
        self.assertEqual(p["channels"]["room"]["missing"], 4)

    def test_bounded_rolling_window_constant_for_24_hours(self):
        start = AT+timedelta(days=2)
        rows = [row(k, start+i*Q, v) for i in range(96) for k,v in (("room", 21),("outdoor", 3))]
        p, _, _ = self.run_view(rows, start+96*Q+timedelta(minutes=2))
        self.assertEqual(p["expected_quarters"], 96)
        self.assertEqual(p["channels"]["room"]["available"], 96)
        self.assertEqual(p["status"], "OK")
        self.assertEqual(len(p["quarters"]), 96)
        self.assertEqual(p["window_start_utc"], start.isoformat())

    def test_bridged_source_visible_and_unrecognized_rejected(self):
        rows = [dict(row("room", AT, 21), source=BRIDGED_SOURCE),
                dict(row("outdoor", AT, 4), source="BOGUS")]
        p, _, _ = self.run_view(rows)
        self.assertEqual(p["quarters"][0]["room"]["source"], BRIDGED_SOURCE)
        self.assertTrue(p["quarters"][0]["room"]["bridged"])
        self.assertIsNone(p["quarters"][0]["outdoor"])


    def test_javascript_panel_contract(self):
        import shutil
        import subprocess
        from pathlib import Path
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js not installed")
        script = Path(__file__).with_name("test_temperature_view_ui.cjs")
        subprocess.run([node, str(script)], check=True, timeout=30)
