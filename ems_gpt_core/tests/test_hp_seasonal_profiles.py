from datetime import datetime, timedelta
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hp_profile_service import heating_profile, parse_windows, validate_heating_profile
from planner_hp_service import prepare_heat_pump_plan


class ProfilePlanningTests(unittest.TestCase):
    class Cursor:
        def __init__(self, observed_cold_slots):
            self.observed_cold_slots = observed_cold_slots
            self.temperature_queries = []

        def execute(self, sql, args):
            if "AND actual_temperature_c" in sql:
                self.temperature_queries.append((sql, args))

        def fetchone(self):
            return {"qualifying_now": self.observed_cold_slots}

        def fetchall(self):
            return []

    def plan(self, settings, start=None, slots=96, observed_cold_slots=0, committed=None):
        start = start or datetime(2026, 11, 29)
        rows = [{"slot_start": start + timedelta(minutes=15 * i)} for i in range(slots)]
        cursor = self.Cursor(observed_cold_slots)
        result = prepare_heat_pump_plan(cursor, rows, rows, start, start, settings, "test",
                                       lambda *args: None, committed_hp_windows=committed)
        return result, cursor

    def test_winter_full_day_and_summer_dhw_only(self):
        winter, cursor = self.plan({"hp_heating_season": "winter"}, slots=192)
        self.assertEqual(winter["hp_selected_indices"], set(range(192)))
        self.assertEqual(winter["hp_shortfalls"], [])
        self.assertEqual(cursor.temperature_queries, [])
        summer, cursor = self.plan({"hp_heating_season": "summer"})
        self.assertEqual(summer["hp_profile"].mode, "DHW only")
        self.assertEqual(summer["hp_selected_indices"], set())
        self.assertEqual(cursor.temperature_queries, [])

    def test_active_profile_uses_configured_temperature_windows_and_cycles(self):
        settings = {
            "hp_shoulder_temperature_c": 5.0,
            "hp_shoulder_temperature_from": "21:00",
            "hp_shoulder_temperature_to": "05:00",
            "hp_shoulder_temperature_samples": 4,
            "hp_shoulder_windows": "07:00-08:00,12:00-13:00",
            "hp_shoulder_extended_windows": "",
            "hp_shoulder_hours": 2,
            "hp_shoulder_min_run_hours": 1,
            "hp_shoulder_min_break_hours": 2,
            "hp_shoulder_mode": "Auto(Heat)+DHW",
        }
        cold, cursor = self.plan(settings, observed_cold_slots=4)
        self.assertEqual(cold["hp_profile"].mode, "Auto(Heat)+DHW")
        self.assertEqual(cold["hp_selected_indices"], {28, 29, 30, 31, 48, 49, 50, 51})
        sql, query = cursor.temperature_queries[0]
        self.assertIn("actual_temperature_c<%s", sql)
        self.assertEqual(query[1:3], (datetime(2026, 11, 28, 21), datetime(2026, 11, 29, 5)))
        self.assertEqual(query[-1], 5.0)
        warm, _ = self.plan(settings, observed_cold_slots=3)
        self.assertEqual(warm["hp_selected_indices"], set())

    def test_summer_cooling_uses_upper_threshold_and_only_configured_windows(self):
        settings = {
            "hp_heating_season": "summer", "hp_summer_mode": "Cool+DHW",
            "hp_summer_hours": 2, "hp_summer_windows": "16:00-18:00",
            "hp_summer_temperature_enabled": True, "hp_summer_temperature_c": 27,
            "hp_summer_temperature_from": "10:00", "hp_summer_temperature_to": "15:00",
        }
        validate_heating_profile(settings, "summer")
        planned, cursor = self.plan(settings, observed_cold_slots=3)
        self.assertEqual(planned["hp_selected_indices"], set(range(64, 72)))
        self.assertTrue(planned["hp_profile"].is_cooling)
        sql, args = cursor.temperature_queries[0]
        self.assertIn("actual_temperature_c>%s", sql)
        self.assertEqual(args[-1], 27)
        self.assertEqual(self.plan(settings, observed_cold_slots=2)[0]["hp_selected_indices"], set())
        dhw_only = {**settings, "hp_summer_mode": "DHW only"}
        validate_heating_profile(dhw_only, "summer")
        self.assertEqual(self.plan(dhw_only)[0]["hp_selected_indices"], set())
        with self.assertRaisesRegex(ValueError, "dodatniej liczby"):
            validate_heating_profile({**settings, "hp_summer_hours": 0}, "summer")

    def test_overnight_window_is_one_continuous_cycle(self):
        start = datetime(2026, 11, 29, 20)
        result, _ = self.plan({
            "hp_heating_season": "winter", "hp_winter_hours": 2,
            "hp_winter_windows": "23:00-01:00", "hp_winter_min_run_hours": 2,
        }, start=start, slots=20)
        self.assertEqual(result["hp_selected_indices"], set(range(12, 20)))
        self.assertEqual(result["hp_shortfalls"], [])

    def test_energy_uses_committed_windows_even_when_temperature_changes(self):
        start = datetime(2026, 11, 29)
        result, cursor = self.plan({}, start=start, committed={start + timedelta(hours=8)})
        self.assertEqual(result["hp_selected_indices"], {32})
        self.assertEqual(cursor.temperature_queries, [])

    def test_legacy_options_and_validation(self):
        profile = heating_profile({"hp_min_heating_hours": 9.1, "night_heating_threshold_c": 7})
        self.assertEqual((profile.season, profile.hours, profile.temperature_c), ("shoulder", 9.25, 7))
        self.assertEqual(parse_windows("22:00-06:00"), ((0, 360), (1320, 1440)))
        with self.assertRaisesRegex(ValueError, "granic"):
            parse_windows("07:07-08:00")
        with self.assertRaisesRegex(ValueError, "krótsza"):
            validate_heating_profile({"hp_winter_min_break_hours": 4}, "winter")


if __name__ == "__main__":
    unittest.main()
