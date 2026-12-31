from __future__ import annotations

from hp_profile_service import DHW_MODE, heating_profile, temperature_counts

import json
from datetime import datetime, timedelta
from typing import Callable

from planner_validation_service import strict_database_bool


HP_SLOT_MINUTES = 15
HP_SLOT_HOURS = HP_SLOT_MINUTES / 60.0
HP_ACTIVE_SLOT_THRESHOLD_KWH = 0.02


def historical_hp_power_kw(heating_rows: list[dict], planning_day,
                           weights_pct: dict[int, float], fallback_kw: float) -> dict:
    """Forecast electric heating power from active historical HP slots."""
    means: dict[int, float | None] = {}
    samples: dict[int, int] = {}
    for horizon in (7, 14, 28):
        values = []
        for row in heating_rows:
            day = row.get("local_day")
            if isinstance(day, str):
                day = datetime.strptime(day[:10], "%Y-%m-%d").date()
            age = (planning_day - day).days if day is not None else 0
            energy = row.get("actual_heating_consumed_kwh")
            if 1 <= age <= horizon and energy is not None and float(energy) > HP_ACTIVE_SLOT_THRESHOLD_KWH:
                values.append(float(energy) / HP_SLOT_HOURS)
        samples[horizon] = len(values)
        means[horizon] = sum(values) / len(values) if values else None
    available_weight = sum(
        max(0.0, float(weights_pct.get(horizon, 0.0)))
        for horizon in (7, 14, 28) if means[horizon] is not None
    )
    if available_weight <= 0.0:
        power_kw = max(0.0, float(fallback_kw))
        source = "FALLBACK_CONFIG"
    else:
        power_kw = sum(
            float(means[horizon]) * max(0.0, float(weights_pct.get(horizon, 0.0)))
            for horizon in (7, 14, 28) if means[horizon] is not None
        ) / available_weight
        source = "WEIGHTED_ACTUAL_HEATING_7_14_28D"
    return {"power_kw": power_kw, "means": means, "samples": samples,
            "available_weight_pct": available_weight, "source": source}


def optimize_hp_heating_slots(rows: list[dict], past_states: list[bool], required_slots: int,
                              min_cycle_slots: int, min_gap_slots: int,
                              max_gap_slots: int, planned_power_kw: float,
                              cycle_start_penalty: float) -> set[int]:
    """Choose the cheapest remaining HP slots while preserving cycle hygiene."""
    on_count = sum(1 for value in past_states if value)
    phase, run_len, gap_len = "BEFORE", 0, 0
    for value in past_states:
        if value:
            if phase == "ON":
                run_len += 1
            else:
                phase, run_len, gap_len = "ON", 1, 0
        elif phase == "ON":
            phase, run_len, gap_len = "GAP", 0, 1
        elif phase == "GAP":
            gap_len += 1

    # state=(delivered, phase, run_len, gap_len), value=(cost, selected indexes)
    start_state = (min(required_slots, on_count), phase, min(run_len, min_cycle_slots), gap_len)
    states = {start_state: (0.0, ())}
    slot_energy = max(0.0, planned_power_kw) * 0.25
    for index, row in enumerate(rows):
        next_states = {}
        pv = max(0.0, float(row.get("forecast_pv_total_kwh") or 0.0))
        load = max(0.0, float(row.get("forecast_load_kwh") or 0.0))
        pv_cover = min(slot_energy, max(0.0, pv - load))
        grid_energy = max(0.0, slot_energy - pv_cover)
        buy_price = float(row.get("price_buy_pln_kwh") or 0.0)
        sell_price = max(0.0, float(row.get("price_sell_pln_kwh") or 0.0))
        on_cost = (grid_energy * buy_price + pv_cover * sell_price
                    + max(0.0, float(row.get("_hp_start_delay_penalty_pln") or 0.0)))
        for state, (cost, selected) in states.items():
            delivered, current_phase, current_run, current_gap = state
            # A cycle already running at the replan boundary is a
            # commitment: keep it on until its minimum duration is met,
            # even when the daily heating requirement was already counted.
            if current_phase == "ON" and current_run < min_cycle_slots:
                choices = [True]
            else:
                choices = [False] if delivered >= required_slots else [False, True]
            for turn_on in choices:
                if turn_on:
                    if not row.get("_hp_allowed", True):
                        continue
                    if current_phase in ("GAP", "WINDOW_GAP") and current_gap < min_gap_slots:
                        continue
                    new_phase = "ON"
                    new_run = min(min_cycle_slots, current_run + 1) if current_phase == "ON" else 1
                    new_gap = 0
                    new_delivered = min(required_slots, delivered + 1)
                    start_cost = cycle_start_penalty if current_phase != "ON" else 0.0
                    new_cost, new_selected = cost + on_cost + start_cost, selected + (index,)
                else:
                    if current_phase == "ON" and current_run < min_cycle_slots:
                        continue
                    if (current_phase == "GAP" and current_gap >= max_gap_slots
                            and delivered < required_slots and row.get("_hp_allowed", True)):
                        continue
                    new_phase = "GAP" if current_phase in ("ON", "GAP", "WINDOW_GAP") else "BEFORE"
                    if new_phase == "GAP" and not row.get("_hp_allowed", True):
                        new_phase = "WINDOW_GAP"
                    if current_phase == "WINDOW_GAP":
                        new_phase = "WINDOW_GAP"
                    new_run = 0
                    new_gap = (current_gap + 1) if current_phase in ("GAP", "WINDOW_GAP") else (1 if current_phase == "ON" else 0)
                    new_delivered = delivered
                    new_cost, new_selected = cost, selected
                new_state = (new_delivered, new_phase, new_run, new_gap)
                previous = next_states.get(new_state)
                if previous is None or new_cost < previous[0]:
                    next_states[new_state] = (new_cost, new_selected)
        states = next_states

    complete = [(value[0], value[1]) for state, value in states.items()
                if state[0] >= required_slots and (state[1] != "ON" or state[2] >= min_cycle_slots)]
    if complete:
        return set(min(complete, key=lambda value: value[0])[1])
    # A late replan must fail toward comfort: use every feasible future slot.
    feasible = ((state, value) for state, value in states.items()
                if state[1] != "ON" or state[2] >= min_cycle_slots)
    fallback = max(feasible, key=lambda item: (item[0][0], -item[1][0]),
                   default=(None, (0.0, ())))[1][1]
    return set(fallback)


