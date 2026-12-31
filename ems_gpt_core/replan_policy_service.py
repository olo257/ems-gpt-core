"""Cheap event checks; full optimization runs only at market boundaries or faults."""
from __future__ import annotations

from hp_profile_service import DHW_MODE, SEASON_KEY, heating_profile, hp_schedule_details, temperature_counts

import math
from datetime import datetime, timedelta
from typing import Callable

from planner_validation_service import strict_database_bool


def market_kind(row: dict | None) -> str:
    row = row or {}
    if strict_database_bool(row.get("sale_window", False), "sale_window"):
        return "SELL"
    if strict_database_bool(row.get("buy_window", False), "buy_window"):
        return "BUY"
    return "NEUTRAL"



BUY_RECHECK_MINUTES = 120
BUY_HISTORY_HOURS = 26


def valid_number(value, minimum=0., maximum=math.inf):
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and minimum <= number <= maximum else None


def closed_buy_windows(rows, start, step):
    """Newest first; only contiguous published BUY slots with a known end."""
    by_time = {row["slot_start"]: row for row in rows}
    oldest_end = start - timedelta(minutes=BUY_RECHECK_MINUTES)
    for end in sorted(by_time, reverse=True):
        if not oldest_end <= end <= start or market_kind(by_time[end]) == "BUY":
            continue
        cursor, window = end-step, []
        while cursor in by_time:
            row = by_time[cursor]
            if market_kind(row) != "BUY" or not row.get("plan_published"):
                break
            window.append(row)
            cursor -= step
        if window:
            yield end, list(reversed(window))


def completed_buy_checks(rows, start, step, options, buy_accounted_through):
    """Measure the whole window; a later published plan already uses fresh SOC."""
    checks = []
    capacity = float(options.get("battery_capacity_kwh", 15.))
    for end, window in closed_buy_windows(rows, start, step):
        charges = [valid_number(row.get("planned_battery_charge_kwh")) for row in window]
        actuals = [valid_number(row.get("actual_battery_charge_kwh")) for row in window]
        planned = sum(charges) if all(v is not None for v in charges) else None
        actual = sum(actuals) if all(v is not None for v in actuals) else None
        missing = max(0., planned-actual) if planned is not None and actual is not None else None
        target = valid_number(window[-1].get("soc_end_plan_pct"), maximum=100.)
        end_soc = valid_number(window[-1].get("soc_end_pct"), maximum=100.)
        required = valid_number(window[-1].get("soc_required_pct"), maximum=100.)
        gap = max(0., target-end_soc) if target is not None and end_soc is not None else None
        coverage_gap = max(0., required-end_soc)*capacity/100 if required is not None and end_soc is not None else None
        shortfall = ((missing is not None and missing >= .25) or (gap is not None and gap >= 2.)
                     or (coverage_gap is not None and coverage_gap >= .25))
        status = "SHORTFALL" if shortfall else (
            "WAITING_TELEMETRY" if missing is None or gap is None else "ON_PLAN")
        # A successful publication after the window already optimizes from the
        # actual SOC. Keep the historical diagnostic, but don't buy again for
        # that same loss. PPD failure has its own independent retry trigger.
        if shortfall and buy_accounted_through is not None and buy_accounted_through >= end:
            status = "REPLANNED"
        checks.append({"window_start": window[0]["slot_start"].isoformat(), "window_end": end.isoformat(),
                       "slots": len(window), "planned_charge_kwh": planned,
                       "actual_charge_kwh": actual, "missing_charge_kwh": missing,
                       "soc_shortfall_pct": gap, "required_soc_pct": required,
                       "actual_end_soc_pct": end_soc, "coverage_shortfall_kwh": coverage_gap,
                       "status": status})
    return checks


