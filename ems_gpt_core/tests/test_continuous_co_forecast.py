"""Continuous CO uses causal, measured quarters without requiring closed sessions."""
import json
import math
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from component_forecast import (MODEL_VERSION, CONTINUOUS_CO_MODEL,
                                build_component_forecast, continuous_co_context,
                                continuous_co_for_plan)
from hp_profile_service import heating_profile
from materialization_service import MaterializationAdapters, build_materializations
from planner_hp_service import prepare_heat_pump_plan

ORIGIN = datetime(2026, 12, 31, 6)
SLOT = timedelta(minutes=15)


def measured(when, value=.12, **changes):
    row = dict(slot_start=when, actual_recorded_at=when+SLOT,
               actual_mode="OBSERVED", execution_reason="CORE_TELEMETRY_15_SAMPLES",
               plan_published=1, heat_pump_window=1,
               actual_heating_consumed_kwh=value)
    row.update(changes)
    return row


def history():
    return [measured(ORIGIN-i*SLOT, .06 if i <= 24 else .14)
            for i in range(96, 0, -1)]


class ContinuousCOTest(unittest.TestCase):
    def test_no_closed_cycles_required_and_uses_actual_zeros(self):
        rows = history()
        rows[-1]["actual_heating_consumed_kwh"] = 0
        context = continuous_co_context(rows, ORIGIN)
        self.assertEqual(context["status"], "READY")
        self.assertEqual(context["samples_24h"], 96)
        self.assertEqual(context["zero_samples_24h"], 1)
        self.assertAlmostEqual(context["mean_6h_kwh"], 23*.06/24)
        self.assertAlmostEqual(context["mean_24h_kwh"], (23*.06+72*.14)/96)

    def test_production_text_flags_and_delayed_commit(self):
        rows = history()
        for row in rows:
            row["heat_pump_window"] = "1"
            row["actual_recorded_at"] += timedelta(seconds=15)
        rows[-2]["actual_heating_consumed_kwh"] = 0
        # The newest closed slot may not be available at the issuance cut.
        report = continuous_co_context(rows, ORIGIN)
        self.assertEqual(report["status"], "READY")
        self.assertEqual(report["samples_6h"], 23)
        self.assertEqual(report["samples_24h"], 95)
        self.assertEqual(report["zero_samples_24h"], 1)
        self.assertAlmostEqual(report["mean_6h_kwh"], 22*.06/23)

    def test_noncanonical_text_flags_never_qualify(self):
        for field in ("heat_pump_window", "plan_published"):
            for value in ("0", "", None, "01", "off", "unknown", "2"):
                with self.subTest(field=field,value=value):
                    rows = history()
                    rows[-2][field] = value
                    report = continuous_co_context(rows, ORIGIN)
                    self.assertEqual(report["samples_24h"], 95)
        rows = history()
        for row in rows:
            row["heat_pump_window"] = row["plan_published"] = "1"
        self.assertEqual(continuous_co_context(rows, ORIGIN)["status"], "READY")

    def test_recency_decays_in_elapsed_time_across_midnight(self):
        context = continuous_co_context(history(), ORIGIN)
        times = [ORIGIN+timedelta(hours=h) for h in (0, 6, 12, 18, 30, 47.75)]
        forecast = continuous_co_for_plan(times, context, ORIGIN)
        self.assertAlmostEqual(forecast[times[0]], .06)
        self.assertAlmostEqual(forecast[times[1]], .09)
        for t in times[2:]:
            self.assertAlmostEqual(forecast[t], .12)

    def test_future_late_and_unclosed_rows_never_enter_context(self):
        rows = history()
        rows[-1]["actual_recorded_at"] = ORIGIN+SLOT
        rows[-2]["actual_recorded_at"] = rows[-2]["slot_start"]
        rows.append(measured(ORIGIN, 99))
        report = continuous_co_context(rows, ORIGIN)
        self.assertEqual(report["samples_6h"], 22)
        self.assertEqual(report["samples_24h"], 94)
        self.assertEqual(report["reason"], "STALE_CONTEXT")

    def test_invalid_co_rows_are_not_zero(self):
        for field, value in (("actual_heating_consumed_kwh",None),
                             ("actual_heating_consumed_kwh",float("nan")),
                             ("actual_heating_consumed_kwh",-1),
                             ("heat_pump_window",0),("plan_published",0),
                             ("actual_mode","MISSING_OUTAGE"),("execution_reason","LEGACY"),
                             ("actual_recorded_at",None)):
            with self.subTest(field=field,value=value):
                rows = history()
                rows[-2][field] = value
                report=continuous_co_context(rows,ORIGIN)
                self.assertEqual(report["samples_24h"],95)
                self.assertEqual(report["zero_samples_24h"],0)
                self.assertAlmostEqual(report["mean_6h_kwh"],.06)

    def test_short_or_long_coverage_below_gate_requires_fallback(self):
        for rows in (history()[:-3],history()[10:]):
            context=continuous_co_context(rows,ORIGIN)
            self.assertEqual(context["reason"],"INSUFFICIENT_COVERAGE")
            self.assertEqual(continuous_co_for_plan([ORIGIN],context,ORIGIN),{})

    def test_all_zero_context_preserves_existing_fallback(self):
        report=continuous_co_context([measured(r["slot_start"],0) for r in history()],ORIGIN)
        self.assertEqual(report["reason"],"NO_HEAT_EVIDENCE")
        self.assertEqual(continuous_co_for_plan([ORIGIN],report,ORIGIN),{})

    def test_duplicate_rows_cannot_inflate_coverage(self):
        rows=history()
        self.assertEqual(continuous_co_context(rows+[rows[-1]],ORIGIN)["reason"],"DUPLICATE_SLOT")

    def test_current_batch_and_valid_numeric_evidence_required(self):
        report=continuous_co_context(history(),ORIGIN)
        self.assertEqual(continuous_co_for_plan([ORIGIN+SLOT],report,ORIGIN+SLOT),{})
        for delta in ({"model":"legacy"},{"mean_24h_kwh":math.inf},
                      {"mean_6h_kwh":-1},{"samples_6h":21},{"samples_24h":100}):
            self.assertEqual(continuous_co_for_plan([ORIGIN],{**report,**delta},ORIGIN),{})

    def test_only_full_day_heat_profile_activates(self):
        self.assertTrue(heating_profile({"hp_heating_season":"winter"}).is_continuous_heating)
        for options in ({"hp_heating_season":"winter","hp_winter_hours":23.75},
                        {"hp_heating_season":"summer"},
                        {"hp_heating_season":"summer","hp_summer_mode":"Cool+DHW",
                         "hp_summer_hours":24,"hp_summer_windows":"00:00-24:00"}):
            self.assertFalse(heating_profile(options).is_continuous_heating)

    def test_same_batch_no_false_cycle_warning_and_no_base_energy_change(self):
        with_data=build_component_forecast(history(),[ORIGIN],now=ORIGIN,continuous_heat=True)
        old=build_component_forecast(history(),[ORIGIN],now=ORIGIN)
        self.assertIsNone(with_data["heat_profile"])
        self.assertIn("INSUFFICIENT_COMPLETE_HEAT_CYCLES",old["reasons"])
        self.assertNotIn("INSUFFICIENT_COMPLETE_HEAT_CYCLES",with_data["reasons"])
        self.assertEqual(with_data["heat_forecast_source"],CONTINUOUS_CO_MODEL)
        self.assertEqual(with_data["slots"],old["slots"])
        self.assertEqual(with_data["dhw_profile"],old["dhw_profile"])

    def test_missing_continuous_context_diagnosed(self):
        result=build_component_forecast([], [ORIGIN], now=ORIGIN, continuous_heat=True)
        self.assertEqual(result["heat_forecast_source"],"CONTINUOUS_CO_FALLBACK")
        self.assertIn("CONTINUOUS_CO_INSUFFICIENT_COVERAGE",result["reasons"])

    def test_materialization_persists_qualified_current_context(self):
        cursor=MagicMock()
        cursor.fetchall.side_effect=[[{"slot_start":ORIGIN,"forecast_load_kwh":.8}],
                                      [dict(r, heat_pump_window="1") for r in history()]]
        # A same-slot batch generated with the intermittent profile must
        # not suppress the first continuous CO forecast after a mode change.
        cursor.fetchone.return_value={"generated_at":ORIGIN,"last_slot":ORIGIN,
            "model_version":MODEL_VERSION,"slot_count":1,"unresolved":0,"continuous_heat_slots":0}
        conn=MagicMock();conn.cursor.return_value.__enter__.return_value=cursor
        db=MagicMock();db.__enter__.return_value=conn
        service=build_materializations(MaterializationAdapters(
            options={"hp_heating_season":"winter"},app_version="test",db=lambda:db,
            local_now=lambda:ORIGIN,slot_start=lambda:ORIGIN,record_event=lambda *a:None))
        service.learn_missing_load()
        insert=next(call for call in cursor.execute.call_args_list
                    if "INSERT INTO ems_gpt_core_consumption_forecasts" in call.args[0])
        self.assertEqual(insert.args[1][2],MODEL_VERSION)
        evidence=json.loads(insert.args[1][9])
        self.assertEqual(evidence["continuous_heat"]["status"],"READY")
        self.assertEqual(evidence["continuous_heat"]["samples_24h"],96)

    def _plan(self, model, context, *, offset=0, issued=ORIGIN, invalidate=None):
        cutoff = ORIGIN+offset*SLOT
        rows=[{"slot_start":cutoff+i*SLOT,"forecast_heat_pump_load_kwh":.9}
              for i in range(192)]
        events=[]
        cur=MagicMock()
        batch=[{"slot_start":r["slot_start"],"batch_id":"test",
            "model_version":model,"heat_profile_json":"null","generated_at":issued,
            "evidence_json":json.dumps({"continuous_heat":context})} for r in rows]
        if invalidate:
            batch[1].update(invalidate)
        # DHW history, historical active CO, component batch, previous observed CO.
        cur.fetchall.side_effect=[[],[],batch,[]]
        result=prepare_heat_pump_plan(cur,rows,rows,ORIGIN+timedelta(minutes=10),cutoff,
            {"hp_heating_season":"winter"},"test",lambda *a:events.append(a),
            committed_hp_windows={r["slot_start"] for r in rows},forecast_origin=ORIGIN)
        return result,events

    def test_energy_planner_next_quarter_still_consumes_current_batch(self):
        report=continuous_co_context(history(),ORIGIN)
        result,events=self._plan(MODEL_VERSION,report,offset=1)
        self.assertEqual(result["heat_forecast_model"],CONTINUOUS_CO_MODEL)
        self.assertNotIn(ORIGIN,result["component_heat"])
        self.assertAlmostEqual(result["component_heat"][ORIGIN+SLOT],.06+(.12-.06)/48)
        self.assertAlmostEqual(result["component_heat"][ORIGIN+timedelta(hours=12)],.12)
        self.assertIsNone(events[-1][2]["heat_fallback"])

    def test_energy_planner_rejects_stale_future_or_mixed_batch(self):
        report=continuous_co_context(history(),ORIGIN)
        for kwargs in ({"issued":ORIGIN-SLOT},{"issued":ORIGIN+SLOT},
                       {"invalidate":{"batch_id":"other"}},
                       {"invalidate":{"generated_at":ORIGIN-SLOT}},
                       {"invalidate":{"model_version":"legacy"}}):
            with self.subTest(kwargs=kwargs):
                result,events=self._plan(MODEL_VERSION,report,offset=1,**kwargs)
                self.assertEqual(result["heat_forecast_model"],"CONTINUOUS_CO_LEGACY_FALLBACK")
                self.assertEqual(events[-1][2]["heat_fallback"],"CONTINUOUS_CO_CONTEXT_UNAVAILABLE")

    def test_planner_consumes_versioned_context_and_preserves_committed_windows(self):
        result,events=self._plan(MODEL_VERSION,continuous_co_context(history(),ORIGIN))
        self.assertEqual(result["hp_selected_indices"],set(range(192)))
        self.assertEqual(result["heat_forecast_model"],CONTINUOUS_CO_MODEL)
        self.assertAlmostEqual(result["component_heat"][ORIGIN],.06)
        self.assertAlmostEqual(result["component_heat"][ORIGIN+timedelta(hours=24)],.12)
        self.assertEqual(events[-1][2]["heat_forecast_model"],CONTINUOUS_CO_MODEL)

    def test_stale_batch_falls_back_to_legacy_not_zero(self):
        report=continuous_co_context(history(),ORIGIN)
        for version,context in (("legacy",report),(MODEL_VERSION,{**report,"origin":"stale"}),
                                (MODEL_VERSION,{**report,"status":"FALLBACK"})):
            result,events=self._plan(version,context)
            self.assertEqual(result["heat_forecast_model"],"CONTINUOUS_CO_LEGACY_FALLBACK")
            self.assertEqual(result["component_heat"][ORIGIN],.375)
            self.assertEqual(events[-1][2]["heat_fallback"],"CONTINUOUS_CO_CONTEXT_UNAVAILABLE")


if __name__ == "__main__":
    unittest.main()
