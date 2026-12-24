import pathlib
import sys
import unittest
from datetime import date, timedelta

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from planner_hp_service import (
    HP_ACTIVE_SLOT_THRESHOLD_KWH,
    HP_SLOT_HOURS,
    HP_SLOT_MINUTES,
    historical_hp_power_kw,
)

PLAN_DAY = date(2026, 12, 24)
WEIGHTS = {7: 50, 14: 25, 28: 25}


def row(age, energy):
    return {"local_day": PLAN_DAY - timedelta(days=age),
            "actual_heating_consumed_kwh": energy}


class HpIntervalContractTests(unittest.TestCase):
    def test_core_contract_is_quarter_hour(self):
        self.assertEqual(HP_SLOT_MINUTES, 15)
        self.assertEqual(HP_SLOT_HOURS, 0.25)
        self.assertEqual(HP_ACTIVE_SLOT_THRESHOLD_KWH, 0.02)

    def test_threshold_is_strict_and_uses_quarter_energy(self):
        result = historical_hp_power_kw(
            [row(1, 0.02), row(2, 0.021), row(3, None), row(4, 0.0)],
            PLAN_DAY, WEIGHTS, 1.5)
        self.assertAlmostEqual(result["power_kw"], 0.084)
        self.assertEqual(result["samples"], {7: 1, 14: 1, 28: 1})

    def test_overlapping_7_14_28_day_weights(self):
        result = historical_hp_power_kw(
            [row(1, 0.10), row(8, 0.20), row(15, 0.30)],
            PLAN_DAY, WEIGHTS, 1.5)
        self.assertEqual(result["samples"], {7: 1, 14: 2, 28: 3})
        self.assertAlmostEqual(result["means"][7], 0.4)
        self.assertAlmostEqual(result["means"][14], 0.6)
        self.assertAlmostEqual(result["means"][28], 0.8)
        self.assertAlmostEqual(result["power_kw"], 0.55)

    def test_missing_and_measured_zero_do_not_become_active_slots(self):
        result = historical_hp_power_kw(
            [row(1, None), row(2, 0.0), row(3, 0.02)],
            PLAN_DAY, WEIGHTS, 1.5)
        self.assertEqual(result["samples"], {7: 0, 14: 0, 28: 0})
        self.assertEqual(result["power_kw"], 1.5)
        self.assertEqual(result["source"], "FALLBACK_CONFIG")

    def test_partial_window_weights_are_renormalized(self):
        result = historical_hp_power_kw([row(10, 0.10)], PLAN_DAY, WEIGHTS, 1.5)
        self.assertEqual(result["available_weight_pct"], 50.0)
        self.assertAlmostEqual(result["power_kw"], 0.4)

    def test_continuous_24_7_load_against_15kwh_5kw_battery(self):
        history = [row(age, 0.15) for age in range(1, 29)
                   for _ in range(24 * 4)]
        result = historical_hp_power_kw(history, PLAN_DAY, WEIGHTS, 1.5)
        daily_energy = result["power_kw"] * 24
        self.assertAlmostEqual(result["power_kw"], 0.6)
        self.assertAlmostEqual(daily_energy, 14.4)
        self.assertLessEqual(result["power_kw"], 5.0)
        self.assertAlmostEqual(daily_energy / 15.0, 0.96)


if __name__ == "__main__":
    unittest.main()