def refresh_buy_observations(cur, rows, start, step):
    """Re-read raw historical samples, including slots already closed as outages.

    A missing power measurement is not a measured zero. Require 80% of
    minute samples and measurements near both ends before extrapolating.
    """
    windows = list(closed_buy_windows(rows, start, step))
    if not windows:
        return
    candidates = {row["slot_start"]: row for _, window in windows for row in window}
    cur.execute("""SELECT slot_start,captured_at,battery_charge_power_w,soc_pct
      FROM ems_gpt_telemetry_snapshots WHERE captured_at>=%s AND captured_at<%s
      ORDER BY captured_at""", (min(candidates), max(candidates)+step))
    readings = {slot: [] for slot in candidates}
    for sample in cur.fetchall():
        slot = sample["slot_start"]
        if slot in readings and slot <= sample["captured_at"] < slot+step:
            readings[slot].append(sample)
    for slot, row in candidates.items():
        samples = readings[slot]
        power = [(sample["captured_at"], valid_number(sample.get("battery_charge_power_w")))
                 for sample in samples]
        power = [(at, value) for at, value in power if value is not None]
        # Distinct minutes prevent duplicated observations from inflating coverage.
        minutes = {int((at-slot).total_seconds()//60) for at, _ in power}
        duration = step.total_seconds()/60
        reliable = (len(minutes) >= math.ceil(duration*.8) and min(minutes) <= 2
                    and max(minutes) >= duration-3)
        row["actual_battery_charge_kwh"] = (sum(v for _, v in power)/len(power)*duration/60/1000
                                            if reliable else None)
        soc = [(sample["captured_at"], valid_number(sample.get("soc_pct"), maximum=100.))
               for sample in samples]
        soc = [(at, value) for at, value in soc if value is not None and at >= slot+step-timedelta(minutes=2)]
        row["soc_end_pct"] = soc[-1][1] if soc else None


def refresh_hp_observations(cur, rows, start, step):
    """Refresh the last two hours of HP slots from raw telemetry.

    Slot materialization may have closed a row before delayed samples arrived,
    and its SQL aggregates cannot tell a measured zero from an all-NULL channel.
    Require 80% distinct minute samples reaching both ends of each slot. Unknown
    or partial HP channels stay NULL so the cumulative policy fails closed.
    """
    earliest = start - timedelta(minutes=120)
    candidates = {
        row["slot_start"]: row for row in rows
        if earliest <= row.get("slot_start", start) < start
        and row.get("heat_pump_window") in (1, "1")
        and row.get("plan_published")
    }
    if not candidates:
        return
    cur.execute("""SELECT slot_start,captured_at,hp_heat_consumption_w,hp_cool_consumption_w
      FROM ems_gpt_telemetry_snapshots WHERE captured_at>=%s AND captured_at<%s
      ORDER BY captured_at""", (min(candidates), max(candidates)+step))
    readings = {slot: [] for slot in candidates}
    for sample in cur.fetchall():
        slot = sample["slot_start"]
        if slot in readings and slot <= sample["captured_at"] < slot+step:
            readings[slot].append(sample)
    required = math.ceil(step.total_seconds()/60 * .8)
    duration = step.total_seconds()/60
    for slot, row in candidates.items():
        samples = readings[slot]
        for column, key in (("hp_heat_consumption_w", "actual_heating_consumed_kwh"),
                            ("hp_cool_consumption_w", "actual_cooling_consumed_kwh")):
            values = [(sample["captured_at"], valid_number(sample.get(column)))
                      for sample in samples]
            values = [(at, value) for at, value in values if value is not None]
            minute_values = {int((at-slot).total_seconds()//60): value for at, value in values}
            minutes = sorted(minute_values)
            reliable = (len(minutes) >= required and minutes[0] <= 2
                        and minutes[-1] >= duration-3)
            row[key] = (sum(minute_values.values()) / len(minute_values)
                        * duration / 60 / 1000 if reliable else None)
        if (row.get("actual_heating_consumed_kwh") is not None
                and row.get("actual_cooling_consumed_kwh") is not None):
            row["actual_mode"] = "OBSERVED"


def active_buy_progress(now, start, step, active, sample, options):
    """Diagnose insufficient charging during a published BUY, not just after it.

    A fresh DC-power sample and accumulated SOC lag are both required. Neither
    missing telemetry nor a short startup transient is treated as zero power.
    This is a monitor/replan reason, not permission to issue extra ON commands.
    """
    if not active or not active.get("plan_published") or market_kind(active) != "BUY":
        return None
    planned = valid_number(active.get("planned_battery_charge_kwh"))
    initial = valid_number(active.get("soc_start_plan_pct"), maximum=100.)
    target = valid_number(active.get("soc_end_plan_pct"), maximum=100.)
    if planned is None or planned < .25 or initial is None or target is None or target <= initial:
        return None
    elapsed = (now-start).total_seconds()
    seconds = step.total_seconds()
    if not 0 <= elapsed < seconds:
        return None
    capacity = max(.001, float(options.get("battery_capacity_kwh", 15.)))
    captured = sample.get("captured_at")
    measured = valid_number(sample.get("soc_pct"), maximum=100.)
    charge = valid_number(sample.get("battery_charge_power_w"))
    discharge = valid_number(sample.get("battery_discharge_power_w"))
    report = {"slot_start": str(start), "planned_charge_kwh": planned,
              "target_soc_pct": target, "status": "WAITING_TELEMETRY"}
    if (not isinstance(captured, datetime)
            or not 0 <= (now-captured).total_seconds() <= float(options.get("telemetry_degraded_seconds", 120))
            or captured < start or measured is None or charge is None or discharge is None):
        return report
    fraction = min(1., (captured-start).total_seconds()/seconds)
    expected = initial + (target-initial)*fraction
    # Fresh normalized telemetry is DC power; no second charge efficiency.
    projected = measured + (charge-discharge)/1000 * (seconds-(captured-start).total_seconds())/3600/capacity*100
    projected = max(0., min(100., projected))
    shortage = max(0., target-projected)*capacity/100
    planned_w = planned*3600/seconds*1000
    report.update(measured_soc_pct=measured, expected_soc_pct=expected,
                  charge_power_w=charge, discharge_power_w=discharge,
                  planned_average_charge_w=planned_w, projected_end_soc_pct=projected,
                  projected_shortfall_kwh=shortage)
    if measured >= target-.5:
        report["status"] = "TARGET_REACHED"
    elif elapsed < 5*60 or fraction*seconds < 4*60:
        report["status"] = "STARTUP_GRACE"
    elif (expected-measured >= 1.0 and shortage >= .25
          and charge < planned_w*.5):
        report["status"] = "SHORTFALL"
    else:
        report["status"] = "ON_TRACK"
    return report


def replan_reasons(clock: datetime, current_slot: datetime, last_published_at: datetime | None,
                   rows: list[dict], sample: dict | None, forecast_changes: list[dict],
                   heating_counts: list[dict], options: dict,
                   recovered: bool = False, planner_failed: bool = False,
                   buy_accounted_through: datetime | None = None) -> dict:
    """Compare telemetry at its timestamp and matching forecast slots, never raw slot ends."""
    now, start = clock.replace(tzinfo=None), current_slot.replace(tzinfo=None)
    step = timedelta(minutes=int(options.get("slot_minutes", 15)))
    by_time = {r["slot_start"]: r for r in rows}
    previous, active, following = (by_time.get(start+offset) for offset in (-step, timedelta(), step))
    reasons = []
    settled = 2 <= (now-start).total_seconds()/60 < 7
    if settled and following and market_kind(following) in {"BUY", "SELL"}:
        if market_kind(active) != market_kind(following):
            reasons.append("BEFORE_"+market_kind(following))
    if last_published_at is None:
        reasons.append("NO_PUBLISHED_PLAN")
    elif following and not following.get("plan_published"):
        reasons.append("MISSING_FUTURE_PLAN")
    if recovered:
        reasons.append("TELEMETRY_RECOVERED")
    if planner_failed:
        reasons.append("PLANNER_RETRY")

    measured = expected = None
    sample = sample or {}
    captured = sample.get("captured_at")
    fresh = isinstance(captured, datetime) and 0 <= (now-captured).total_seconds() <= float(
        options.get("telemetry_degraded_seconds", 120))
    raw_soc = sample.get("soc_pct")
    if fresh and raw_soc is not None and math.isfinite(float(raw_soc)) and 0 <= float(raw_soc) <= 100:
        measured = float(raw_soc)
        if active and active.get("plan_published"):
            left, right = active.get("soc_start_plan_pct"), active.get("soc_end_plan_pct")
            if left is not None and right is not None:
                fraction = max(0., min(1., (captured-start).total_seconds()/step.total_seconds()))
                expected = float(left)+(float(right)-float(left))*fraction
                if abs(measured-expected) >= float(options.get("replan_soc_deviation_pct", 5.)):
                    reasons.append("SOC_DEVIATION")
        reserve = float(options.get("battery_min_soc_pct", 15.))
        discharge = max(0., float(sample.get("battery_discharge_power_w") or 0.))
        charge = max(0., float(sample.get("battery_charge_power_w") or 0.))
        projected = measured + (charge-discharge)/1000*step.total_seconds()/3600 / max(
            .001, float(options.get("battery_capacity_kwh", 15.))) * 100
        if measured < reserve or (discharge > charge and projected < reserve):
            reasons.append("SOC_RESERVE_AT_RISK")

    active_charge = active_buy_progress(now, start, step, active, sample, options)
    if active_charge and active_charge["status"] == "SHORTFALL":
        reasons.append("ACTIVE_BUY_CHARGE_SHORTFALL")

    # Reconstruct pending windows from durable slot rows, not process memory.
    buy_checks = completed_buy_checks(rows, start, step, options, buy_accounted_through)
    if any(check["status"] == "SHORTFALL" for check in buy_checks):
        reasons.append("BUY_EXECUTION_SHORTFALL")
    buy_check = next((check for check in buy_checks if check["status"] == "SHORTFALL"),
                     buy_checks[0] if buy_checks else None)

    conditioning = None
    if (previous and previous.get("actual_mode") == "OBSERVED"
            and previous.get("heat_pump_window") in (1, "1")
            and previous.get("forecast_heat_pump_load_kwh") is not None):
        planned_hp = float(previous["forecast_heat_pump_load_kwh"])
        actual_hp = sum(float(previous.get(key) or 0) for key in (
            "actual_heating_consumed_kwh", "actual_cooling_consumed_kwh"))
        conditioning = {"planned_kwh": planned_hp, "actual_kwh": actual_hp}
        if actual_hp - planned_hp >= .15 and actual_hp > planned_hp * 1.25:
            reasons.append("HP_LOAD_FORECAST_SHORTFALL")

    # Only complete, contiguous, newly observed slots after publication count.
    # Net error lets overestimates offset defrost-related underestimates.
    hp_windows = {}
    publication = last_published_at.replace(tzinfo=None) if last_published_at else None
    for minutes, minimum, fraction in ((60, .30, .15), (120, .50, .10)):
        count = minutes // int(step.total_seconds() / 60)
        if count < 1 or count * step != timedelta(minutes=minutes):
            continue
        planned_values, actual_values = [], []
        for offset in range(1, count + 1):
            slot = start - offset * step
            row = by_time.get(slot)
            if (publication is None or slot < publication or not row
                    or row.get("actual_mode") != "OBSERVED"
                    or row.get("heat_pump_window") not in (1, "1")
                    or not row.get("plan_published")):
                break
            values = [row.get(k) for k in ("forecast_heat_pump_load_kwh",
                      "actual_heating_consumed_kwh", "actual_cooling_consumed_kwh")]
            try:
                # A missing component is not assumed to be zero.
                planned, heating, cooling = map(float, values)
            except (TypeError, ValueError, OverflowError):
                break
            if not all(math.isfinite(v) and v >= 0 for v in (planned, heating, cooling)):
                break
            planned_values.append(planned)
            actual_values.append(heating + cooling)
        planned, actual = math.fsum(planned_values), math.fsum(actual_values)
        gap = actual - planned
        complete = len(planned_values) == count
        triggered = complete and gap + 1e-9 >= minimum and gap > planned * fraction + 1e-9
        hp_windows[str(minutes)] = {"valid_slots": len(planned_values), "required_slots": count,
                                   "planned_kwh": planned, "actual_kwh": actual,
                                   "shortfall_kwh": gap, "triggered": triggered}
        if triggered:
            reasons.append(f"HP_LOAD_FORECAST_SHORTFALL_{minutes}M")


    # Absolute slot differences retain changes in timing that totals would hide.
    changes = {}
    for key in ("load", "pv"):
        valid = [r for r in forecast_changes if r.get("current_"+key) is not None
                 and r.get("planned_"+key) is not None]
        delta = sum(abs(float(r["current_"+key])-float(r["planned_"+key])) for r in valid)
        baseline = sum(abs(float(r["planned_"+key])) for r in valid)
        changes[key] = round(delta, 4)
        if delta >= float(options.get("replan_forecast_change_kwh", 1.)) and delta >= baseline*float(
                options.get("replan_forecast_change_fraction", .2)):
            reasons.append(key.upper()+"_FORECAST_CHANGED")
    profile = heating_profile(options)
    minimum = profile.temperature_samples
    if any(int(r.get("qualifying_now") or 0) >= minimum
           and int(r.get("qualifying_at_publication") or 0) < minimum for r in heating_counts):
        reasons.append("HP_COOLING_QUALIFIED" if profile.is_cooling else "HP_HEATING_QUALIFIED")
    return {"reasons": reasons, "measured_soc_pct": measured, "expected_soc_pct": expected,
            "forecast_changes_kwh": changes, "buy_completion": buy_check,
            "completed_hp_slot": conditioning, "buy_completions": buy_checks,
            "active_buy_progress": active_charge}


def inspect_replan_inputs(db: Callable, clock: datetime, current_slot: datetime,
                          last_published_at: datetime | None, options: dict,
                          recovered: bool = False, planner_failed: bool = False) -> dict:
    """Read durable published baselines; comparisons survive scheduler restarts."""
    now, start = clock.replace(tzinfo=None), current_slot.replace(tzinfo=None)
    step = timedelta(minutes=int(options.get("slot_minutes", 15)))
    publication = last_published_at or start-timedelta(days=2)
    with db() as conn, conn.cursor() as cur:
        cur.execute("""SELECT slot_start,buy_window,sale_window,plan_published,
          soc_start_plan_pct,soc_end_plan_pct,soc_end_pct,soc_required_pct,
          planned_battery_charge_kwh,actual_battery_charge_kwh,
          heat_pump_window,forecast_heat_pump_load_kwh,actual_mode,
          actual_heating_consumed_kwh,actual_cooling_consumed_kwh
          FROM ems_gpt_slots WHERE slot_start BETWEEN %s AND %s ORDER BY slot_start""",
          (start-timedelta(hours=BUY_HISTORY_HOURS), start+step))
        rows = list(cur.fetchall())
        cur.execute("""SELECT captured_at,soc_pct,battery_charge_power_w,battery_discharge_power_w
          FROM ems_gpt_telemetry_snapshots WHERE captured_at<=%s AND captured_at>=%s
          ORDER BY captured_at DESC LIMIT 1""", (now, now-timedelta(minutes=2)))
        sample = cur.fetchone()
        cur.execute("""SELECT p.forecast_load_kwh current_load,s.forecast_load_kwh planned_load,
          p.forecast_pv_total_kwh current_pv,s.forecast_pv_total_kwh planned_pv
          FROM ems_gpt_slots p JOIN ems_gpt_plan_stage_rows s
            ON s.run_id=p.plan_run_id AND s.slot_start=p.slot_start
          WHERE p.plan_published=1 AND p.slot_start>=%s AND p.slot_start<%s""",
          (start+step, start+timedelta(hours=6)))
        forecasts = list(cur.fetchall())
        profile = heating_profile(options)
        days = (start.date(), (start + timedelta(days=1)).date())
        heating = (temperature_counts(cur, profile, days, now, publication)
                   if profile.temperature_enabled and profile.hours and profile.mode != DHW_MODE else {})
        profile_changed = False
        if SEASON_KEY in options:
            cur.execute("SELECT reason_json FROM ems_gpt_hp_schedule WHERE slot_start=%s", (start,))
            schedule = hp_schedule_details(cur.fetchone() or {})
            profile_changed = schedule.get("profile_key") != profile.key()
        refresh_buy_observations(cur, rows, start, step)
        refresh_hp_observations(cur, rows, start, step)
        # Publication may finish across a BUY boundary. Only a plan whose
        # input horizon began after the boundary has read post-BUY SOC.
        buy_accounted_through = None
        windows = list(closed_buy_windows(rows, start, step))
        if last_published_at is not None and any(end <= last_published_at.replace(tzinfo=None)
                                                 for end, _ in windows):
            cur.execute("""SELECT MIN(slot_start) horizon_start FROM ems_gpt_plan_stage_rows
              WHERE run_id=(SELECT run_id FROM ems_gpt_plan_runs WHERE status='PUBLISHED'
                AND published_at<=%s ORDER BY published_at DESC LIMIT 1)""",
                        (last_published_at.replace(tzinfo=None),))
            horizon = (cur.fetchone() or {}).get("horizon_start")
            if horizon is not None:
                buy_accounted_through = horizon-step
    report = replan_reasons(clock, current_slot, last_published_at, rows, sample,
                            forecasts, list(heating.values()), options, recovered, planner_failed,
                            buy_accounted_through)
    if profile_changed:
        report["reasons"].append("HP_SETTINGS_CHANGED")
    return report
