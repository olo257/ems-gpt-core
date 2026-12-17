from datetime import datetime, timedelta
import unittest
from unittest.mock import patch
from time import perf_counter
from planner_dispatch_service import optimize_energy_horizon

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


def plan(rows, *, start=15, end=25, inventory=None, capacity=10, **kwargs):
    return solve_buy_policy(
        rows, initial_soc_pct=start, terminal_soc_pct=end, capacity_kwh=capacity,
        reserve_pct=15, eta_c=0.9, eta_d=0.9, degradation=0.08,
        min_margin=0.03, max_power_kw=5, slot_minutes=15,
        required_soc_pcts=[15] * (len(rows) - 1) + [end],
        sale_floor_pcts=[15] * len(rows), initial_inventory=inventory, **kwargs,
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

    def test_group_rejection_tries_profitable_subset(self):
        rows = [slot(0, .6, load=.5), slot(1, .7, load=.5)]
        inventory = BatteryInventory(grid_kwh=10.5, grid_cost_pln=18.9)
        calls = []

        def optimizer(candidates, **kwargs):
            selected = frozenset(i for i, row in enumerate(candidates)
                                 if row.get("economic_grid_feed"))
            calls.append(selected)
            cost = {frozenset(): 2., frozenset({0, 1}): 2.2,
                    frozenset({0}): 1.5, frozenset({1}): 1.8}[selected]
            return {"objective_pln": cost, "flows": [
                {"soc_start_pct": 70, "soc_end_pct": 70,
                 "grid_charge_kwh": 0.} for row in candidates]}

        result = plan(rows, start=70, end=70, capacity=15,
                      inventory=inventory, optimizer=optimizer)
        self.assertEqual(set(result["economic_grid_feed"]), {0})
        self.assertAlmostEqual(result["optimization"]["objective_pln"], 1.5)
        self.assertEqual(result["optimization"]["flows"][-1]["soc_end_pct"], 70)
        self.assertLessEqual(len(calls), 12)

    def test_subset_budget_exhaustion_preserves_baseline(self):
        rows = [slot(0, .6, load=.5), slot(1, .7, load=.5)]
        inventory = BatteryInventory(grid_kwh=10.5, grid_cost_pln=18.9)

        def optimizer(candidates, **kwargs):
            return {"objective_pln": 2. if not any(
                row.get("economic_grid_feed") for row in candidates) else 2.2,
                "flows": [{"soc_start_pct": 70, "soc_end_pct": 70,
                           "grid_charge_kwh": 0.} for row in candidates]}

        def budget(stage):
            if stage.startswith("ECONOMIC_GRID_FEED_SUBSET"):
                raise RuntimeError("GRID_FEED_BUDGET_EXHAUSTED_KEEP_BASELINE")

        result = plan(rows, start=70, end=70, capacity=15,
                      inventory=inventory, optimizer=optimizer, budget_check=budget)
        self.assertEqual(result["economic_grid_feed"], {})
        self.assertEqual(result["optimization"]["objective_pln"], 2.)

    def test_winter_mixed_pv_rce_real_optimizer(self):
        # Same physical model for all scenarios; optional search must never
        # worsen the accepted no-subset dispatch.
        for horizon, solar in ((96, 0.), (96, .3), (96, 1.2), (192, .3)):
            with self.subTest(horizon=horizon, solar=solar):
                rows = []
                for i in range(horizon):
                    hour = (i % 96) / 4
                    rce = -.1 if 11 <= hour < 14 else (
                        .9 if 17 <= hour < 21 else .18)
                    row = slot(i, rce + .59,
                               "BUY" if hour < 6 or 11 <= hour < 14 else "NEUTRAL",
                               load=.15, pv=solar if 10 <= hour < 15 else 0.)
                    row["price_sell_pln_kwh"] = rce
                    row["forecast_heat_pump_load_kwh"] = .22
                    rows.append(row)
                inventory = BatteryInventory(grid_kwh=7.5, grid_cost_pln=12.,
                                             pv_kwh=3., pv_cost_pln=.3)
                def no_subset(stage):
                    if stage.startswith("ECONOMIC_GRID_FEED_SUBSET"):
                        raise RuntimeError("GRID_FEED_BUDGET_EXHAUSTED_KEEP_BASELINE")
                started = perf_counter()
                before = plan(rows, start=70, end=40, capacity=15,
                              inventory=inventory, budget_check=no_subset)
                before_seconds = perf_counter() - started
                started = perf_counter()
                after = plan(rows, start=70, end=40, capacity=15, inventory=inventory)
                after_seconds = perf_counter() - started
                a, b = before["optimization"], after["optimization"]
                print("GRID_FEED_BENCHMARK", horizon, solar,
                      a["objective_pln"], b["objective_pln"],
                      a["flows"][-1]["soc_end_pct"], b["flows"][-1]["soc_end_pct"],
                      before_seconds, after_seconds, flush=True)
                self.assertLessEqual(b["objective_pln"], a["objective_pln"] + 1e-9)
                self.assertGreaterEqual(b["flows"][-1]["soc_end_pct"],
                                        a["flows"][-1]["soc_end_pct"] - 1e-9)
                self.assertTrue(all(f["soc_end_pct"] >= 15 - 1e-9 for f in b["flows"]))


if __name__ == "__main__":
    unittest.main()
