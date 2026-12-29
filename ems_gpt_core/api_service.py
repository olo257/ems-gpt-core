"""HTTP and Ingress API service for EMS-GPT Core."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

from planner_diagnostics_service import diagnostic_rows

from energy_balance_service import calculate_slot_energy_balance
from economic_shadow_live import inspect_production_slots


@dataclass(frozen=True)
class ApiAdapters:
    app_name: str
    app_version: str
    state: dict
    lock: Any
    log: Any
    db: Callable
    local_now: Callable
    slot_start: Callable
    settings_payload: Callable
    update_operational_settings: Callable
    update_executor_mode: Callable
    update_process_override: Callable
    stage_executor_commands: Callable
    acknowledge_command: Callable
    run_serialized: Callable
    run_planner: Callable
    run_ppd: Callable
    refresh_rce: Callable
    complete_rce_cycle: Callable
    refresh_pv_forecast: Callable
    refresh_weather_forecast: Callable
    run_analytics: Callable
    run_ai_observer: Callable
    generate_diagnostic_report: Callable
    review_todo: Callable
    database_audit: Callable
    database_catalog: Callable
    slot_column_audit: Callable
    html: str
    icon_path: str = "/app/icon.png"
    performance_snapshot: Callable | None = None
    temperature_view: Callable | None = None


def build_handler(a: ApiAdapters):
    APP_NAME, APP_VERSION = a.app_name, a.app_version
    STATE, LOCK, LOG = a.state, a.lock, a.log
    db, local_now, slot_start = a.db, a.local_now, a.slot_start
    settings_payload = a.settings_payload
    update_operational_settings = a.update_operational_settings
    update_executor_mode, update_process_override = a.update_executor_mode, a.update_process_override
    stage_executor_commands, acknowledge_command = a.stage_executor_commands, a.acknowledge_command
    run_serialized, run_planner, run_ppd = a.run_serialized, a.run_planner, a.run_ppd
    refresh_rce, complete_rce_cycle = a.refresh_rce, a.complete_rce_cycle
    refresh_pv_forecast, refresh_weather_forecast = a.refresh_pv_forecast, a.refresh_weather_forecast
    run_analytics, run_ai_observer = a.run_analytics, a.run_ai_observer
    generate_diagnostic_report, review_todo = a.generate_diagnostic_report, a.review_todo
    database_audit = a.database_audit
    database_catalog = a.database_catalog
    slot_column_audit = a.slot_column_audit
    HTML, icon_path = a.html, a.icon_path

    class Handler(BaseHTTPRequestHandler):
        def json(self, payload: dict, status=HTTPStatus.OK):
            data = json.dumps(payload, ensure_ascii=False, default=str).encode()
            self.send_response(status); self.send_header("Content-Type", "application/json; charset=utf-8"); self.send_header("Cache-Control", "no-store"); self.send_header("Pragma", "no-cache"); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)

        def do_GET(self):
            path = self.path.split("?", 1)[0].rstrip("/")
            if path.endswith("/live") or path == "/live":
                return self.json({"ok": True, "app": APP_NAME, "version": APP_VERSION,
                                  "status": "PROCESS_RUNNING"})
            if path.endswith("/health") or path == "/health":
                with LOCK:
                    heartbeat = STATE.get("last_heartbeat")
                    database_ok = STATE["database"] == "CONNECTED"
                    status_ok = STATE["status"] == "RUNNING"
                    readiness = STATE.get("readiness")
                    telemetry_age = STATE.get("telemetry_age_seconds")
                heartbeat_age = None
                if heartbeat:
                    try:
                        heartbeat_age = (datetime.now(timezone.utc) - datetime.fromisoformat(heartbeat)).total_seconds()
                    except (TypeError, ValueError):
                        heartbeat_age = None
                healthy = (database_ok and status_ok and readiness == "READY" and
                           heartbeat_age is not None and heartbeat_age < 180)
                return self.json({"ok": healthy, "app": APP_NAME, "version": APP_VERSION,
                                  "readiness": readiness,
                                  "heartbeat_age_seconds": None if heartbeat_age is None else round(heartbeat_age, 1),
                                  "telemetry_age_seconds": telemetry_age},
                                 HTTPStatus.OK if healthy else HTTPStatus.SERVICE_UNAVAILABLE)
            if path.endswith("/ready") or path == "/ready":
                with LOCK:
                    readiness = STATE.get("readiness")
                    payload = {"ok": readiness == "READY", "app": APP_NAME,
                               "version": APP_VERSION, "readiness": readiness,
                               "ha_input": STATE.get("ha_input"),
                               "telemetry_age_seconds": STATE.get("telemetry_age_seconds"),
                               "telemetry_consecutive_failures": STATE.get("telemetry_consecutive_failures"),
                               "last_telemetry_success": STATE.get("last_telemetry_success")}
                return self.json(payload, HTTPStatus.OK if payload["ok"] else HTTPStatus.SERVICE_UNAVAILABLE)
            if path.endswith("/api/temperatures"):
                if urlparse(self.path).query:
                    return self.json({"error": "invalid_query"}, HTTPStatus.BAD_REQUEST)
                if a.temperature_view is None:
                    return self.json({"error": "temperature_view_unavailable"}, HTTPStatus.SERVICE_UNAVAILABLE)
                try:
                    return self.json(a.temperature_view())
                except Exception:
                    LOG.warning("temperature view unavailable")
                    return self.json({"error": "temperature_view_unavailable"}, HTTPStatus.SERVICE_UNAVAILABLE)
            if path.endswith("/api/performance"):
                hours = parse_qs(urlparse(self.path).query).get("hours", ["1"])[0]
                if hours not in ("1", "6", "24", "48"):
                    return self.json({"error": "invalid_range"}, HTTPStatus.BAD_REQUEST)
                if a.performance_snapshot is None:
                    return self.json({"error": "monitor_unavailable"}, HTTPStatus.SERVICE_UNAVAILABLE)
                try:
                    return self.json(a.performance_snapshot(int(hours)))
                except Exception:
                    LOG.exception("performance snapshot failed")
                    return self.json({"error": "monitor_unavailable"}, HTTPStatus.SERVICE_UNAVAILABLE)
            if path.endswith("/api/status") or path == "/api/status":
                with LOCK:
                    payload = dict(STATE)
                try:
                    current = slot_start().replace(tzinfo=None)
                    with db() as conn, conn.cursor() as cur:
                        cur.execute("""SELECT slot_start,forecast_pv_total_kwh,forecast_load_kwh,grid_policy_planned,
                          forecast_heat_pump_load_kwh,planned_battery_discharge_kwh,
                          planned_buy_kwh,planned_battery_charge_kwh,planned_sell_kwh,
                          planned_pv_to_bat_kwh,planned_pv_to_cwu_kwh,planned_pv_to_ev_kwh,
                          planned_pv_export_kwh FROM ems_gpt_slots
                          WHERE slot_start=%s LIMIT 1""", (current,))
                        row = cur.fetchone()
                    if row:
                        settings = settings_payload()
                        eta_c = max(0.01, float(settings["battery_charge_efficiency"]["value"]))
                        eta_d = max(0.01, float(settings["battery_discharge_efficiency"]["value"]))
                        payload["active_slot_balance"] = {
                            "slot_start": row["slot_start"],
                            **calculate_slot_energy_balance(row, eta_c, eta_d),
                        }
                    else:
                        payload["active_slot_balance"] = None
                except Exception as exc:
                    LOG.warning("active slot balance unavailable: %s", type(exc).__name__)
                    payload["active_slot_balance"] = None
                return self.json(payload)
            if path.endswith("/api/executor-diagnostics") or path == "/api/executor-diagnostics":
                params = parse_qs(urlparse(self.path).query)
                raw_start = params.get("from", [None])[0]
                raw_end = params.get("to", [None])[0]
                if not raw_start or not raw_end:
                    return self.json({"error": "from_and_to_required",
                                      "format": "YYYY-MM-DDTHH:MM:SS in Home Assistant local time"},
                                     HTTPStatus.BAD_REQUEST)
                try:
                    start_at = datetime.fromisoformat(raw_start)
                    end_at = datetime.fromisoformat(raw_end)
                except ValueError:
                    return self.json({"error": "invalid_datetime"}, HTTPStatus.BAD_REQUEST)
                if (start_at.tzinfo is not None or end_at.tzinfo is not None
                        or end_at <= start_at or end_at - start_at > timedelta(hours=48)):
                    return self.json({"error": "invalid_range", "max_hours": 48,
                                      "timezone": "Home Assistant local time"},
                                     HTTPStatus.BAD_REQUEST)
                limit = min(96, max(1, int(params.get("limit", ["96"])[0])))
                offset = min(192, max(0, int(params.get("offset", ["0"])[0])))
                with db() as conn, conn.cursor() as cur:
                    cur.execute("""SELECT s.slot_start,s.plan_run_id,
                      s.soc_charge_target_pct,
                      COALESCE(s.soc_charge_target_pct,s.soc_target_pct) executor_target_pct,
                      CASE WHEN s.soc_charge_target_pct IS NOT NULL
                        THEN 'soc_charge_target_pct' ELSE 'soc_target_pct' END executor_target_source,
                      s.soc_target_pct,s.soc_end_plan_pct,s.planned_buy_kwh,
                      s.planned_battery_charge_kwh,
                      d.eligible ppd_eligible,d.decision ppd_decision,d.reason ppd_reason,
                      x.command_id execution_command_id,x.planned_state,x.effective_state,
                      x.observed_state,x.observed_energy_kwh,x.decision_source,
                      x.reason execution_reason,x.recorded_at execution_recorded_at,
                      c.command_id,c.plan_version command_plan_version,
                      c.decision command_decision,c.source command_source,c.status command_status,
                      c.created_at command_created_at,c.dispatched_at command_dispatched_at,
                      JSON_UNQUOTE(JSON_EXTRACT(c.acknowledgement_json, '$.reason')) command_result_reason,
                      JSON_UNQUOTE(JSON_EXTRACT(c.acknowledgement_json, '$.live_soc')) command_live_soc_pct,
                      JSON_UNQUOTE(JSON_EXTRACT(c.acknowledgement_json, '$.target_soc')) command_guard_target_pct,
                      JSON_UNQUOTE(JSON_EXTRACT(c.acknowledgement_json,
                        '$.tou_target_update.target_soc_pct')) inverter_tou_target_pct
                      FROM ems_gpt_slots s
                      LEFT JOIN ems_gpt_core_process_decisions d
                        ON d.slot_start=s.slot_start AND d.plan_run_id=s.plan_run_id
                        AND d.process_name='BATTERY_IMPORT'
                      LEFT JOIN ems_gpt_core_process_execution x
                        ON x.slot_start=s.slot_start AND x.process_name='BATTERY_IMPORT'
                      LEFT JOIN (
                        SELECT c.* FROM ems_gpt_core_commands c
                        JOIN (SELECT slot_start,MAX(created_at) created_at
                          FROM ems_gpt_core_commands
                          WHERE process_name='BATTERY_IMPORT' AND created_at>=%s AND created_at<%s
                          GROUP BY slot_start) latest
                          ON latest.slot_start=c.slot_start AND latest.created_at=c.created_at
                        WHERE c.process_name='BATTERY_IMPORT'
                      ) c ON c.slot_start=s.slot_start
                      WHERE s.plan_stage='PUBLISHED' AND s.slot_start>=%s AND s.slot_start<%s
                      ORDER BY s.slot_start DESC LIMIT %s OFFSET %s""",
                      (start_at,end_at,start_at,end_at,limit,offset))
                    rows = cur.fetchall()
                return self.json({"view":"executor-diagnostics","timezone":"Europe/Warsaw",
                                  "from":start_at,"to":end_at,"count":len(rows),"offset":offset,
                                  "has_more":len(rows)==limit,"rows":rows})

            if path.endswith("/api/settings") or path == "/api/settings":
                return self.json({"settings": settings_payload()})
            if path.endswith("/api/database-audit") or path == "/api/database-audit":
                try:
                    return self.json(database_audit())
                except Exception as exc:
                    LOG.exception("read-only database audit failed")
                    return self.json({"status":"ERROR","error":type(exc).__name__}, HTTPStatus.INTERNAL_SERVER_ERROR)
            if path.endswith("/api/database-catalog") or path == "/api/database-catalog":
                try:
                    return self.json(database_catalog())
                except Exception as exc:
                    LOG.exception("read-only database catalog failed")
                    return self.json({"status":"ERROR","error":type(exc).__name__}, HTTPStatus.INTERNAL_SERVER_ERROR)
            if path.endswith("/api/slot-column-audit") or path == "/api/slot-column-audit":
                try:
                    return self.json(slot_column_audit())
                except Exception as exc:
                    LOG.exception("read-only slot column audit failed")
                    return self.json({"status":"ERROR","error":type(exc).__name__}, HTTPStatus.INTERNAL_SERVER_ERROR)
            if path.endswith("/api/process-status") or path == "/api/process-status":
                return self.json({})
            if path.endswith("/api/rce-chart") or path == "/api/rce-chart":
                chart_range = "48h"
                now = local_now().replace(tzinfo=None)
                with db() as conn, conn.cursor() as cur:
                    cur.execute("""SELECT slot_start label,price_sell_pln_kwh sell_avg,
                      price_buy_pln_kwh buy_avg,price_sell_pln_kwh sell_min,
                      price_sell_pln_kwh sell_max,
                      (market_window='BUY') buy_window,
                      (market_window='SELL') sale_window
                      FROM ems_gpt_slots WHERE slot_start>=%s AND slot_start<%s
                      AND price_sell_pln_kwh IS NOT NULL ORDER BY slot_start""",
                                (now-timedelta(hours=24), now+timedelta(hours=24)))
                    rows = cur.fetchall()
                return self.json({"range":chart_range,"unit":"PLN/kWh",
                                  "current_slot":slot_start().replace(tzinfo=None),
                                  "count":len(rows),"rows":rows})
            if path.endswith('/api/planner-diagnostics'):
                params = parse_qs(urlparse(self.path).query)
                attempt_id = (params.get('attempt_id') or [None])[0]
                with db() as conn, conn.cursor() as cur:
                    if attempt_id:
                        cur.execute('SELECT trace_json FROM ems_gpt_planner_traces WHERE attempt_id=%s', (attempt_id,))
                    else:
                        cur.execute('SELECT trace_json FROM ems_gpt_planner_traces ORDER BY created_at DESC LIMIT 10')
                    traces = [json.loads(row['trace_json']) for row in cur.fetchall()]
                    cur.execute('SELECT * FROM ems_gpt_hp_schedule WHERE slot_start>=%s ORDER BY slot_start',
                                (slot_start().replace(tzinfo=None),))
                    hp = list(cur.fetchall())
                rows = [row for trace in traces for row in diagnostic_rows(trace)]
                return self.json({'view':'planner-diagnostics', 'count':len(rows),
                                  'rows':rows, 'traces':traces, 'hp_schedule':hp})
            if path.endswith("/api/rejected-plans") or path == "/api/rejected-plans":
                try:
                    with db() as conn, conn.cursor() as cur:
                        cur.execute("""SELECT attempt_id,run_id,run_type,status,
                          attempted_at,failed_stage,failure_index,failed_slot,
                          initial_soc_pct,failure_reason,candidate_rows_json
                          FROM ems_gpt_plan_attempts ORDER BY attempted_at DESC LIMIT 1""")
                        attempt = cur.fetchone()
                    if not attempt:
                        return self.json({"view":"rejected-plans","count":0,"rows":[]})
                    candidate_rows = json.loads(attempt.get("candidate_rows_json") or "[]")
                    if not isinstance(candidate_rows, list) or not candidate_rows:
                        candidate_rows = [{}]
                    shared = {
                        "attempt_id": attempt.get("attempt_id"),
                        "run_id": attempt.get("run_id"),
                        "run_type": attempt.get("run_type"),
                        "status": attempt.get("status"),
                        "attempted_at": attempt.get("attempted_at"),
                        "failed_stage": attempt.get("failed_stage"),
                        "failure_index": attempt.get("failure_index"),
                        "failed_slot": attempt.get("failed_slot"),
                        "initial_soc_pct": attempt.get("initial_soc_pct"),
                        "failure_reason": attempt.get("failure_reason"),
                    }
                    rows = [{**shared, **row} for row in candidate_rows]
                    return self.json({"view":"rejected-plans","count":len(rows),"rows":rows})
                except Exception as exc:
                    LOG.warning("rejected planner attempt unavailable: %s", type(exc).__name__)
                    return self.json({"error":"rejected_planner_attempt_unavailable"},
                                     HTTPStatus.SERVICE_UNAVAILABLE)
            if any(path.endswith(f"/api/{name}") or path == f"/api/{name}" for name in ("consumption-forecast","plan","execution","hourly","daily","runs","analytics","target-history","diagnostics","processes","overrides","commands","process-execution","todo","ai-runs","appliances")):
                name=path.rsplit("/",1)[-1]; params=parse_qs(urlparse(self.path).query); limit=min(500,max(1,int(params.get("limit",["96"])[0])))
                if name == "todo":
                    requested_status = params.get("status", [None])[0]
                    if requested_status:
                        requested_status = requested_status.upper()
                        allowed_statuses = {"WATCHING", "OPEN", "SUGGESTED", "ACCEPTED",
                                            "REJECTED", "RESOLVED", "ARCHIVED"}
                        if requested_status not in allowed_statuses:
                            return self.json({"error": "invalid_todo_status"}, HTTPStatus.BAD_REQUEST)
                        queries_todo = ("SELECT * FROM ems_gpt_core_todo WHERE status=%s "
                                        "ORDER BY created_at DESC LIMIT %s",
                                        (requested_status, limit))
                    else:
                        queries_todo = ("SELECT * FROM ems_gpt_core_todo ORDER BY created_at DESC LIMIT %s",
                                        (limit,))
                queries={
                  "consumption-forecast":("SELECT * FROM ems_gpt_core_consumption_forecasts ORDER BY slot_start DESC LIMIT %s",(limit,)),
                  "plan":("SELECT * FROM ems_gpt_slots WHERE actual_recorded_at IS NULL AND slot_start>=%s ORDER BY slot_start LIMIT %s",(slot_start().replace(tzinfo=None),limit)),
                  "execution":("""SELECT s.*,d.actual_grid_export_kwh,d.actual_ev_kwh,d.actual_dhw_kwh,
                    d.soc_start_pct,d.soc_min_pct,d.soc_delta_pct,
                    d.sample_count,d.coverage_pct,d.export_attribution,
                    CASE WHEN s.actual_recorded_at IS NULL THEN 'IN_PROGRESS' ELSE 'CLOSED' END AS execution_status
                    FROM ems_gpt_slots s
                    LEFT JOIN ems_gpt_core_execution_details d ON d.slot_start=s.slot_start
                    WHERE (s.actual_recorded_at IS NOT NULL OR s.slot_start=%s)
                    ORDER BY s.slot_start DESC LIMIT %s""",(slot_start().replace(tzinfo=None),limit)),
                  "hourly":("SELECT * FROM ems_gpt_core_hourly WHERE hour_start<=%s ORDER BY hour_start DESC LIMIT %s",(local_now().replace(tzinfo=None),limit)),
                  "daily":("SELECT * FROM ems_gpt_daily ORDER BY day_date DESC LIMIT %s",(limit,)),
                  "runs":("SELECT * FROM ems_gpt_plan_runs ORDER BY created_at DESC LIMIT %s",(limit,)),
                  "analytics":("SELECT * FROM ems_gpt_core_analytics_runs ORDER BY started_at DESC LIMIT %s",(limit,)),
                  "target-history":("SELECT * FROM ems_gpt_core_target_history ORDER BY slot_start DESC LIMIT %s",(limit,)),
                  "diagnostics":("SELECT * FROM ems_gpt_core_diagnostic_reports ORDER BY created_at DESC LIMIT %s",(limit,)),
                  "processes":("""SELECT d.*,
                    d.decision planned_decision,
                    CASE WHEN d.eligible=1 THEN 'ON' ELSE 'OFF' END planned_state,
                    COALESCE(o.requested_state,'AUTO') control_mode,
                    CASE WHEN o.requested_state='FORCE_ON' THEN 'ON'
                         WHEN o.requested_state='FORCE_OFF' THEN 'OFF'
                         WHEN d.eligible=1 THEN 'ON' ELSE 'OFF' END effective_state,
                    CASE d.process_name
                      WHEN 'BATTERY_IMPORT' THEN s.planned_buy_kwh
                      WHEN 'SELL_BAT' THEN s.planned_sell_kwh
                      WHEN 'SELL_PV' THEN s.planned_pv_export_kwh
                      WHEN 'PV_CWU' THEN s.planned_pv_to_cwu_kwh
                      WHEN 'PV_EV' THEN s.planned_pv_to_ev_kwh
                      WHEN 'HP_HEAT_DHW' THEN CASE WHEN s.heat_pump_window=1
                        THEN s.forecast_heat_pump_load_kwh ELSE 0 END
                      ELSE NULL END planned_energy_kwh
                    FROM ems_gpt_core_process_decisions d
                    JOIN ems_gpt_slots s ON s.slot_start=d.slot_start
                      AND s.plan_run_id=d.plan_run_id
                    LEFT JOIN ems_gpt_core_process_overrides o
                      ON o.process_name=d.process_name AND o.status='ACTIVE'
                      AND o.valid_from<d.valid_until AND o.valid_until>d.slot_start
                    WHERE d.slot_start>=%s ORDER BY d.slot_start,d.process_name LIMIT %s""",
                    (slot_start().replace(tzinfo=None),limit)),
                  "overrides":("SELECT * FROM ems_gpt_core_process_overrides ORDER BY requested_at DESC LIMIT %s",(limit,)),
                  "commands":("SELECT * FROM ems_gpt_core_commands ORDER BY created_at DESC LIMIT %s",(limit,)),
                  "process-execution":("SELECT * FROM ems_gpt_core_process_execution ORDER BY recorded_at DESC LIMIT %s",(limit,)),
                  "todo":queries_todo if name == "todo" else
                         ("SELECT * FROM ems_gpt_core_todo ORDER BY created_at DESC LIMIT %s",(limit,)),
                  "ai-runs":("SELECT * FROM ems_gpt_core_ai_runs ORDER BY started_at DESC LIMIT %s",(limit,)),
                  "appliances":("SELECT * FROM ems_gpt_core_appliance_daily ORDER BY local_day DESC,appliance_name LIMIT %s",(limit,)),
                }
                with db() as conn,conn.cursor() as cur: cur.execute(*queries[name]); rows=cur.fetchall()
                return self.json({"view":name,"count":len(rows),"rows":rows})
            if path.endswith("/api/economic-shadow") or path == "/api/economic-shadow":
                # Read-only, bounded future P slots; never invoke E as controller.
                with db() as conn, conn.cursor() as cur:
                    cur.execute(
                        "SELECT * FROM ems_gpt_slots WHERE actual_recorded_at IS NULL "
                        "AND slot_start >= %s ORDER BY slot_start LIMIT %s",
                        (slot_start().replace(tzinfo=None), 288))
                    rows = cur.fetchall()
                return self.json(inspect_production_slots(rows))
            if path.endswith("/icon.png") or path == "/icon.png":
                data = Path(icon_path).read_bytes(); self.send_response(200); self.send_header("Content-Type", "image/png"); self.send_header("Cache-Control", "no-store"); self.send_header("Content-Length", str(len(data))); self.end_headers(); return self.wfile.write(data)
            data = HTML.encode(); self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.send_header("Cache-Control", "no-store"); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
    
        def do_POST(self):
            path=self.path.split("?",1)[0].rstrip("/")
            if path.endswith("/api/settings") or path=="/api/settings":
                try:
                    length=min(65536,int(self.headers.get("Content-Length","0") or 0))
                    payload=json.loads(self.rfile.read(length) or b"{}")
                    return self.json({"status":"OK",**update_operational_settings(payload)})
                except (ValueError,TypeError,json.JSONDecodeError) as exc:
                    return self.json({"status":"REJECTED","error":str(exc)},HTTPStatus.BAD_REQUEST)
            if path.endswith("/api/executor/mode") or path=="/api/executor/mode":
                try:
                    length=min(65536,int(self.headers.get("Content-Length","0") or 0))
                    payload=json.loads(self.rfile.read(length) or b"{}")
                    actor=self.headers.get("X-Ingress-User") or "operator"
                    return self.json({"status":"OK", **update_executor_mode(payload, actor)})
                except (ValueError,TypeError,json.JSONDecodeError) as exc:
                    return self.json({"status":"REJECTED","error":str(exc)},HTTPStatus.BAD_REQUEST)
            if path.endswith("/api/process/override") or path=="/api/process/override":
                try:
                    length=min(65536,int(self.headers.get("Content-Length","0") or 0))
                    payload=json.loads(self.rfile.read(length) or b"{}")
                    actor=self.headers.get("X-Ingress-User") or "operator"
                    return self.json({"status":"OK", **update_process_override(payload, actor)})
                except (ValueError,TypeError,json.JSONDecodeError) as exc:
                    return self.json({"status":"REJECTED","error":str(exc)},HTTPStatus.BAD_REQUEST)
            if path.endswith("/api/executor/stage") or path=="/api/executor/stage":
                try:
                    return self.json(stage_executor_commands())
                except Exception as exc:
                    return self.json({"status":"ERROR","error":str(exc)},HTTPStatus.CONFLICT)
            if path.endswith("/api/connector/ack") or path=="/api/connector/ack":
                try:
                    length=min(65536,int(self.headers.get("Content-Length","0") or 0))
                    payload=json.loads(self.rfile.read(length) or b"{}")
                    return self.json(acknowledge_command(payload))
                except (ValueError,TypeError,json.JSONDecodeError) as exc:
                    return self.json({"status":"REJECTED","error":str(exc)},HTTPStatus.CONFLICT)
            if path.endswith("/api/planner/run") or path=="/api/planner/run":
                started_at = datetime.now(timezone.utc).isoformat()
                with LOCK:
                    STATE["modules"]["planner"] = "RUNNING"
                    STATE["modules"]["ppd"] = "WAITING"
                    STATE.setdefault("module_details", {})["planner"] = {
                        "activity": "Ręczne przeliczanie planu", "updated_at": started_at}
                    STATE["module_details"]["ppd"] = {
                        "activity": "Oczekiwanie na wynik planera", "updated_at": started_at}
                try:
                    result = run_serialized("planner", run_planner, "manual_api")
                    try:
                        ppd = (run_serialized("ppd", run_ppd, result.get("run_id"), "manual_api")
                               if result.get("status") != "WAITING" else {"status": "WAITING_FOR_PLAN"})
                    except Exception as ppd_exc:
                        ppd = {"status": "ERROR", "error": str(ppd_exc),
                               "plan_run_id": result.get("run_id")}
                        LOG.exception("manual PPD failed after successful planner run")
                    completed_at = datetime.now(timezone.utc).isoformat()
                    health = "RUNNING" if result.get("status") != "WAITING" else "WAITING"
                    with LOCK:
                        STATE["modules"]["planner"] = health
                        ppd_status = ppd.get("status")
                        STATE["modules"]["ppd"] = ("RUNNING" if ppd_status == "COMPLETED" and health == "RUNNING"
                                                   else "WAITING" if ppd_status in ("WAITING", "WAITING_FOR_PLAN") or health == "WAITING"
                                                   else "DEGRADED")
                        STATE["module_details"]["planner"] = {
                            "activity": "Plan opublikowany" if health == "RUNNING" else "Oczekiwanie na komplet danych",
                            "updated_at": completed_at}
                        STATE["module_details"]["ppd"] = {
                            "activity": (f"Błąd PPD: {ppd.get('error')}" if ppd.get("status") == "ERROR"
                                         else "Decyzje PPD odświeżone" if STATE["modules"]["ppd"] == "RUNNING"
                                         else "Oczekiwanie na plan"),
                            "updated_at": completed_at}
                        STATE["planner_failure_latched"] = None
                        STATE["ppd_failure_latched"] = (
                            str(ppd.get("error") or "PPD_FAILED")
                            if ppd.get("status") == "ERROR" else
                            "WAITING_FOR_VALID_PLAN"
                            if health == "WAITING" or ppd.get("status") in {"WAITING", "WAITING_FOR_PLAN"}
                            else f"PPD_NOT_COMPLETED:{ppd.get('status')}"
                            if ppd.get("status") != "COMPLETED" else None)
                    return self.json({"status":"ACCEPTED",**result,"ppd":ppd})
                except Exception as exc:
                    failed_at = datetime.now(timezone.utc).isoformat()
                    with LOCK:
                        STATE["modules"]["planner"] = "DEGRADED"
                        STATE["modules"]["ppd"] = "DEGRADED"
                        STATE["module_details"]["planner"] = {
                            "activity": f"Błąd przeliczenia: {exc}", "updated_at": failed_at}
                        STATE["module_details"]["ppd"] = {
                            "activity": "Zachowano ostatnie poprawne decyzje", "updated_at": failed_at}
                        STATE["planner_failure_latched"] = str(exc)
                    LOG.exception("manual planner failed")
                    return self.json({"status":"REJECTED","error":str(exc)},HTTPStatus.CONFLICT)
            if path.endswith("/api/rce/refresh") or path=="/api/rce/refresh":
                try:
                    params=parse_qs(urlparse(self.path).query)
                    requested=params.get("day",[None])[0]
                    target=datetime.strptime(requested,"%Y-%m-%d").date() if requested else None
                    result=refresh_rce(target)
                    return self.json(complete_rce_cycle(result,"manual_rce_refresh"))
                except Exception as exc: return self.json({"status":"ERROR","error":str(exc)},HTTPStatus.BAD_GATEWAY)
            if path.endswith("/api/forecast/refresh") or path=="/api/forecast/refresh":
                try: return self.json({"status":"ACCEPTED", "pv": refresh_pv_forecast(), "weather": refresh_weather_forecast()})
                except Exception as exc: return self.json({"status":"ERROR","error":str(exc)},HTTPStatus.INTERNAL_SERVER_ERROR)
            if path.endswith("/api/analytics/run") or path=="/api/analytics/run":
                try:
                    result=run_serialized("analytics", run_analytics)
                    return self.json({"status":"ACCEPTED", **result, "observer":run_ai_observer(result.get("run_id"))})
                except Exception as exc: return self.json({"status":"ERROR","error":str(exc)},HTTPStatus.INTERNAL_SERVER_ERROR)
            if path.endswith("/api/ai-observer/run") or path=="/api/ai-observer/run":
                try: return self.json(run_ai_observer())
                except Exception as exc: return self.json({"status":"ERROR","error":str(exc)},HTTPStatus.INTERNAL_SERVER_ERROR)
            if path.endswith("/api/diagnostics/run") or path=="/api/diagnostics/run":
                try: return self.json(run_serialized("diagnostics", generate_diagnostic_report, "manual_api"))
                except Exception as exc: return self.json({"status":"ERROR","error":str(exc)},HTTPStatus.INTERNAL_SERVER_ERROR)
            if path.endswith("/api/todo/review") or path=="/api/todo/review":
                try:
                    length=min(65536,int(self.headers.get("Content-Length","0") or 0))
                    payload=json.loads(self.rfile.read(length) or b"{}")
                    actor=self.headers.get("X-Ingress-User") or "operator"
                    return self.json({"status":"OK", **review_todo(payload, actor)})
                except (ValueError,TypeError,json.JSONDecodeError) as exc:
                    return self.json({"status":"REJECTED","error":str(exc)},HTTPStatus.BAD_REQUEST)
            return self.json({"error":"not_found"},HTTPStatus.NOT_FOUND)
    
        def log_message(self, fmt, *args):
            LOG.info("http " + fmt, *args)
    
    

    return Handler
