import pathlib
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]
HTML = (ROOT / "webui.html").read_text(encoding="utf-8")
API = (ROOT / "api_service.py").read_text(encoding="utf-8")


class WebUiContractTests(unittest.TestCase):
    def test_plan_and_analytics_expose_hp_and_battery_diagnostics(self):
        self.assertIn("['forecast_heat_pump_load_kwh','HP plan']", HTML)
        self.assertIn("['forecast_heat_pump_dhw_load_kwh','CWU HP plan']", HTML)
        self.assertIn("['battery_charge_wape_pct','Ład. BAT WAPE']", HTML)
        self.assertIn("['battery_discharge_wape_pct','Rozł. BAT WAPE']", HTML)

    def test_rce_chart_is_48_hours_with_current_slot(self):
        self.assertIn("data-view='rce-chart'", HTML)
        self.assertNotIn("data-rce-range='365d'", HTML)
        self.assertIn("api/rce-chart", HTML)
        self.assertIn("chart-window-buy", HTML)
        self.assertIn("chart-window-sell", HTML)
        self.assertIn('path.endswith("/api/rce-chart")', API)
        self.assertNotIn("GROUP BY DATE(slot_start) ORDER BY label", API)
        self.assertIn('"current_slot":slot_start().replace(tzinfo=None)', API)
        self.assertIn("data-current-slot='true'", HTML)
        self.assertIn("class='rce-chart-scroll'", HTML)
        self.assertIn("overflow-x:scroll", HTML)
        self.assertIn("rceChart.style.width=svgWidth+'px'", HTML)
        self.assertIn("Data i czas:", HTML)
        self.assertIn("Cena sprzedaży:", HTML)
        self.assertIn("Cena zakupu:", HTML)
        self.assertIn("toFixed(3)} PLN/kWh", HTML)

    def test_plan_view_requests_all_open_slots(self):
        self.assertIn('params.get("limit",["96"])', API)
        self.assertIn('"plan":("SELECT * FROM ems_gpt_slots', API)
        self.assertIn('ORDER BY slot_start LIMIT %s', API)
        self.assertNotIn('if name == "plan": limit = 500', API)

    def test_every_panel_request_disables_browser_cache(self):
        self.assertIn("window.fetch=(url,options={})=>nativeFetch(url,{cache:'no-store',...options})", HTML)
        self.assertIn('self.send_header("Cache-Control", "no-store")', API)

    def test_module_tiles_are_stable_and_only_text_is_refreshed(self):
        self.assertIn("grid-auto-rows:92px", HTML)
        self.assertIn("height:92px", HTML)
        self.assertIn("window.updateModuleTiles=state=>", HTML)
        self.assertIn("tile.value.textContent=displayStatus(status)", HTML)
        self.assertIn("RUNNING:'URUCHOMIONY'", HTML)
        self.assertIn("STARTING:'STARTUJE'", HTML)
        self.assertIn("LIVE:'URUCHOMIONE'", HTML)
        self.assertIn("OFF:'WYŁĄCZONY'", HTML)
        self.assertIn("DISABLED:'WYŁĄCZONY'", HTML)
        self.assertIn("if(value==='DISABLED')return 'disabled'", HTML)
        self.assertNotIn("modules.innerHTML=Object.entries", HTML)
        self.assertIn("id='rceModuleTile' class='module-tile'", HTML)

    def test_active_slot_has_compact_local_time_and_energy_balance(self):
        self.assertIn("id='slotBalance'", HTML)
        self.assertIn("slot.textContent=formatInstantWarsaw(s.active_slot)", HTML)
        self.assertIn("PV ${n(eb.pv_balance_kwh)} + BAT", HTML)
        self.assertIn("zakup ${n(eb.grid_import_kwh)}", HTML)
        self.assertIn("ładowanie ${n(eb.battery_charge_input_kwh)}", HTML)
        self.assertIn("sprzedaż BAT ${n(eb.planned_sell_kwh)}", HTML)
        self.assertIn('payload["active_slot_balance"]', API)
        self.assertIn('calculate_slot_energy_balance(row, eta_c, eta_d)', API)
        balance = (ROOT / "energy_balance_service.py").read_text(encoding="utf-8")
        self.assertIn("forecast_heat_pump_load_kwh", balance)
        self.assertIn('"difference_kwh": round(supply - demand, 6)', balance)

    def test_diagnostics_are_newest_first_and_show_refresh_time(self):
        self.assertIn("ems_gpt_core_diagnostic_reports ORDER BY created_at DESC", API)
        self.assertIn("Ostatnie odświeżenie:", HTML)
        self.assertIn("document.querySelectorAll('.tabs button').forEach(b=>b.disabled=true)", HTML)

    def test_time_format_is_stable_and_warsaw_specific(self):
        self.assertIn("timeZone:'Europe/Warsaw'", HTML)
        self.assertIn("toLocaleString('sv-SE'", HTML)
        self.assertIn("text.slice(0,19)", HTML)
        self.assertIn("p[0].padStart(2,'0')+':'+p[1]+':'+(p[2]||'00')", HTML)

    def test_todo_popup_has_full_lifecycle(self):
        self.assertIn("todo:[['title','Krótki opis'],['status','Status']]", HTML)
        self.assertIn("id='todoModal'", HTML)
        self.assertIn("row.source_ref||row.module_name", HTML)
        self.assertIn("row.occurrence_count", HTML)
        self.assertIn("row.consecutive_days", HTML)
        self.assertIn("data-decision='ACCEPTED'", HTML)
        self.assertIn("data-decision='REJECTED'", HTML)
        self.assertIn("data-decision='RESOLVED'", HTML)
        self.assertIn("note:todoNote.value", HTML)
        self.assertIn("e.key==='Escape'", HTML)
        self.assertIn("if(e.target===todoModal)closeTodo()", HTML)

    def test_shared_temperature_api_remains_without_panel(self):
        self.assertNotIn('id="sharedTemperaturePanel"', HTML)
        for key in ("stRoomSlot","stOutdoorSlot","stRoomCoverage","stOutdoorCoverage","stRecovery","stRows"):
            self.assertNotIn('id="'+key+'"', HTML)
        self.assertNotIn('fetch("./api/temperatures"', HTML)
        self.assertIn('path.endswith("/api/temperatures")', API)
        self.assertIn("['actual_temperature_c','Temp. zewn. °C']", HTML)
        self.assertNotIn("['actual_temperature_c','Temp. ogród']", HTML)

    def test_execution_pairs_plan_and_actual_and_includes_open_slot(self):
        self.assertIn("['execution_status','Status slotu']", HTML)
        self.assertIn("['forecast_pv_total_kwh','PV plan kWh']", HTML)
        self.assertIn("['actual_pv_total_kwh','PV wykon. kWh']", HTML)
        self.assertIn("['planned_buy_kwh','Import plan kWh']", HTML)
        self.assertIn("['actual_buy_kwh','Import wykon. kWh']", HTML)
        self.assertIn("s.actual_recorded_at IS NOT NULL OR s.slot_start=%s", API)
        self.assertIn("'IN_PROGRESS'", API)
        self.assertIn("v==='IN_PROGRESS'?'W TOKU'", HTML)

    def test_diagnostic_rows_open_human_readable_report_details(self):
        self.assertIn("id='diagnosticModal'", HTML)
        self.assertIn("data-diagnostic-id=", HTML)
        self.assertIn("function openDiagnostic(reportId)", HTML)
        self.assertIn("diagnosticLabels={planner_runtime_health:'Stan modułów planera i PPD'", HTML)
        self.assertIn("function diagnosticSummaryForRow(row)", HTML)
        self.assertIn("diagnosticFailedChecks(row)", HTML)
        self.assertIn("if(e.target===diagnosticModal)closeDiagnostic()", HTML)
        self.assertIn("checks_json", HTML)
        self.assertIn("Wykryte problemy:", HTML)

    def test_agent_ui_is_removed_and_observer_tab_remains(self):
        self.assertNotIn("data-view='agent'", HTML)
        self.assertNotIn("api/agent/", HTML)
        self.assertIn("data-view='ai-runs'", HTML)
        self.assertIn('"ai-runs"', API)


if __name__ == "__main__":
    unittest.main()
