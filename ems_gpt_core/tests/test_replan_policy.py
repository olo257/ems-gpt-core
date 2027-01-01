"""Boundary scheduling, persistent events, telemetry timing and minute dispatch."""
import pathlib
import sys
import unittest
from datetime import datetime, timedelta
from unittest.mock import Mock, patch
from dataclasses import fields

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from replan_policy_service import (replan_reasons, inspect_replan_inputs,
                                   refresh_buy_observations, refresh_hp_observations)
from scheduler_service import should_run_slot_replan, run_scheduler, SchedulerAdapters


class ReplanPolicyTests(unittest.TestCase):
    start = datetime(2026, 10, 20, 4, 30)
    published = datetime(2026, 10, 19, 14)

    def row(self, offset=0, kind='NEUTRAL', **kwargs):
        return dict(slot_start=self.start+timedelta(minutes=offset),
                    buy_window=kind=='BUY', sale_window=kind=='SELL', plan_published=1,
                    soc_start_plan_pct=50., soc_end_plan_pct=50., **kwargs)

    def check(self, rows=None, sample=None, changes=None, heating=None, **kwargs):
        return replan_reasons(self.start+timedelta(minutes=2), self.start, self.published,
                              rows if rows is not None else [self.row(), self.row(15)],
                              sample, changes or [], heating or [], {}, **kwargs)

    def test_neutral_slots_do_not_replan(self):
        result = self.check()
        self.assertEqual(result['reasons'], [])
        self.assertFalse(should_run_slot_replan(self.start+timedelta(minutes=2),
                                               self.start, self.published, True, result['reasons']))

    def test_observed_hp_shortfall_prompts_replan_without_base_forecast_change(self):
        previous = self.row(-15, actual_mode="OBSERVED", heat_pump_window=1,
                            forecast_heat_pump_load_kwh=.009, actual_heating_consumed_kwh=.26)
        result = self.check([previous, self.row(), self.row(15)])
        self.assertEqual(result["reasons"], ["HP_LOAD_FORECAST_SHORTFALL"])
        self.assertEqual(result["completed_hp_slot"], {"planned_kwh": .009, "actual_kwh": .26})
        previous["actual_mode"] = "MISSING_OUTAGE"
        self.assertEqual(self.check([previous, self.row(), self.row(15)])["reasons"], [])

    def hp_history(self, errors, forecast=.25):
        return [self.row(-15*(len(errors)-i), actual_mode="OBSERVED",
                         heat_pump_window=1, forecast_heat_pump_load_kwh=forecast,
                         actual_heating_consumed_kwh=forecast+error,
                         actual_cooling_consumed_kwh=0.)
                for i, error in enumerate(errors)]

    def test_cumulative_hp_shortfalls(self):
        for errors, wanted in (
                ([.10]*4, {60}), ([.10]*8, {60,120}),
                ([.07]*8, {120}), ([.05]*8, set()),
                ([.12,-.12]*4, set())):
            with self.subTest(errors=errors):
                report = self.check(self.hp_history(errors)+[self.row(),self.row(15)])
                self.assertNotIn("HP_LOAD_FORECAST_SHORTFALL", report["reasons"])
                self.assertEqual({m for m in (60,120) if
                    f"HP_LOAD_FORECAST_SHORTFALL_{m}M" in report["reasons"]}, wanted)

    def test_cumulative_hp_requires_complete_contiguous_valid_observations(self):
        for key, value in (("actual_mode","MISSING_OUTAGE"),
                           ("actual_heating_consumed_kwh",None),
                           ("actual_cooling_consumed_kwh",float("nan")),
                           ("forecast_heat_pump_load_kwh",-1),
                           ("heat_pump_window",0), ("plan_published",0)):
            rows = self.hp_history([.1]*8)
            rows[-2][key] = value
            report = self.check(rows+[self.row(),self.row(15)])
            self.assertFalse(any(x.endswith(("60M","120M")) for x in report["reasons"]))
        rows = self.hp_history([.1]*8)
        del rows[-2]
        self.assertFalse(any(x.endswith(("60M","120M")) for x in
            self.check(rows+[self.row(),self.row(15)])["reasons"]))

    def test_hp_refresh_distinguishes_delayed_missing_partial_and_measured_zero(self):
        class Cursor:
            def __init__(self, samples):
                self.samples = samples
                self.args = None
            def execute(self, query, args):
                self.args = args
            def fetchall(self):
                return self.samples

        rows = self.hp_history([.10]*4)+[self.row(),self.row(15)]
        hp_rows = rows[:4]
        for row in hp_rows:
            row["actual_mode"] = "MISSING_OUTAGE"
        # A first pass closes the outage before the delayed samples arrive.
        refresh_hp_observations(Mock(fetchall=Mock(return_value=[])), rows,
                                self.start, timedelta(minutes=15))
        self.assertIsNone(hp_rows[-1]["actual_heating_consumed_kwh"])
        self.assertFalse(any(x.endswith(("60M", "120M")) for x in
                             self.check(rows)["reasons"]))
        # These raw records arrive after the slots were first closed. Refresh
        # must reconstruct the same complete HP history, as BUY #267 does.
        late = []
        for row in hp_rows:
            for minute in range(15):
                late.append({"slot_start": row["slot_start"],
                             "captured_at": row["slot_start"]+timedelta(minutes=minute),
                             "hp_heat_consumption_w": 1400.,
                             "hp_cool_consumption_w": 0.})
        cur = Cursor(late)
        refresh_hp_observations(cur, rows, self.start, timedelta(minutes=15))
        self.assertEqual(len(cur.args), 2)
        self.assertTrue(all(r["actual_mode"] == "OBSERVED" for r in hp_rows))
        report = self.check(rows)
        self.assertIn("HP_LOAD_FORECAST_SHORTFALL_60M", report["reasons"])

        # Eleven samples are partial (<80%); they remain unknown and break the
        # cumulative interval instead of being interpreted as a zero-heat slot.
        partial = [s for s in late if s["slot_start"] != hp_rows[-1]["slot_start"]
                   or s["captured_at"] < hp_rows[-1]["slot_start"]+timedelta(minutes=11)]
        cur = Cursor(partial)
        refresh_hp_observations(cur, rows, self.start, timedelta(minutes=15))
        self.assertIsNone(hp_rows[-1]["actual_heating_consumed_kwh"])
        report = self.check(rows)
        self.assertFalse(any(x.endswith(("60M", "120M")) for x in report["reasons"]))

        # Full coverage with measured zeros is valid data and remains exactly
        # zero, rather than becoming missing or creating a false shortfall.
        zeros = [{**s, "hp_heat_consumption_w": 0., "hp_cool_consumption_w": 0.}
                 for s in late]
        cur = Cursor(zeros)
        refresh_hp_observations(cur, rows, self.start, timedelta(minutes=15))
        self.assertEqual(hp_rows[-1]["actual_heating_consumed_kwh"], 0.)
        self.assertEqual(hp_rows[-1]["actual_cooling_consumed_kwh"], 0.)
        report = self.check(rows)
        self.assertFalse(any(x.endswith(("60M", "120M")) for x in report["reasons"]))

    def test_cumulative_hp_does_not_reuse_prepublication_history(self):
        rows = self.hp_history([.1]*8)+[self.row(),self.row(15)]
        report = replan_reasons(self.start+timedelta(minutes=2), self.start,
                                self.start-timedelta(minutes=46), rows, None, [], [], {})
        self.assertFalse(any(x.endswith(("60M","120M")) for x in report["reasons"]))

    def test_cumulative_hp_preserves_soc_and_market_events(self):
        rows = self.hp_history([.1]*4)+[self.row(),self.row(15,"BUY")]
        sample = dict(captured_at=self.start,soc_pct=14.)
        report = self.check(rows,sample)
        self.assertTrue({"HP_LOAD_FORECAST_SHORTFALL_60M","SOC_DEVIATION",
                         "SOC_RESERVE_AT_RISK","BEFORE_BUY"}.issubset(report["reasons"]))

    def test_cumulative_hp_and_completed_buy_shortfall_are_both_preserved(self):
        rows = self.hp_history([.10] * 4)
        for row in rows:
            row.update(buy_window=True, sale_window=False,
                       planned_battery_charge_kwh=1.0,
                       actual_battery_charge_kwh=.5,
                       soc_end_pct=50., soc_required_pct=15.)
        rows.extend([self.row(), self.row(15)])

        report = self.check(rows)

        self.assertIn("HP_LOAD_FORECAST_SHORTFALL_60M", report["reasons"])
        self.assertIn("BUY_EXECUTION_SHORTFALL", report["reasons"])
        self.assertEqual(report["buy_completion"]["status"], "SHORTFALL")
        self.assertEqual(report["buy_completion"]["slots"], 4)

    def test_buy_and_sell_start_are_prepared_in_preceding_slot(self):
        for kind in ('BUY', 'SELL'):
            result = self.check([self.row(), self.row(15, kind)])
            self.assertEqual(result['reasons'], ['BEFORE_'+kind])
            self.assertTrue(should_run_slot_replan(self.start+timedelta(minutes=2),
                                                  self.start, self.published, True, result['reasons']))

    def test_contiguous_buy_or_sell_is_not_replanned(self):
        for kind in ('BUY', 'SELL'):
            self.assertEqual(self.check([self.row(0,kind), self.row(15,kind)])['reasons'], [])

    def test_direct_buy_to_sell_transition_prepares_sell(self):
        self.assertIn('BEFORE_SELL', self.check([self.row(0,'BUY'), self.row(15,'SELL')])['reasons'])

    def test_boundary_only_in_settling_interval(self):
        for minute in (0, 1, 7, 14):
            report = replan_reasons(self.start+timedelta(minutes=minute), self.start,
                                    self.published, [self.row(),self.row(15,'BUY')], None, [], [], {})
            self.assertEqual(report['reasons'], [])

    def test_no_repeated_publication_in_same_slot(self):
        now = self.start+timedelta(minutes=3)
        self.assertFalse(should_run_slot_replan(now,self.start,self.start+timedelta(minutes=2),
                                               True,['BEFORE_BUY','SOC_DEVIATION']))

    def test_persistent_event_cooldown_and_boundary_exception(self):
        now = self.start+timedelta(minutes=2)
        recent = self.start-timedelta(minutes=1)
        self.assertFalse(should_run_slot_replan(now,self.start,recent,True,['SOC_DEVIATION']))
        self.assertTrue(should_run_slot_replan(now,self.start,recent,True,['BEFORE_BUY']))
        self.assertTrue(should_run_slot_replan(now,self.start,recent-timedelta(minutes=15),True,['SOC_DEVIATION']))

    def test_rce_is_required_and_emergency_is_allowed_at_midnight(self):
        now = self.start.replace(hour=0, minute=2)
        slot = now.replace(minute=0)
        self.assertFalse(should_run_slot_replan(now,slot,None,False,['NO_PUBLISHED_PLAN']))
        self.assertTrue(should_run_slot_replan(now,slot,self.published,True,['SOC_RESERVE_AT_RISK']))

    def test_live_soc_compares_at_sample_time_not_plan_end(self):
        row = self.row(); row.update(soc_start_plan_pct=20.,soc_end_plan_pct=32.)
        sample = dict(captured_at=self.start+timedelta(minutes=1),soc_pct=20.8)
        self.assertEqual(self.check([row,self.row(15)],sample)['reasons'], [])
        sample['soc_pct']=14.
        result=self.check([row,self.row(15)],sample)
        self.assertIn('SOC_DEVIATION',result['reasons'])
        self.assertIn('SOC_RESERVE_AT_RISK',result['reasons'])

    def test_stale_missing_or_nan_soc_cannot_trigger_a_false_soc_event(self):
        for sample in (None,dict(captured_at=self.start-timedelta(minutes=5),soc_pct=5.),
                       dict(captured_at=self.start,soc_pct=float('nan'))):
            self.assertEqual(self.check(sample=sample)['reasons'], [])

    def test_projected_discharge_to_reserve_is_detected(self):
        result=self.check(sample=dict(captured_at=self.start,soc_pct=16.,battery_discharge_power_w=2000.))
        self.assertIn('SOC_RESERVE_AT_RISK',result['reasons'])

    def test_forecast_changes_require_absolute_and_relative_thresholds(self):
        for base,changed,wanted in ((1.,2.1,True),(10.,11.1,False),(1.,1.9,False)):
            result=self.check(changes=[dict(current_load=changed,planned_load=base,
                                             current_pv=1.,planned_pv=1.)])
            self.assertEqual('LOAD_FORECAST_CHANGED' in result['reasons'],wanted)

    def test_shifted_pv_is_detected_even_if_total_is_unchanged(self):
        result=self.check(changes=[dict(planned_pv=2.,current_pv=0.),
                                   dict(planned_pv=0.,current_pv=2.)])
        self.assertIn('PV_FORECAST_CHANGED',result['reasons'])

    def test_hp_third_reading_triggers_without_waiting_for_buy(self):
        self.assertIn('HP_HEATING_QUALIFIED',self.check(heating=[dict(
            qualifying_now=3,qualifying_at_publication=2)])['reasons'])
        self.assertNotIn('HP_HEATING_QUALIFIED',self.check(heating=[dict(
            qualifying_now=4,qualifying_at_publication=3)])['reasons'])

    def test_buy_end_checks_battery_execution_and_soc_and_replans_only_shortfall(self):
        previous=self.row(-15,'BUY',planned_battery_charge_kwh=1.2,actual_battery_charge_kwh=.6,
                           soc_end_pct=46.)
        report=self.check([previous,self.row(),self.row(15)])
        self.assertEqual(report['buy_completion']['status'],'SHORTFALL')
        self.assertIn('BUY_EXECUTION_SHORTFALL',report['reasons'])
        previous.update(actual_battery_charge_kwh=1.2,soc_end_pct=50.)
        report=self.check([previous,self.row(),self.row(15)])
        self.assertEqual(report['buy_completion']['status'],'ON_PLAN')
        self.assertEqual(report['reasons'],[])

    def test_buy_end_reports_energy_gap_even_when_lower_plan_was_executed(self):
        previous=self.row(-15,'BUY',planned_battery_charge_kwh=1.2,actual_battery_charge_kwh=1.2,
                          soc_end_pct=50.,soc_required_pct=55.)
        report=self.check([previous,self.row(),self.row(15)])
        self.assertEqual(report['buy_completion']['coverage_shortfall_kwh'],.75)
        self.assertIn('BUY_EXECUTION_SHORTFALL',report['reasons'])

    def test_buy_end_unknown_execution_is_not_zero_and_buy_continuation_not_end(self):
        previous=self.row(-15,'BUY',planned_battery_charge_kwh=1.2)
        report=self.check([previous,self.row(),self.row(15)])
        self.assertEqual(report['buy_completion']['status'],'WAITING_TELEMETRY')
        self.assertNotIn('BUY_EXECUTION_SHORTFALL',report['reasons'])
        self.assertIsNone(self.check([previous,self.row(0,'BUY'),self.row(15,'BUY')])['buy_completion'])

    def late_buy_rows(self, delay):
        rows = [self.row(offset, "BUY" if -60 <= offset < 0 else "NEUTRAL")
                for offset in range(-75, delay+30, 15)]
        for row in rows:
            if row["buy_window"]:
                row.update(planned_battery_charge_kwh=1.0, actual_battery_charge_kwh=0.,
                           soc_end_pct=50., actual_mode="MISSING_OUTAGE")
        return rows

    def buy_samples(self, *, failed=False, missing_power=False, missing_soc=False):
        readings = []
        for minute in range(-60, 0):
            slot = self.start + timedelta(minutes=(minute//15)*15)
            readings.append(dict(slot_start=slot, captured_at=self.start+timedelta(minutes=minute),
                                 battery_charge_power_w=None if missing_power else (
                                     0. if failed and minute < -15 else 4000.),
                                 soc_pct=None if missing_soc else 50.))
        return readings

    def delayed_report(self, delay, samples, accounted=None, recovered=False):
        rows = self.late_buy_rows(delay)
        slot = self.start + timedelta(minutes=delay)
        cursor = Mock()
        cursor.fetchall.return_value = samples
        refresh_buy_observations(cursor, rows, slot, timedelta(minutes=15))
        return replan_reasons(slot+timedelta(minutes=2), slot, self.published, rows, None,
                              [], [], {"battery_capacity_kwh":15., "battery_max_power_kw":5.},
                              recovered=recovered, buy_accounted_through=accounted)

    def test_late_telemetry_at_15_30_60_minutes_and_restart(self):
        for delay in (15, 30, 60):
            with self.subTest(delay=delay):
                for waiting in range(0, delay, 15):
                    result = self.delayed_report(waiting, [])
                    self.assertEqual(result["buy_completion"]["status"], "WAITING_TELEMETRY")
                    self.assertNotIn("BUY_EXECUTION_SHORTFALL", result["reasons"])
                # New rows and cursor each invocation model an independent process.
                result = self.delayed_report(delay, self.buy_samples(failed=True), recovered=True)
                self.assertEqual(result["buy_completion"]["status"], "SHORTFALL")
                self.assertEqual(result["buy_completion"]["slots"], 4)
                self.assertAlmostEqual(result["buy_completion"]["missing_charge_kwh"], 3.)
                self.assertIn("BUY_EXECUTION_SHORTFALL", result["reasons"])
                self.assertIn("TELEMETRY_RECOVERED", result["reasons"])
                self.assertEqual(self.delayed_report(delay, self.buy_samples())["reasons"], [])

    def test_late_completion_after_replan_is_diagnostic_only(self):
        result = self.delayed_report(60, self.buy_samples(failed=True),
                                     accounted=self.start+timedelta(minutes=15))
        self.assertEqual(result["buy_completion"]["status"], "REPLANNED")
        self.assertNotIn("BUY_EXECUTION_SHORTFALL", result["reasons"])
        # A plan started before the end does not account for that BUY.
        result = self.delayed_report(60, self.buy_samples(failed=True),
                                     accounted=self.start-timedelta(minutes=15))
        self.assertIn("BUY_EXECUTION_SHORTFALL", result["reasons"])

    def test_missing_and_sparse_raw_power_is_not_zero(self):
        for samples in (self.buy_samples(missing_power=True), self.buy_samples()[::15]):
            result = self.delayed_report(30, samples)
            self.assertEqual(result["buy_completion"]["status"], "WAITING_TELEMETRY")
            self.assertIsNone(result["buy_completion"]["actual_charge_kwh"])
            self.assertNotIn("BUY_EXECUTION_SHORTFALL", result["reasons"])

    def test_late_buy_window_does_not_repeat_indefinitely(self):
        result = self.delayed_report(135, self.buy_samples(failed=True))
        self.assertIsNone(result["buy_completion"])
        self.assertNotIn("BUY_EXECUTION_SHORTFALL", result["reasons"])

    def test_long_buy_failure_missed_by_last_quarter_only(self):
        result = self.delayed_report(0, self.buy_samples(failed=True))
        self.assertEqual(result["buy_completion"]["planned_charge_kwh"], 4.)
        self.assertEqual(result["buy_completion"]["actual_charge_kwh"], 1.)
        self.assertEqual(result["buy_completion"]["soc_shortfall_pct"], 0.)
        self.assertIn("BUY_EXECUTION_SHORTFALL", result["reasons"])

    def test_missing_plan_recovery_and_failure_triggers(self):
        following=self.row(15);following['plan_published']=0
        self.assertIn('MISSING_FUTURE_PLAN',self.check([self.row(),following])['reasons'])
        self.assertIn('TELEMETRY_RECOVERED',self.check(recovered=True)['reasons'])
        self.assertIn('PLANNER_RETRY',self.check(planner_failed=True)['reasons'])

    def test_db_adapter_uses_durable_same_slot_plan_and_published_heating_baseline(self):
        class Cursor:
            queries=[]
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def execute(inner,sql,params):inner.queries.append((sql,params));inner.sql=sql
            def fetchall(inner):
                if 'BETWEEN %s AND %s ORDER BY' in inner.sql:return [self.row(),self.row(15,'BUY')]
                return []
            def fetchone(inner):return None
        cursor=Cursor()
        conn=Mock();conn.__enter__=Mock(return_value=conn);conn.__exit__=Mock(return_value=False)
        conn.cursor=Mock(return_value=cursor)
        report=inspect_replan_inputs(lambda:conn,self.start+timedelta(minutes=2),self.start,self.published,{})
        self.assertEqual(report['reasons'],['BEFORE_BUY'])
        self.assertIn('s.run_id=p.plan_run_id',cursor.queries[2][0])
        self.assertEqual(cursor.queries[3][1][0], self.published)
        self.assertEqual(cursor.queries[3][1][1:3],
                         (self.start.replace(hour=19, minute=0) - timedelta(days=1),
                          self.start.replace(hour=6, minute=0)))
        self.assertIn('COALESCE(actual_temperature_recorded_at,actual_recorded_at)<=%s',cursor.queries[3][0])


class SchedulerMinuteDispatchTests(unittest.TestCase):
    def run_cycles(self, reasons):
        publication={'at':datetime(2026,10,20,14)}
        class Lock:
            def __enter__(self):return self
            def __exit__(self,*args):pass
        class Cursor:
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def execute(self,sql,*args):self.sql=sql
            def fetchone(self):
                if 'last_run' in self.sql:return {'last_run':publication['at']}
                return {'created_at':datetime(2026,10,20,14),'payload_json':'{}'}
        class Connection:
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def cursor(self):return Cursor()
        args={f.name:Mock(return_value={}) for f in fields(SchedulerAdapters)}
        args.update(options={},state={'modules':{}},lock=Lock(),db=lambda:Connection(),
                    local_now=lambda:datetime(2026,10,20,15,32),
                    slot_start=lambda _:datetime(2026,10,20,15,30),
                    capture_telemetry=Mock(return_value=True),telemetry_health=None,
                    publish_current_prices=Mock(return_value={'status':'OK'}))
        args['run_serialized']=lambda _,fn,*values:fn(*values)
        def publish(*_args):
            publication['at']=datetime(2026,10,20,15,32)
            return {'run_id':'new-plan'}
        args['run_planner'].side_effect=publish
        args['run_ppd'].return_value={'status':'COMPLETED'}
        monitor=dict(reasons=reasons,buy_completion=None)
        with patch('scheduler_service.inspect_replan_inputs',return_value=monitor),patch(
                'scheduler_service.time.sleep',side_effect=[None,StopIteration]):
            with self.assertRaises(StopIteration):run_scheduler(SchedulerAdapters(**args))
        return args

    def test_idle_monitor_does_not_stop_minute_executor(self):
        args=self.run_cycles([])
        self.assertEqual(args['dispatch_ready_commands'].call_count,2)
        self.assertEqual(args['stage_executor_commands'].call_count,2)
        args['run_planner'].assert_not_called()
        args['run_ppd'].assert_not_called()

    def test_boundary_calls_serialized_planner_then_ppd_and_still_dispatches(self):
        args=self.run_cycles(['BEFORE_BUY'])
        self.assertEqual(args['run_planner'].call_count,1)
        args['run_planner'].assert_called_with('event_replan')
        args['run_ppd'].assert_called_with('new-plan','event_replan')
        self.assertEqual(args['dispatch_ready_commands'].call_count,2)


if __name__=='__main__':unittest.main()


class ActiveBuyProgressTests(unittest.TestCase):
    start = datetime(2026, 12, 31, 22, 45)

    def check(self, minute=8, power=0, measured=18., stale=False, kind="BUY", **extra):
        now = self.start + timedelta(minutes=minute)
        active = dict(slot_start=self.start, buy_window=kind=="BUY",
                      sale_window=kind=="SELL", plan_published=1,
                      planned_battery_charge_kwh=1.215,
                      soc_start_plan_pct=18., soc_end_plan_pct=26.1)
        active.update(extra)
        sample = dict(captured_at=now-timedelta(minutes=3 if stale else 0),
                      soc_pct=measured, battery_charge_power_w=power,
                      battery_discharge_power_w=0.)
        return replan_reasons(now, self.start, self.start-timedelta(minutes=20),
                              [active], sample, [], [], {})

    def test_detects_actual_delayed_start_before_slot_closes(self):
        result = self.check()
        self.assertIn("ACTIVE_BUY_CHARGE_SHORTFALL",result["reasons"])
        self.assertEqual(result["active_buy_progress"]["status"],"SHORTFALL")
        self.assertGreater(result["active_buy_progress"]["projected_shortfall_kwh"],1.)
        self.assertTrue(should_run_slot_replan(self.start+timedelta(minutes=8),self.start,
                                               self.start-timedelta(minutes=20),True,result["reasons"]))

    def test_healthy_power_target_and_startup_do_not_trigger(self):
        for result in (self.check(power=4900, measured=22.3),
                       self.check(measured=26.1), self.check(minute=2),
                       self.check(kind="SELL"), self.check(planned_battery_charge_kwh=0.)):
            self.assertNotIn("ACTIVE_BUY_CHARGE_SHORTFALL",result["reasons"])

    def test_missing_stale_power_is_not_zero(self):
        for result in (self.check(stale=True), self.check(power=None),
                       self.check(power=float("nan"))):
            self.assertEqual(result["active_buy_progress"]["status"],"WAITING_TELEMETRY")
            self.assertNotIn("ACTIVE_BUY_CHARGE_SHORTFALL",result["reasons"])
