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


    def test_real_optimizer_recovers_profitable_subset(self):
        # Expensive historical inventory: early direct supply competes with
        # free PV refill, while later direct supply avoids expensive recharge.
        # Search a fixed, reproducible matrix, not a mocked objective.
        found = []
        max_extra = 0
        worst_overhead = 0.
        for start in (80, 90, 95):
            for early in (.85, 1.15, 1.45):
                for late in (.35, .55, .75):
                    for pv in (1.25, 2.5):
                        rows = [slot(0, early, load=1.),
                                slot(1, early, load=.8),
                                slot(2, .8, pv=pv),
                                slot(3, .8, pv=pv),
                                slot(4, late, load=.8),
                                slot(5, late, load=.8),
                                slot(6, 1.75, "BUY"),
                                slot(7, 1.75, "BUY")]
                        for row in rows:
                            row["forecast_heat_pump_load_kwh"] = .1
                        inventory = BatteryInventory(
                            grid_kwh=15*start/100,
                            grid_cost_pln=15*start/100*2.4)
                        stages = []
                        def stop(stage):
                            if stage.startswith("ECONOMIC_GRID_FEED_SUBSET"):
                                raise RuntimeError("GRID_FEED_BUDGET_EXHAUSTED_KEEP_BASELINE")
                        def count(stage):
                            if stage == "ECONOMIC_GRID_FEED_SUBSET":
                                stages.append(stage)
                        t = perf_counter()
                        try:
                            before = plan(rows, start=start, end=start, capacity=15,
                                          inventory=inventory, budget_check=stop)
                        except RuntimeError as exc:
                            if str(exc).startswith(("No feasible SOC state", "No feasible terminal SOC")):
                                continue
                            raise
                        elapsed_before = perf_counter()-t
                        t = perf_counter()
                        after = plan(rows, start=start, end=start, capacity=15,
                                     inventory=inventory, checkpoint=count)
                        elapsed_after = perf_counter()-t
                        max_extra = max(max_extra, len(stages))
                        worst_overhead = max(worst_overhead, elapsed_after-elapsed_before)
                        self.assertLessEqual(len(stages), 4)
                        a,b = before["optimization"],after["optimization"]
                        self.assertLessEqual(b["objective_pln"], a["objective_pln"]+1e-9)
                        self.assertGreaterEqual(b["flows"][-1]["soc_end_pct"],
                                                a["flows"][-1]["soc_end_pct"]-1e-9)
                        if b["objective_pln"] < a["objective_pln"]-.001:
                            found.append((start, early, late, pv, a["objective_pln"],
                                          b["objective_pln"], a["flows"][-1]["soc_end_pct"],
                                          b["flows"][-1]["soc_end_pct"],
                                          sorted(after["economic_grid_feed"]), len(stages)))
        print("GRID_FEED_REAL_SUBSET", len(found), found[:5], flush=True)
        print("GRID_FEED_SEARCH_MAX", max_extra, worst_overhead, flush=True)
        self.assertTrue(found, "No physical scenario reproduced subset savings")


if __name__ == "__main__":
    unittest.main()


class DailyCloseRecoveryTest(unittest.TestCase):
    def recover(self, rows, floors, closes, start=22., **kwargs):
        from planner_policy_service import solve_buy_policy_with_daily_recovery
        return solve_buy_policy_with_daily_recovery(
            rows, daily_close_indices=closes,
            safety_required_soc_pcts=[12.] * len(rows),
            initial_soc_pct=start, terminal_soc_pct=floors[-1],
            capacity_kwh=15., reserve_pct=12., eta_c=.975, eta_d=.975,
            degradation=.08, min_margin=.05, max_power_kw=5., slot_minutes=15,
            required_soc_pcts=floors, sale_floor_pcts=[12.] * len(rows), **kwargs)

    def test_dec31_two_buy_slots_cannot_reach_40_but_tomorrow_goal_preserved(self):
        rows = [slot(0, .94, "BUY", load=.325), slot(1, .85, "BUY", load=.31),
                slot(2, .95, "NEUTRAL", load=.32), slot(3, .50, "BUY", load=.30)]
        result = self.recover(rows, [12.,40.,12.,40.], {1,3})
        report, = result["daily_close_shortfalls"]
        self.assertAlmostEqual(report["optimistic_ceiling_pct"], 38.2)
        self.assertAlmostEqual(report["planned_soc_pct"], 38.2)
        self.assertAlmostEqual(report["shortfall_pct"], 1.8)
        self.assertEqual(result["required"][-1], 40.)
        self.assertGreaterEqual(result["optimization"]["flows"][-1]["soc_end_pct"], 40.)
        self.assertTrue(all(v >= 12. for v in result["required"]))

    def test_strict_goal_when_reachable_and_no_unnecessary_relaxation(self):
        rows = [slot(0, .94, "BUY"), slot(1, .85, "BUY")]
        result = self.recover(rows, [12.,40.], {1}, start=30.)
        self.assertEqual(result["daily_close_shortfalls"], [])
        self.assertEqual(result["required"][-1], 40.)

    def test_sell_cannot_be_promoted_and_optimistic_bound_may_require_search(self):
        rows = [slot(0, 1., "SELL", load=.45), slot(1, .93, "BUY"),
                slot(2, .85, "BUY")]
        result = self.recover(rows, [12.,12.,40.], {2})
        report, = result["daily_close_shortfalls"]
        self.assertLess(report["planned_soc_pct"], report["optimistic_ceiling_pct"])
        self.assertGreater(report["planned_soc_pct"], 32.)
        self.assertTrue(result["rows"][0]["sale_window"])
        self.assertFalse(result["rows"][0]["buy_window"])
        self.assertAlmostEqual(result["optimization"]["flows"][0]["grid_charge_kwh"], 0.)

    def test_unreachable_non_economic_target_is_never_relaxed(self):
        from planner_policy_service import EnergyInfeasible
        rows = [slot(0, 1., "SELL"), slot(1, .85, "BUY")]
        with self.assertRaises(EnergyInfeasible):
            self.recover(rows, [40.,40.], {1})

    def test_unexpected_error_not_converted_to_recovery(self):
        with patch("planner_policy_service.solve_buy_policy",
                   side_effect=ValueError("broken input")) as solver:
            with self.assertRaisesRegex(ValueError, "broken input"):
                self.recover([slot(0, .85, "BUY")], [40.], {0})
            self.assertEqual(solver.call_count, 1)

    def test_trace_selected_solver_and_shortfall_audit_remain_available(self):
        from planner_diagnostics_service import PlannerTrace
        trace = PlannerTrace("recovery-test")
        rows = [slot(0, .94, "BUY"), slot(1, .85, "BUY")]
        result = self.recover(rows, [12.,40.], {1}, trace=trace)
        evidence, = [e for e in trace.entries if e["stage"]=="DAILY_CLOSE_SOC_SHORTFALL"]
        self.assertEqual(evidence["reports"], result["daily_close_shortfalls"])
        trace.record_publication(result["optimization"], "run", len(rows), len(rows))
        self.assertEqual(trace._publication["status"], "LINKED")

    def test_neutral_is_still_tried_before_any_economic_relaxation(self):
        rows = [slot(0, .94, "NEUTRAL"), slot(1, .85, "BUY")]
        result = self.recover(rows, [12.,40.], {1}, start=30.)
        self.assertEqual(result["daily_close_shortfalls"], [])
        self.assertTrue(result["rows"][0]["buy_window"])
        self.assertEqual(result["required"][-1], 40.)
