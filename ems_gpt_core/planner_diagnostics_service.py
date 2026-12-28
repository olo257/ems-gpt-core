"""Durable, replayable planner traces, independent of the plan transaction."""
from __future__ import annotations

import copy
from hashlib import sha256
from pathlib import Path
import platform
import sys
import inspect
import json
import time

EXPECTED_STAGES = ('HP_COMFORT', 'INPUT_COVERAGE', 'RCE_RAW', 'FORECAST', 'WINDOWS', 'WINDOW_CANDIDATES',
                   'LOAD', 'PV', 'TARGET_COMMITMENT', 'SLOT_BALANCE', 'DISPATCH',
                   'REPLENISHMENT', 'FLEX_SURPLUS', 'SOC', 'VALIDATE')


class PlannerTrace:
    def __init__(self, attempt_id):
        self.attempt_id = attempt_id
        self.started = time.monotonic()
        self.entries = []
        # Strong references prevent object-ID reuse, including identical outputs
        # from different alternatives. Released as soon as publication is linked.
        self._optimizer_objects = []
        self._publication = None
        self._published_rows = None

    def add(self, stage, status, **evidence):
        self.entries.append(dict(sequence=len(self.entries) + 1, stage=stage,
            status=status, elapsed_ms=round((time.monotonic()-self.started)*1000),
            **copy.deepcopy(evidence)))

    def optimizer(self, func, stage, *args, **kwargs):
        bound = inspect.signature(func).bind(*args, **kwargs)
        bound.apply_defaults()
        inputs = dict(bound.arguments)
        inputs.pop("abort_check", None)  # scheduling callback, not a physical model input
        self.add(stage, 'RUNNING', optimizer_inputs=inputs)
        entry = self.entries[-1]
        optimizer_started = time.monotonic()
        try:
            result = func(*args, **kwargs)
        except Exception as exc:
            entry.update(status='REJECTED', error=str(exc),
                         deficit=getattr(exc,'planner_evidence',None))
            raise
        finally:
            entry['optimizer_duration_ms'] = round((time.monotonic()-optimizer_started)*1000, 3)
        flows = result.get('flows', [])
        summary = {'objective_pln':result.get('objective_pln'), 'slots':len(flows),
            'buy_kwh':sum(float(f.get('grid_charge_kwh') or 0) for f in flows),
            'grid_load_kwh':sum(float(f.get('grid_load_kwh') or 0) for f in flows),
            'pv_charge_kwh':sum(float(f.get('pv_to_bat_kwh') or 0) for f in flows),
            'sell_kwh':sum(float(f.get('battery_sell_kwh') or 0) for f in flows),
            'terminal_soc_pct':flows[-1].get('soc_end_pct') if flows else None}
        previous = next((e for e in reversed(self.entries[:-1]) if 'optimizer_result' in e), None)
        comparison = None
        if previous:
            before = previous['optimizer_inputs']
            comparison = {'previous_sequence':previous['sequence'],
                'changed_inputs':[k for k in inputs if inputs[k] != before.get(k)],
                'objective_delta_pln':None,
                'interpretation':'Koszt porównywalny tylko przy tych samych wejściach i wymaganiach.'}
            if not comparison['changed_inputs']:
                comparison['objective_delta_pln'] = result['objective_pln']-previous['optimizer_result']['objective_pln']
            weakened = []
            for key in ('minimum_soc_targets', 'required_soc_pcts', 'target_due_indices',
                        'hard_target_indices', 'terminal_soc_pct', 'full_volume_soc_caps'):
                old, new = before.get(key), inputs.get(key)
                if old is None:
                    continue
                if new is None:
                    weakened.append(key)
                elif key in ('target_due_indices', 'hard_target_indices'):
                    if set(old)-set(new):
                        weakened.append(key)
                elif isinstance(old, (list, tuple)):
                    if len(old) != len(new) or any(b < a-1e-9 for a,b in zip(old,new)):
                        weakened.append(key)
                elif float(new) < float(old)-1e-9:
                    weakened.append(key)
            for key in ('allow_terminal_shortfall', 'allow_buy_target_shortfall'):
                if not before.get(key) and inputs.get(key):
                    weakened.append(key)
            comparison['weakened_contracts'] = weakened
        entry.update(status='OK', optimizer_result=copy.deepcopy(result),
                     summary=summary, comparison=comparison)
        self._optimizer_objects.append((result, entry))
        return result

    def record_publication(self, selected, run_id, published_slots, expected_slots):
        """Post-commit observation only. Never change selection or planner outcome."""
        self._publication = dict(contract="SELECTED_OPTIMIZER_V1", status="UNAVAILABLE")
        try:
            if type(published_slots) is not int or type(expected_slots) is not int or expected_slots <= 0 or published_slots != expected_slots:
                self._publication["reason"] = "PARTIAL_PUBLICATION"
                return
            matches = [entry for obj, entry in self._optimizer_objects if obj is selected]
            if len(matches) != 1:
                self._publication["reason"] = "SELECTED_RESULT_NOT_UNIQUE"
                return
            entry = matches[0]
            if (entry["status"] != "OK" or len(entry["optimizer_result"]["flows"]) != expected_slots
                    or len(entry["optimizer_inputs"]["rows"]) != expected_slots):
                self._publication["reason"] = "SELECTED_HORIZON_MISMATCH"
                return
            # The policy adds a known effective-required-SOC vector after
            # solver return. Accept only that exact bound input augmentation,
            # never a mutated physical flow, objective or other result field.
            candidate = dict(selected)
            original = entry["optimizer_result"]
            if "effective_required_soc_pcts" in candidate and "effective_required_soc_pcts" not in original:
                vector = candidate.pop("effective_required_soc_pcts")
                if canonical_evidence(vector) != canonical_evidence(entry["optimizer_inputs"].get("required_soc_pcts")):
                    self._publication["reason"] = "SELECTED_REQUIRED_SOC_CHANGED"
                    return
            if canonical_evidence(candidate) != canonical_evidence(original):
                self._publication["reason"] = "SELECTED_RESULT_CHANGED"
                return
            self._publication = dict(contract="SELECTED_OPTIMIZER_V1", status="LINKED",
                run_id=run_id, published_slots=published_slots, expected_slots=expected_slots,
                optimizer_sequence=entry["sequence"], optimizer_stage=entry["stage"],
                optimizer_sha256=optimizer_evidence_sha256(entry))
        except Exception:
            # Evidence collection is best effort. A valid plan already committed
            # must never be reported failed due to diagnostic serialization.
            self._publication = dict(contract="SELECTED_OPTIMIZER_V1", status="UNAVAILABLE",
                                     reason="PUBLICATION_EVIDENCE_ERROR")
        finally:
            self._optimizer_objects.clear()

    def record_published_rows(self, db, run_id):
        """Read committed rows, not stage rows or inferred SQL values.

        This is a separate best-effort SELECT after commit. A superseded or
        partial result cannot be presented as complete. No PPD/actuals included.
        """
        marker = self._publication or {}
        base = dict(contract="PUBLISHED_FLOW_ROWS_V1", status="UNAVAILABLE")
        self._published_rows = base
        if marker.get("status") != "LINKED" or marker.get("run_id") != run_id:
            base["reason"] = "SELECTED_RESULT_UNBOUND"
            return
        try:
            with db() as conn, conn.cursor() as cur:
                cur.execute("""SELECT slot_start_utc,soc_start_plan_pct,soc_end_plan_pct,
                    planned_buy_kwh,planned_sell_kwh,planned_battery_charge_kwh,
                    planned_battery_discharge_kwh,planned_pv_to_bat_kwh
                    FROM ems_gpt_slots WHERE plan_run_id=%s AND plan_published=1
                    AND plan_validation_status='ACCEPTED'
                    ORDER BY slot_start_utc LIMIT 289""", (run_id,))
                rows = cur.fetchall()
            if len(rows) != marker["published_slots"] or not 1 <= len(rows) <= 288:
                base["reason"] = "COMMITTED_ROW_COUNT_MISMATCH"
                return
            normalized = json.loads(encode_evidence(rows))
            evidence = dict(run_id=run_id, optimizer_sha256=marker["optimizer_sha256"],
                            rows=normalized)
            self._published_rows = dict(base, status="AVAILABLE", **evidence,
                rows_sha256=sha256(canonical_evidence(evidence)).hexdigest())
        except Exception:
            base["reason"] = "COMMITTED_ROW_READ_UNAVAILABLE"

    def payload(self, attempt, status, result=None, error=None):
        seen = {e['stage'] for e in self.entries if e['status'] in ('OK', 'ACCEPTED')}
        missing = [s for s in EXPECTED_STAGES if s not in seen]
        publication = dict(contract="SELECTED_OPTIMIZER_V1",
                           status="NOT_PUBLISHED" if status != "PUBLISHED" else "UNAVAILABLE")
        if status == "PUBLISHED" and self._publication:
            publication = dict(self._publication)
            if publication["status"] == "LINKED" and (
                    not isinstance(result, dict) or result.get("run_id") != publication["run_id"]
                    or attempt.get("planner_run_id") != publication["run_id"]
                    or result.get("rows") != publication["published_slots"]):
                publication = dict(contract="SELECTED_OPTIMIZER_V1", status="UNAVAILABLE",
                                   reason="PUBLISHED_RESULT_MISMATCH")
        self._optimizer_objects.clear()
        return dict(schema_version=1, attempt_id=self.attempt_id,
            run_id=attempt.get('planner_run_id'), status=status,
            started_at=attempt['started_at'], run_type=attempt['run_type'],
            failed_stage=attempt.get('failed_stage') if error else None,
            error=str(error) if error else None,
            traceback=attempt.get('traceback') if error else None,
            complete=status == 'PUBLISHED' and not missing,
            missing_stages=missing, hp=attempt.get('hp_schedule'),
            optimizer_backend=attempt.get('optimizer_backend'),
            result=result, stages=self.entries, publication_evidence=publication,
            published_flow_rows=(self._published_rows if self._published_rows is not None and publication.get("status") == "LINKED" else
                dict(contract="PUBLISHED_FLOW_ROWS_V1", status="UNAVAILABLE", reason="SELECTED_RESULT_UNBOUND")),
            runtime_provenance=attempt.get("runtime_provenance"))


