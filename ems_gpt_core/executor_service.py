"""Guarded executor, operator overrides and command lifecycle."""
from __future__ import annotations

import json
import math
import os
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

from battery_supply_policy import GRID_FEED
from config_service import deye_program_soc_baselines
from executor_fallback_service import fallback_import_reason
from hp_profile_service import (COOL_MODE, DEFAULT_MODE, DHW_MODE, HEAT_MODES, LEGACY_FIELDS,
                                SEASON_KEY, SEASONS, hp_schedule_details, hp_settings, hp_value,
                                validate_heating_profile)


def scalar_number(value) -> float | None:
    """Parse a numeric SQL scalar without using the HA-state adapter."""
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
        return parsed if math.isfinite(parsed) else None
    except (TypeError, ValueError):
        return None


def database_bool(value, field: str) -> bool:
    """Decode a SQL flag and reject ambiguous truthy representations."""
    if isinstance(value, (bytes, bytearray)):
        if value in (b"\x00", b"0"):
            return False
        if value in (b"\x01", b"1"):
            return True
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in ("0", "false"):
            return False
        if normalized in ("1", "true"):
            return True
    if value in (False, 0):
        return False
    if value in (True, 1):
        return True
    raise RuntimeError(f"EXECUTOR_INVALID_DATABASE_BOOL:{field}:{value!r}")


def battery_soc_guard_actions(live_soc: float | None, planned_end_soc: float | None,
                              import_active: bool, export_active: bool,
                              import_target_soc=...) -> tuple[bool, bool]:
    """Return stop actions using the charge target for imports and slot endpoint for exports."""
    import_target = (planned_end_soc if import_target_soc is ...
                     else import_target_soc)
    stop_import = (bool(import_active) if live_soc is None or import_target is None
                   else bool(import_active and live_soc >= import_target - 0.01))
    stop_export = (bool(export_active) if live_soc is None or planned_end_soc is None
                   else bool(export_active and live_soc <= planned_end_soc))
    return stop_import, stop_export


def battery_import_guard_reason(live_soc, target, planned_buy, flow_threshold: float) -> str | None:
    """Reject grid mode unless the battery can absorb the planned purchase."""
    if target is None or live_soc is None or planned_buy is None:
        return "IMPORT_PLAN_OR_SOC_UNAVAILABLE"
    if float(planned_buy) <= float(flow_threshold):
        return f"IMPORT_FLOW_BELOW_THRESHOLD:{float(planned_buy):.6f}"
    if float(live_soc) >= float(target) - 0.01:
        return f"IMPORT_TARGET_ALREADY_REACHED:live={float(live_soc):.2f};target={float(target):.2f}"
    return None


def process_decision_is_allowed(row: dict, process_name: str) -> bool:
    """Require both PPD eligibility and its explicit policy decision."""
    if not database_bool(row.get("eligible"), f"{process_name}.eligible"):
        return False
    expected = {
        "BATTERY_IMPORT": "BUY_ALLOWED",
        "SELL_BAT": "ALLOWED",
        "PV_CWU": "ALLOW",
        "PV_EV": "ALLOW",
        "HP_HEAT_DHW": "ON",
    }.get(process_name)
    return expected is not None and str(row.get("decision") or "").upper() == expected


def flexible_process_is_allowed(decision_rows: list[dict], process_name: str) -> bool:
    """Honor the PPD's explicit ALLOW/BLOCK status and eligibility."""
    for row in decision_rows:
        if row.get("process_name") == process_name:
            return process_decision_is_allowed(row, process_name)
    return False


def flexible_surplus_runtime_decisions(
        *, pv_power_w, load_power_w, battery_charge_power_w, ev_power_w,
        pv_cwu_on, live_soc_pct, target_soc_pct, cwu_allowed: bool,
        ev_allowed: bool, cwu_threshold_kw: float, ev_threshold_kw: float,
        hysteresis_ratio: float = 0.80) -> dict:
    """Gate flexible PV loads from live surplus without feeding SOC planning.

    PV_CWU and PV_EV remain outside native load and every SOC calculation.
    Flexible PV loads open only at physical full SOC (100%); soc_target alone
    is not sufficient. The target argument is retained for caller compatibility.
    Existing flexible consumption is added back to inverter load before priority
    priority is reapplied, preventing immediate ON/OFF oscillation.
    """
    required = (pv_power_w, load_power_w, live_soc_pct, target_soc_pct)
    if any(value is None for value in required):
        return {"pv_cwu": False, "pv_ev": False,
                "reason": "LIVE_SURPLUS_DATA_UNAVAILABLE", "surplus_kw": None}
    if float(live_soc_pct) + 0.01 < 100.0:
        return {"pv_cwu": False, "pv_ev": False,
                "reason": "LIVE_SOC_BELOW_100_PERCENT", "surplus_kw": None}
    ratio = max(0.0, min(1.0, float(hysteresis_ratio)))
    cwu_threshold = max(0.0, float(cwu_threshold_kw))
    ev_threshold = max(0.0, float(ev_threshold_kw))
    ev_running_kw = max(0.0, float(ev_power_w or 0.0) / 1000.0)
    cwu_running = bool(pv_cwu_on)
    # inverter_load already contains running flexible consumers; add them back
    # to reconstruct the surplus which existed before CWU/EV allocation.
    # Until full SOC the gate above reserves available PV for the battery.
    # At 100%, flexible consumers take priority over PV export/curtailment.
    pre_flexible_kw = (
        float(pv_power_w) - float(load_power_w)
    ) / 1000.0 + ev_running_kw + (cwu_threshold if cwu_running else 0.0)
    cwu_required = cwu_threshold * (ratio if cwu_running else 1.0)
    cwu_on = bool(cwu_allowed and pre_flexible_kw + 1e-9 >= cwu_required)
    after_cwu = max(0.0, pre_flexible_kw - (cwu_threshold if cwu_on else 0.0))
    ev_running = ev_running_kw > 0.10
    ev_required = ev_threshold * (ratio if ev_running else 1.0)
    ev_on = bool(ev_allowed and after_cwu + 1e-9 >= ev_required)
    return {
        "pv_cwu": cwu_on, "pv_ev": ev_on,
        "reason": "LIVE_SURPLUS_PRIORITY",
        "surplus_kw": round(pre_flexible_kw, 3),
        "after_cwu_kw": round(after_cwu, 3),
        "battery_charge_kw_observed": (
            None if battery_charge_power_w is None
            else round(max(0.0, float(battery_charge_power_w)) / 1000.0, 3)),
    }


def flexible_command_plan_version(plan_run_id, ppd_run_id, revision, decision) -> str:
    """Return a stable live-transition key that fits commands.plan_version."""
    value = ":".join((str(plan_run_id)[:16], str(ppd_run_id or "NO_PPD")[:16],
                      str(revision or "base")[:16], "FLEX", str(decision)))
    if len(value) > 80:
        raise RuntimeError("FLEX_PLAN_VERSION_TOO_LONG")
    return value


@dataclass(frozen=True)
class ExecutorAdapters:
    options: dict
    operational_settings: dict
    runtime_settings_path: Path
    lock: Any
    state: dict
    record_event: Callable
    local_now: Callable
    db: Callable
    slot_start: Callable
    tou_program_snapshot: Callable
    active_tou_program: Callable
    number: Callable
    ha_state: Callable
    ha_service_response: Callable
    config_settings: dict | None = None


