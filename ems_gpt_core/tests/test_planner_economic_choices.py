from datetime import datetime, timedelta
import unittest

from battery_supply_policy import BatteryInventory
from planner_policy_service import solve_buy_policy


def slot(index, price, window="NEUTRAL", *, load=0, pv=0):
    return {
        "slot_start": datetime(2026, 12, 15) + timedelta(minutes=15 * index),
        "price_buy_pln_kwh": price,
        "price_sell_pln_kwh": 0.0,
        "buy_window": window == "BUY",
        "sale_window": window == "SELL",
        "market_window": window,
        "forecast_load_kwh": load,
        "forecast_pv_total_kwh": pv,
    }


def plan(rows, *, start=15, end=25, inventory=None):
    return solve_buy_policy(
        rows, initial_soc_pct=start, terminal_soc_pct=end, capacity_kwh=10,
        reserve_pct=15, eta_c=0.9, eta_d=0.9, degradation=0.08,
        min_margin=0.03, max_power_kw=5, slot_minutes=15,
        required_soc_pcts=[15] * (len(rows) - 1) + [end],
        sale_floor_pcts=[15] * len(rows), initial_inventory=inventory,
    )


class PlannerEconomicChoicesTest(unittest.TestCase):
    def test_promotes_cheaper_neutral_when_original_buy_is_feasible(self):
        rows = [slot(0, 0.6), slot(1, 1.5, "BUY")]
        result = plan(rows)
        self.assertEqual(result["promoted_indices"], {0})
        self.assertTrue(result["rows"][0]["buy_window"])
        self.assertFalse(rows[0]["buy_window"])
        self.assertAlmostEqual(result["optimization"]["objective_pln"], 0.666667)
        self.assertAlmostEqual(result["optimization"]["flows"][-1]["soc_end_pct"], 25)

    def test_preserves_sell_and_skips_equal_price_neutral(self):
        result = plan([slot(0, 0.2, "SELL"), slot(1, 1.5), slot(2, 1.5, "BUY")])
        self.assertEqual(result["promoted_indices"], set())
        self.assertTrue(result["rows"][0]["sale_window"])
        self.assertAlmostEqual(result["optimization"]["objective_pln"], 1.666667)

    def test_retains_neutral_recovery_if_original_buy_is_infeasible(self):
        result = plan([slot(0, 0.6)])
        self.assertEqual(result["promoted_indices"], {0})
        self.assertAlmostEqual(result["optimization"]["flows"][-1]["soc_end_pct"], 25)

    def test_rejects_grid_feed_when_pv_refills_battery_for_less(self):
        rows = [slot(0, 1, load=1), slot(1, 1, pv=2), slot(2, 1, pv=2)]
        inventory = BatteryInventory(grid_kwh=9.5, grid_cost_pln=17.1)
        result = plan(rows, start=95, end=100, inventory=inventory)
        self.assertEqual(result["economic_grid_feed"], {})
        self.assertAlmostEqual(result["optimization"]["objective_pln"], 0.08092)
        self.assertAlmostEqual(result["optimization"]["flows"][-1]["soc_end_pct"], 100)

    def test_accepts_grid_feed_when_it_avoids_expensive_recharging(self):
        rows = [slot(0, 0.6, load=1), slot(1, 1.5, "BUY")]
        inventory = BatteryInventory(grid_kwh=7, grid_cost_pln=12.6)
        result = plan(rows, start=70, end=70, inventory=inventory)
        self.assertEqual(set(result["economic_grid_feed"]), {0})
        self.assertAlmostEqual(result["optimization"]["objective_pln"], 0.6)
        self.assertAlmostEqual(result["optimization"]["flows"][-1]["soc_end_pct"], 70)

    def test_retains_grid_feed_when_it_restores_feasibility(self):
        inventory = BatteryInventory(grid_kwh=7, grid_cost_pln=12.6)
        result = plan([slot(0, 0.6, load=1)], start=70, end=70, inventory=inventory)
        self.assertEqual(set(result["economic_grid_feed"]), {0})
        self.assertAlmostEqual(result["optimization"]["objective_pln"], 0.6)


if __name__ == "__main__":
    unittest.main()