def encode_evidence(value):
    def encode(item):
        if isinstance(item, (set, frozenset)):
            return sorted(item)
        if hasattr(item, 'isoformat'):
            return item.isoformat()
        return str(item)
    return json.dumps(value, ensure_ascii=False, default=encode)


def canonical_evidence(value):
    """Use exactly the JSON data model persisted by encode_evidence."""
    normalized = json.loads(encode_evidence(value))
    return json.dumps(normalized, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def optimizer_evidence_sha256(entry):
    return sha256(canonical_evidence(dict(sequence=entry["sequence"], stage=entry["stage"],
        optimizer_inputs=entry["optimizer_inputs"], optimizer_result=entry["optimizer_result"]))).hexdigest()


def runtime_provenance(backend, app_version, planner_version, *, root=None):
    """Hash runtime Python files and the selected solver artifact at startup.

    Not an image/dependency hash, signature, or disclosure of runtime options.
    Failure is explicitly unavailable and does not change backend selection.
    """
    base = dict(contract="CORE_RUNTIME_SOURCE_V1", app_version=app_version,
                planner_version=planner_version, backend=backend.name, status="UNAVAILABLE")
    try:
        if not isinstance(app_version, str) or not app_version:
            return dict(base, reason="APP_VERSION_UNAVAILABLE")
        root = Path(root or Path(__file__).resolve().parent).resolve()
        source = sorted(root.glob("*.py"), key=lambda p:p.name)
        if not source:
            raise ValueError("no runtime source files")
        digest = sha256()
        for path in source:
            data = path.read_bytes()
            digest.update(path.name.encode("utf-8") + b"\0")
            digest.update(len(data).to_bytes(8, "big"))
            digest.update(data)
        module = sys.modules.get(backend.solver.__module__)
        artifact = Path(module.__file__).resolve()
        if artifact.parent != root or not artifact.name.startswith("planner_dispatch_"):
            raise ValueError("solver artifact outside runtime source")
        metadata = dict(base, status="AVAILABLE", python_source_sha256=digest.hexdigest(),
                        python_source_count=len(source), solver_artifact=artifact.name,
                        solver_artifact_sha256=sha256(artifact.read_bytes()).hexdigest(),
                        python_version=platform.python_version(), architecture=platform.machine())
        # V2 is a Python driver plus a loaded compiled kernel. Hash BOTH
        # artifacts, not just the driver which could stay unchanged.
        if backend.name == "cython_v2":
            kernel = Path(sys.modules["planner_dense_kernel_v2"].__file__).resolve()
            if kernel.parent != root or not kernel.name.startswith("planner_dense_kernel_v2."):
                raise ValueError("native kernel artifact outside runtime source")
            metadata.update(native_kernel_artifact=kernel.name,
                            native_kernel_sha256=sha256(kernel.read_bytes()).hexdigest())
        return metadata
    except Exception:
        return dict(base, reason="RUNTIME_PROVENANCE_UNAVAILABLE")


def persist_trace(db, payload):
    with db() as conn, conn.cursor() as cur:
        cur.execute('''INSERT INTO ems_gpt_planner_traces
          (attempt_id,run_id,created_at,status,trace_json)
          VALUES(%s,%s,NOW(6),%s,%s)''',
          (payload['attempt_id'], payload.get('run_id'), payload['status'],
           encode_evidence(payload)))
        cur.execute('DELETE FROM ems_gpt_planner_traces WHERE created_at<NOW(6)-INTERVAL 7 DAY')


STAGE_LABELS = {
    'BUY_VOLUME_CONTRACT':'Kontrakt pełnego wolumenu zakupu',
    'PRIMARY_BUY':'Pierwsza próba: pierwotne BUY',
    'PRIMARY_DEFICIT':'Deficyt pierwotnych BUY',
    'NEUTRAL_CANDIDATES':'Druga próba: kandydaci NEUTRAL',
    'NEUTRAL_SELECTED':'Weryfikacja wybranych NEUTRAL',
    'NEUTRAL_SELECTION':'Wybrane dodatkowe zakupy',
    'ECONOMIC_NEUTRAL_CANDIDATES':'Ocena tańszych kwadransów NEUTRAL',
    'ECONOMIC_NEUTRAL_CONTRACT':'Weryfikacja wykonania tańszych zakupów',
    'ECONOMIC_NEUTRAL_SELECTION':'Wybór tańszych zakupów',
    'ECONOMIC_GRID_FEED_COMPARISON':'Porównanie zasilania z sieci z planem bazowym',
    'PRIMARY_CONTRACT':'Weryfikacja wykonania pierwotnych BUY',
    'NEUTRAL_CONTRACT':'Weryfikacja wykonania rozszerzonego BUY',
    'OPTIONAL_SALE':'Ocena opcjonalnej sprzedaży',
    'SALE_CONTRACT':'Weryfikacja wykonania sprzedaży',
    'INPUT_COVERAGE':'Kompletność danych wejściowych',
    'HP_COMFORT':'Harmonogram CO i CWU', 'INPUTS':'Dane wejściowe',
    'RCE_RAW':'Ceny RCE', 'FORECAST':'Prognozy PV i zużycia',
    'WINDOWS':'Pierwotne okna rynkowe', 'HP_ENERGY_INPUT':'Obciążenie pompy w bilansie',
    'BUY_PREPARATION':'Przygotowanie i rozszerzenie BUY',
    'WINDOW_CANDIDATES':'Kandydaci okien', 'LOAD':'Zapotrzebowanie instalacji',
    'PV':'Bilans fotowoltaiki', 'TARGET_COMMITMENT':'Zobowiązania ładowania',
    'SLOT_BALANCE':'Bilans slotów', 'DISPATCH':'Przepływy energii',
    'REPLENISHMENT':'Uzupełnienie energii', 'FLEX_SURPLUS':'Nadwyżki PV',
    'SOC':'Trajektoria SOC', 'VALIDATE':'Walidacja publikacji'}


def explain_entry(entry):
    if entry.get('error'):
        return 'Odrzucono: '+entry['error']
    summary = entry.get('summary')
    if summary:
        text = (f"Koszt celu {summary['objective_pln']:.3f} zł; zakup do baterii "
                f"{summary['buy_kwh']:.3f} kWh; zasilanie odbiorów z sieci "
                f"{summary['grid_load_kwh']:.3f} kWh; PV do baterii "
                f"{summary['pv_charge_kwh']:.3f} kWh; końcowy SOC {summary['terminal_soc_pct']}%.")
        comparison = entry.get('comparison') or {}
        if comparison.get('weakened_contracts'):
            text += ' Utracono ograniczenia: '+', '.join(comparison['weakened_contracts'])+'.'
        if comparison.get('changed_inputs'):
            text += ' Zmieniono wejścia: '+', '.join(comparison['changed_inputs'])+'.'
        return text
    if entry['stage'] == 'INPUT_COVERAGE':
        return 'Wykryte braki danych: '+str(entry.get('issues') or 'brak')
    if entry['stage'] == 'HP_COMFORT':
        details = entry.get('details') or {}
        return ('Harmonogram zapisany niezależnie od planu energii; CWU dostępne. '
                f"Sloty ogrzewania: {details.get('heat_slots')}; niedobory: {details.get('shortfalls', [])}."
                if details.get('status') == 'COMMITTED' else
                'Odświeżenie harmonogramu HP nieudane: '+str(details.get('error')))
    return str(entry.get('details') or ('Etap rozpoczęty.' if entry['status'] == 'RUNNING'
                else 'Etap zakończony; szczegóły w dowodach.'))


def diagnostic_rows(payload):
    """Flat Polish table, with full inputs/flows available in each evidence cell."""
    return [dict(attempt_id=payload['attempt_id'], run_id=payload.get('run_id'),
        started_at=payload.get('started_at'), outcome=payload['status'],
        complete='TAK' if payload['complete'] else 'NIE',
        missing_stages=payload['missing_stages'], sequence=e['sequence'],
        stage=STAGE_LABELS.get(e['stage'], e['stage']), status=e['status'],
        explanation=explain_entry(e), elapsed_ms=e['elapsed_ms'],
        evidence=encode_evidence({k:v for k,v in e.items() if k not in
            ('sequence','stage','status','elapsed_ms')}))
        for e in payload['stages']]