def build_executor(a: ExecutorAdapters):
    OPTIONS, OPERATIONAL_SETTINGS = a.options, a.operational_settings
    CONFIG_SETTINGS = {**hp_settings(), **(a.config_settings or {})}

    process_script_keys = {
        "BATTERY_IMPORT": {"ON": "executor_battery_import_on_script", "OFF": "executor_battery_import_off_script"},
        "SELL_BAT": {"ON": "executor_battery_export_on_script", "OFF": "executor_battery_export_off_script"},
        "PV_CWU": {"ON": "executor_pv_cwu_on_script", "OFF": "executor_pv_cwu_off_script"},
        "PV_EV": {"ON": "executor_pv_ev_on_script", "OFF": "executor_pv_ev_off_script"},
        "HP_HEAT_DHW": {"ON": "executor_hp_heat_dhw_on_script", "OFF": "executor_hp_heat_dhw_off_script"},
    }

    def configured_service_map() -> dict:
        """Return explicit script settings, with the legacy JSON as migration fallback."""
        try:
            legacy = json.loads(str(OPTIONS.get("connector_service_map_json") or "{}"))
        except json.JSONDecodeError:
            legacy = {}
        service_map = {}
        for process, states in process_script_keys.items():
            service_map[process] = {}
            for state, key in states.items():
                explicit = str(OPTIONS.get(key) or "").strip()
                legacy_process = "BATTERY_EXPORT" if process == "SELL_BAT" else process
                service_map[process][state] = (explicit
                    or legacy.get(process, {}).get(state)
                    or legacy.get(legacy_process, {}).get(state))
        return service_map
    RUNTIME_SETTINGS_PATH, LOCK, STATE = a.runtime_settings_path, a.lock, a.state
    record_event, local_now, db, slot_start = a.record_event, a.local_now, a.db, a.slot_start
    tou_program_snapshot, active_tou_program = a.tou_program_snapshot, a.active_tou_program
    number, ha_state, ha_service_response = a.number, a.ha_state, a.ha_service_response
    program_restore_path = RUNTIME_SETTINGS_PATH.with_name("battery_program_soc_restore.json")

    def read_program_restore() -> dict[str, bool]:
        try:
            payload = json.loads(program_restore_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return {}
        # Older files stored the SOC value at the time of the override. Treat
        # those values only as markers: the current configuration owns SOC.
        if not isinstance(payload, dict):
            return {}
        return {str(key): True for key in payload
                if str(key) in {str(program) for program in range(1, 7)}}

    def write_program_restore(payload: dict[str, bool]) -> None:
        temporary = program_restore_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, program_restore_path)

    def set_active_program_target(now: datetime, target_pct: float) -> dict:
        """Persist the original TOU target, then apply the quantitative plan target."""
        program = active_tou_program(now, tou_program_snapshot())
        if not program:
            raise RuntimeError("ACTIVE_TOU_PROGRAM_UNAVAILABLE")
        program_number = int(program["program"])
        entity_id = f"number.inverter_program_{program_number}_soc"
        live_value = number(ha_state(entity_id))
        if live_value is None:
            raise RuntimeError("ACTIVE_TOU_SOC_UNAVAILABLE")
        restore = read_program_restore()
        configured_baselines = deye_program_soc_baselines(OPTIONS)
        configured_original = configured_baselines[str(program_number)]
        restore[str(program_number)] = True
        write_program_restore(restore)
        requested = max(0.0, min(100.0, float(target_pct)))
        if round(float(live_value)) == round(requested):
            return {"program": program_number, "entity_id": entity_id,
                    "original_soc_pct": float(configured_original),
                    "target_soc_pct": round(requested), "already_set": True}
        response = ha_service_response("number", "set_value", {
            "entity_id": entity_id, "value": round(requested),
        })
        if response is None:
            raise RuntimeError("ACTIVE_TOU_SOC_WRITE_FAILED")
        return {"program": program_number, "entity_id": entity_id,
                "original_soc_pct": float(configured_original),
                "target_soc_pct": round(requested)}

    def set_active_program_charging(now: datetime, option: str) -> dict:
        """Set the active Deye TOU program charging source explicitly."""
        program = active_tou_program(now, tou_program_snapshot())
        if not program:
            raise RuntimeError("ACTIVE_TOU_PROGRAM_UNAVAILABLE")
        program_number = int(program["program"])
        entity_id = f"select.inverter_program_{program_number}_charging"
        response = ha_service_response("select", "select_option", {
            "entity_id": entity_id, "option": option,
        })
        if response is None:
            raise RuntimeError("ACTIVE_TOU_CHARGING_WRITE_FAILED")
        return {"program": program_number, "entity_id": entity_id, "option": option}

    def set_all_program_targets(target_pct: float) -> list[dict]:
        """Apply the active BUY target to all six Deye TOU programs."""
        requested = max(0.0, min(100.0, float(target_pct)))
        restore = read_program_restore()
        restore.update({str(program): True for program in range(1, 7)})
        write_program_restore(restore)
        updates, failed = [], []
        for program in range(1, 7):
            entity_id = f"number.inverter_program_{program}_soc"
            response = ha_service_response("number", "set_value", {
                "entity_id": entity_id, "value": round(requested),
            })
            if response is None:
                failed.append(str(program))
            else:
                updates.append({"program": program, "entity_id": entity_id,
                                "target_soc_pct": round(requested)})
        if failed:
            raise RuntimeError("TOU_SOC_WRITE_FAILED:" + ",".join(failed))
        return updates

    def set_all_program_charging(option: str) -> list[dict]:
        """Set the charging source on every Deye TOU program."""
        updates, failed = [], []
        for program in range(1, 7):
            entity_id = f"select.inverter_program_{program}_charging"
            response = ha_service_response("select", "select_option", {
                "entity_id": entity_id, "option": option,
            })
            if response is None:
                failed.append(str(program))
            else:
                updates.append({"program": program, "entity_id": entity_id,
                                "option": option})
        if failed:
            raise RuntimeError("TOU_CHARGING_WRITE_FAILED:" + ",".join(failed))
        return updates

    def restore_program_targets(all_programs: bool = False, exclude_program=None) -> list[dict]:
        """Restore configured TOU targets; retain failed entries for retry."""
        restore = read_program_restore()
        if all_programs:
            restore.update({str(program): True for program in range(1, 7)})
        restored, pending = [], {}
        baselines = deye_program_soc_baselines(OPTIONS)
        for program_number in restore:
            if program_number == str(exclude_program):
                pending[program_number] = True
                continue
            original = float(baselines[program_number])
            entity_id = f"number.inverter_program_{int(program_number)}_soc"
            response = ha_service_response("number", "set_value", {
                "entity_id": entity_id, "value": round(float(original)),
            })
            if response is None:
                pending[program_number] = True
            else:
                restored.append({"program": int(program_number),
                                 "entity_id": entity_id,
                                 "restored_soc_pct": float(original)})
        write_program_restore(pending)
        return restored

    def restore_program_targets_if_idle(exclude_program=None) -> list[dict]:
        """Restore only after Deye confirms that neither grid charge nor export is active."""
        grid_state = ha_state("switch.inverter_battery_grid_charging") or {}
        mode_state = ha_state("select.inverter_work_mode") or {}
        grid_off = str(grid_state.get("state") or "").lower() == "off"
        export_off = str(mode_state.get("state") or "") != "Export First"
        restore = read_program_restore()
        program_grid_disabled = all(
            str((ha_state(f"select.inverter_program_{int(program)}_charging") or {}).get("state") or "") == "Disabled"
            for program in restore
        )
        if not (grid_off and export_off and program_grid_disabled):
            return []
        return restore_program_targets(exclude_program=exclude_program)

    def apply_economic_grid_feed(plan, now, current_slot):
        """Keep the battery available while the current plan supplies only load from grid."""
        grid = ha_state("switch.inverter_battery_grid_charging") or {}
        mode = ha_state("select.inverter_work_mode") or {}
        if grid.get("state") != "off" or mode.get("state") in (None, "unknown", "unavailable", "Export First"):
            record_event("economic_grid_feed_blocked", "executor",
                         {"slot_start": str(current_slot), "reason": "CHARGING_OR_EXPORT_NOT_CLEARED"},
                         "WARNING")
            return
        try:
            program = active_tou_program(now, tou_program_snapshot())
            if not program:
                raise RuntimeError("ACTIVE_TOU_PROGRAM_UNAVAILABLE")
            program_id = int(program["program"])
            charging = ha_state(f"select.inverter_program_{program_id}_charging") or {}
            if charging.get("state") != "Disabled":
                set_active_program_charging(now, "Disabled")
            # Clear a previous TOU program at a boundary while leaving the
            # current one in the existing restart-safe restore registry.
            restore = read_program_restore()
            old_programs = {key: pending for key, pending in restore.items() if key != str(program_id)}
            if old_programs:
                restore_program_targets_if_idle(exclude_program=program_id)
            result = set_active_program_target(now, 100)
            if not result.get("already_set"):
                record_event("economic_grid_feed_applied", "executor", {
                    **result, "slot_start": str(current_slot), "plan_run_id": plan.get("plan_run_id"),
                })
        except RuntimeError as exc:
            record_event("economic_grid_feed_failed", "executor",
                         {"slot_start": str(current_slot), "reason": str(exc)}, "ERROR")

    def apply_planned_tou_bridge_override(cur, now: datetime,
                                          current_slot: datetime) -> dict | None:
        """Let native load follow a proven program-5/6 bridge to a near BUY."""
        grid_state = ha_state("switch.inverter_battery_grid_charging") or {}
        mode_state = ha_state("select.inverter_work_mode") or {}
        if (str(grid_state.get("state") or "").lower() == "on"
                or str(mode_state.get("state") or "") == "Export First"):
            return None
        program = active_tou_program(now, tou_program_snapshot())
        if not program or int(program["program"]) not in {5, 6}:
            restore_program_targets_if_idle()
            return None
        cur.execute("""SELECT plan_run_id,local_day,soc_end_plan_pct,soc_required_pct
          FROM ems_gpt_slots WHERE slot_start=%s AND plan_stage='PUBLISHED'
          LIMIT 1""", (current_slot,))
        plan = cur.fetchone() or {}
        plan_run_id = plan.get("plan_run_id")
        local_day = plan.get("local_day")
        target = scalar_number(plan.get("soc_end_plan_pct"))
        if not plan_run_id or local_day is None or target is None:
            restore_program_targets_if_idle()
            return None
        deadline = current_slot + timedelta(minutes=max(
            15, int(OPTIONS.get("tou_bridge_override_max_minutes", 180))))
        threshold = float(OPTIONS.get("planned_flow_threshold_kwh", 0.02))
        cur.execute("""SELECT slot_start FROM ems_gpt_slots
          WHERE plan_run_id=%s AND plan_stage='PUBLISHED' AND local_day=%s
            AND slot_start>%s AND slot_start<=%s AND planned_buy_kwh>%s
          ORDER BY slot_start LIMIT 1""",
          (plan_run_id, local_day, current_slot, deadline, threshold))
        next_buy = cur.fetchone()
        cur.execute("""SELECT soc_end_plan_pct,soc_required_pct FROM ems_gpt_slots
          WHERE plan_run_id=%s AND plan_stage='PUBLISHED' AND local_day=%s
          ORDER BY slot_start DESC LIMIT 1""", (plan_run_id, local_day))
        day_close = cur.fetchone() or {}
        close_end = scalar_number(day_close.get("soc_end_plan_pct"))
        close_required = scalar_number(day_close.get("soc_required_pct"))
        close_safe = (close_end is not None and close_required is not None
                      and close_end + 0.01 >= close_required)
        if not next_buy or not close_safe:
            restore_program_targets_if_idle()
            return None
        try:
            baseline = deye_program_soc_baselines(OPTIONS)[str(int(program["program"]))]
        except (KeyError, RuntimeError):
            restore_program_targets_if_idle()
            return None
        requested = max(float(OPTIONS.get("battery_min_soc_pct", 15.0)),
                        min(baseline, math.ceil(target - 1e-9)))
        if requested >= baseline - 0.01:
            restore_program_targets_if_idle()
            return None
        set_active_program_charging(now, "Disabled")
        update = set_active_program_target(now, requested)
        record_event("tou_native_load_bridge_override", "executor", {
            **update, "slot_start": str(current_slot),
            "next_buy_slot": str(next_buy["slot_start"]),
            "daily_close_soc_pct": close_end,
            "daily_required_soc_pct": close_required,
        })
        return update

    def settings_payload() -> dict:
        result = {key: {"value": float(OPTIONS[key]), "min": spec[0], "max": spec[1],
                        "step": 0.01, "type": "number", "label": spec[2], "group": spec[3]}
                  for key, spec in OPERATIONAL_SETTINGS.items()
                  if key not in LEGACY_FIELDS.values()}
        for key, spec in CONFIG_SETTINGS.items():
            value = OPTIONS.get(key)
            if key == SEASON_KEY:
                value = OPTIONS.get(key, "shoulder")
            elif spec.get("hp_profile_field"):
                value = hp_value(OPTIONS, *spec["hp_profile_field"])
            result[key] = {**spec, "value": value}
        return result
    
    
    def update_operational_settings(payload: dict) -> dict:
        changed = {}
        for key, raw in payload.items():
            if key not in OPERATIONAL_SETTINGS and key not in CONFIG_SETTINGS:
                raise ValueError(f"unknown setting: {key}")
            if key in OPERATIONAL_SETTINGS:
                low, high, _, _ = OPERATIONAL_SETTINGS[key]
                value = float(raw)
                if not low <= value <= high:
                    raise ValueError(f"{key} must be between {low} and {high}")
            else:
                spec = CONFIG_SETTINGS[key]
                setting_type = spec["type"]
                if setting_type == "boolean":
                    if not isinstance(raw, bool):
                        raise ValueError(f"{key} must be boolean")
                    value = raw
                elif setting_type == "number":
                    value = float(raw)
                    if not float(spec["min"]) <= value <= float(spec["max"]):
                        raise ValueError(f"{key} must be between {spec['min']} and {spec['max']}")
                    if float(spec.get("step", 0.01)).is_integer():
                        value = int(value)
                elif setting_type == "select":
                    value = str(raw)
                    if value not in spec["options"]:
                        raise ValueError(f"{key} has invalid option")
                else:
                    value = str(raw).strip()
                    if setting_type == "time":
                        try:
                            hour, minute = (int(part) for part in value.split(":"))
                        except (TypeError, ValueError):
                            raise ValueError(f"{key} must use HH:MM")
                        if not (0 <= hour <= 23 and 0 <= minute <= 59):
                            raise ValueError(f"{key} must use HH:MM")
                        value = f"{hour:02d}:{minute:02d}"
                    elif setting_type == "entity" and value and "." not in value:
                        raise ValueError(f"{key} must be an entity_id")
            changed[key] = value
        if not changed:
            raise ValueError("no settings supplied")
        current = {}
        try:
            current = json.loads(RUNTIME_SETTINGS_PATH.read_text(encoding="utf-8"))
        except FileNotFoundError:
            pass
        candidate = {**OPTIONS, **current, **changed}
        for season in SEASONS:
            if SEASON_KEY in changed or any(key.startswith(f"hp_{season}_") for key in changed):
                validate_heating_profile(candidate, season)
        history_weight_keys = (
            "soc_target_history_weight_7d_pct",
            "soc_target_history_weight_14d_pct",
            "soc_target_history_weight_28d_pct",
        )
        history_weight_sum = sum(float(candidate.get(key, 0.0)) for key in history_weight_keys)
        if (any(key in changed for key in history_weight_keys)
                and abs(history_weight_sum - 100.0) > 0.001):
            raise ValueError("Wagi końcowego SOC 7/14/28 dni muszą sumować się do 100%")
        if candidate.get("backup_enabled"):
            local_path = str(candidate.get("backup_local_directory") or "")
            omv_path = str(candidate.get("backup_omv_directory") or "")
            if not (local_path == "/backup" or local_path.startswith("/backup/")):
                raise ValueError("backup_local_directory must be under /backup")
            if not (omv_path == "/media" or omv_path.startswith("/media/")):
                raise ValueError("backup_omv_directory must be under /media")
            if local_path == omv_path:
                raise ValueError("local and OMV backup directories must differ")
        for appliance in ("dishwasher", "large_fridge", "small_fridge", "freezer", "washer", "dryer"):
            prefix = f"appliance_{appliance}_"
            if candidate.get(prefix + "enabled") and not str(candidate.get(prefix + "energy_entity") or "").strip():
                raise ValueError(f"{prefix}energy_entity is required when enabled")
        current.update(changed)
        temporary = RUNTIME_SETTINGS_PATH.with_suffix(".tmp")
        temporary.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, RUNTIME_SETTINGS_PATH)
        with LOCK:
            OPTIONS.update(changed)
        record_event("operational_settings_updated", "core", {"changed": changed})
        return {"changed": changed, "settings": settings_payload()}
    
    
    def update_executor_mode(payload: dict, requested_by: str = "operator") -> dict:
        requested = str(payload.get("mode", "")).upper()
        if requested not in {"LIVE", "OFF"}:
            raise ValueError("mode must be LIVE or OFF")
        if requested == "LIVE":
            if payload.get("confirmation") != "EMS_CONNECTOR_ACCEPTED":
                raise ValueError("explicit executor confirmation required")
            service_map = configured_service_map()
            missing = [p for p in PROCESS_NAMES if not all(
                isinstance(service_map.get(p, {}).get(state), str)
                and service_map[p][state].startswith("script.")
                for state in ("ON", "OFF")
            )]
            if missing:
                raise ValueError("missing safe script mapping: " + ", ".join(missing))
            changed = {
                "executor_enabled": True,
                "executor_dry_run": False,
                "executor_activation_ack": "EMS_CONNECTOR_ACCEPTED",
            }
            state = "LIVE"
        else:
            changed = {
                "executor_enabled": False,
                "executor_dry_run": True,
                "executor_activation_ack": "",
            }
            state = "OFF"
        try:
            current = json.loads(RUNTIME_SETTINGS_PATH.read_text(encoding="utf-8"))
        except FileNotFoundError:
            current = {}
        current.update(changed)
        temporary = RUNTIME_SETTINGS_PATH.with_suffix(".tmp")
        temporary.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, RUNTIME_SETTINGS_PATH)
        with LOCK:
            OPTIONS.update(changed)
            STATE["executor"] = state
            STATE["modules"]["executor"] = state
        record_event("executor_mode_updated", "executor", {
            "mode": state, "requested_by": requested_by
        }, "WARNING" if state == "LIVE" else "INFO")
        return {"mode": state}
    
    
    PROCESS_NAMES = ("BATTERY_IMPORT", "SELL_BAT", "PV_CWU", "PV_EV", "HP_HEAT_DHW")
    # Reserved management contract.  It is deliberately excluded from
    # PROCESS_NAMES until the summer control policy and safe scripts exist.
    FUTURE_PROCESS_NAMES = ("COOL_DHW",)
    OVERRIDE_STATES = ("AUTO", "FORCE_ON", "FORCE_OFF")
    
    
    def enable_production_on_startup() -> dict:
        """Start LIVE when the complete guarded script connector is available."""
        service_map = configured_service_map()
        missing = [p for p in PROCESS_NAMES if not all(
            isinstance(service_map.get(p, {}).get(state), str)
            and service_map[p][state].startswith("script.")
            for state in ("ON", "OFF")
        )]
        configured_enabled = bool(OPTIONS.get("executor_enabled", False))
        live = configured_enabled and not missing
        changed = {
            "executor_enabled": live,
            "executor_dry_run": not live,
            "executor_activation_ack": "EMS_CONNECTOR_ACCEPTED" if live else "",
        }
        state = "LIVE" if live else "OFF"
        try:
            current = json.loads(RUNTIME_SETTINGS_PATH.read_text(encoding="utf-8"))
        except FileNotFoundError:
            current = {}
        current.update(changed)
        temporary = RUNTIME_SETTINGS_PATH.with_suffix(".tmp")
        temporary.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, RUNTIME_SETTINGS_PATH)
        with LOCK:
            OPTIONS.update(changed)
            STATE["executor"] = state
            STATE["modules"]["executor"] = state
        return {"mode": state, "missing_safe_script_mappings": missing}
    
    
    def update_process_override(payload: dict, requested_by: str = "operator") -> dict:
        process = str(payload.get("process") or "").upper()
        requested = str(payload.get("state") or "").upper()
        if process not in PROCESS_NAMES:
            raise ValueError("unknown process")
        if requested not in OVERRIDE_STATES:
            raise ValueError("state must be AUTO, FORCE_ON or FORCE_OFF")
        reason = str(payload.get("reason") or "operator panel")[:1000]
        now = local_now().replace(tzinfo=None)
        indefinite_override = requested in {"FORCE_ON", "FORCE_OFF"}
        override_until = datetime(9999, 12, 31, 23, 59, 59)
        with db() as conn, conn.cursor() as cur:
            cur.execute("""UPDATE ems_gpt_core_process_overrides SET status='CANCELLED',cancelled_at=NOW(6)
              WHERE process_name=%s AND status='ACTIVE'""", (process,))
            if requested == "AUTO":
                override_id = None
            else:
                override_id = str(uuid.uuid4())
                cur.execute("""INSERT INTO ems_gpt_core_process_overrides
                  (override_id,process_name,requested_state,requested_at,valid_from,valid_until,
                   requested_by,reason,status) VALUES(%s,%s,%s,NOW(6),%s,%s,%s,%s,'ACTIVE')""",
                  (override_id, process, requested, now, override_until, requested_by[:100], reason))
        control_revision = uuid.uuid4().hex
        try:
            runtime_settings = json.loads(RUNTIME_SETTINGS_PATH.read_text(encoding="utf-8"))
        except FileNotFoundError:
            runtime_settings = {}
        runtime_settings["_process_control_revision"] = control_revision
        temporary = RUNTIME_SETTINGS_PATH.with_suffix(".tmp")
        temporary.write_text(json.dumps(runtime_settings, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, RUNTIME_SETTINGS_PATH)
        with LOCK:
            OPTIONS["_process_control_revision"] = control_revision
        result = {"process": process, "state": requested, "override_id": override_id,
                  "valid_until": override_until if override_id and not indefinite_override else None,
                  "indefinite": bool(override_id and indefinite_override)}
        record_event("process_override_updated", "operator", result)
        return result
    
    
    def expire_process_overrides() -> int:
        with db() as conn, conn.cursor() as cur:
            cur.execute("""UPDATE ems_gpt_core_process_overrides SET status='EXPIRED'
              WHERE status='ACTIVE' AND valid_until<=NOW(6)""")
            expired = cur.rowcount
        if expired:
            record_event("process_overrides_expired", "operator", {"count": expired})
        return expired
    
    
    def expire_stale_commands() -> int:
        """Close every unacknowledged command after TTL, including already dispatched rows."""
        with db() as conn, conn.cursor() as cur:
            cur.execute("""UPDATE ems_gpt_core_commands SET status='EXPIRED',
              acknowledgement_json=COALESCE(acknowledgement_json,JSON_OBJECT('reason','TTL_EXPIRED'))
              WHERE status IN ('READY_FOR_CONNECTOR','DISPATCHED','ACCEPTED') AND expires_at<=NOW(6)""")
            expired = cur.rowcount
        if expired:
            record_event("commands_expired", "executor", {"count": expired})
        return expired
    
    
    def externally_started_hp_is_running(cur, now: datetime) -> bool:
        """Return true only for a fresh compressor run not initiated by EMS.
    
        A FORCE_OFF override always remains authoritative and is handled by the
        caller.  Requiring compressor frequency avoids treating standby power as
        an external heating cycle.  A recent EMS ON command keeps ownership with
        EMS, so the planned end of an automatic cycle can still issue OFF.
        """
        cur.execute("""SELECT hp_compressor_frequency_hz,captured_at
          FROM ems_gpt_telemetry_snapshots
          WHERE captured_at>=%s ORDER BY captured_at DESC LIMIT 1""",
          (now - timedelta(minutes=3),))
        sample = cur.fetchone()
        if not sample or float(sample.get("hp_compressor_frequency_hz") or 0) <= 0:
            return False
        cur.execute("""SELECT decision,created_at FROM ems_gpt_core_commands
          WHERE process_name='HP_HEAT_DHW' AND status<>'DRY_RUN'
          ORDER BY created_at DESC LIMIT 1""")
        command = cur.fetchone()
        return not (command and command.get("decision") == "ON"
                    and command.get("created_at") >= now - timedelta(minutes=30))
    
    
    def fallback_import_authorization(cur, now, start):
        cur.execute("""SELECT s.*,r.status published_run_status,
          o.requested_state,o.override_id FROM ems_gpt_slots s
          LEFT JOIN ems_gpt_plan_runs r ON r.run_id=s.plan_run_id
          LEFT JOIN ems_gpt_core_process_overrides o
            ON o.process_name='BATTERY_IMPORT' AND o.status='ACTIVE'
            AND o.valid_from<=%s AND o.valid_until>%s
          WHERE s.slot_start=%s LIMIT 1""", (now,now,start))
        plan = cur.fetchone() or {}
        max_age = max(30,int(OPTIONS.get('telemetry_degraded_seconds',120)))
        cur.execute("""SELECT soc_pct,captured_at FROM ems_gpt_telemetry_snapshots
          WHERE captured_at>=%s AND captured_at<=%s ORDER BY captured_at DESC LIMIT 1""",
          (now-timedelta(seconds=max_age),now))
        live = cur.fetchone() or {}
        reason = fallback_import_reason(plan,live,now,start,
            int(OPTIONS.get('slot_minutes',15)),
            float(OPTIONS.get('planned_flow_threshold_kwh',.02)),max_age)
        return plan,live,reason

    def stage_fallback_battery(cur, now, start, slot_id, dry_run, failure):
        plan,live,reason = fallback_import_authorization(cur,now,start)
        decision = 'OFF' if reason else 'ON'
        run_id = str(plan.get('plan_run_id') or 'NO_PLAN')
        # Reuse an active intent, but permit recovery after OFF/stale telemetry
        # or a failed command instead of permanently deduplicating a retry.
        cur.execute("""SELECT * FROM ems_gpt_core_commands WHERE slot_start=%s
          AND process_name='BATTERY_IMPORT' AND source='PLAN_FALLBACK'
          ORDER BY created_at DESC,command_id DESC LIMIT 1""", (start,))
        previous = cur.fetchone() or {}
        same = (previous.get('decision') == decision
            and str(previous.get('plan_version') or '').split(':',1)[0] == run_id
            and previous.get('status') in ('READY_FOR_CONNECTOR','DISPATCHED','ACCEPTED','EXECUTED','DRY_RUN')
            and previous.get('expires_at') is not None and previous['expires_at'] > now)
        version = previous['plan_version'] if same else run_id+':FB:'+str(uuid.uuid4())[:12]
        cur.execute("""UPDATE ems_gpt_core_commands SET status='REJECTED',acknowledgement_json=%s
          WHERE slot_start=%s AND process_name='BATTERY_IMPORT'
            AND status='READY_FOR_CONNECTOR' AND plan_version<>%s""",
          (json.dumps({'reason':'CURRENT_FALLBACK_AUTHORIZATION'}),start,version))
        cur.execute("""UPDATE ems_gpt_core_commands SET status=%s
          WHERE slot_start=%s AND source='PLAN_FALLBACK' AND process_name='SELL_BAT'
            AND decision='OFF' AND status='FAILED' AND expires_at>%s""",
          ('DRY_RUN' if dry_run else 'READY_FOR_CONNECTOR',start,now))
        safety = dict(executor_enabled=True,dry_run=dry_run,connector_required=True,
            soc_programs_1_6_write_allowed=True,soc_restore_required=True,
            planner_failure=str(failure)[:500],plan_run_id=plan.get('plan_run_id'),
            fallback_reason=reason or 'CONTINUE_ACCEPTED_BUY',
            target_soc_pct=plan.get('soc_charge_target_pct'),live_soc_pct=live.get('soc_pct'),
            override_id=plan.get('override_id'))
        staged = 0
        for process,state,revision in (
                ('BATTERY_IMPORT',decision,version),
                ('SELL_BAT','OFF',version+':SELL_OFF')):
            if process == 'BATTERY_IMPORT' and same:
                continue
            cur.execute("""INSERT IGNORE INTO ems_gpt_core_commands
              (command_id,slot_start,slot_id,process_name,decision,plan_version,
               created_at,expires_at,source,status,safety_json)
              VALUES(%s,%s,%s,%s,%s,%s,NOW(6),%s,'PLAN_FALLBACK',%s,%s)""",
              (str(uuid.uuid4()),start,slot_id,process,state,revision,
               start+timedelta(minutes=int(OPTIONS.get('slot_minutes',15))),
               'DRY_RUN' if dry_run else 'READY_FOR_CONNECTOR',json.dumps(safety)))
            staged += max(0,int(cur.rowcount))
        if staged:
            record_event('published_buy_fallback','executor',{
                'slot_start':str(start),'plan_run_id':plan.get('plan_run_id'),
                'decision':decision,'reason':reason or 'CONTINUE_ACCEPTED_BUY',
                'target_soc_pct':plan.get('soc_charge_target_pct'),
                'live_soc_pct':live.get('soc_pct'),'failure':str(failure)[:500]},
                'WARNING' if reason else 'INFO')
        return staged

    def stage_hp_comfort(cur, now, start, end, slot_id, dry_run):
        # Comfort has its own committed schedule, independent of BUY/SELL.
        cur.execute("""SELECT * FROM ems_gpt_hp_schedule
          WHERE slot_start=%s LIMIT 1""", (start,))
        hp = cur.fetchone() or {}
        if 'heat_enabled' in hp:
            cur.execute("""SELECT requested_state,override_id
              FROM ems_gpt_core_process_overrides
              WHERE process_name='HP_HEAT_DHW' AND status='ACTIVE'
                AND valid_from<=%s AND valid_until>%s LIMIT 1""", (now, now))
            override = cur.fetchone() or {}
            requested = override.get('requested_state')
            heat = (True if requested == 'FORCE_ON' else False
                    if requested == 'FORCE_OFF' else database_bool(hp['heat_enabled'], 'heat_enabled'))
            hp_decision = 'ON' if heat else 'OFF'
            hp_version = str(hp['schedule_id'])+':'+hp_decision+':'+str(override.get('override_id') or 'AUTO')
            hp_safety = {
                'executor_enabled': True, 'dry_run': dry_run, 'connector_required': True,
                'soc_programs_1_6_write_allowed': False, 'soc_restore_required': False,
                'independent_hp': True, 'override_id': override.get('override_id'),
            }
            hp['effective_heat'] = heat and hp_schedule_details(hp).get("mode") != DHW_MODE
            cur.execute("""UPDATE ems_gpt_core_commands SET status='REJECTED',
              acknowledgement_json=%s WHERE slot_start=%s
              AND process_name='HP_HEAT_DHW' AND status='READY_FOR_CONNECTOR'
              AND plan_version<>%s""",
              (json.dumps({'reason':'INDEPENDENT_HP_SCHEDULE'}), start, hp_version))
            cur.execute("""INSERT IGNORE INTO ems_gpt_core_commands
              (command_id,slot_start,slot_id,process_name,decision,plan_version,
               created_at,expires_at,source,status,safety_json)
              VALUES(%s,%s,%s,'HP_HEAT_DHW',%s,%s,NOW(6),%s,'HP_COMFORT',%s,%s)""",
              (str(uuid.uuid4()), start, slot_id, hp_decision,
               hp_version,
               end, 'DRY_RUN' if dry_run else 'READY_FOR_CONNECTOR', json.dumps(hp_safety)))
            return max(0, int(cur.rowcount)), hp
        cur.execute("""UPDATE ems_gpt_core_commands SET status='REJECTED',
          acknowledgement_json=%s WHERE slot_start=%s
          AND process_name='HP_HEAT_DHW' AND status='READY_FOR_CONNECTOR'""",
          (json.dumps({'reason':'HP_SCHEDULE_MISSING_PRESERVE_STATE'}), start))
        record_event('hp_independent_schedule_missing', 'executor', {
            'slot_start':str(start), 'action':'PRESERVE_DEVICE_STATE',
            'dhw':'NOT_DISABLED'}, 'ERROR')
        return 0, hp


    def stage_executor_commands() -> dict:
        """Build auditable commands; never call HA unless the guarded executor is explicitly enabled."""
        if not bool(OPTIONS.get("executor_enabled", False)):
            with LOCK:
                STATE["executor"] = "OFF"
                STATE["modules"]["executor"] = "OFF"
            return {"status": "OFF", "staged": 0}
        dry_run = bool(OPTIONS.get("executor_dry_run", True))
        live_accepted = OPTIONS.get("executor_activation_ack") == "EMS_CONNECTOR_ACCEPTED"
        if not dry_run and not live_accepted:
            with LOCK:
                STATE["executor"] = "ACTIVATION_ACK_REQUIRED"
                STATE["modules"]["executor"] = "ACTIVATION_ACK_REQUIRED"
            return {"status": "ACTIVATION_ACK_REQUIRED", "staged": 0}
        now = local_now().replace(tzinfo=None)
        start = slot_start().replace(tzinfo=None)
        end = start + timedelta(minutes=int(OPTIONS.get("slot_minutes", 15)) + 1)
        staged = 0
        with LOCK:
            planner_failure = (STATE.get("planner_failure_latched")
                               or STATE.get("ppd_failure_latched"))
        with db() as conn, conn.cursor() as cur:
            if planner_failure:
                # Do not execute stale PPD from the last published plan after
                # the planner/PPD has failed. Stage explicit OFF commands for
                # flexible PV loads. HP follows its independent comfort schedule.
                cur.execute("SELECT slot_id FROM ems_gpt_slots WHERE slot_start=%s LIMIT 1",
                            (start,))
                slot = cur.fetchone() or {}
                slot_id = slot.get("slot_id")
                if not slot_id:
                    record_event("planner_failure_failsafe_missing_slot", "executor", {
                        "slot_start": str(start), "error": str(planner_failure),
                    }, "CRITICAL")
                    return {"status": "PLANNER_FAILURE_FAIL_SAFE_SLOT_MISSING", "staged": 0}
                cur.execute("""UPDATE ems_gpt_core_commands SET status='REJECTED',
                  acknowledgement_json=%s
                  WHERE slot_start=%s AND process_name IN ('PV_CWU','PV_EV','SELL_BAT')
                    AND decision='ON' AND status='READY_FOR_CONNECTOR'""",
                  (json.dumps({"reason": "PLANNER_FAILURE_FAIL_SAFE"}), start))
                plan_version = "PLANNER_FAIL_SAFE:" + start.strftime("%Y%m%dT%H%M")
                safety = json.dumps({
                    "executor_enabled": True, "dry_run": dry_run,
                    "connector_required": True,
                    "soc_programs_1_6_write_allowed": False,
                    "soc_restore_required": False,
                    "planner_failure": str(planner_failure)[:500],
                    "fail_safe": True,
                })
                for process in ("PV_CWU", "PV_EV"):
                    cur.execute("""INSERT IGNORE INTO ems_gpt_core_commands
                      (command_id,slot_start,slot_id,process_name,decision,plan_version,
                       created_at,expires_at,source,status,safety_json)
                      VALUES(%s,%s,%s,%s,'OFF',%s,NOW(6),%s,'PLANNER_FAIL_SAFE',%s,%s)""",
                      (str(uuid.uuid4()), start, slot_id, process, plan_version, end,
                       "DRY_RUN" if dry_run else "READY_FOR_CONNECTOR", safety))
                    staged += max(0, int(cur.rowcount))
                staged += stage_fallback_battery(cur,now,start,slot_id,dry_run,planner_failure)
                hp_staged, hp = stage_hp_comfort(cur, now, start, end, slot_id, dry_run)
                staged += hp_staged
                state = "DRY_RUN" if dry_run else "LIVE"
                with LOCK:
                    STATE["executor"] = state
                    STATE["modules"]["executor"] = state
                if staged:
                    record_event("planner_failure_failsafe_staged", "executor", {
                        "slot_start": str(start), "slot_id": slot_id,
                        "processes": ["PV_CWU", "PV_EV"],
                        "hp_schedule": hp,
                        "error": str(planner_failure),
                    }, "CRITICAL")
                return {"status": "PLANNER_FAILURE_FAIL_SAFE", "staged": staged}

            # If a valid planner/PPD cycle recovered before emergency OFF
            # commands were dispatched, discard those pending commands. The
            # current published plan will be staged below.
            cur.execute("""UPDATE ems_gpt_core_commands SET status='REJECTED',
              acknowledgement_json=%s
              WHERE slot_start=%s AND source IN ('PLANNER_FAIL_SAFE','HP_COMFORT','PLAN_FALLBACK')
                AND status='READY_FOR_CONNECTOR'
                AND (source<>'HP_COMFORT' OR %s=0)""",
              (json.dumps({"reason": "PLANNER_RECOVERED_BEFORE_DISPATCH"}), start,
               int(SEASON_KEY in OPTIONS)))
            seasonal_hp = {}
            if SEASON_KEY in OPTIONS:
                cur.execute("SELECT slot_id FROM ems_gpt_slots WHERE slot_start=%s LIMIT 1", (start,))
                slot = cur.fetchone() or {}
                if slot.get("slot_id"):
                    hp_staged, seasonal_hp = stage_hp_comfort(cur, now, start, end, slot["slot_id"], dry_run)
                    staged += hp_staged
            if seasonal_hp.get("effective_heat"):
                cur.execute("""UPDATE ems_gpt_core_commands SET status='REJECTED',
                  acknowledgement_json=%s WHERE slot_start=%s AND process_name='SELL_BAT'
                    AND decision='ON' AND status='READY_FOR_CONNECTOR'""",
                  (json.dumps({"reason": "HP_COMFORT_PRIORITY"}), start))
            cur.execute("""SELECT d.*,s.heat_pump_window planner_heat_pump_window,
              COALESCE(s.soc_charge_target_pct,s.soc_target_pct) runtime_soc_target_pct,
              o.requested_state,o.override_id FROM ems_gpt_core_process_decisions d
              JOIN ems_gpt_slots s ON s.slot_start=d.slot_start
               AND s.plan_run_id=d.plan_run_id AND s.plan_stage='PUBLISHED'
              LEFT JOIN ems_gpt_core_process_overrides o ON o.process_name=d.process_name
               AND o.status='ACTIVE' AND o.valid_from<=%s AND o.valid_until>%s
              WHERE d.slot_start=%s AND d.ppd_run_id IS NOT NULL
              ORDER BY d.process_name""", (now, now, start))
            decision_rows = list(cur.fetchall())
            cur.execute("""SELECT pv_power_w,load_power_w,battery_charge_power_w,
              ev_power_w,pv_cwu_on,soc_pct,captured_at
              FROM ems_gpt_telemetry_snapshots
              WHERE captured_at>=%s ORDER BY captured_at DESC LIMIT 1""",
              (now - timedelta(seconds=max(30, int(OPTIONS.get(
                  "telemetry_degraded_seconds", 120)))),))
            live = cur.fetchone() or {}
            planned = {str(row["process_name"]): process_decision_is_allowed(
                           row, str(row["process_name"]))
                       for row in decision_rows}
            runtime_flexible = flexible_surplus_runtime_decisions(
                pv_power_w=live.get("pv_power_w"),
                load_power_w=live.get("load_power_w"),
                battery_charge_power_w=live.get("battery_charge_power_w"),
                ev_power_w=live.get("ev_power_w"),
                pv_cwu_on=bool(live.get("pv_cwu_on")),
                live_soc_pct=live.get("soc_pct"),
                target_soc_pct=next((row.get("runtime_soc_target_pct")
                                     for row in decision_rows
                                     if row.get("runtime_soc_target_pct") is not None), None),
                # The published corridor is forecast based. A fresh measured
                # surplus above the live SOC target may open the current slot
                # even when PV was significantly under-forecast. The runtime
                # guard still checks SOC, telemetry age and each load threshold.
                cwu_allowed=flexible_process_is_allowed(decision_rows, "PV_CWU"),
                ev_allowed=flexible_process_is_allowed(decision_rows, "PV_EV"),
                cwu_threshold_kw=float(OPTIONS.get("pv_cwu_min_surplus_kw", 2.0)),
                ev_threshold_kw=float(OPTIONS.get("pv_ev_min_surplus_kw", 1.5)),
                hysteresis_ratio=float(OPTIONS.get("pv_flexible_hysteresis_ratio", 0.80)),
            )
            for row in decision_rows:
                if row["process_name"] == "HP_HEAT_DHW" and SEASON_KEY in OPTIONS:
                    continue  # Seasonal execution follows the independent comfort schedule.
                if row["process_name"] == "SELL_PV":
                    # Informational PPD decision. Surplus PV follows the
                    # inverter's native export path and has no HA script.
                    continue
                planned_on = process_decision_is_allowed(
                    row, str(row["process_name"]))
                if row["process_name"] == "HP_HEAT_DHW":
                    planner_window = database_bool(
                        row.get("planner_heat_pump_window"), "heat_pump_window")
                    if planned_on and not planner_window:
                        record_event("hp_decision_blocked_by_planner_window", "executor", {
                            "slot_start": str(start), "plan_run_id": str(row["plan_run_id"]),
                        }, "ERROR")
                    planned_on = planned_on and planner_window
                requested = row.get("requested_state")
                if requested is None and row["process_name"] == "PV_CWU":
                    planned_on = bool(runtime_flexible["pv_cwu"])
                elif requested is None and row["process_name"] == "PV_EV":
                    planned_on = bool(runtime_flexible["pv_ev"])
                effective_on = (True if requested == "FORCE_ON" else
                                False if requested == "FORCE_OFF" else planned_on)
                heat_priority = row["process_name"] == "SELL_BAT" and seasonal_hp.get("effective_heat")
                decision = "ON" if effective_on and not heat_priority else "OFF"
                source = "OVERRIDE" if requested else "PLAN"
                command_id = str(uuid.uuid4())
                plan_version = (str(row["plan_run_id"]) + ":" + str(row.get("ppd_run_id") or "NO_PPD") + ":"
                                + str(OPTIONS.get("_process_control_revision") or "base"))
                if heat_priority:
                    plan_version = f"HP_PRIORITY:{str(seasonal_hp['schedule_id'])[:20]}:{str(row['plan_run_id'])[:20]}"
                if row["process_name"] in {"PV_CWU", "PV_EV"} and requested is None:
                    # Allow one live ON and one live OFF transition per slot and
                    # plan version without emitting duplicate commands each minute.
                    # Compact UUID fragments keep the value within VARCHAR(80).
                    plan_version = flexible_command_plan_version(
                        row["plan_run_id"], row.get("ppd_run_id"),
                        OPTIONS.get("_process_control_revision"), decision)
                battery_flow = row["process_name"] in {"BATTERY_IMPORT", "SELL_BAT"}
                safety = {"executor_enabled": True, "dry_run": dry_run, "connector_required": True,
                          "soc_programs_1_6_write_allowed": battery_flow,
                          "soc_restore_required": battery_flow,
                          "override_id": row.get("override_id"),
                          "live_surplus_guard": (runtime_flexible
                              if row["process_name"] in {"PV_CWU", "PV_EV"} else None)}
                cur.execute("""INSERT IGNORE INTO ems_gpt_core_commands
                  (command_id,slot_start,slot_id,process_name,decision,plan_version,created_at,expires_at,
                   source,status,safety_json) VALUES(%s,%s,%s,%s,%s,%s,NOW(6),%s,%s,%s,%s)""",
                  (command_id, start, row.get("slot_id"), row["process_name"], decision, plan_version, end, source,
                   "DRY_RUN" if dry_run else "READY_FOR_CONNECTOR", json.dumps(safety)))
                staged += cur.rowcount
        state = "DRY_RUN" if dry_run else "LIVE"
        with LOCK:
            STATE["executor"] = state
            STATE["modules"]["executor"] = state
        return {"status": state, "staged": staged}
    
    
    def reconcile_battery_import(cur, now, current_slot, service_map) -> None:
        """Repair register drift only while a current, dispatched BUY authorizes it."""
        with LOCK:
            failed = STATE.get("planner_failure_latched") or STATE.get("ppd_failure_latched")
        if now >= current_slot + timedelta(minutes=int(OPTIONS.get("slot_minutes", 15))):
            return
        # Read the latest command including OFF/rejected commands: an older ON
        # must never override a newer operator action or a failed dispatch.
        cur.execute("""SELECT c.*,s.plan_run_id,s.plan_stage,s.buy_window,s.sale_window,
          s.grid_policy_planned,s.planned_buy_kwh,
          COALESCE(s.soc_charge_target_pct,s.soc_target_pct) charge_target,
          d.eligible,d.decision ppd_decision,o.requested_state
          FROM ems_gpt_core_commands c
          JOIN ems_gpt_slots s ON s.slot_start=c.slot_start
          LEFT JOIN ems_gpt_core_process_decisions d
            ON d.slot_start=s.slot_start AND d.plan_run_id=s.plan_run_id
            AND d.process_name='BATTERY_IMPORT'
          LEFT JOIN ems_gpt_core_process_overrides o
            ON o.process_name='BATTERY_IMPORT' AND o.status='ACTIVE'
            AND o.valid_from<=%s AND o.valid_until>%s
          WHERE c.slot_start=%s AND c.process_name='BATTERY_IMPORT'
          ORDER BY c.created_at DESC,c.command_id DESC LIMIT 1""", (now, now, current_slot))
        command = cur.fetchone() or {}
        if (command.get("decision") != "ON"
                or command.get("status") not in {"DISPATCHED", "ACCEPTED", "EXECUTED"}
                or command.get("expires_at") is None or command["expires_at"] <= now
                or command.get("plan_stage") != "PUBLISHED"
                or str(command.get("plan_version") or "").split(":", 1)[0] != str(command.get("plan_run_id"))
                or command.get("requested_state") == "FORCE_OFF"):
            return
        if (not database_bool(command.get("buy_window"), "buy_window")
                or database_bool(command.get("sale_window"), "sale_window")
                or command.get("grid_policy_planned") != "BUY_ALLOWED"):
            return
        fallback = command.get('source') == 'PLAN_FALLBACK'
        if failed and not fallback:
            return
        if fallback:
            plan,live,reason = fallback_import_authorization(cur,now,current_slot)
            if reason or str(plan.get('plan_run_id')) != str(command.get('plan_run_id')):
                return
        override_on = (command.get("source") == "OVERRIDE"
                       and command.get("requested_state") == "FORCE_ON")
        if not fallback and not override_on and (command.get("eligible") is None or not process_decision_is_allowed(
                {"eligible": command.get("eligible"), "decision": command.get("ppd_decision")},
                "BATTERY_IMPORT")):
            return
        cur.execute("""SELECT captured_at FROM ems_gpt_telemetry_snapshots
          WHERE captured_at>=%s ORDER BY captured_at DESC LIMIT 1""",
          (now - timedelta(seconds=max(30, int(OPTIONS.get("telemetry_degraded_seconds", 120)))),))
        if not cur.fetchone():
            return
        target = scalar_number(command.get("charge_target"))
        live_soc = scalar_number(number(ha_state("sensor.inverter_battery")))
        buy = scalar_number(command.get("planned_buy_kwh"))
        threshold = float(OPTIONS.get("planned_flow_threshold_kwh", 0.02))
        if (target is None or not 0 <= target <= 100
                or battery_import_guard_reason(live_soc, target, buy, threshold)):
            return

        def snapshot():
            return {
                "grid": (ha_state("switch.inverter_battery_grid_charging") or {}).get("state"),
                "mode": (ha_state("select.inverter_work_mode") or {}).get("state"),
                "programs": [{"program": p,
                    "soc": scalar_number(number(ha_state(f"number.inverter_program_{p}_soc"))),
                    "charging": (ha_state(f"select.inverter_program_{p}_charging") or {}).get("state")}
                    for p in range(1, 7)],
            }

        def matches(state):
            return (state["grid"] == "on" and state["mode"] == "Zero Export To Load"
                    and all(p["soc"] == round(target) and p["charging"] == "Grid"
                            for p in state["programs"]))

        before = snapshot()
        if matches(before):
            return
        entity = service_map.get("BATTERY_IMPORT", {}).get("ON")
        if not isinstance(entity, str) or not entity.startswith("script."):
            return
        details = {"slot_start": current_slot, "command_id": command["command_id"],
                   "target_soc": target, "live_soc": live_soc, "before": before}
        try:
            if any(p["soc"] != round(target) for p in before["programs"]):
                set_all_program_targets(target)
            if any(p["charging"] != "Grid" for p in before["programs"]):
                set_all_program_charging("Grid")
            if before["grid"] != "on" or before["mode"] != "Zero Export To Load":
                if ha_service_response("script", entity.split(".", 1)[1], {}) is None:
                    raise RuntimeError("BUY_RECONCILE_ON_FAILED")
            after = snapshot()
            details.update(after=after, confirmed=matches(after),
                           reason="BUY_REGISTER_DRIFT")
            record_event("battery_import_reconciled", "executor", details,
                         "INFO" if details["confirmed"] else "WARNING")
        except RuntimeError as exc:
            # Do not claim success or mark the command executed on an HTTP ACK.
            # The next scheduler cycle may retry only if BUY remains authorized.
            details.update(reason=str(exc), confirmed=False)
            record_event("battery_import_reconcile_failed", "executor", details, "ERROR")

    def dispatch_ready_commands() -> dict:
        """Dispatch mapped scripts and approved Panasonic operating modes."""
        if not bool(OPTIONS.get("executor_enabled", False)) or bool(OPTIONS.get("executor_dry_run", True)):
            return {"status": "DISABLED_OR_DRY_RUN", "dispatched": 0}
        if OPTIONS.get("executor_activation_ack") != "EMS_CONNECTOR_ACCEPTED":
            return {"status": "ACTIVATION_ACK_REQUIRED", "dispatched": 0}
        service_map = configured_service_map()
        now = local_now().replace(tzinfo=None)
        current_slot = slot_start().replace(tzinfo=None)
        dispatched = 0
        with db() as conn, conn.cursor() as cur:
            cur.execute("""UPDATE ems_gpt_core_commands SET status='EXPIRED',
              acknowledgement_json=COALESCE(acknowledgement_json,JSON_OBJECT('reason','TTL_EXPIRED'))
              WHERE status IN ('READY_FOR_CONNECTOR','DISPATCHED','ACCEPTED') AND expires_at<=%s""", (now,))
            cur.execute("""SELECT * FROM ems_gpt_core_commands WHERE status='READY_FOR_CONNECTOR'
              AND slot_start=%s AND expires_at>%s ORDER BY created_at,command_id""", (current_slot, now))
            # Finish OFF scripts before applying a new battery ON target. These
            # processes share the Deye work mode and TOU charging selector.
            commands = sorted(cur.fetchall(), key=lambda command:
                              0 if command["decision"] == "OFF" else 1)
            battery_off_failed = False
            for command in commands:
                if (battery_off_failed and command["decision"] == "ON"
                        and command["process_name"] in {"BATTERY_IMPORT", "SELL_BAT"}):
                    cur.execute("UPDATE ems_gpt_core_commands SET status='FAILED',acknowledgement_json=%s WHERE command_id=%s",
                                (json.dumps({"reason": "BATTERY_OFF_FAILED"}), command["command_id"]))
                    continue
                hp_mode = DEFAULT_MODE
                if command["process_name"] == "HP_HEAT_DHW" and command["decision"] == "ON":
                    if command.get('source') == 'HP_COMFORT':
                        cur.execute("""SELECT CASE
                          WHEN o.requested_state='FORCE_ON' THEN 1
                          WHEN o.requested_state='FORCE_OFF' THEN 0
                          ELSE h.heat_enabled END heat_pump_window, h.reason_json
                          FROM ems_gpt_hp_schedule h
                          LEFT JOIN ems_gpt_core_process_overrides o
                            ON o.process_name='HP_HEAT_DHW' AND o.status='ACTIVE'
                            AND o.valid_from<=%s AND o.valid_until>%s
                          WHERE h.slot_start=%s LIMIT 1""",
                          (now, now, current_slot))
                    else:
                        cur.execute("""SELECT s.heat_pump_window,h.reason_json FROM ems_gpt_slots s
                          LEFT JOIN ems_gpt_hp_schedule h ON h.slot_start=s.slot_start
                          WHERE s.slot_start=%s AND s.plan_stage='PUBLISHED' LIMIT 1""",
                          (current_slot,))
                    hp_plan = cur.fetchone() or {}
                    hp_mode = hp_schedule_details(hp_plan).get("mode", DEFAULT_MODE)
                    if not database_bool(hp_plan.get("heat_pump_window"), "heat_pump_window"):
                        cur.execute("""UPDATE ems_gpt_core_commands SET status='REJECTED',
                          acknowledgement_json=%s WHERE command_id=%s""",
                          (json.dumps({"reason": "HP_PLANNER_WINDOW_OFF"}),
                           command["command_id"]))
                        record_event("hp_command_blocked_by_planner_window", "executor", {
                            "slot_start": str(current_slot), "command_id": command["command_id"],
                        }, "ERROR")
                        continue
                process_map = service_map.get(command["process_name"], {}) if isinstance(service_map, dict) else {}
                entity_id = process_map.get(command["decision"])
                if not isinstance(entity_id, str) or not entity_id.startswith("script."):
                    cur.execute("UPDATE ems_gpt_core_commands SET status='REJECTED',acknowledgement_json=%s WHERE command_id=%s",
                                (json.dumps({"reason": "MISSING_OR_INVALID_ALLOWLIST_MAPPING"}), command["command_id"]))
                    continue
                if "inverter_program_" in entity_id or "soc" in entity_id.lower():
                    cur.execute("UPDATE ems_gpt_core_commands SET status='REJECTED',acknowledgement_json=%s WHERE command_id=%s",
                                (json.dumps({"reason": "PROTECTED_SOC_PROGRAM_MAPPING"}), command["command_id"]))
                    continue
                if command["process_name"] == "SELL_BAT" and command["decision"] == "ON":
                    live_soc = number(ha_state("sensor.inverter_battery"))
                    cur.execute("""SELECT soc_floor_pct,grid_policy_planned FROM ems_gpt_slots
                      WHERE slot_start=%s LIMIT 1""", (current_slot,))
                    floor_row = cur.fetchone() or {}
                    plan_floor = scalar_number(floor_row.get("soc_floor_pct"))
                    grid_feed = floor_row.get("grid_policy_planned") == GRID_FEED
                    if grid_feed or live_soc is None or plan_floor is None or live_soc <= plan_floor + 0.01:
                        reason = ("ECONOMIC_GRID_FEED" if grid_feed else
                                  "PLAN_FLOOR_UNAVAILABLE" if live_soc is None or plan_floor is None else
                                  f"PLAN_FLOOR_BLOCK: soc_floor={plan_floor:.2f}%")
                        off_entity = process_map.get("OFF")
                        safe_response = ha_service_response("script", "turn_on", {"entity_id": off_entity}) \
                            if isinstance(off_entity, str) and off_entity.startswith("script.") else None
                        cur.execute("UPDATE ems_gpt_core_commands SET status='REJECTED',acknowledgement_json=%s WHERE command_id=%s",
                                    (json.dumps({"reason": reason, "live_soc": live_soc,
                                                 "safe_off_dispatched": safe_response is not None}), command["command_id"]))
                        record_event("battery_export_blocked_by_tou_floor", "executor",
                                     {"reason": reason, "live_soc": live_soc}, "WARNING")
                        continue
                target_update = None
                restored_targets = []
                if command["process_name"] == "BATTERY_IMPORT" and command["decision"] == "ON":
                    plan_run_id = str(command.get("plan_version") or "").split(":", 1)[0]
                    if command.get('source') == 'PLAN_FALLBACK':
                        fallback_plan,live,reason = fallback_import_authorization(cur,now,current_slot)
                        if reason or str(fallback_plan.get('plan_run_id')) != plan_run_id:
                            # Replace an obsolete ON with a guarded OFF in this
                            # dispatch, so a preceding BUY cannot leak past its slot.
                            cur.execute("UPDATE ems_gpt_core_commands SET decision='OFF' WHERE command_id=%s",
                                (command['command_id'],))
                            command = dict(command,decision='OFF')
                            entity_id = process_map.get('OFF')
                            if (not isinstance(entity_id,str) or not entity_id.startswith('script.')
                                    or 'inverter_program_' in entity_id or 'soc' in entity_id.lower()):
                                cur.execute("UPDATE ems_gpt_core_commands SET status='REJECTED',acknowledgement_json=%s WHERE command_id=%s",
                                    (json.dumps({'reason':'MISSING_OR_INVALID_FALLBACK_OFF_MAPPING'}),command['command_id']))
                                continue
                            record_event('published_buy_fallback_blocked','executor',{
                                'command_id':command['command_id'],
                                'slot_start':str(current_slot),
                                'reason':reason or 'PLAN_VERSION_CHANGED'},'WARNING')
                    if command['decision'] == 'ON':
                        cur.execute("""SELECT soc_charge_target_pct,soc_target_pct,soc_end_plan_pct,planned_buy_kwh FROM ems_gpt_slots
                          WHERE slot_start=%s AND plan_run_id=%s AND plan_stage='PUBLISHED'
                          LIMIT 1""", (current_slot, plan_run_id))
                        plan_target = cur.fetchone() or {}
                        target = (plan_target.get("soc_charge_target_pct")
                                  if plan_target.get("soc_charge_target_pct") is not None
                                  else plan_target.get("soc_target_pct"))
                        live_soc = number(ha_state("sensor.inverter_battery"))
                        planned_buy = scalar_number(plan_target.get("planned_buy_kwh"))
                        flow_threshold = float(OPTIONS.get("planned_flow_threshold_kwh", 0.02))
                        guard_buy = (max(flow_threshold * 2.0, 0.001)
                                     if command.get("source") == "OVERRIDE" else planned_buy)
                        guard_reason = battery_import_guard_reason(
                            live_soc, target, guard_buy, flow_threshold)
                        if guard_reason:
                            off_entity = process_map.get("OFF")
                            safe_response = ha_service_response("script", "turn_on", {"entity_id": off_entity}) \
                                if isinstance(off_entity, str) and off_entity.startswith("script.") else None
                            try:
                                set_active_program_charging(now, "Disabled")
                            except RuntimeError:
                                pass
                            restored_targets = restore_program_targets_if_idle()
                            cur.execute("UPDATE ems_gpt_core_commands SET status='REJECTED',acknowledgement_json=%s WHERE command_id=%s",
                                        (json.dumps({"reason": guard_reason, "live_soc": live_soc,
                                                     "target_soc": target, "planned_buy_kwh": planned_buy,
                                                     "safe_off_dispatched": safe_response is not None,
                                                     "tou_targets_restored": restored_targets}), command["command_id"]))
                            record_event("battery_import_blocked_by_live_target", "executor", {
                                "reason": guard_reason, "slot_start": current_slot,
                            }, "WARNING")
                            continue
                        try:
                            target_update = set_all_program_targets(float(target))
                            charging_updates = set_all_program_charging("Grid")
                            target_update = {"programs": target_update,
                                             "charging": charging_updates}
                        except (RuntimeError, TypeError, ValueError) as exc:
                            # Fail closed if any TOU register could not be prepared.
                            off_entity = process_map.get("OFF")
                            if isinstance(off_entity, str) and off_entity.startswith("script."):
                                ha_service_response("script", off_entity.split(".", 1)[1], {})
                            try:
                                set_all_program_charging("Disabled")
                            except RuntimeError:
                                pass
                            restore_program_targets(all_programs=True)
                            cur.execute("UPDATE ems_gpt_core_commands SET status='FAILED',acknowledgement_json=%s WHERE command_id=%s",
                                        (json.dumps({"reason": str(exc)}), command["command_id"]))
                            record_event("battery_import_target_failed", "executor", {
                                "reason": str(exc), "slot_start": current_slot,
                            }, "ERROR")
                            continue
                if command["process_name"] == "SELL_BAT" and command["decision"] == "ON":
                    cur.execute("""SELECT soc_floor_pct FROM ems_gpt_slots
                      WHERE slot_start=%s LIMIT 1""", (current_slot,))
                    export_plan = cur.fetchone() or {}
                    try:
                        set_active_program_charging(now, "Disabled")
                        target_update = set_active_program_target(
                            now, float(export_plan.get("soc_floor_pct")))
                    except (RuntimeError, TypeError, ValueError) as exc:
                        cur.execute("UPDATE ems_gpt_core_commands SET status='FAILED',acknowledgement_json=%s WHERE command_id=%s",
                                    (json.dumps({"reason": str(exc)}), command["command_id"]))
                        record_event("battery_export_floor_failed", "executor", {
                            "reason": str(exc), "slot_start": current_slot,
                        }, "ERROR")
                        continue
                # Calling the named script waits for its sequence to finish;
                # script.turn_on only schedules it and permits ON/OFF races.
                # Alternate modes require the Panasonic selector itself. The
                # default mode still uses the existing mapped ON/OFF scripts.
                if command["process_name"] == "HP_HEAT_DHW" and hp_mode != DEFAULT_MODE:
                    if hp_mode not in (*HEAT_MODES, DHW_MODE, COOL_MODE):
                        response = None
                    else:
                        entity_id = "select.panasonic_heat_pump_main_operating_mode_state"
                        response = ha_service_response("select", "select_option",
                                                       {"entity_id": entity_id, "option": hp_mode})
                        if response is not None:
                            response = ha_service_response("switch", "turn_on", {
                                "entity_id": "switch.panasonic_heat_pump_main_heatpump_state",
                            })
                else:
                    response = ha_service_response("script", entity_id.split(".", 1)[1], {})
                if response is None:
                    if command["decision"] == "OFF" and command["process_name"] in {"BATTERY_IMPORT", "SELL_BAT"}:
                        battery_off_failed = True
                    cur.execute("UPDATE ems_gpt_core_commands SET status='FAILED',acknowledgement_json=%s WHERE command_id=%s",
                                (json.dumps({"reason": "HA_SERVICE_FAILED", "entity_id": entity_id}), command["command_id"]))
                    if target_update is not None:
                        off_entity = process_map.get("OFF")
                        if isinstance(off_entity, str) and off_entity.startswith("script."):
                            ha_service_response("script", "turn_on", {"entity_id": off_entity})
                        restore_program_targets_if_idle()
                    continue
                if command["process_name"] in {"BATTERY_IMPORT", "SELL_BAT"} and command["decision"] == "OFF":
                    grid_state = ha_state("switch.inverter_battery_grid_charging") or {}
                    # SELL_BAT OFF must preserve an already-running BUY, even
                    # when its ON command was dispatched in an earlier cycle.
                    disable_grid = (command["process_name"] == "BATTERY_IMPORT"
                                    or str(grid_state.get("state") or "").lower() == "off")
                    if disable_grid:
                        try:
                            set_all_program_charging("Disabled")
                        except RuntimeError as exc:
                            battery_off_failed = True
                            record_event("battery_program_grid_disable_failed", "executor", {
                                "reason": str(exc), "slot_start": current_slot,
                            }, "ERROR")
                        restored_targets = restore_program_targets(all_programs=True)
                    else:
                        restored_targets = restore_program_targets_if_idle()
                cur.execute("""UPDATE ems_gpt_core_commands SET status='DISPATCHED',dispatched_at=NOW(6),
                  acknowledgement_json=%s WHERE command_id=%s AND status='READY_FOR_CONNECTOR'""",
                  (json.dumps({"entity_id": entity_id, "ha_response": response,
                               "tou_target_update": target_update,
                               "tou_targets_restored": restored_targets},
                              ensure_ascii=False, default=str), command["command_id"]))
                dispatched += cur.rowcount
            # Scripts are binary for the duration of a slot. Re-check the live
            # SOC every scheduler minute so a partial final slot stops at the
            # quantitative SOC endpoint produced by PPD.
            cur.execute("""SELECT soc_end_plan_pct,soc_charge_target_pct,soc_target_pct,
              grid_policy_planned,plan_stage,plan_run_id,planned_buy_kwh,planned_sell_kwh
              FROM ems_gpt_slots
              WHERE slot_start=%s LIMIT 1""", (current_slot,))
            plan = cur.fetchone() or {}
            live_soc = scalar_number(number(ha_state("sensor.inverter_battery")))
            try:
                planned_end_soc = float(plan["soc_end_plan_pct"])
            except (KeyError, TypeError, ValueError):
                planned_end_soc = None
            import_target_soc = scalar_number(plan.get("soc_charge_target_pct"))
            if import_target_soc is None:
                import_target_soc = scalar_number(plan.get("soc_target_pct"))
            grid_state = ha_state("switch.inverter_battery_grid_charging") or {}
            mode_state = ha_state("select.inverter_work_mode") or {}
            stop_import, stop_export = battery_soc_guard_actions(
                live_soc, planned_end_soc,
                str(grid_state.get("state") or "").lower() == "on",
                str(mode_state.get("state") or "") == "Export First",
                import_target_soc=import_target_soc,
            )
            guard_actions = []
            if stop_import:
                entity_id = service_map.get("BATTERY_IMPORT", {}).get("OFF")
                if isinstance(entity_id, str) and entity_id.startswith("script."):
                    response = ha_service_response("script", entity_id.split(".", 1)[1], {})
                    if response is not None:
                        guard_actions.append("BATTERY_IMPORT_OFF")
                        try:
                            set_all_program_charging("Disabled")
                            guard_actions.append("TOU_GRID_DISABLED")
                        except RuntimeError:
                            pass
                        restored = restore_program_targets_if_idle()
                        if restored:
                            guard_actions.append("TOU_SOC_RESTORED")
            if stop_export:
                entity_id = service_map.get("SELL_BAT", {}).get("OFF")
                if isinstance(entity_id, str) and entity_id.startswith("script."):
                    response = ha_service_response("script", "turn_on", {"entity_id": entity_id})
                    if response is not None:
                        guard_actions.append("BATTERY_EXPORT_OFF")
                        try:
                            set_active_program_charging(now, "Disabled")
                            guard_actions.append("TOU_GRID_DISABLED")
                        except RuntimeError:
                            pass
                        restored = restore_program_targets_if_idle()
                        if restored:
                            guard_actions.append("TOU_SOC_RESTORED")
            if guard_actions:
                record_event("battery_soc_guard_applied", "executor", {
                    "actions": guard_actions, "live_soc": live_soc,
                    "planned_end_soc": plan.get("soc_end_plan_pct"),
                    "import_target_soc": import_target_soc,
                    "reason": ("IMPORT_SOC_UNAVAILABLE" if live_soc is None else
                               "IMPORT_TARGET_UNAVAILABLE" if import_target_soc is None else
                               "IMPORT_TARGET_REACHED" if stop_import else "EXPORT_ENDPOINT_REACHED"),
                    "slot_start": current_slot,
                })
            if not battery_off_failed and not stop_import and not stop_export:
                reconcile_battery_import(cur, now, current_slot, service_map)
            # Outside active BUY/SELL, programs 5/6 may follow the published
            # native-load trajectory only when a near same-day BUY and the
            # protected daily close are both present in the same plan version.
            if (plan.get("grid_policy_planned") == GRID_FEED
                    and plan.get("plan_stage") == "PUBLISHED" and plan.get("plan_run_id")
                    and all(scalar_number(plan.get(key)) == 0.0
                            for key in ("planned_buy_kwh", "planned_sell_kwh"))):
                apply_economic_grid_feed(plan, now, current_slot)
            else:
                apply_planned_tou_bridge_override(cur, now, current_slot)
        return {"status": "DISPATCHED", "dispatched": dispatched}
    
    
    def acknowledge_command(payload: dict) -> dict:
        command_id = str(payload.get("command_id") or "")
        status = str(payload.get("status") or "").upper()
        if not command_id:
            raise ValueError("command_id is required")
        if status not in {"ACCEPTED", "EXECUTED", "REJECTED", "FAILED"}:
            raise ValueError("invalid acknowledgement status")
        now = local_now().replace(tzinfo=None)
        with db() as conn, conn.cursor() as cur:
            cur.execute("SELECT * FROM ems_gpt_core_commands WHERE command_id=%s FOR UPDATE", (command_id,))
            command = cur.fetchone()
            if not command:
                raise ValueError("unknown command_id")
            if command["expires_at"] <= now and status in {"ACCEPTED", "EXECUTED"}:
                cur.execute("UPDATE ems_gpt_core_commands SET status='EXPIRED',acknowledgement_json=%s WHERE command_id=%s",
                            (json.dumps(payload, ensure_ascii=False), command_id))
                raise ValueError("expired command cannot be accepted or executed")
            terminal = command["status"] in {"EXECUTED", "REJECTED", "FAILED", "EXPIRED"}
            if terminal and command["status"] != status:
                raise ValueError(f"command already terminal: {command['status']}")
            cur.execute("""UPDATE ems_gpt_core_commands SET status=%s,
              acknowledged_at=CASE WHEN %s='ACCEPTED' THEN COALESCE(acknowledged_at,NOW(6)) ELSE acknowledged_at END,
              executed_at=CASE WHEN %s='EXECUTED' THEN COALESCE(executed_at,NOW(6)) ELSE executed_at END,
              acknowledgement_json=%s WHERE command_id=%s""",
              (status, status, status, json.dumps(payload, ensure_ascii=False), command_id))
        result = {"command_id": command_id, "status": status}
        record_event("connector_acknowledgement", "executor", result, "INFO" if status in {"ACCEPTED", "EXECUTED"} else "WARNING")
        return result
    
    

    return SimpleNamespace(
        settings_payload=settings_payload,
        update_operational_settings=update_operational_settings,
        update_executor_mode=update_executor_mode,
        enable_production_on_startup=enable_production_on_startup,
        update_process_override=update_process_override,
        expire_process_overrides=expire_process_overrides,
        expire_stale_commands=expire_stale_commands,
        externally_started_hp_is_running=externally_started_hp_is_running,
        stage_executor_commands=stage_executor_commands,
        dispatch_ready_commands=dispatch_ready_commands,
        acknowledge_command=acknowledge_command,
        set_active_program_target=set_active_program_target,
        set_active_program_charging=set_active_program_charging,
        restore_program_targets=restore_program_targets,
        restore_program_targets_if_idle=restore_program_targets_if_idle,
    )
