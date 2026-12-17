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


    def test_grid_feed_mixed_group_fallback_with_heating(self):
        # Controlled dispatch outcomes isolate the policy regression from DP.
        from unittest.mock import patch
        rows = [slot(0, .65), slot(1, .90), slot(2, 1.5, "BUY", pv=1)]
        for row in rows:
            row["forecast_heat_pump_load_kwh"] = .5
        evidence = {i: {"battery_ac_pln_kwh": 2., "grid_pln_kwh": rows[i]["price_buy_pln_kwh"]}
                    for i in (0, 1)}
        outcomes = {frozenset(): (2., 70.), frozenset({0, 1}): (2.1, 70.),
                    frozenset({0}): (1.4, 70.), frozenset({1}): (2.2, 70.)}
        calls = []
        def optimizer(data, **kwargs):
            group = frozenset(i for i, row in enumerate(data) if row.get("economic_grid_feed"))
            calls.append(group)
            cost, soc = outcomes[group]
            return {"objective_pln": cost, "flows": [
                {"soc_end_pct": soc, "grid_charge_kwh": 0.} for row in data]}
        with patch("planner_policy_service.economical_grid_slots", return_value=evidence):
            result = solve_buy_policy(
                rows, initial_soc_pct=70, terminal_soc_pct=70, capacity_kwh=15,
                reserve_pct=15, eta_c=.9, eta_d=.9, degradation=.08,
                min_margin=.03, max_power_kw=5, slot_minutes=15,
                required_soc_pcts=[15, 15, 70], sale_floor_pcts=[100]*3,
                initial_inventory=BatteryInventory(grid_kwh=10.5, grid_cost_pln=18.9),
                optimizer=optimizer)
        self.assertEqual(set(result["economic_grid_feed"]), {0})
        self.assertAlmostEqual(result["optimization"]["objective_pln"], 1.4)
        self.assertAlmostEqual(result["optimization"]["flows"][-1]["soc_end_pct"], 70)
        self.assertLessEqual(len(calls), 18)

    def test_winter_day_mixed_pv_and_rce_no_regression(self):
        # Real optimizer, synthetic 24h heat load and mixed PV/grid inventory.
        from unittest.mock import patch
        from planner_policy_service import economical_grid_slots
        for pv_peak in (0., .65, 1.4):
            with self.subTest(pv_peak=pv_peak):
                rows = []
                for i in range(96):
                    h = i / 4
                    rce = -.1 if h < 6 else .95 if 16 <= h < 21 else .25
                    window = "BUY" if h < 6 or 12 <= h < 15 or h >= 21 else "NEUTRAL"
                    pv = pv_peak * max(0., 1 - abs(h - 12) / 4)
                    row = slot(i, rce + .59, window, load=.12, pv=pv)
                    row["forecast_heat_pump_load_kwh"] = .28
                    row["price_sell_pln_kwh"] = rce
                    rows.append(row)
                kwargs = dict(initial_soc_pct=70, terminal_soc_pct=40, capacity_kwh=15,
                              reserve_pct=15, eta_c=.9, eta_d=.9, degradation=.08,
                              min_margin=.03, max_power_kw=5, slot_minutes=15,
                              required_soc_pcts=[15]*95+[40], sale_floor_pcts=[100]*96,
                              initial_inventory=BatteryInventory(grid_kwh=8, grid_cost_pln=14.4,
                                                                 pv_kwh=2.5, pv_cost_pln=.5))
                with patch("planner_policy_service.economical_grid_slots", return_value={}):
                    baseline = solve_buy_policy(rows, **kwargs)
                result = solve_buy_policy(rows, **kwargs)
                before, after = baseline["optimization"], result["optimization"]
                print("WINTER", pv_peak, "cost", before["objective_pln"], after["objective_pln"],
                      "SOC", before["flows"][-1]["soc_end_pct"], after["flows"][-1]["soc_end_pct"])
                self.assertLessEqual(after["objective_pln"], before["objective_pln"] + 1e-9)
                self.assertGreaterEqual(after["flows"][-1]["soc_end_pct"] + 1e-9,
                                        before["flows"][-1]["soc_end_pct"])


if __name__ == "__main__":
    unittest.main()