def hp_temperature_eligible(below_threshold_sample_count: int,
                            minimum_samples: int = 3) -> bool:
    """Qualify HP heating after enough actual below-threshold readings."""
    return int(below_threshold_sample_count) >= int(minimum_samples)


def elapsed_hp_plan_states(cur, day_start: datetime, cutoff: datetime) -> tuple[list[bool], list[dict]]:
    """Count committed comfort windows, falling back to published energy plans."""
    cur.execute("""SELECT s.slot_start,
      CASE WHEN h.slot_start IS NOT NULL THEN 1 ELSE s.plan_published END plan_published,
      COALESCE(h.heat_enabled,s.heat_pump_window) heat_pump_window
      FROM ems_gpt_slots s LEFT JOIN ems_gpt_hp_schedule h ON h.slot_start=s.slot_start
      WHERE s.slot_start>=%s AND s.slot_start<%s ORDER BY s.slot_start""",
      (day_start, cutoff))
    states, unknown = [], []
    for row in cur.fetchall():
        # Missing publication metadata is also legacy/unknown history. Never
        # use an unpublished window (even a stored 1) as completed heating.
        published = row["plan_published"]
        value = row["heat_pump_window"]
        if published is None or not strict_database_bool(published, "plan_published"):
            states.append(False)
            unknown.append({"slot_start": str(row["slot_start"]), "reason": "UNPUBLISHED"})
        elif value is None:
            states.append(False)
            unknown.append({"slot_start": str(row["slot_start"]), "reason": "MISSING_HP_WINDOW"})
        else:
            states.append(strict_database_bool(value, "heat_pump_window"))
    return states, unknown


def hp_heating_window_indices(rows: list[dict], day_value, windows=None, workday_anchor: int = 0) -> set[int]:
    """Return full slots inside the profile's local-time windows."""
    if windows is None:
        windows = heating_profile({}).windows
    day_start = datetime.combine(day_value, datetime.min.time())
    bounds = []
    for start, end in windows:
        shift = timedelta(days=int(end <= workday_anchor))
        bounds.append((day_start + shift + timedelta(minutes=start),
                       day_start + shift + timedelta(minutes=end)))
    return {index for index, row in enumerate(rows)
            if any(start <= row['slot_start']
                   and (row.get('slot_end') or row['slot_start'] + timedelta(minutes=15)) <= end
                   for start, end in bounds)}


