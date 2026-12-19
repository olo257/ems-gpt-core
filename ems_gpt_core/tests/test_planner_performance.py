"""Regression fixtures from the original full-scan optimizer (0.40.93)."""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from planner_dispatch_service import optimize_energy_horizon
from planner_diagnostics_service import PlannerTrace

def slot(buy=False, sale=False, pv=0, load=0, feed=False):
    return dict(buy_window=buy,sale_window=sale,forecast_pv_total_kwh=pv,
        forecast_load_kwh=load,price_buy_pln_kwh=.5,
        price_sell_pln_kwh=2 if sale else .2,economic_grid_feed=feed)

class PlannerPerformanceContracts(unittest.TestCase):
    def test_pv_buy_sell_grid_feed_path_matches_full_scan(self):
        rows=[slot(buy=True,pv=.3,load=.05),slot(load=.3),
              slot(sale=True,load=.2),slot(feed=True,load=.3),slot(pv=.7,load=.1)]
        result=optimize_energy_horizon(rows,initial_soc_pct=40,capacity_kwh=15,
            reserve_pct=15,eta_c=.9,eta_d=.95,degradation=.08,min_margin=.03,
            max_power_kw=5,slot_minutes=15,sale_floor_pct=[15]*5,
            terminal_soc_pct=35,soc_step_pct=.1,required_soc_pcts=[15]*5,
            grid_charge_caps=[100]*5,full_volume_soc_caps=[100]*5,
            minimum_grid_charge_kwh=.02,economic_target_selection=True,
            preserve_buy_alternatives=True,forbid_reserve_grid_load=True,
            target_due_indices=set(),hard_target_indices=set())
        self.assertAlmostEqual(result['objective_pln'],-1.586285)
        self.assertEqual([round(f['soc_end_pct'],1) for f in result['flows']],
                         [41.5,39.4,31.4,31.4,35.0])
        self.assertAlmostEqual(result['flows'][2]['battery_sell_kwh'],.94)
        self.assertAlmostEqual(result['flows'][3]['grid_load_kwh'],.3)
        self.assertEqual(result['flows'][3]['battery_discharge_internal_kwh'],0)
        self.assertAlmostEqual(result['flows'][4]['pv_to_bat_kwh'],.6)

    def test_optimizer_duration_recorded_on_success_and_failure(self):
        trace=PlannerTrace('perf')
        trace.optimizer(lambda: {'flows':[], 'objective_pln':0},'SUCCESS')
        def reject():
            raise RuntimeError('test')
        with self.assertRaises(RuntimeError):
            trace.optimizer(reject,'FAILURE')
        self.assertEqual([x['status'] for x in trace.entries],['OK','REJECTED'])
        for entry in trace.entries:
            self.assertGreaterEqual(entry['optimizer_duration_ms'],0)

if __name__ == '__main__':
    unittest.main()
