import pathlib
import sys
import unittest
from datetime import datetime, timedelta
from unittest.mock import Mock


ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from materialization_service import materialize_hp_channel_energy, restore_published_slot_forecasts


class HpMaterializationTests(unittest.TestCase):
    def test_absent_channel_is_unknown_not_zero(self):
        self.assertIsNone(materialize_hp_channel_energy(None, 0, 15, 12))

    def test_partial_channel_is_unknown_below_coverage_threshold(self):
        self.assertIsNone(materialize_hp_channel_energy(900., 11, 15, 12))
        self.assertIsNone(materialize_hp_channel_energy(900., 15, 11, 12))

    def test_complete_measured_zero_remains_zero(self):
        self.assertEqual(materialize_hp_channel_energy(0., 15, 15, 12), 0.)

    def test_complete_nonzero_power_converts_to_slot_energy(self):
        self.assertAlmostEqual(materialize_hp_channel_energy(1200., 12, 15, 12), .3)


class PublishedForecastClosureTests(unittest.TestCase):
    def test_exact_accepted_run_only_and_no_changes_to_closed_or_future_slots(self):
        cur = Mock(rowcount=1)
        start = datetime(2026, 12, 31, 12)
        cutoff = start + timedelta(minutes=15)
        self.assertEqual(restore_published_slot_forecasts(cur, start, cutoff), 1)
        sql, params = cur.execute.call_args.args
        self.assertEqual(params, (start, cutoff))
        for condition in ("s.slot_start=p.slot_start AND s.run_id=p.plan_run_id",
                          "r.run_id=s.run_id", "p.slot_end<=%s",
                          "p.actual_recorded_at IS NULL", "p.plan_published=1",
                          "p.plan_stage='PUBLISHED'", "p.plan_validation_status='ACCEPTED'",
                          "p.plan_published_at<=p.slot_start",
                          "r.status='PUBLISHED'", "r.validation_status='ACCEPTED'",
                          "r.published_at<=p.slot_start"):
            self.assertIn(condition, sql)
        for field in ("forecast_pv1_kwh", "forecast_pv2_kwh", "forecast_pv_total_kwh",
                      "forecast_load_kwh", "forecast_heat_pump_load_kwh",
                      "forecast_heat_pump_dhw_load_kwh", "forecast_pv_source",
                      "pv_correction", "load_correction"):
            self.assertIn(f"p.{field}=s.{field}", sql)
        self.assertNotIn("COALESCE", sql)
        self.assertNotIn("ORDER BY", sql)
        self.assertNotIn("actual_recorded_at=", sql)

    def test_no_matching_run_does_not_invent_forecast(self):
        cur = Mock(rowcount=0)
        start = datetime(2026, 12, 31, 12)
        self.assertEqual(restore_published_slot_forecasts(cur, start, start + timedelta(minutes=15)), 0)
        cur.execute.assert_called_once()


if __name__ == "__main__":
    unittest.main()