def prepare_heat_pump_plan(cur, source: list[dict], rows: list[dict], now,
                           cutoff, options: dict, run_id: str,
                           record_event: Callable, *, committed_hp_windows=None,
                           forecast_origin=None) -> dict:
    """Load HP/DHW histories and prepare per-slot heating inputs for dispatch."""
    hp_shortfalls = []
    # Learn recurring DHW demand independently from native household
    # load. Weekdays and weekends have different schedules, while the
    # exact quarter-hour profile lets the 06:00 cycle raise the bridge
    # target before it starts instead of reacting after SOC falls.
    history_cutoff = now - timedelta(days=30)
    cur.execute("""SELECT CASE WHEN WEEKDAY(slot_start)<5 THEN 0 ELSE 1 END day_type,
      HOUR(slot_start) hour_no,MINUTE(slot_start) minute_no,
      AVG(COALESCE(actual_dhw_consumed_kwh,0)) mean_dhw_kwh,COUNT(*) sample_count
      FROM ems_gpt_slots WHERE slot_start>=%s AND slot_start<%s
        AND actual_recorded_at IS NOT NULL AND plan_published=1
        AND execution_reason LIKE 'CORE_TELEMETRY_%%'
      GROUP BY day_type,hour_no,minute_no""", (history_cutoff, now))
    dhw_profile = {
        (int(value["day_type"]), int(value["hour_no"]), int(value["minute_no"])):
            float(value["mean_dhw_kwh"] or 0.0)
        for value in cur.fetchall() if int(value["sample_count"] or 0) >= 2
    }
    profile = heating_profile(options)
    day_values = sorted({profile.workday(row["slot_start"]) for row in rows})
    counts = (temperature_counts(cur, profile, day_values, now)
              if (committed_hp_windows is None and profile.hours
                  and profile.temperature_enabled and profile.mode != DHW_MODE) else {})
    required_slots = int(profile.hours * 4)
    min_cycle_slots = int(profile.min_run_hours * 4)
    min_gap_slots = int(profile.min_break_hours * 4)
    max_gap_slots = int(profile.max_break_hours * 4)
    hp_fallback_kw = max(0.0, float(options.get("hp_planned_power_kw", 1.5)))
    hp_history_start = min(day_values) - timedelta(days=28) if day_values else now.date()
    hp_meter = ("actual_cooling_consumed_kwh" if profile.is_cooling
                else "actual_heating_consumed_kwh")
    cur.execute(f"""SELECT local_day,{hp_meter} actual_heating_consumed_kwh
      FROM ems_gpt_slots WHERE local_day>=%s AND local_day<%s
        AND actual_recorded_at IS NOT NULL AND plan_published=1
        AND execution_reason LIKE 'CORE_TELEMETRY_%%'
        AND {hp_meter}>0.02""",
        (hp_history_start, min(day_values) if day_values else now.date()))
    hp_heating_history = list(cur.fetchall())
    hp_history_weights = {
        7: float(options.get("soc_target_history_weight_7d_pct", 50.0)),
        14: float(options.get("soc_target_history_weight_14d_pct", 25.0)),
        28: float(options.get("soc_target_history_weight_28d_pct", 25.0)),
    }
    planned_hp_kw_by_day = {}
    for day_value in day_values:
        hp_power = historical_hp_power_kw(
            hp_heating_history, day_value, hp_history_weights, hp_fallback_kw)
        planned_hp_kw_by_day[day_value] = max(0.0, float(hp_power["power_kw"]))
        record_event("historical_hp_power_forecast", "planner", {
            "planning_day": str(day_value), "hp_mode": profile.mode,
            "planned_power_kw": round(planned_hp_kw_by_day[day_value], 3),
            **hp_power,
        })
    cycle_penalty = max(0.0, float(options.get("hp_cycle_start_penalty_pln", 0.25)))
    hp_selected_indices = ({index for index, row in enumerate(rows)
                            if row["slot_start"] in committed_hp_windows}
                           if committed_hp_windows is not None else set())
    for day_value in day_values if committed_hp_windows is None else ():
        planned_hp_kw = planned_hp_kw_by_day[day_value]
        day_key = str(day_value)
        if (not required_slots or profile.mode == DHW_MODE
                or (profile.temperature_enabled and not hp_temperature_eligible(
                    counts.get(day_value, {}).get("qualifying_now", 0), profile.temperature_samples))):
            continue
        indexed_rows = [(index, row) for index, row in enumerate(rows)
                        if profile.workday(row["slot_start"]) == day_value]
        day_start = datetime.combine(day_value, datetime.min.time()) + timedelta(minutes=profile.workday_anchor)
        # Planning remains independent from PPD and operator overrides.
        # For elapsed slots the planner assumes its own published plan
        # was executed.  Differences belong to execution analytics and
        # must never feed a PPD decision back into the next plan.
        past_states, unknown_hp_history = elapsed_hp_plan_states(
            cur, day_start, min(cutoff, day_start + timedelta(days=1)))
        if unknown_hp_history:
            record_event("hp_elapsed_plan_history_missing", "planner", {
                "planning_day": day_key, "run_id": run_id,
                "unknown_slots": len(unknown_hp_history),
                "slots": unknown_hp_history,
                "action": "NO_HEATING_CREDIT_CONTINUE_PLANNING",
            }, "WARNING")
        day_rows = [row for _, row in indexed_rows]
        def select_with_windows(windows) -> set[int]:
            allowed = hp_heating_window_indices(day_rows, day_value, windows, profile.workday_anchor)
            if not allowed:
                return set()
            # Keep excluded slots in the timeline so a cycle cannot jump over
            # a window boundary and a scheduled break counts in real time.
            first_slot = day_rows[min(allowed)]["slot_start"]
            candidate_rows = [
                dict(row, _hp_allowed=index in allowed, _hp_start_delay_penalty_pln=
                     max(0, (row["slot_start"] - first_slot).total_seconds() // 900) * 0.75)
                for index, row in enumerate(day_rows)
            ]
            return optimize_hp_heating_slots(
                candidate_rows, past_states, required_slots, min_cycle_slots,
                min_gap_slots, max_gap_slots, planned_hp_kw, cycle_penalty)

        selected_local = select_with_windows(profile.windows)
        delivered_slots = sum(past_states) + len(selected_local)
        if delivered_slots < required_slots and profile.extended_windows:
            selected_local = select_with_windows(profile.extended_windows)
            delivered_slots = sum(past_states) + len(selected_local)
        if delivered_slots < required_slots:
            hp_shortfalls.append({
                "day": day_key, "required_slots": required_slots,
                "scheduled_slots": delivered_slots,
                "missing_hours": round((required_slots-delivered_slots)/4, 2),
            })
        # A shortfall is reported after publication, but it never aborts the
        # planner. The best feasible comfort schedule remains in the plan.
        hp_selected_indices.update(indexed_rows[index][0] for index in selected_local)

    # Consume the same versioned batch used for household + DHW.
    # A missing component preserves previous production input explicitly.
    from component_forecast import (MODEL_VERSION, CONTINUOUS_CO_MODEL,
                                    continuous_co_for_plan, heating_profile_for_plan)
    cur.execute("""SELECT * FROM ems_gpt_core_consumption_forecasts
      WHERE slot_start>=%s ORDER BY slot_start""", (cutoff,))
    component_rows = {item["slot_start"]: item for item in cur.fetchall()}
    previous_loads = ({} if profile.is_cooling else {
        item["slot_start"]: item.get("forecast_heat_pump_load_kwh") for item in source})
    component_heat = {}
    heat_model = None
    continuous_context = None
    selected_times = [rows[i]["slot_start"] for i in sorted(hp_selected_indices)]
    if selected_times and not profile.is_cooling:
        evidence = component_rows.get(selected_times[0]) or {}
        heat_curve = json.loads(evidence.get("heat_profile_json") or "null")
        cur.execute("""SELECT slot_start,actual_heating_consumed_kwh heat_kwh
          FROM ems_gpt_slots WHERE slot_start>=%s AND slot_start<%s
            AND actual_recorded_at IS NOT NULL AND actual_mode='OBSERVED'
          ORDER BY slot_start""", (cutoff-timedelta(days=1), cutoff))
        past = list(cur.fetchall())
        recent = [float(row["heat_kwh"]) for row in past
                  if row["slot_start"] >= cutoff - timedelta(hours=2)
                  and float(row["heat_kwh"] or 0) >= .02]
        recent_mean = sum(recent) / len(recent) if len(recent) >= 4 else None
        steady = {
            slot: (recent_mean if recent_mean is not None and profile.workday(slot) == profile.workday(cutoff)
                   else planned_hp_kw_by_day[profile.workday(slot)] * .25)
            for slot in selected_times
        }
        if profile.is_continuous_heating:
            # The continuous CO estimate is generated with the same versioned
            # input batch as house/DHW. Never extrapolate a stale batch or
            # restart the heating curve at midnight; keep the legacy fallback
            # if the independently measured CO context is incomplete.
            # Materialization issues at the current quarter, while the
            # energy planner deliberately starts at the NEXT quarter. The
            # independent comfort pass can still start in the live quarter.
            # Use the caller's issuance cut, not the optimization horizon.
            issue_cut = cutoff if forecast_origin is None else forecast_origin
            batch_id = evidence.get("batch_id")
            current_batch = bool(batch_id) and all(
                component_rows.get(slot, {}).get("batch_id") == batch_id
                and component_rows.get(slot, {}).get("model_version") == MODEL_VERSION
                and component_rows.get(slot, {}).get("generated_at") == issue_cut
                for slot in selected_times)
            if current_batch:
                try:
                    continuous_context = json.loads(evidence.get("evidence_json") or "{}").get("continuous_heat")
                except (TypeError, ValueError, AttributeError):
                    continuous_context = None
            candidate = continuous_co_for_plan(selected_times, continuous_context, issue_cut)
            if len(candidate) == len(selected_times):
                component_heat = candidate
                heat_model = CONTINUOUS_CO_MODEL
            else:
                component_heat = steady
                heat_model = "CONTINUOUS_CO_LEGACY_FALLBACK"
        else:
            component_heat = heating_profile_for_plan(
                selected_times, heat_curve, past, max_pause_slots=max_gap_slots, steady_kwh=steady)
            heat_model = "COMPLETE_HEAT_CYCLES" if heat_curve else "HISTORICAL_STEADY"
    record_event("planner_consumption_batch", "planner", {
        "run_id": run_id,
        "batch_ids": sorted({item["batch_id"] for item in component_rows.values()}),
        "profiled_heat_slots": len(component_heat),
        "hp_mode": profile.mode,
        "heat_forecast_model": heat_model,
        "continuous_heat": continuous_context,
        "heat_fallback": ("COOLING_HISTORICAL_POWER_OR_CONFIG" if profile.is_cooling else
                          "CONTINUOUS_CO_CONTEXT_UNAVAILABLE" if heat_model == "CONTINUOUS_CO_LEGACY_FALLBACK" else
                          "PRESERVE_PREVIOUS_OR_HISTORICAL_POWER" if not component_heat else None)})
    return {
        "dhw_profile": dhw_profile,
        "hp_profile": profile,
        "hp_fallback_kw": hp_fallback_kw,
        "planned_hp_kw_by_day": planned_hp_kw_by_day,
        "hp_selected_indices": hp_selected_indices,
        "hp_shortfalls": hp_shortfalls,
        "component_rows": component_rows,
        "previous_loads": previous_loads,
        "component_heat": component_heat,
        "heat_forecast_model": heat_model,
    }


def persist_independent_hp_schedule(db, now, cutoff, options, schedule_id, record_event):
    """Commit comfort before energy validation; no RCE/forecast completeness gate.

    OFF means the existing DHW-only script, never power-off. A failed HP
    refresh retains the last committed per-slot schedule and is reported.
    """
    profile = heating_profile(options)
    with db() as conn, conn.cursor() as cur:
        cur.execute("""SELECT * FROM ems_gpt_slots WHERE slot_start>=%s
          AND slot_start<%s ORDER BY slot_start""",
          (cutoff, datetime.combine(now.date()+timedelta(days=2), datetime.min.time())
           + timedelta(minutes=profile.workday_anchor)))
        rows = list(cur.fetchall())
        if not rows:
            raise RuntimeError("HP_SCHEDULE_NO_SLOTS")
        # HP must not depend on RCE availability. The price is only a ranking
        # hint for the existing comfort optimizer when it is available.
        rows = [dict(row, price_buy_pln_kwh=float(row.get('price_buy_pln_kwh') or 0))
                for row in rows]
        context = prepare_heat_pump_plan(cur, rows, rows, now, cutoff, options,
                                         schedule_id, record_event)
        selected = context['hp_selected_indices']
        for i, row in enumerate(rows):
            cur.execute("""INSERT INTO ems_gpt_hp_schedule
              (slot_start,schedule_id,heat_enabled,dhw_enabled,created_at,reason_json)
              VALUES(%s,%s,%s,1,NOW(6),%s) ON DUPLICATE KEY UPDATE
              schedule_id=VALUES(schedule_id),heat_enabled=VALUES(heat_enabled),
              dhw_enabled=1,created_at=NOW(6),reason_json=VALUES(reason_json)""",
              (row['slot_start'], schedule_id, i in selected, json.dumps({
                  'source': 'INDEPENDENT_COMFORT', 'season': profile.season,
                  'mode': profile.mode, 'profile_key': profile.key(),
                  'shortfalls': context['hp_shortfalls']}, default=str)))
        cur.execute("DELETE FROM ems_gpt_hp_schedule WHERE slot_start<%s", (now-timedelta(days=7),))
    return dict(schedule_id=schedule_id, status='COMMITTED', rows=len(rows),
                heat_slots=len(selected), dhw_enabled=True,
                season=profile.season, mode=profile.mode, profile_key=profile.key(),
                shortfalls=context['hp_shortfalls'])
