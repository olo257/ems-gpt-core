import ast
import pathlib
import re
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]
APP_SOURCE = (ROOT / "app.py").read_text(encoding="utf-8")
MODULE_SOURCES = {
    path.name: path.read_text(encoding="utf-8")
    for path in ROOT.glob("*_service.py")
}
WEBUI = (ROOT / "webui.html").read_text(encoding="utf-8")
PYTHON_SOURCE = "\n".join([APP_SOURCE, *MODULE_SOURCES.values()])
SOURCE = PYTHON_SOURCE + "\n" + WEBUI
CONFIG = (ROOT / "config.yaml").read_text(encoding="utf-8")
DOCS = (ROOT / "DOCS.md").read_text(encoding="utf-8")
README = (ROOT.parent / "README.md").read_text(encoding="utf-8")
PLANNER_README = (ROOT / "README.md").read_text(encoding="utf-8")
PLANNER_CONTRACT = (ROOT / "PLANNER_CONTRACT.md").read_text(encoding="utf-8")


class OfflineContractTests(unittest.TestCase):
    def test_soc_reachability_is_joint_and_measured_soc_is_never_clamped(self):
        planner = MODULE_SOURCES["planner_soc_service.py"]
        self.assertIn("def _soc_reachability_profile(", planner)
        self.assertIn("feasible_soc_path_pcts", planner)
        self.assertIn("unreachable_indices", planner)
        self.assertIn("lower_state = current if current < first_unit else first_unit", planner)
        self.assertIn("INVALID_INITIAL_SOC", planner)
        contract = PLANNER_CONTRACT
        for marker in (
            "CWU", "EV", "sprzedaż pozostałej nadwyżki",
            "ograniczenie produkcji jako ostatnia możliwość",
        ):
            self.assertIn(marker, contract)

    def test_python_parses(self):
        ast.parse(APP_SOURCE)
        for name, source in MODULE_SOURCES.items():
            with self.subTest(module=name):
                ast.parse(source)

    def test_version_is_consistent(self):
        app_version = re.search(r'^APP_VERSION = "([0-9]+\.[0-9]+\.[0-9]+)"$', APP_SOURCE, re.MULTILINE)
        config_version = re.search(r'^version: "([0-9]+\.[0-9]+\.[0-9]+)"$', CONFIG, re.MULTILINE)
        self.assertIsNotNone(app_version)
        self.assertIsNotNone(config_version)
        self.assertEqual(app_version.group(1), config_version.group(1))
        version = app_version.group(1)
        for label, source in (("README", README), ("planner README", PLANNER_README)):
            with self.subTest(document=label):
                self.assertRegex(source, rf"(?<![0-9]){re.escape(version)}(?![0-9])")
                self.assertIn(f"**{version}**", source)
        self.assertIn(f"## {version}", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))

    def test_impossible_soc_bridge_never_becomes_full_purchase_target(self):
        contract = PLANNER_CONTRACT
        self.assertNotIn("Jeżeli wymaganie przekracza pojemność, target wynosi", contract)
        self.assertIn("nie może zostać przekształcone w cel", contract)
        self.assertIn("Target nie jest progiem sprzedaży", contract)
        self.assertIn("nigdy nie przekracza 100%", contract)

    def test_soc_target_limits_grid_only_and_pv_has_physical_priority(self):
        contract = PLANNER_CONTRACT
        self.assertIn("ogranicza wyłącznie energię ładowania z sieci", contract)
        self.assertIn("ładowanie baterii PV do fizycznego maksimum 100%", contract)
        self.assertIn("sprzedaż pozostałej nadwyżki PV wyłącznie przy cenie > 0 PLN/kWh", contract)
        self.assertNotIn("ładowanie baterii do `soc_target`;\n3. CWU", contract)

    def test_internal_observer_remains_and_agent_worker_is_removed(self):
        observer = MODULE_SOURCES["observer_service.py"]
        api = (ROOT / "api_service.py").read_text(encoding="utf-8")
        self.assertIn("def run_ai_observer(", observer)
        self.assertIn("SHADOW_READ_ONLY", observer)
        self.assertFalse((ROOT / "agent_service.py").exists())
        self.assertFalse((ROOT / "observer_worker_service.py").exists())
        self.assertFalse((ROOT.parent / "ems_gpt_ai_observer_worker").exists())
        self.assertNotIn("/api/agent/", api)
        self.assertIn('"ai-runs"', api)

    def test_policy_uses_one_physical_model_and_no_target_relaxation(self):
        policy = MODULE_SOURCES['planner_policy_service.py']
        self.assertIn('required = tuple(float(v) for v in required_soc_pcts)', policy)
        self.assertIn('allow_terminal_shortfall=False', policy)
        self.assertIn('forbid_reserve_grid_load=True', policy)
        self.assertNotIn('terminal_soc_recovery(', policy)
        self.assertNotIn('relax_soc_requirement_to_reachable(', policy)

    def test_target_is_output_of_economic_solution(self):
        planner = MODULE_SOURCES['planner_service.py']
        self.assertIn('policy = solve_buy_policy_with_daily_recovery(', planner)
        self.assertIn('daily_close_indices=daily_close_indices', planner)
        self.assertIn('safety_required_soc_pcts=safety_required_soc', planner)
        self.assertIn('daily_close_soc_shortfall', planner)
        self.assertIn("targets = policy['targets']", planner)
        self.assertNotIn('target_contract = deterministic_soc_target_contract(', planner)

    def test_primary_policy_replaces_old_feedback_passes(self):
        planner = MODULE_SOURCES['planner_service.py']
        self.assertNotIn('def optimize_remaining_pass(', planner)
        self.assertNotIn('a.prepare_buy_windows(', planner)
        self.assertIn('original_rce_windows(cur, normalized_source, OPTIONS)', planner)

    def test_daily_exposes_soc_means_and_pv_bounds_without_global_counts(self):
        schema=MODULE_SOURCES["schema_service.py"]
        api=MODULE_SOURCES["api_service.py"]
        materializations=MODULE_SOURCES["materialization_service.py"]
        for field in ("soc_mean_7d_pct","soc_mean_14d_pct","soc_mean_28d_pct",
                      "soc_terminal_forecast_pct","pv_production_start_time",
                      "pv_production_end_time"):
            self.assertIn(field,schema)
            self.assertIn(field,WEBUI)
        for field in ("daily_record_count","learning_record_count",
                      "non_learning_record_count"):
            self.assertNotIn(field,api)
            self.assertNotIn(field,WEBUI)
        self.assertIn("actual_pv_total_kwh>0.001",materializations)

    def test_four_soc_contracts_are_persisted_and_visible(self):
        schema=MODULE_SOURCES["schema_service.py"]
        planner=MODULE_SOURCES["planner_service.py"]
        for field in ("soc_reserve_pct","soc_required_pct",
                      "soc_charge_target_pct","soc_sale_floor_pct"):
            self.assertIn(field,schema)
            self.assertIn(field,planner)
            self.assertIn(field,WEBUI)
        self.assertNotIn("PPD_VOLUNTARY_GRID_LOAD_NOT_NEUTRAL",
                         MODULE_SOURCES["ppd_service.py"])

    def test_soc_hold_for_future_sale_is_completely_removed(self):
        planner = MODULE_SOURCES["planner_service.py"] + MODULE_SOURCES["planner_dispatch_service.py"]
        for obsolete in (
            "Ochrona SOC przed sprzedażą",
            "SOC_HOLD_FOR_FUTURE_SALE",
            "allow_grid_hold",
            "orphan_grid_hold",
        ):
            self.assertNotIn(obsolete, planner)
        self.assertIn("floor_pct = max(reserve, min(100.0, float(sale_floor_pct[index])))", planner)
        self.assertIn("current_energy-battery_sell/eta_d < capacity*floor_pct/100-1e-9", planner)
        self.assertIn("max_grid_import_kw=max_grid_import_kw", planner)
        self.assertNotIn("enforced_target_unit", planner)

    def test_hourly_and_daily_soc_boundaries_are_continuous_actuals(self):
        materialization = MODULE_SOURCES["materialization_service.py"]
        schema = MODULE_SOURCES["schema_service.py"]
        self.assertIn("def _actual_soc_bounds", materialization)
        self.assertIn("actual_recorded_at IS NOT NULL AND soc_end_pct IS NOT NULL", materialization)
        self.assertIn("slot_start<%s", materialization)
        self.assertGreaterEqual(materialization.count("soc_start_pct=%s,soc_end_pct=%s"), 4)
        self.assertIn('(\"ems_gpt_core_hourly\", \"ems_gpt_daily\")', schema)
        self.assertIn("['soc_start_pct','SOC początek']", WEBUI)
        self.assertIn("for(const view of ['hourly','daily'])", WEBUI)
        self.assertIn("selected.add('soc_start_pct')", WEBUI)
        self.assertIn("selected.add('soc_end_pct')", WEBUI)

    def test_historical_soc_sets_each_daily_terminal_boundary(self):
        planner = MODULE_SOURCES["planner_service.py"]
        executor = MODULE_SOURCES["executor_service.py"]
        for key in (
            "soc_target_history_weight_7d_pct",
            "soc_target_history_weight_14d_pct",
            "soc_target_history_weight_28d_pct",
        ):
            self.assertIn(key, planner)
            self.assertIn(key, executor)
        self.assertIn("daily_terminal_soc[planning_day] = end_of_day_soc_target(", planner)
        self.assertIn("daily_close_soc_requirements(", planner)
        self.assertIn("required_soc_pcts=daily_required_soc", planner)
        self.assertNotIn("waived_daily_closes", planner)
        self.assertIn("Wagi końcowego SOC 7/14/28 dni muszą sumować się do 100%", executor)

    def test_battery_flow_accuracy_is_diagnostic_only(self):
        analytics = MODULE_SOURCES["analytics_service.py"]
        planner = MODULE_SOURCES["planner_service.py"]
        for metric in (
            "battery_charge_wape_pct",
            "battery_discharge_wape_pct",
            "battery_charge_active_mae_kwh",
            "battery_discharge_active_mae_kwh",
        ):
            self.assertIn(metric, analytics)
            self.assertNotIn(metric, planner)
        self.assertIn('"battery_flow_mode": "DIAGNOSTIC_READ_ONLY"', analytics)

    def test_planner_publishes_the_hp_load_used_by_soc_optimization(self):
        planner = MODULE_SOURCES["planner_service.py"]
        schema = MODULE_SOURCES["schema_service.py"]
        for column in (
            "forecast_heat_pump_load_kwh",
            "forecast_heat_pump_dhw_load_kwh",
        ):
            self.assertIn(f'"{column} DOUBLE NULL"', schema)
            self.assertIn(f"p.{column}=s.{column}", planner)
        self.assertIn(
            'work["forecast_heat_pump_dhw_load_kwh"] = historical_dhw_kwh',
            planner,
        )

    def test_target_history_is_observational_only(self):
        analytics = MODULE_SOURCES["analytics_service.py"]
        planner = MODULE_SOURCES["planner_service.py"]
        self.assertIn('target_history_mode": "SHADOW_READ_ONLY"', analytics)
        self.assertIn("ems_gpt_core_target_history", analytics)
        self.assertNotIn("ems_gpt_core_target_history", planner)
        self.assertNotIn("target_suggested_correction_pct", planner)

    def test_sale_is_optional_and_cannot_expand_buy_permissions(self):
        policy = MODULE_SOURCES['planner_policy_service.py']
        self.assertIn("baseline = attempt('PRIMARY_BUY', original)", policy)
        self.assertIn("except EnergyInfeasible as primary_error:", policy)
        self.assertIn("assessment['eligible']", policy)
        self.assertNotIn("enforced_daily_required[failed_index] =", MODULE_SOURCES['planner_service.py'])

    def test_executor_scripts_are_explicit_configuration_fields(self):
        config_service = MODULE_SOURCES["config_service.py"]
        executor = MODULE_SOURCES["executor_service.py"]
        for process in (
            "battery_import", "battery_export", "pv_cwu", "pv_ev", "hp_heat_dhw"
        ):
            for state in ("on", "off"):
                key = f"executor_{process}_{state}_script"
                entity_id = f"script.ems_gpt_core_{process}_{state}"
                self.assertIn(f"{key}: {entity_id}", CONFIG)
                self.assertIn(f'"{key}": "{entity_id}"', config_service)
                self.assertIn(key, executor)
        self.assertIn("configured_service_map()", executor)

    def test_planner_contract_is_versioned_and_keeps_core_definitions(self):
        self.assertIn("kanoniczny kontrakt RCE, planera i SOC", PLANNER_CONTRACT)
        self.assertIn("`soc_required_pct` jest wymaganym zapotrzebowaniem energetycznym", PLANNER_CONTRACT)
        self.assertIn("`soc_target` / `soc_charge_target_pct` jest sufitem", PLANNER_CONTRACT)
        self.assertIn("wspólny najwyższy target", PLANNER_CONTRACT)
        self.assertIn("`soc_floor` jest wyłącznie dolną granicą", PLANNER_CONTRACT)
        self.assertIn("PV + rozładowanie baterii + import", PLANNER_CONTRACT)
        self.assertIn("ogranicza wyłącznie energię ładowania z sieci", PLANNER_CONTRACT)
        self.assertIn("pozostawia ostatni poprawny plan", PLANNER_CONTRACT)

    def test_modular_runtime_boundaries(self):
        self.assertIn("from observer_service import", APP_SOURCE)
        self.assertIn("from diagnostics_service import", APP_SOURCE)
        self.assertIn("from todo_service import", APP_SOURCE)
        self.assertIn("from analytics_service import", APP_SOURCE)
        self.assertIn("from scheduler_service import", APP_SOURCE)
        self.assertIn("from api_service import", APP_SOURCE)
        self.assertIn("from executor_service import", APP_SOURCE)
        self.assertIn("from ingestion_service import", APP_SOURCE)
        self.assertIn("from telemetry_service import", APP_SOURCE)
        self.assertIn("from materialization_service import", APP_SOURCE)
        self.assertIn("from slot_calendar_service import", APP_SOURCE)
        self.assertIn("from ha_gateway_service import", APP_SOURCE)
        self.assertIn("from runtime_service import", APP_SOURCE)
        self.assertIn("from database_service import", APP_SOURCE)
        self.assertIn("from recovery_service import", APP_SOURCE)
        self.assertIn("from time_service import", APP_SOURCE)
        self.assertIn("from config_service import", APP_SOURCE)
        self.assertIn("from planner_service import", APP_SOURCE)
        self.assertIn("from schema_service import", APP_SOURCE)
        self.assertIn("_PLANNER = build_planner(PlannerAdapters(", APP_SOURCE)
        self.assertIn("def build_planner(", MODULE_SOURCES["planner_service.py"])
        self.assertIn("def ensure_runtime_schema(", MODULE_SOURCES["schema_service.py"])
        self.assertIn("_EXECUTOR = build_executor(ExecutorAdapters(", APP_SOURCE)
        self.assertIn("_INGESTION = build_ingestion(IngestionAdapters(", APP_SOURCE)
        self.assertIn("Handler = build_handler(ApiAdapters(", APP_SOURCE)
        self.assertNotIn("class Handler(", APP_SOURCE)
        self.assertIn("class Handler(", MODULE_SOURCES["api_service.py"])
        self.assertIn("def build_executor(", MODULE_SOURCES["executor_service.py"])
        self.assertIn("def build_ingestion(", MODULE_SOURCES["ingestion_service.py"])
        self.assertIn("def build_telemetry(", MODULE_SOURCES["telemetry_service.py"])
        self.assertIn("def build_materializations(", MODULE_SOURCES["materialization_service.py"])
        self.assertIn("_MATERIALIZATIONS = build_materializations(MaterializationAdapters(", APP_SOURCE)
        self.assertIn("_SLOT_CALENDAR = build_slot_calendar(SlotCalendarAdapters(", APP_SOURCE)
        self.assertIn("_HA_GATEWAY = build_home_assistant_gateway(HomeAssistantAdapters(", APP_SOURCE)
        self.assertIn("_RUNTIME = build_runtime(APP_NAME, APP_VERSION, LOG)", APP_SOURCE)
        self.assertIn("_DATABASE = build_database(OPTIONS, TZ)", APP_SOURCE)
        self.assertIn("_RECOVERY = build_recovery(RecoveryAdapters(", APP_SOURCE)
        self.assertIn("_TIME = build_time_service(TimeAdapters(", APP_SOURCE)
        self.assertIn("OPTIONS = load_options(OPTIONS_PATH, RUNTIME_SETTINGS_PATH)", APP_SOURCE)
        self.assertIn('with_name("webui.html")', APP_SOURCE)
        self.assertNotIn("<!doctype html>", APP_SOURCE)
        self.assertIn("<!doctype html>", WEBUI)
        self.assertIn("SHADOW_READ_ONLY", MODULE_SOURCES["observer_service.py"])

    def test_stability_scheduler_and_health_contract(self):
        self.assertIn("heavy_job_lock = threading.RLock()", SOURCE)
        self.assertIn('run_serialized("recovery_materializations"', SOURCE)
        self.assertIn("recovery_rebuild_day != clock.date()", SOURCE)
        self.assertNotIn('if start.minute == 8:', SOURCE)
        self.assertIn("if minute < 15:", SOURCE)
        self.assertIn("heartbeat_age < 180", SOURCE)
        self.assertIn('readiness == "READY"', SOURCE)
        self.assertIn('path.endswith("/ready")', SOURCE)
        self.assertIn("executor dispatch suppressed", SOURCE)
        loop = MODULE_SOURCES["scheduler_service.py"]
        self.assertEqual(loop.count("a.rebuild_recovery_materializations"), 2)
        self.assertIn(
            'run_serialized("slot_materializations", a.rebuild_recovery_materializations, 1)',
            loop,
        )
        self.assertIn('a.state["rce"] = {', loop)
        self.assertIn('"status": "ALREADY_COMPLETED"', loop)
        self.assertIn('json.loads(prior_rce.get("payload_json")', loop)
        self.assertIn('"RCE import completed: status=%s rows=%s/%s planner=%s"', loop)
        self.assertIn('"RCE import failed: target=%s"', loop)
        self.assertIn('"rce_dependent_cycle_failed"', APP_SOURCE)
        self.assertIn('"planner": {"status": "ERROR", "error": str(exc)}', APP_SOURCE)
        self.assertIn('"RCE dependent cycle failed after complete import"', APP_SOURCE)
        self.assertIn('should_run_slot_replan(clock, start, last_run,', loop)
        self.assertIn('rce_done or hp_settings_changed, trigger["reasons"]', loop)
        self.assertIn('"event_replan"', loop)
        self.assertNotIn('"hourly_replan"', loop)
        self.assertIn('"slot_replan_failed"', loop)
        self.assertIn('"RCE state restored: status=ALREADY_COMPLETED rows=%s/%s target=%s"', loop)
        self.assertIn("id='rceStatus'", WEBUI)
        self.assertIn("rs.rows??'—'", WEBUI)
        self.assertIn("currentView!=='configuration'", WEBUI)
        self.assertIn("loadView(currentView)},30000", WEBUI)
        self.assertIn("rce_event_keys(clock)", MODULE_SOURCES["scheduler_service.py"])

    def test_watchdog_uses_early_liveness_endpoint(self):
        api = MODULE_SOURCES["api_service.py"]
        self.assertIn("watchdog: http://[HOST]:[PORT:8099]/live", CONFIG)
        self.assertIn('path.endswith("/live")', api)
        self.assertIn('"status": "PROCESS_RUNNING"', api)
        self.assertIn("server_thread.start()", APP_SOURCE)
        main_position = APP_SOURCE.index("def main()")
        self.assertLess(APP_SOURCE.index("server_thread.start()", main_position),
                        APP_SOURCE.index("initialize()", main_position))
        self.assertIn("database_ok and status_ok", api)

    def test_hp_manual_duration_and_plan_priority(self):
        self.assertNotIn("hpManualHours", SOURCE)
        self.assertNotIn("body.minutes=60", SOURCE)
        self.assertIn('"OVERRIDE" if requested else', SOURCE)
        self.assertNotIn('True if external_hp_on else planned_on', SOURCE)
        self.assertNotIn('external_hp_control_preserved', SOURCE)
        self.assertIn('False if requested == "FORCE_OFF" else planned_on', SOURCE)
        self.assertNotIn('external_manual_on', MODULE_SOURCES["planner_service.py"])
        self.assertIn('external_manual = requested is None and observed == "RUNNING"', SOURCE)
        self.assertIn('indefinite_override = requested in {"FORCE_ON", "FORCE_OFF"}', SOURCE)
        self.assertIn("manualOff?'WYŁĄCZONY':'AUTO'", SOURCE)
        self.assertIn("manualOff?'danger'", SOURCE)
        observed_position = SOURCE.index('observed = None if energy_value is None')
        external_position = SOURCE.index('external_manual = requested is None and observed == "RUNNING"')
        self.assertLess(observed_position, external_position)
        self.assertIn('FUTURE_PROCESS_NAMES = ("COOL_DHW",)', SOURCE)
        self.assertIn("PLANOWANE — LATO", WEBUI)

    def test_all_hp_modes_are_materialized_and_analyzed(self):
        materializations = MODULE_SOURCES["materialization_service.py"]
        analytics = MODULE_SOURCES["analytics_service.py"]
        schema = MODULE_SOURCES["schema_service.py"]
        for mode in ("heating", "dhw", "cooling"):
            for direction in ("consumed", "generated"):
                column = f"actual_{mode}_{direction}_kwh"
                self.assertIn(column, materializations)
                self.assertIn(column, analytics)
                self.assertIn(column, schema)
        self.assertIn("metrics.update(_hp_execution_metrics(", analytics)
        self.assertIn('options.get("hp_mode_min_energy_kwh", 0.02)', analytics)
        self.assertIn("cooling_production_start_time", materializations)
        self.assertIn("cooling_production_end_time", materializations)
        self.assertIn("TIME(slot_start)", materializations)
        self.assertIn("MODIFY COLUMN {column} TIME NULL", schema)
        self.assertIn("hp_cool_energy_consumed", MODULE_SOURCES["entity_mapping_service.py"])
        self.assertIn("load_entity_mapping(", APP_SOURCE)
        self.assertIn("AVG(COALESCE(actual_dhw_consumed_kwh,0)) mean_dhw_kwh", MODULE_SOURCES["planner_hp_service.py"])
        self.assertIn("historical_dhw_kwh", MODULE_SOURCES["planner_service.py"])

    def test_app_status_card_uses_backend_start_time(self):
        self.assertIn('"started_at": datetime.now(timezone.utc).isoformat()', SOURCE)
        for label in ("URUCHOMIONY", "STARTUJE", "TRYB OGRANICZONY", "BŁĄD", "BRAK POŁĄCZENIA"):
            self.assertIn(label, SOURCE)
        self.assertIn("s.started_at", SOURCE)
        self.assertIn("id='appStatus'", SOURCE)
        self.assertIn("document.getElementById('appStatus')", SOURCE)
        self.assertNotIn("id='status'", SOURCE)
        self.assertIn("uruchomiono:", SOURCE)
        self.assertNotIn("Wersja: … · heartbeat: …", SOURCE)

    def test_panel_translates_technical_connection_and_executor_states(self):
        self.assertIn("CONNECTED:'POŁĄCZONY'", WEBUI)
        self.assertIn("LIVE:'URUCHOMIONE'", WEBUI)
        self.assertIn("db.textContent=displayStatus(s.database)", WEBUI)
        self.assertIn("executor.textContent=displayStatus(s.executor)", WEBUI)
        self.assertIn("executor.className='value '+statusTone(s.executor)", WEBUI)

    def test_hourly_source_version_tracks_runtime(self):
        self.assertNotIn("'CORE_0_22_1',%s,%s,%s) ON DUPLICATE KEY UPDATE", SOURCE)
        self.assertIn("f\"CORE_{APP_VERSION.replace('.', '_')}\"", SOURCE)

    def test_ai_observer_is_read_only_and_persisted(self):
        self.assertIn("def run_ai_observer", SOURCE)
        self.assertIn('"mode": "SHADOW_READ_ONLY"', SOURCE)
        self.assertIn('"PLAN_WRITE", "PPD_WRITE", "COMMAND_WRITE", "HA_SERVICE_CALL"', SOURCE)
        self.assertIn("INSERT INTO ems_gpt_core_ai_runs", SOURCE)
        self.assertIn("run_ai_observer(analytics_result.get(\"run_id\"))", SOURCE)

    def test_external_observer_worker_bridge_is_removed(self):
        api = MODULE_SOURCES["api_service.py"]
        self.assertFalse((ROOT / "observer_worker_service.py").exists())
        self.assertNotIn("/api/agent/observer-result", api)
        self.assertIn("def run_ai_observer(", MODULE_SOURCES["observer_service.py"])

    def test_command_expiry_covers_dispatched_and_accepted(self):
        self.assertIn("def expire_stale_commands", SOURCE)
        self.assertIn("'READY_FOR_CONNECTOR','DISPATCHED','ACCEPTED'", SOURCE)
        loop = MODULE_SOURCES["scheduler_service.py"]
        self.assertIn("expire_stale_commands()", loop)

    def test_observer_todo_lifecycle(self):
        self.assertIn('require_consecutive_days=item["severity"] != "CRITICAL"', SOURCE)
        self.assertIn("consecutive >= 3", SOURCE)
        self.assertIn("def maintain_todo_archive", SOURCE)
        self.assertIn("def reconcile_diagnostic_todos", SOURCE)
        self.assertIn("def review_todo", SOURCE)
        self.assertIn('path.endswith("/api/todo/review")', SOURCE)

    def test_v3_analytics_metrics_are_migrated(self):
        for metric in ("pv_bias_kwh", "load_bias_kwh", "import_bias_kwh",
                       "export_bias_kwh", "soc_mae_pct", "net_cost_variance_pln"):
            self.assertIn(metric, SOURCE)
        analytics = MODULE_SOURCES["analytics_service.py"]
        self.assertIn("metric_rows = [row for row in rows if _is_core_quality_slot(row)]", analytics)
        self.assertIn('_wape(pv_metric_rows, "forecast_pv_total_kwh", "actual_pv_total_kwh")', analytics)
        self.assertIn('_wape(metric_rows, "forecast_load_kwh", "actual_native_load_kwh")', analytics)
        self.assertIn('"load_basis": "HOUSEHOLD_EXCLUDING_EV_AND_HEAT_PUMP"', analytics)
        self.assertIn('"metric_confidence_pct"', analytics)
        self.assertIn('"import_event_f1_pct"', analytics)
        self.assertIn('"export_event_f1_pct"', analytics)
        self.assertIn('for r in metric_rows)', analytics)

    def test_planner_uses_all_available_rce_slots(self):
        planner = MODULE_SOURCES["planner_service.py"]
        materialization = MODULE_SOURCES["materialization_service.py"]
        self.assertNotIn("ORDER BY slot_start LIMIT 96", planner)
        self.assertIn("checks[\"n\"]==len(source)", planner)
        self.assertIn("MISSING_LOAD_FORECAST", planner)
        self.assertNotIn("ORDER BY slot_start LIMIT 192", materialization)
        self.assertIn("LIMIT 2688", materialization)
        self.assertIn("ostatni ciągły niezamknięty slot", PLANNER_CONTRACT)
        self.assertIn("Replan nie może kończyć się na granicy dnia", PLANNER_CONTRACT)

    def test_grid_supply_label_requires_a_physical_grid_flow(self):
        ppd = MODULE_SOURCES["ppd_service.py"]
        self.assertIn('"Zasilanie z sieci" if grid_load > technical_threshold', ppd)
        self.assertIn("grid_load = max(0.0, load - pv_to_load - battery_to_load)", ppd)

    def test_migration_audit_closure(self):
        self.assertIn('\"ai_observer\": \"SHADOW_READ_ONLY\"', SOURCE)
        self.assertIn('grid_to_battery >= float(OPTIONS.get("technical_flow_threshold_kwh",0.05))', SOURCE)
        self.assertIn("module_name=%s AND title=%s", SOURCE)
        self.assertIn("status IN ('WATCHING','OPEN','SUGGESTED')", SOURCE)
        self.assertIn('(command_id,slot_start,slot_id,process_name', SOURCE)

    def test_allocator_is_materialized_in_hour_and_daily(self):
        self.assertIn('core_schema_0_24_2', SOURCE)
        self.assertIn('UPDATE ems_gpt_core_hourly SET planned_pv_to_bat_kwh', SOURCE)
        self.assertIn('UPDATE ems_gpt_daily SET planned_pv_to_bat_kwh', SOURCE)

    def test_quantitative_allocator_and_independent_soc(self):
        for field in ("planned_pv_to_bat_kwh", "planned_pv_to_cwu_kwh",
                      "planned_pv_to_ev_kwh", "planned_pv_curtail_kwh"):
            self.assertIn(field, SOURCE)
        self.assertNotIn("target=min(95,max(floor,targets[i]))", SOURCE)
        planner = MODULE_SOURCES["planner_service.py"]
        self.assertNotIn("evening_soc_target_pct", planner)
        self.assertNotIn("terminal_soc_value_weight", planner)

    def test_historical_slot_relations_have_fail_closed_audit(self):
        self.assertIn("def backfill_slot_relations", SOURCE)
        self.assertIn('"ready": not any(unresolved.values())', SOURCE)
        self.assertIn('WHERE slot_start IS NOT NULL AND slot_id IS NULL', SOURCE)

    def test_canonical_time_and_dst_contract(self):
        for marker in ("ems_gpt_core_slot_calendar", "slot_id", "slot_start_utc",
                       "utc_offset_minutes", "local_fold", "slot_index_local"):
            self.assertIn(marker, SOURCE)
        self.assertIn("minute % 10 == 0", SOURCE)
        self.assertNotIn("hour==0 and 1<=minute<10", SOURCE)

    def test_rce_and_battery_import_regressions(self):
        self.assertIn('{"sell":raw,"buy":raw+margin', SOURCE)
        self.assertIn('"BUY_ALLOWED" if buy > flow_threshold',
                      MODULE_SOURCES["planner_service.py"])
        self.assertNotIn("PPD_VOLUNTARY_GRID_LOAD_NOT_NEUTRAL", SOURCE)
        self.assertNotIn("VOLUNTARY_GRID_LOAD_WITHOUT_BATTERY_CHARGE", SOURCE)
        self.assertIn("voluntary_grid_load =", MODULE_SOURCES["planner_dispatch_service.py"])
        ingestion = MODULE_SOURCES["ingestion_service.py"]
        config = MODULE_SOURCES["config_service.py"]
        self.assertNotIn("sale_session", ingestion)
        self.assertNotIn("sale_morning_start_hour", config)
        self.assertNotIn("sale_evening_end_hour", config)
        self.assertIn("derive_price_windows", ingestion)
        self.assertIn('audit_stage(cur,run_id,"REPLENISHMENT"', MODULE_SOURCES["planner_service.py"])

    def test_rce_import_is_the_single_writer_of_price_windows(self):
        planner = MODULE_SOURCES["planner_service.py"]
        ingestion = MODULE_SOURCES["ingestion_service.py"]
        self.assertNotIn("derive_price_windows", planner)
        self.assertNotIn("UPDATE ems_gpt_slots SET sale_window", planner)
        self.assertIn("validate_rce_market_window(row)", planner)
        self.assertIn("market_window=IF(actual_recorded_at IS NULL,VALUES(market_window),market_window)", ingestion)
        self.assertIn("SET sale_window=%s,buy_window=%s,market_window=%s", ingestion)
        self.assertIn("właścicielem zapisów", PLANNER_CONTRACT)

    def test_operational_constants_are_panel_configurable(self):
        for setting in (
            "buy_window_tolerance_pln_kwh", "planned_flow_threshold_kwh",
            "technical_flow_threshold_kwh", "soc_floor_max_pct", "soc_target_max_pct",
            "hp_min_heating_hours", "hp_min_cycle_hours",
            "hp_min_cycle_break_hours", "hp_max_cycle_break_hours",
            "telemetry_min_samples_per_slot", "telemetry_learning_coverage_pct",
            "observer_pv_wape_warn_pct", "observer_load_wape_warn_pct",
            "observer_soc_mae_warn_pct", "observer_cost_variance_warn_pln",
            "observer_min_quality_score_pct",
        ):
            self.assertIn(f'"{setting}"', SOURCE)
        self.assertNotIn("CASE WHEN COUNT(t.captured_at)>=12", SOURCE)

    def test_neutral_typo_is_normalized(self):
        self.assertIn("IN ('NEURAL','NEUTRAL')", SOURCE)
        self.assertIn("replace(/^NEU\\\\s*RAL$/i,'NEUTRAL')", SOURCE)

    def test_table_formatter_preserves_letter_t(self):
        self.assertNotIn("replace('T',' ')", SOURCE)
        self.assertIn("if(text[10]==='T')", SOURCE)
        self.assertIn("if(text.length===16)text+=':00'", SOURCE)

    def test_canonical_market_and_flow_contract_is_persisted_and_validated(self):
        self.assertIn("market_window", SOURCE)
        self.assertIn("market_window NOT IN ('BUY','SELL','NEUTRAL')", SOURCE)
        self.assertIn("planned_battery_charge_kwh>0.000001 AND planned_battery_discharge_kwh>0.000001", SOURCE)
        self.assertIn("heat_pump_window NOT IN (0,1)", SOURCE)
        self.assertIn("CORE_0_40_5", SOURCE)

    def test_planner_and_ppd_have_separate_slot_write_ownership(self):
        planner = MODULE_SOURCES["planner_service.py"]
        ppd = MODULE_SOURCES["ppd_service.py"]
        self.assertNotIn("p.planned_pv_to_cwu_kwh=", planner)
        self.assertNotIn("p.planned_pv_to_ev_kwh=", planner)
        self.assertNotIn("p.planned_pv_export_kwh=", planner)
        self.assertNotIn("p.planned_pv_curtail_kwh=", planner)
        self.assertNotIn("p.recommendation=", planner)
        self.assertIn("return max(0.0, pv - load - pv_to_bat)", ppd)
        self.assertIn("target_read_only", ppd)

    def test_planner_input_writers_share_the_heavy_job_lock(self):
        self.assertIn('run_serialized("load_learning", _learn_missing_load)', APP_SOURCE)
        self.assertIn('run_serialized("pv_forecast", _INGESTION.refresh_pv_forecast)', APP_SOURCE)
        self.assertIn('run_serialized("rce_import", _INGESTION.refresh_rce, target_day)', APP_SOURCE)
        self.assertIn('run_serialized("planner", run_planner', APP_SOURCE)

    def test_executor_is_safe_by_default(self):
        self.assertIn("executor_enabled: false", CONFIG)
        self.assertIn("executor_dry_run: true", CONFIG)
        self.assertIn('executor_activation_ack: ""', CONFIG)
        self.assertIn('EMS_CONNECTOR_ACCEPTED', SOURCE)

    def test_executor_service_adapter_and_status(self):
        self.assertIn('service_url = f"{a.ha_api}/services/{domain}/{service}"', SOURCE)
        self.assertIn('if return_response:', SOURCE)
        self.assertIn('service_url += "?return_response"', SOURCE)
        self.assertIn('return_response=True', SOURCE)
        self.assertIn('state = "DRY_RUN" if dry_run else "LIVE"', SOURCE)
        self.assertIn('STATE["executor"] = "OFF"', SOURCE)

    def test_executor_startup_respects_explicit_enabled_setting(self):
        self.assertIn("def enable_production_on_startup()", SOURCE)
        self.assertIn("startup_executor = enable_production_on_startup()", SOURCE)
        self.assertIn('configured_enabled = bool(OPTIONS.get("executor_enabled", False))', SOURCE)
        self.assertIn('live = configured_enabled and not missing', SOURCE)
        self.assertIn('"executor_enabled": live', SOURCE)
        self.assertIn('"executor_dry_run": not live', SOURCE)
        self.assertIn('"missing_safe_script_mappings": missing', SOURCE)

    def test_circulation_is_outside_application_control_and_panel(self):
        self.assertNotRegex(SOURCE, r"switch\.[a-z0-9_]*cyrkul[a-z0-9_]*")
        process_contract = SOURCE[SOURCE.index("PROCESS_NAMES ="):SOURCE.index("OVERRIDE_STATES =")]
        self.assertNotIn("MANUAL_CIRCULATION", process_contract)
        self.assertIn("/api/process-status", SOURCE)
        self.assertNotIn("circulationActual", SOURCE)
        self.assertNotIn("circulationStatus", SOURCE)
        self.assertNotIn("Pompa cyrkulacyjna: DZIAŁA", SOURCE)
        self.assertIn("applicationStatus", SOURCE)
        self.assertIn("Wersja: ${s.version", SOURCE)

    def test_direct_battery_source_needs_explicit_sign(self):
        self.assertIn("direct_battery_power_mode: discharge_positive", CONFIG)
        self.assertIn("charge_positive", CONFIG)
        self.assertIn("discharge_positive", CONFIG)

    def test_no_runtime_dependency_on_v3_measurement_helpers(self):
        from entity_mapping_service import ENTITY_KEYS
        self.assertTrue({"battery_direct", "grid", "soc"} <= ENTITY_KEYS)
        mapping = MODULE_SOURCES["entity_mapping_service.py"]
        # Telemetry and PV sources must not use hard-coded HA entity identifiers.
        for source in (APP_SOURCE, mapping):
            self.assertNotRegex(source, r"\b(?:sensor|binary_sensor|switch|light)\.[a-z0-9_]+")
        self.assertIn('"source": "EMS_GPT_SLOTS"', SOURCE)
        self.assertNotIn('battery_source = "LEGACY_HELPERS"', SOURCE)

    def test_independent_processes_are_present(self):
        for name in ("BATTERY_IMPORT", "SELL_BAT", "SELL_PV", "PV_CWU", "PV_EV", "HP_HEAT_DHW"):
            self.assertIn(name, SOURCE)
        self.assertNotIn('"HP_DHW"', SOURCE)
        self.assertNotIn('"MANUAL_CIRCULATION"', SOURCE)

    def test_heat_dhw_uses_actual_garden_temperature_and_configured_threshold(self):
        for marker in ("night_heating_threshold_c", "hp_temperature_eligible",
                       "temperature_counts(cur, profile", "AND actual_temperature_c{operator}%s",
                       "profile.temperature_samples", "slot_start<=%s"):
            self.assertIn(marker, SOURCE)
        self.assertNotIn("MIN(forecast_temperature_c) night_min", SOURCE)
        self.assertNotIn("COUNT(actual_temperature_c) sample_count", SOURCE)
        self.assertIn("i in hp_selected_indices", SOURCE)
        self.assertIn("heat_pump_window=%s", SOURCE)
        self.assertIn('_database_bool(row.get("heat_pump_window")', SOURCE)
        self.assertNotIn('hp_window = bool(row.get("heat_pump_window"))', SOURCE)

    def test_dhw_energy_cannot_mark_space_heating_as_running(self):
        materialization = MODULE_SOURCES["materialization_service.py"]
        self.assertIn('"HP_HEAT_DHW": (round(hp_heat_cons + hp_cool_cons, 6)', materialization)
        self.assertIn('if hp_heat_cons is not None and hp_cool_cons is not None else None', materialization)
        self.assertNotIn('"HP_HEAT_DHW": round(hp_heat_cons + dhw_energy, 6)', materialization)

    def test_hp_planning_is_independent_from_ppd_and_execution_overrides(self):
        planner = MODULE_SOURCES["planner_service.py"]
        hp = MODULE_SOURCES["planner_hp_service.py"]
        self.assertNotIn("ems_gpt_core_process_decisions", planner)
        self.assertNotIn("ems_gpt_core_process_overrides", planner)
        self.assertIn("COALESCE(h.heat_enabled,s.heat_pump_window)", hp)
        hp_history = hp[hp.index("SELECT s.slot_start,"):]
        hp_history = hp_history[:hp_history.index("ORDER BY s.slot_start")]
        self.assertNotIn("actual_recorded_at", hp_history)

    def test_executor_fails_closed_when_hp_planner_window_is_off(self):
        executor = MODULE_SOURCES["executor_service.py"]
        self.assertIn("planner_heat_pump_window", executor)
        self.assertIn("planned_on = planned_on and planner_window", executor)
        self.assertIn("HP_PLANNER_WINDOW_OFF", executor)
        self.assertNotIn('planned_on = bool(row["eligible"])', executor)

    def test_ppd_copies_target_affecting_decisions_without_recalculation(self):
        ppd = MODULE_SOURCES["ppd_service.py"]
        self.assertIn("def plan_bound_decisions", ppd)
        self.assertNotIn("def _sale_economics", ppd)
        self.assertNotIn("grid_policy_planned=%s,export_policy_planned=%s", ppd)
        self.assertIn("decisions = plan_bound_decisions(decision_row, threshold)", ppd)
        self.assertIn('0 if process == "SELL_PV" else 1', ppd)

    def test_process_view_separates_plan_override_and_effective_state(self):
        api = MODULE_SOURCES["api_service.py"]
        for field in ("planned_decision", "planned_state", "control_mode",
                      "effective_state", "planned_energy_kwh"):
            self.assertIn(field, api)
            self.assertIn(f"['{field}'", WEBUI)
        self.assertIn("WHEN 'BATTERY_IMPORT' THEN s.planned_buy_kwh", api)
        self.assertIn("WHEN o.requested_state='FORCE_OFF' THEN 'OFF'", api)

    def test_soc_history_reads_independent_complete_slot_horizons(self):
        materialization = MODULE_SOURCES["materialization_service.py"]
        self.assertIn("day_value-timedelta(days=28)", materialization)
        self.assertIn("GROUP BY DATE(slot_start)", materialization)
        self.assertIn('int(row.get("slot_count") or 0) in (92,96,100)', materialization)
        self.assertNotIn("day_date<%s AND learning_eligible=1", materialization)

    def test_default_shoulder_heat_dhw_is_restricted_to_daytime_window(self):
        planner = MODULE_SOURCES["planner_service.py"]
        hp = MODULE_SOURCES["planner_hp_service.py"]
        self.assertIn("hp_heating_window_indices", planner)
        self.assertIn('0 if c == "heat_pump_window" else row.get(c)', planner)
        from datetime import datetime
        from planner_hp_service import hp_heating_window_indices
        day = datetime(2026,11,1)
        rows = [{'slot_start':day.replace(hour=h), 'sale_window':True} for h in (6,7,18,19)]
        self.assertEqual(hp_heating_window_indices(rows, day.date()), {1,2})

    def test_hp_cost_replan_cycle_contract(self):
        for marker in ("hp_min_heating_hours", "hp_min_cycle_hours",
                       "hp_min_cycle_break_hours", "hp_max_cycle_break_hours",
                       "hp_cycle_start_penalty_pln", "optimize_hp_heating_slots",
                       "hp_minimum_heating_shortfall"):
            self.assertIn(marker, SOURCE)
        self.assertIn('"hp_min_cycle_hours": 2.0', SOURCE)
        self.assertIn('"hp_min_heating_hours": 10.0', SOURCE)

    def test_hp_load_is_coupled_into_soc_and_recharge_plan(self):
        self.assertIn('planned_heating_kwh = (planned_hp_kw_by_day.get(row_day, hp_fallback_kw) * 0.25', SOURCE)
        self.assertIn('work["forecast_heat_pump_load_kwh"] = planned_heating_kwh', SOURCE)
        self.assertIn('work["forecast_heat_pump_dhw_load_kwh"] = historical_dhw_kwh', SOURCE)
        self.assertIn("hp_load = float(row.get('forecast_heat_pump_load_kwh') or 0.0)", SOURCE)
        self.assertIn('+ max(0.0, float(row.get("forecast_heat_pump_load_kwh") or 0.0))',
                      MODULE_SOURCES["planner_dispatch_service.py"])
        self.assertIn("load=native_load+hp_load", SOURCE)
        self.assertIn("hp_load_kwh={hp_load:.3f}", SOURCE)
        self.assertIn('"planner_bound; published_heat_pump_window"', SOURCE)

    def test_hp_has_only_binary_window_decision(self):
        planner = MODULE_SOURCES["planner_service.py"]
        for obsolete in ("hp_run_preferred", "hp_run_neutral", "hp_run_avoid", "heat_pump_no_buy"):
            self.assertNotIn(obsolete, planner)
        ppd = MODULE_SOURCES["ppd_service.py"]
        self.assertIn('"ON" if hp_window else "OFF"', ppd)

    def test_ppd_is_a_separate_read_plan_write_decisions_run(self):
        planner = MODULE_SOURCES["planner_service.py"]
        ppd = MODULE_SOURCES["ppd_service.py"]
        scheduler = MODULE_SOURCES["scheduler_service.py"]
        self.assertNotIn("INSERT INTO ems_gpt_core_process_decisions", planner)
        self.assertIn("INSERT INTO ems_gpt_core_process_decisions", ppd)
        self.assertIn("input_watermark", ppd)
        self.assertIn("ppd_run_id", ppd)
        self.assertIn('ppd = a.run_serialized(\n                                "ppd", a.run_ppd', scheduler)
        self.assertIn("d.ppd_run_id IS NOT NULL", MODULE_SOURCES["executor_service.py"])
        self.assertIn("s.plan_run_id=d.plan_run_id", MODULE_SOURCES["executor_service.py"])
        self.assertIn('"ppd_run_failed", "ppd"', scheduler)
        self.assertNotIn("soc_target_pct=%s", ppd)
        self.assertNotIn("soc_start_plan_pct=%s", ppd)
        self.assertNotIn("soc_end_plan_pct=%s", ppd)

    def test_nearby_pv_is_accounted_without_buy_path_feedback(self):
        planner = MODULE_SOURCES["planner_service.py"]
        dispatch = MODULE_SOURCES["planner_dispatch_service.py"]
        self.assertIn("build_soc_contracts", planner)
        self.assertIn("used_pv", dispatch)
        self.assertNotIn("SOC_TARGET_PATH_OSCILLATION", planner)

    def test_manual_control_origin_is_recorded(self):
        for marker in ("MANUAL_FORCE_ON", "MANUAL_BLOCK", "EXTERNAL_MANUAL",
                       "override_id", "requested_by", "override_reason", "override_valid_until"):
            self.assertIn(marker, SOURCE)

    def test_pv_battery_charge_is_not_classified_as_grid_import(self):
        self.assertIn("native_grid_need = max(0.0, load - pv)", SOURCE)
        self.assertIn("grid_to_battery = min(", SOURCE)
        self.assertIn('"BATTERY_IMPORT": round(grid_to_battery, 6)', SOURCE)
        self.assertNotIn('"BATTERY_IMPORT": round(battery_charge, 6)', SOURCE)

    def test_executor_reads_import_guard_from_exact_plan_run(self):
        self.assertIn('plan_run_id = str(command.get("plan_version") or "").split(":", 1)[0]', SOURCE)
        self.assertIn("WHERE slot_start=%s AND plan_run_id=%s AND plan_stage='PUBLISHED'", SOURCE)
        self.assertIn('planned_buy = scalar_number(plan_target.get("planned_buy_kwh"))', SOURCE)
        self.assertNotIn('planned_buy = number(plan_target.get("planned_buy_kwh"))', SOURCE)

    def test_process_execution_separates_cwu_and_export_sources(self):
        materialization = MODULE_SOURCES["materialization_service.py"]
        telemetry = MODULE_SOURCES["telemetry_service.py"]
        schema = MODULE_SOURCES["schema_service.py"]
        self.assertIn("pv_cwu_state", MODULE_SOURCES["entity_mapping_service.py"])
        self.assertIn('states.get("pv_cwu_state")', telemetry)
        self.assertIn("pv_cwu_on TINYINT NULL", schema)
        self.assertIn("pv_cwu_on", telemetry)
        self.assertIn("MAX(pv_cwu_on) pv_cwu_on", materialization)
        self.assertIn('"PV_CWU": None', materialization)
        self.assertIn("battery_to_grid = min(", materialization)
        self.assertIn('"SELL_BAT": round(battery_to_grid, 6)', materialization)
        self.assertIn('"SELL_PV": round(max(0.0, grid_export - battery_to_grid), 6)', materialization)

    def test_command_contract_and_ttl_are_present(self):
        for field in ("command_id", "expires_at", "plan_version", "acknowledgement_json"):
            self.assertIn(field, SOURCE)

    def test_soc_program_writes_are_scoped_and_restored(self):
        for marker in ("soc_programs_1_6_write_allowed", "soc_restore_required",
                       "battery_program_soc_restore.json", "restore_program_targets",
                       "deye_program_soc_baselines"):
            self.assertIn(marker, SOURCE)
        import_off = SOURCE.index('if command["process_name"] in {"BATTERY_IMPORT", "SELL_BAT"} and command["decision"] == "OFF"')
        disable_grid = SOURCE.index('set_active_program_charging(now, "Disabled")', import_off)
        restore_soc = SOURCE.index("restore_program_targets_if_idle()", disable_grid)
        self.assertLess(import_off, disable_grid)
        self.assertLess(disable_grid, restore_soc)

    def test_dynamic_plan_floor_blocks_impossible_battery_sale(self):
        for marker in ("tou_program_snapshot", "active_tou_program",
                       "PLAN_FLOOR_BLOCK", "PLAN_FLOOR_UNAVAILABLE",
                       "battery_export_blocked_by_tou_floor"):
            self.assertIn(marker, SOURCE)
        self.assertIn("live_soc <= plan_floor + 0.01", SOURCE)
        planner = MODULE_SOURCES["planner_service.py"]
        self.assertIn('sale_constraints.append(reserve if work["sale_window"] else 100.0)', planner)
        self.assertIn('float(flow.get("soc_end_pct") or reserve)', planner)
        self.assertNotIn('effective_floor=max(reserve,tou_floor)', planner)

    def test_outside_temperature_contract(self):
        self.assertIn('OPTIONS["garden_temperature_entity"]', APP_SOURCE)
        self.assertIn('result["outside_temperature"] = _entity(garden_entity)', MODULE_SOURCES["entity_mapping_service.py"])
        self.assertIn("garden_temperature_entity", CONFIG)

    def test_missing_optional_sensor_is_safe(self):
        self.assertIn("if not isinstance(state, dict):", SOURCE)

    def test_outage_recovery_contract(self):
        for marker in ("MISSING_OUTAGE", "RECOVERED", "completion_status",
                       "terminal_slot_count", "missing_actual_slot_count", "learning_eligible"):
            self.assertIn(marker, SOURCE)
        self.assertIn("ORDER BY slot_start ASC LIMIT 2688", SOURCE)
        self.assertIn('a.options.get("recovery_lookback_days", 7)', SOURCE)

    def test_database_audit_is_read_only_and_non_blocking(self):
        audit_source = (ROOT / "database_audit_service.py").read_text(encoding="utf-8")
        self.assertIn("information_schema.tables", audit_source)
        self.assertIn("exact_row_count", audit_source)
        self.assertNotIn("DELETE FROM", audit_source)
        self.assertNotIn("UPDATE ", audit_source)
        self.assertNotIn("INSERT INTO", audit_source)
        self.assertNotIn("ALTER TABLE", audit_source)
        self.assertIn('LOG.exception("startup read-only database audit failed")', SOURCE)
        self.assertIn("threading.Thread(target=startup_database_audit, daemon=True).start()", SOURCE)
        self.assertIn("slot_column_audit()", APP_SOURCE)
        self.assertIn("content_scanned\": False", audit_source)

if __name__ == "__main__":
    unittest.main()
