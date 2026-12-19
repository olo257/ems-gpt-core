"""Synthetic full-day winter optimizer replay, not live HA measurements."""
import pathlib
import sys
import time
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from planner_dispatch_service import optimize_energy_horizon
from replan_policy_service import replan_reasons


class BuyExecutionBenchmark(unittest.TestCase):
    def test_winter_recovery_cost_and_soc(self):
        end = datetime(2026, 12, 19, 3)
        step = timedelta(minutes=15)
        # HP runs the entire day (0.25 kWh/slot); native load adds 0.10.
        # 15 kWh / 5 kW, no battery sales. Prices include purchase margin.
        rows = [dict(slot_start=end+i*step, slot_end=end+(i+1)*step,
                     buy_window=(i in range(8, 16) or i in range(80, 96)),
                     sale_window=False, forecast_load_kwh=.35,
                     forecast_heat_pump_load_kwh=.25,
                     forecast_pv_total_kwh=.3 if 32 <= i < 48 else 0.,
                     price_buy_pln_kwh=.65 if i in range(8, 16) or i in range(80, 96) else 1.6,
                     price_sell_pln_kwh=.25) for i in range(96)]

        def optimize(horizon, soc):
            return optimize_energy_horizon(
                horizon, soc, 15., 15., .9, .95, .08, .05, 5., 15,
                [15.]*len(horizon), 40., soc_step_pct=1., battery_sales_enabled=False, grid_charge_caps=[40.]*len(horizon))["flows"]

        baseline = optimize(rows, 40.)

        def replay(horizon, flows, initial):
            energy = initial*15/100
            minimum = energy
            cost = 0.
            for row, flow in zip(horizon, flows):
                new_energy = energy + (flow["soc_end_pct"]-flow["soc_start_pct"])*15/100
                # A reserve-protected inverter buys remaining HP/native load
                # when the original discharge setpoint can no longer be met.
                reserve_import = max(0., 2.25-new_energy)*.95
                cost += ((flow["grid_charge_kwh"]+flow["grid_load_kwh"]+reserve_import)
                         *row["price_buy_pln_kwh"]-flow["pv_export_kwh"]*row["price_sell_pln_kwh"])
                energy = max(2.25, min(15., new_energy))
                minimum = min(minimum, energy)
            return cost, energy/15*100, minimum/15*100

        for delay in (15, 30, 60):
            with self.subTest(delay=delay):
                slot = end+timedelta(minutes=delay)
                before = [dict(slot_start=end-step, buy_window=True, sale_window=False,
                               plan_published=1, planned_battery_charge_kwh=1.,
                               actual_battery_charge_kwh=.4, soc_end_plan_pct=40., soc_end_pct=36.)]
                history = before + [dict(row, plan_published=1) for row in rows]
                report = replan_reasons(slot+timedelta(minutes=2), slot, end-step, history,
                                        None, [], [], {"battery_capacity_kwh":15.})
                self.assertIn("BUY_EXECUTION_SHORTFALL", report["reasons"])
                cut = delay//15+1  # planner cannot rewrite the active slot
                prefix = replay(rows[:cut], baseline[:cut], 36.)
                old = replay(rows, baseline, 36.)
                started = time.monotonic()
                recovery = optimize(rows[cut:], prefix[1])
                elapsed = time.monotonic()-started
                suffix = replay(rows[cut:], recovery, prefix[1])
                new = (prefix[0]+suffix[0], suffix[1], min(prefix[2], suffix[2]))
                self.assertGreaterEqual(new[1]+1e-7, 40.)
                self.assertGreaterEqual(new[2]+1e-7, 15.)
                self.assertTrue(all(f["grid_charge_kwh"] <= 1.25+1e-7 for f in recovery))
                self.assertTrue(all(f["grid_charge_kwh"] <= 1e-7 or r["buy_window"]
                                    for r, f in zip(rows[cut:], recovery)))
                print(f"BUY_REPLAY delay={delay} old_cost={old[0]:.4f} new_cost={new[0]:.4f} "
                      f"old_final_soc={old[1]:.2f} new_final_soc={new[1]:.2f} "
                      f"old_min_soc={old[2]:.2f} new_min_soc={new[2]:.2f} optimizer_s={elapsed:.3f}")


if __name__ == "__main__":
    unittest.main()
