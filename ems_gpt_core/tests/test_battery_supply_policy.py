from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from battery_supply_policy import (BatteryInventory, battery_slot_valuations,
                                   economical_grid_slots, observed_inventory)
from energy_balance_service import calculate_slot_energy_balance
from executor_service import ExecutorAdapters, build_executor
from observer_service import audit_operational_rows
from planner_policy_service import solve_buy_policy


def slot(index, price, **fields):
    return {
        "slot_start": datetime(2026, 11, 29, 12) + timedelta(minutes=15 * index),
        "price_buy_pln_kwh": price, "price_sell_pln_kwh": 0.0,
        "forecast_load_kwh": 0.6, "forecast_pv_total_kwh": 0.0,
        "buy_window": False, "sale_window": False, "market_window": "NEUTRAL",
        **fields,
    }


class BatterySupplyTests(unittest.TestCase):
    def test_actual_grid_and_pv_charge_are_valued_separately(self):
        rows = [
            dict(soc_start_pct=0, soc_end_pct=40, actual_battery_charge_kwh=4,
                 actual_buy_kwh=6, actual_load_kwh=1, price_buy_pln_kwh=1),
            dict(soc_start_pct=40, soc_end_pct=80, actual_battery_charge_kwh=4,
                 actual_pv_total_kwh=6, actual_load_kwh=1, price_sell_pln_kwh=0.2),
        ]
        inv = observed_inventory(rows, capacity_kwh=10, initial_soc_pct=80, eta_c=.8)
        self.assertEqual((inv.grid_kwh, inv.pv_kwh), (4, 4))
        self.assertAlmostEqual(inv.delivered_price(.9), (.5 * 1 + .5 * .2) / (.8 * .9))
        rows = [slot(0, .8), slot(1, .9)]
        candidates = economical_grid_slots(rows, [{}, {}], inv, eta_c=.8, eta_d=.9,
                                           capacity_kwh=10, max_grid_kwh=3)
        self.assertEqual(set(candidates), {0})

    def test_planner_uses_grid_when_cheaper_without_buy_or_discharge(self):
        slots = [slot(0, .8), slot(1, 1.4)]
        plan = solve_buy_policy(slots, initial_soc_pct=80, capacity_kwh=10, reserve_pct=10,
                               eta_c=.8, eta_d=.9, degradation=0, min_margin=.05,
                               max_power_kw=5, slot_minutes=15, terminal_soc_pct=10,
                               required_soc_pcts=[10, 10], sale_floor_pcts=[100, 100],
                               initial_inventory=BatteryInventory(grid_kwh=4, grid_cost_pln=5,
                                                                 pv_kwh=4, pv_cost_pln=1))
        direct, battery = plan["optimization"]["flows"]
        self.assertEqual(plan["rows"][0]["market_window"], "NEUTRAL")
        self.assertEqual(direct["grid_charge_kwh"], 0)
        self.assertEqual(direct["battery_discharge_internal_kwh"], 0)
        self.assertAlmostEqual(direct["grid_load_kwh"], .6)
        self.assertGreater(battery["battery_to_load_kwh"], 0)
        self.assertEqual(set(plan["economic_grid_feed"]), {0})

    def test_grid_feed_preserves_required_close_without_opening_extra_buy(self):
        plan = solve_buy_policy(
            [slot(0, .8)], initial_soc_pct=80, capacity_kwh=10, reserve_pct=10,
            eta_c=.8, eta_d=.9, degradation=0, min_margin=.05, max_power_kw=5,
            slot_minutes=15, terminal_soc_pct=80, required_soc_pcts=[80],
            sale_floor_pcts=[100], initial_inventory=BatteryInventory(grid_kwh=8, grid_cost_pln=10),
        )
        self.assertEqual(set(plan["economic_grid_feed"]), {0})
        self.assertEqual(plan["promoted_indices"], set())

    def test_executor_blocks_discharge_then_restores_active_program(self):
        plan = dict(grid_policy_planned="GRID_FEED", plan_stage="PUBLISHED",
                    plan_run_id="current", planned_buy_kwh=0, planned_sell_kwh=0)
        soc_entity = "number.inverter_program_1_soc"
        states = {"switch.inverter_battery_grid_charging": "off",
                  "select.inverter_work_mode": "Zero Export To Load",
                  "select.inverter_program_1_charging": "Disabled", soc_entity: 10}
        calls = []

        class Cursor:
            def __enter__(self): return self
            def __exit__(self, *_): return False
            def execute(self, sql, params=()): self.sql = sql
            def fetchall(self): return []
            def fetchone(self):
                return plan if "SELECT soc_end_plan_pct,soc_charge_target_pct,soc_target_pct" in self.sql else None

        class Connection:
            def __enter__(self): return self
            def __exit__(self, *_): return False
            def cursor(self): return Cursor()

        def call(domain, service, data):
            calls.append((domain, service, data))
            if (domain, service) == ("number", "set_value"):
                states[data["entity_id"]] = data["value"]
            return []

        with TemporaryDirectory() as directory:
            service = build_executor(ExecutorAdapters(
                options={"executor_enabled": True, "executor_dry_run": False,
                         "executor_activation_ack": "EMS_CONNECTOR_ACCEPTED",
                         **{f"deye_program_{i}_soc_pct": 10 for i in range(1, 7)}},
                operational_settings={}, runtime_settings_path=Path(directory) / "settings.json",
                lock=RLock(), state={}, record_event=lambda *args: None,
                local_now=datetime.now, db=Connection, slot_start=datetime.now,
                tou_program_snapshot=lambda: [{"program": 1}],
                active_tou_program=lambda moment, programs: programs[0],
                ha_state=lambda entity: {"state": states.get(entity)},
                number=lambda state: state.get("state"), ha_service_response=call,
            ))
            service.dispatch_ready_commands()
            self.assertEqual(states[soc_entity], 100)
            plan["grid_policy_planned"] = "NEUTRAL"
            service.dispatch_ready_commands()
            self.assertEqual(states[soc_entity], 10)
        self.assertEqual(calls, [
            ("number", "set_value", {"entity_id": soc_entity, "value": 100}),
            ("number", "set_value", {"entity_id": soc_entity, "value": 10}),
        ])

    def test_pv_only_and_missing_prices_do_not_invent_expensive_energy(self):
        rows = [slot(0, .1)]
        for inv in (BatteryInventory(pv_kwh=5), BatteryInventory(unknown_kwh=5)):
            self.assertEqual(economical_grid_slots(rows, [{}], inv, eta_c=.9, eta_d=.95,
                                                   capacity_kwh=10, max_grid_kwh=3), {})

    def test_forecast_pv_charge_changes_break_even_for_following_slot(self):
        rows = [slot(0, .9, forecast_pv_total_kwh=5, price_sell_pln_kwh=.05),
                slot(1, .9)]
        existing = BatteryInventory(grid_kwh=4, grid_cost_pln=5)
        opportunities = economical_grid_slots(rows, [{"pv_to_bat_kwh": 5}, {}], existing,
                                               eta_c=.8, eta_d=.9, capacity_kwh=10, max_grid_kwh=3)
        self.assertEqual(opportunities, {})
        without_pv = economical_grid_slots(rows, [{}, {}], existing,
                                           eta_c=.8, eta_d=.9, capacity_kwh=10, max_grid_kwh=3)
        self.assertEqual(set(without_pv), {1})

    def test_valuation_is_available_even_when_pv_covers_the_load(self):
        rows = [slot(0, .9, forecast_pv_total_kwh=5, price_sell_pln_kwh=.05),
                slot(1, 1.4)]
        inventory = BatteryInventory(grid_kwh=4, grid_cost_pln=5)
        valuations = list(battery_slot_valuations(
            rows, [{"pv_to_bat_kwh": 5}, {}], inventory,
            eta_c=.8, eta_d=.9, capacity_kwh=10))
        self.assertAlmostEqual(valuations[0]["battery_ac_pln_kwh"], 5 / (4 * .9))
        self.assertAlmostEqual(valuations[1]["battery_ac_pln_kwh"], 5.25 / (8 * .9))
        self.assertEqual(inventory.pv_kwh, 0)
        empty = list(battery_slot_valuations(rows, [{}, {}], BatteryInventory(),
                                            eta_c=.8, eta_d=.9, capacity_kwh=10))
        self.assertIsNone(empty[0]["battery_ac_pln_kwh"])

    def test_observer_still_reports_excess_import_in_grid_feed_slot(self):
        row = {"market_window": "NEUTRAL", "grid_policy_planned": "GRID_FEED",
               "actual_pv_total_kwh": .2, "actual_load_kwh": .9, "actual_buy_kwh": .7}
        self.assertNotIn("import_outside_buy_window",
                         {x["metric"] for x in audit_operational_rows([], [], options={}, incident_rows=[row])[0]})
        row["actual_buy_kwh"] = 1.1
        self.assertIn("import_outside_buy_window",
                      {x["metric"] for x in audit_operational_rows([], [], options={}, incident_rows=[row])[0]})
        accounting = calculate_slot_energy_balance(slot(0, .8, grid_policy_planned="GRID_FEED"), .8, .9)
        self.assertEqual(accounting["unplanned_grid_load_kwh"], 0)
        self.assertEqual(accounting["economic_grid_feed_kwh"], .6)


if __name__ == "__main__":
    unittest.main()
