import pathlib
import sys
import unittest
from datetime import datetime, timedelta
from unittest.mock import MagicMock
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from component_forecast import (split_slot, complete_cycles, build_component_forecast,
                                heating_profile_for_plan, mean_profile)
from materialization_service import build_materializations, MaterializationAdapters

SLOT = timedelta(minutes=15)
NOW = datetime(2026, 10, 16, 6, 15)


def raw(when, house=.2, dhw=0, heat=0, **changes):
    row = dict(slot_start=when, actual_load_kwh=house+dhw+heat,
               actual_heating_consumed_kwh=heat,actual_dhw_consumed_kwh=dhw,
               actual_cooling_consumed_kwh=0,actual_ev_kwh=0,pv_cwu_on=0,
               actual_mode='AUTO',execution_reason='CORE_TELEMETRY_15_SAMPLES',
               sample_count=15,component_samples=15,dhw_samples=15,coverage_pct=100)
    row.update(changes)
    return row


def history():
    rows=[]
    for days_ago in range(7,0,-1):
        day=(NOW-timedelta(days=days_ago)).replace(hour=0,minute=0)
        for i in range(96):
            minute=i*15
            dhw=0
            for start in (360,510,660,810,960,1110):
                if start <= minute < start+30:
                    dhw=(.4,.2)[(minute-start)//15]
            heat=(.5,.3,.2,.1)[(i-28)%4] if 28 <= i < 40 else 0
            rows.append(raw(day+SLOT*i,dhw=dhw,heat=heat))
    return rows


class ComponentTests(unittest.TestCase):
    def test_energy_conservation_and_flexible_exclusion(self):
        row=raw(NOW,actual_load_kwh=2,actual_ev_kwh=.3,pv_cwu_on=0,
                actual_dhw_consumed_kwh=.5,actual_heating_consumed_kwh=.2)
        result=split_slot(row)
        self.assertAlmostEqual(result['house_kwh'],1.0)
        self.assertAlmostEqual(sum(result[k] for k in ('house_kwh','heat_kwh','dhw_kwh')),2-.3)
        self.assertIsNone(split_slot(raw(NOW,actual_load_kwh=2,pv_cwu_on=1)))

    def test_measured_cooling_is_subtracted_from_the_household_base(self):
        row = raw(NOW, actual_load_kwh=1.75, actual_cooling_consumed_kwh=.5,
                  actual_dhw_consumed_kwh=.25)
        result = split_slot(row)
        self.assertEqual(result["cooling_kwh"], .5)
        self.assertEqual(result["house_kwh"], 1.0)

    def test_missing_quality_and_unmetered_flexible_load_do_not_become_zero(self):
        for changes in ({'pv_cwu_on':1},{'actual_dhw_consumed_kwh':None},
                        {'sample_count':3},{'coverage_pct':20},
                        {'actual_mode':'MISSING_OUTAGE'},
                        {'actual_load_kwh':float('nan')}, {'execution_reason':'LEGACY'},
                        {'actual_heating_consumed_kwh':100}):
            with self.subTest(changes=changes):
                self.assertIsNone(split_slot(raw(NOW,**changes)))
        self.assertEqual(split_slot(raw(NOW,actual_ev_kwh=None))['house_kwh'],.2)
        self.assertEqual(split_slot(raw(NOW,pv_cwu_on=None))['house_kwh'],.2)

    def test_circulation_losses_stay_in_dhw_without_an_extra_energy_margin(self):
        result=split_slot(raw(NOW))
        self.assertEqual(result['house_kwh'],.2)
        self.assertNotIn('circulation_kwh',result)
        model=build_component_forecast(history(),[NOW],now=NOW)
        self.assertEqual(model['circulation_effect'],'IN_MEASURED_DHW_CYCLES')

    def test_gap_fragments_and_unclosed_cycles_are_excluded(self):
        def part(i,kwh): return {'slot_start':NOW+SLOT*i,'dhw_kwh':kwh}
        rows=[part(0,.5),part(1,0),part(2,.4),part(4,.3),part(5,0),part(6,.2)]
        self.assertEqual(complete_cycles(rows,'dhw_kwh'),[])
        self.assertEqual(complete_cycles([part(0,0),part(1,.4),part(2,.2),part(3,0)],'dhw_kwh')[0]['profile'],[.4,.2])

    def test_variable_duration_profiles_preserve_mean_whole_cycle_energy(self):
        profile=mean_profile([{'profile':[.4,.2]},{'profile':[.6,.4,.2]}])
        self.assertAlmostEqual(sum(profile),.9)

    def test_full_dhw_cycle_is_forecast_during_heating_and_recent_execution_learns(self):
        start=NOW.replace(hour=6,minute=0)
        horizon=[start+SLOT*i for i in range(8)]
        result=build_component_forecast(history(),horizon,now=start)
        self.assertAlmostEqual(sum(row['dhw_kwh'] for row in result['slots'].values()),.6)
        self.assertEqual(result['slots'][start]['house_kwh'],.2)
        self.assertEqual(result['dhw_interval_slots'],10)
        self.assertIsNotNone(result['heat_profile'])
        raised=history()
        for row in raised: row['actual_load_kwh']+=.1
        changed=build_component_forecast(raised,horizon,now=start)
        self.assertEqual(changed['slots'][start]['house_kwh'],.3)

    def test_replan_forecasts_only_remaining_dhw_cycle(self):
        rows=history()+[raw(NOW-SLOT,dhw=.4)]
        result=build_component_forecast(rows,[NOW,NOW+SLOT],now=NOW)
        self.assertEqual(result['slots'][NOW]['dhw_kwh'],.2)
        self.assertEqual(result['slots'][NOW+SLOT]['dhw_kwh'],0)

    def test_missing_history_preserves_input(self):
        result=build_component_forecast([], [NOW],now=NOW)
        self.assertIsNone(result['slots'][NOW]['house_kwh'])
        self.assertIn('INSUFFICIENT_COMPLETE_DHW_CYCLES',result['reasons'])

    def test_dhw_uses_its_own_samples_when_flexible_load_telemetry_is_incomplete(self):
        start = NOW.replace(hour=6, minute=0)
        rows = history()
        for row in rows:
            row.update(actual_ev_kwh=None, actual_cooling_consumed_kwh=None,
                       component_samples=0, pv_cwu_on=None)
        for row in rows[::2]:
            row["pv_cwu_on"] = 1
        horizon = [start, start + SLOT]

        result = build_component_forecast(rows, horizon, now=start)

        self.assertEqual(result['dhw_profile_source'], 'RECENT_COMPLETE_CYCLES')
        self.assertEqual([result['slots'][when]['dhw_kwh'] for when in horizon], [.4, .2])
        self.assertTrue(all(result['slots'][when]['house_kwh'] is None for when in horizon))

        for row in rows:
            if row['actual_dhw_consumed_kwh'] > 0:
                row['dhw_samples'] = 0
        result = build_component_forecast(rows, horizon, now=start)
        self.assertEqual(result['dhw_profile_source'],
                         'LOW_SAMPLE_RECENT_DHW_SLOT_ENVELOPE')
        self.assertEqual([result['slots'][when]['dhw_kwh'] for when in horizon], [.4, .2])

        for row in rows:
            if row['actual_dhw_consumed_kwh'] > 0:
                row['sample_count'] = 9
                row['coverage_pct'] = 60
                row['execution_reason'] = 'CORE_TELEMETRY_9_SAMPLES'
        result = build_component_forecast(rows, horizon, now=start)
        self.assertIsNone(result['slots'][start]['dhw_kwh'])

    def test_materialization_saves_dhw_without_overwriting_preserved_total(self):
        start = NOW.replace(hour=6, minute=0)
        rows = history()
        for row in rows:
            row.update(pv_cwu_on=1)
        cur = MagicMock()
        cur.fetchall.side_effect = [[{'slot_start': start, 'forecast_load_kwh': .9}], rows]
        cur.fetchone.return_value = None
        context = MagicMock()
        context.__enter__.return_value.cursor.return_value.__enter__.return_value = cur
        service = build_materializations(MaterializationAdapters(
            options={}, app_version='test', db=lambda: context,
            local_now=lambda: start, slot_start=lambda: start, record_event=lambda *a: None))

        service.learn_missing_load()

        params = next(call.args[1] for call in cur.execute.call_args_list
                      if 'INSERT INTO ems_gpt_core_consumption_forecasts' in call.args[0])
        self.assertEqual((params[4], params[5], params[8]),
                         (None, .4, 'PRESERVED_EXISTING_FORECAST'))
        self.assertFalse(any('SET forecast_load_kwh=%s' in call.args[0]
                             for call in cur.execute.call_args_list))

    def test_single_historical_dhw_cycle_fills_two_sparse_forecast_gaps(self):
        first = NOW.replace(hour=14, minute=15)
        second = NOW.replace(hour=16, minute=0)
        day = (NOW - timedelta(days=8)).replace(hour=0, minute=0)
        rows = [raw(day.replace(hour=5, minute=45)), raw(day.replace(hour=6), dhw=.4),
                raw(day.replace(hour=6, minute=15), dhw=.2),
                raw(day.replace(hour=6, minute=30)),
                raw(day.replace(hour=14), house=.3),
                raw(day.replace(hour=14, minute=30), house=.5),
                raw(day.replace(hour=16, minute=15), house=.6)]
        future = [{'slot_start': first, 'forecast_load_kwh': None},
                  {'slot_start': first + SLOT, 'forecast_load_kwh': .9},
                  {'slot_start': second, 'forecast_load_kwh': None}]
        cur = MagicMock()
        cur.fetchall.side_effect = [future, rows]
        cur.fetchone.side_effect = [None, {}, {}]
        context = MagicMock()
        context.__enter__.return_value.cursor.return_value.__enter__.return_value = cur
        service = build_materializations(MaterializationAdapters(
            options={}, app_version='test', db=lambda: context,
            local_now=lambda: NOW, slot_start=lambda: NOW, record_event=lambda *a: None))

        service.learn_missing_load()

        writes = [call.args[1] for call in cur.execute.call_args_list
                  if 'SET forecast_load_kwh=%s' in call.args[0]]
        self.assertEqual(writes, [(.5, first), (1.0, second)])
        batches = [call.args[1] for call in cur.execute.call_args_list
                   if 'INSERT INTO ems_gpt_core_consumption_forecasts' in call.args[0]]
        self.assertEqual([row[8] for row in batches],
                         ['READY', 'PRESERVED_EXISTING_FORECAST', 'READY'])
        self.assertIn('LOW_SAMPLE_SINGLE_COMPLETE_CYCLE', batches[0][9])
        self.assertIn('HISTORICAL_LOW_SAMPLE_NEAREST_QUARTER', batches[0][9])

    def test_dhw_profile_combines_complete_cycles_from_both_history_ranges(self):
        recent = (NOW - timedelta(days=1)).replace(hour=5, minute=45)
        older = recent - timedelta(days=7)
        rows = [raw(start + offset * SLOT, dhw=dhw)
                for start, energy in ((recent, .4), (older, .8))
                for offset, dhw in enumerate((0, energy, 0))]
        model = build_component_forecast(rows, [NOW], now=NOW)
        self.assertEqual(model['dhw_profile_source'], 'MIXED_COMPLETE_CYCLES')
        self.assertAlmostEqual(model['dhw_profile'][0], .6)

    def test_wide_fallback_uses_measured_house_load_to_fill_missing_slot(self):
        target = NOW.replace(hour=16, minute=0)
        day = (NOW - timedelta(days=8)).replace(hour=0, minute=0)
        rows = [raw(day.replace(hour=5, minute=45)), raw(day.replace(hour=6), dhw=.181467),
                raw(day.replace(hour=6, minute=15)),
                raw(day.replace(hour=13, minute=45), house=.8),
                raw(day.replace(hour=14), house=.390217),
                raw(day.replace(hour=16), house=.9,
                    actual_cooling_consumed_kwh=None)]
        future = [{'slot_start': target - SLOT, 'forecast_load_kwh': .91},
                  {'slot_start': target, 'forecast_load_kwh': None},
                  {'slot_start': target + SLOT, 'forecast_load_kwh': None}]
        cur = MagicMock()
        cur.fetchall.side_effect = [future, rows]
        cur.fetchone.side_effect = [None, {}, {}]
        context = MagicMock()
        context.__enter__.return_value.cursor.return_value.__enter__.return_value = cur
        service = build_materializations(MaterializationAdapters(
            options={}, app_version='test', db=lambda: context,
            local_now=lambda: NOW, slot_start=lambda: NOW, record_event=lambda *a: None))

        service.learn_missing_load()

        writes = [call.args[1] for call in cur.execute.call_args_list
                  if 'SET forecast_load_kwh=%s' in call.args[0]]
        self.assertEqual(writes, [(.571684, target)])
        batches = [call.args[1] for call in cur.execute.call_args_list
                   if 'INSERT INTO ems_gpt_core_consumption_forecasts' in call.args[0]]
        self.assertEqual([row[8] for row in batches],
                         ['PRESERVED_EXISTING_FORECAST', 'READY', 'BLOCKED_NO_NEARBY_FALLBACK'])
        self.assertIn('LOW_SAMPLE_WIDE_NEAREST_QUARTER', batches[1][9])
        self.assertIn('"house_wide_fallback_distance_minutes": 120', batches[1][9])

    def test_two_exact_quarter_samples_use_nearest_qualified_quarter(self):
        rows=history()
        exact=[row for row in rows if row['slot_start'].hour==NOW.hour
               and row['slot_start'].minute==NOW.minute]
        for row in exact[:5]:
            row['sample_count']=0
        estimate=build_component_forecast(rows,[NOW],now=NOW)['slots'][NOW]
        self.assertEqual(estimate['sample_count'],2)
        self.assertEqual(estimate['house_source'],'NEAREST_QUALIFIED_QUARTER')
        self.assertAlmostEqual(estimate['house_kwh'],.2)
        self.assertIsNotNone(estimate['dhw_kwh'])

    def test_heating_pause_does_not_repeat_startup(self):
        future=[NOW,NOW+SLOT*4,NOW+SLOT*20]
        result=heating_profile_for_plan(future,[.5,.3,.1],
                [{'slot_start':NOW-SLOT,'heat_kwh':.5}])
        self.assertEqual([result[when] for when in future],[.3,.1,.5])

    def test_long_heating_uses_steady_load_after_a_short_learned_curve(self):
        future = [NOW + SLOT * i for i in range(4)]
        steady = dict.fromkeys(future, .26)
        forecast = heating_profile_for_plan(future, [.4, .009], steady_kwh=steady)
        self.assertEqual(list(forecast.values()), [.4, .26, .26, .26])

    def test_short_heat_break_is_one_training_session(self):
        rows=[{'slot_start':NOW+SLOT*i,'heat_kwh':value}
              for i,value in enumerate([0,.5,.3,0,0,.2,.1]+[0]*13)]
        cycles=complete_cycles(rows,'heat_kwh',max_idle_slots=12)
        self.assertEqual(len(cycles),1)
        self.assertEqual(cycles[0]['profile'],[.5,.3,.2,.1])

    def test_component_energy_raises_bridge_without_pv_flexible_loads(self):
        from planner_service import replenishment_soc_requirements
        start=NOW.replace(hour=6,minute=0)
        times=[start+SLOT*i for i in range(8)]
        model=build_component_forecast(history(),times,now=start)
        def bridge(include_dhw):
            rows=[dict(forecast_load_kwh=0,forecast_heat_pump_load_kwh=0,
                       forecast_pv_total_kwh=0,buy_window=False,sale_window=False)]
            rows += [dict(forecast_load_kwh=model['slots'][when]['house_kwh']+
                          (model['slots'][when]['dhw_kwh'] if include_dhw else 0),
                          forecast_heat_pump_load_kwh=0,forecast_pv_total_kwh=0,
                          buy_window=False,sale_window=False) for when in times]
            return replenishment_soc_requirements(rows,15,15,2,.9,.95,5,15,0)[0]
        self.assertAlmostEqual(bridge(True)-bridge(False),.6/.95/15*100)
        # A meter for PV-only flexible loads changes neither learned house nor SOC.
        metered=history()
        for row in metered:
            row.update(actual_load_kwh=row['actual_load_kwh']+1.4,
                       actual_ev_kwh=.8,pv_cwu_on=1,pv_cwu_kwh=.6)
        other=build_component_forecast(metered,times,now=start)
        for when in times:
            self.assertEqual(model['slots'][when]['dhw_kwh'],
                             other['slots'][when]['dhw_kwh'])
            self.assertIsNone(other['slots'][when]['house_kwh'])

    def test_new_rce_horizon_in_same_slot_is_not_skipped(self):
        cur=MagicMock()
        future=[{'slot_start':NOW+SLOT,'forecast_load_kwh':1}]
        cur.fetchall.side_effect=[future,[]]
        cur.fetchone.return_value={'generated_at':NOW,'last_slot':NOW,'slot_count':1}
        conn=MagicMock();conn.cursor.return_value.__enter__.return_value=cur
        context=MagicMock();context.__enter__.return_value=conn
        service=build_materializations(MaterializationAdapters(options={},app_version='test',
                db=lambda:context,local_now=lambda:NOW,slot_start=lambda:NOW,
                record_event=lambda *a:None))
        service.learn_missing_load()
        self.assertTrue(any('INSERT INTO ems_gpt_core_consumption_forecasts' in call.args[0]
                            for call in cur.execute.call_args_list))

    def test_materialization_writes_same_batch_and_preserves_missing_rows(self):
        valid_time=NOW.replace(minute=30)
        missing_time=valid_time+SLOT
        samples=history()
        for row in samples:
            if row['slot_start'].hour==missing_time.hour and row['slot_start'].minute==missing_time.minute:
                row['sample_count']=0
        # 06:30 stays valid; 06:45 uses the nearest qualified quarter.
        future=[{'slot_start':valid_time,'forecast_load_kwh':9},
                {'slot_start':missing_time,'forecast_load_kwh':8}]
        cur=MagicMock();cur.fetchall.side_effect=[future,samples];cur.fetchone.return_value=None
        conn=MagicMock();conn.cursor.return_value.__enter__.return_value=cur
        context=MagicMock();context.__enter__.return_value=conn
        service=build_materializations(MaterializationAdapters(options={},app_version='test',
                db=lambda:context,local_now=lambda:NOW,slot_start=lambda:NOW,
                record_event=lambda *a:None))
        service.learn_missing_load()
        writes=[call.args[1] for call in cur.execute.call_args_list
                if 'SET forecast_load_kwh=' in call.args[0]]
        self.assertEqual([write[1] for write in writes],[valid_time,missing_time])
        self.assertEqual([write[0] for write in writes],[.2,.2])
        batches=[call.args[1][1] for call in cur.execute.call_args_list
                 if 'INSERT INTO ems_gpt_core_consumption_forecasts' in call.args[0]]
        self.assertEqual(len(batches),2)
        self.assertEqual(batches[0],batches[1])

    def test_incomplete_batch_retries_and_restores_last_published_same_slot(self):
        future=[{'slot_start':NOW,'forecast_load_kwh':None}]
        cur=MagicMock()
        cur.fetchall.side_effect=[future,[]]
        cur.fetchone.side_effect=[
            {'generated_at':NOW,'last_slot':NOW,'slot_count':1,'unresolved':1},
            {'forecast_load_kwh':.73},
        ]
        cur.rowcount=1
        conn=MagicMock();conn.cursor.return_value.__enter__.return_value=cur
        context=MagicMock();context.__enter__.return_value=conn
        events=[]
        service=build_materializations(MaterializationAdapters(options={},app_version='test',
                db=lambda:context,local_now=lambda:NOW,slot_start=lambda:NOW,
                record_event=lambda *args:events.append(args)))

        service.learn_missing_load()

        fallback_query=next(call for call in cur.execute.call_args_list
                            if 'JOIN ems_gpt_plan_runs' in call.args[0])
        self.assertEqual(fallback_query.args[1],(NOW,))
        restore=next(call for call in cur.execute.call_args_list
                     if 'SET forecast_load_kwh=%s' in call.args[0])
        self.assertEqual(restore.args[1],(.73,NOW))
        batch=next(call for call in cur.execute.call_args_list
                   if 'INSERT INTO ems_gpt_core_consumption_forecasts' in call.args[0])
        self.assertEqual(batch.args[1][8],'PRESERVED_LAST_PUBLISHED_PLAN')
        self.assertIn('PUBLISHED_PLAN_SAME_SLOT',batch.args[1][9])
        retry_query=next(call.args[0] for call in cur.execute.call_args_list
                         if 'unresolved' in call.args[0])
        self.assertIn("'PRESERVED_INCOMPLETE_HISTORY'",retry_query)
        self.assertIn("'BLOCKED_NO_ACCEPTED_FALLBACK'",retry_query)

    def test_missing_history_without_published_fallback_stays_blocked(self):
        future=[{'slot_start':NOW,'forecast_load_kwh':None}]
        cur=MagicMock()
        cur.fetchall.side_effect=[future,[]]
        cur.fetchone.side_effect=[None,{}]
        cur.rowcount=0
        conn=MagicMock();conn.cursor.return_value.__enter__.return_value=cur
        context=MagicMock();context.__enter__.return_value=conn
        service=build_materializations(MaterializationAdapters(options={},app_version='test',
                db=lambda:context,local_now=lambda:NOW,slot_start=lambda:NOW,
                record_event=lambda *args:None))

        service.learn_missing_load()

        batch=next(call for call in cur.execute.call_args_list
                   if 'INSERT INTO ems_gpt_core_consumption_forecasts' in call.args[0])
        self.assertEqual(batch.args[1][8],'BLOCKED_NO_NEARBY_FALLBACK')
        self.assertFalse(any('SET forecast_load_kwh=%s' in call.args[0]
                             for call in cur.execute.call_args_list))


if __name__=='__main__': unittest.main()
