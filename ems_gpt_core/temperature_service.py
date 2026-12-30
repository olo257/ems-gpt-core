"""Canonical closed UTC quarter temperatures, owned by Core.

Recorder's boundary state plus all transitions define a time-weighted mean.
No report-age expiry. Only short, explicitly bracketed constant-temperature
availability gaps can be certified by complete five-minute Recorder statistics.
Independent from technical telemetry and device control.
"""
from datetime import datetime, timedelta, timezone
from math import isfinite, fsum
import json
import re
import time
from urllib.parse import quote, urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler
from temperature_gap import AVAILABILITY_STATES, constant_gap_candidate, bridge_constant_quarter, numeric

UTC = timezone.utc
SLOT = timedelta(minutes=15)
GRACE = timedelta(minutes=2)
LOOKBACK = timedelta(days=7)
SOURCE = "HA_RECORDER_TIME_WEIGHTED_V1"
BRIDGED_SOURCE = "HA_RECORDER_5MIN_BRIDGED_V1"
STATS = "http://supervisor/core/api/services/recorder/get_statistics?return_response"
TABLE = "ems_gpt_core_temperature_15"
LIMITS = {"room": (-5, 55), "outdoor": (-50, 55)}
SCHEMA = """CREATE TABLE IF NOT EXISTS ems_gpt_core_temperature_15 (
  entity_id VARCHAR(255) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  slot_start_utc DATETIME(6) NOT NULL, temperature_c DOUBLE NOT NULL,
  source VARCHAR(48) NOT NULL, recorded_at_utc DATETIME(6) NOT NULL,
  PRIMARY KEY(entity_id,slot_start_utc), INDEX ix_temperature_utc(slot_start_utc)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"""


def utc(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None:
        raise ValueError("explicit timezone required")
    return value.astimezone(UTC)


def floor(value):
    t = utc(value)
    return t.replace(minute=t.minute-t.minute%15, second=0, microsecond=0)


def sqltime(value):
    return utc(value).replace(tzinfo=None)


def activation(value):
    if not value:
        return None
    t = utc(value)
    if t.minute or t.second or t.microsecond:
        raise ValueError("temperature activation must be at a UTC hour")
    return t


def configuration(options):
    start = activation(options.get("shared_temperature_from_utc"))
    if start is None:
        return None, {}
    entities = {"room": options.get("room_temperature_entity"),
                "outdoor": options.get("garden_temperature_entity")}
    if any(not isinstance(v,str) or not re.fullmatch(r"sensor\.[a-z0-9_]+", v)
           for v in entities.values()) or len(set(entities.values())) != 2:
        raise ValueError("two distinct temperature sensors required")
    return start, entities


def temperature(state, limits):
    try:
        if state.get("attributes", {}).get("unit_of_measurement") != "°C":
            return None
        raw = state.get("state")
        if isinstance(raw, bool):
            return None
        x = float(raw)
        return x if isfinite(x) and limits[0] <= x <= limits[1] else None
    except (TypeError, ValueError, OverflowError, AttributeError):
        return None


def parse_history(payload, entities, start, end):
    """Allow one predecessor/synthetic boundary per entity, reject bad ordering."""
    if not isinstance(payload, list):
        raise ValueError("history response shape")
    result = {}
    reverse = {v:k for k,v in entities.items()}
    for series in payload:
        if not isinstance(series, list):
            raise ValueError("history series shape")
        if not series:
            continue
        eid = series[0]["entity_id"]
        if eid not in reverse or eid in result:
            raise ValueError("unexpected entity")
        values = []
        for state in series:
            if state.get("entity_id") != eid:
                raise ValueError("mixed entity")
            t = utc(state["last_updated"])
            if t >= end:
                continue
            if (t < start and values) or (values and t <= values[-1][0]):
                raise ValueError("invalid history ordering")
            value = temperature(state, LIMITS[reverse[eid]])
            raw = state.get("state")
            unit = (state.get("attributes") or {}).get("unit_of_measurement")
            if isinstance(raw,str) and raw in AVAILABILITY_STATES and unit in (None,"°C"):
                value = raw
            values.append((t, value))
        result[eid] = values
    return result


def quarter_mean(events, start):
    """Continuous valid state for all 900 seconds, otherwise missing."""
    end = start + SLOT
    initial = [v for t,v in events if t <= start]
    if not initial or not numeric(initial[-1]):
        return None
    v = initial[-1]
    cursor = start
    parts = []
    for t, value in events:
        if not start < t < end:
            continue
        if not numeric(value):
            return None
        parts.append(v * (t-cursor).total_seconds())
        cursor, v = t, value
    parts.append(v * (end-cursor).total_seconds())
    return fsum(parts) / 900


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("Recorder redirect denied")


def read_history(token, entities, start, end):
    if not token:
        raise ValueError("no Supervisor token")
    address = "http://supervisor/core/api/history/period/" + quote(start.isoformat(), safe="")
    address += "?" + urlencode({"filter_entity_id": ",".join(entities.values()),
                                 "end_time": end.isoformat()})
    req = Request(address, headers={"Authorization": "Bearer " + token, "Accept": "application/json"})
    with build_opener(NoRedirect()).open(req, timeout=15) as response:
        raw = response.read(4*1024*1024+1)
    if len(raw) > 4*1024*1024:
        raise ValueError("Recorder response too large")
    return parse_history(json.loads(raw), entities, start, end)


def millis(t):
    return int(utc(t).timestamp()*1000)


def parse_statistics(payload, ids, start, end):
    """Only native, aligned, closed five-minute temperature rows."""
    data = payload["service_response"]["statistics"]
    if not isinstance(data,dict) or not set(data)<=set(ids):
        raise ValueError("unexpected statistics")
    result = {}
    lo, hi = millis(start), millis(end)
    for eid, rows in data.items():
        out = {}
        for row in rows:
            a,b = millis(row["start"]),millis(row["end"])
            if a % 300000 or b-a != 300000 or not lo<=a<b<=hi or a in out:
                raise ValueError("invalid five-minute interval")
            out[a] = tuple(row.get(k) for k in ("mean","min","max"))
        result[eid] = out
    return result


def read_statistics(token, ids, start, end):
    if not token:
        raise ValueError("no Supervisor token")
    req = Request(STATS, method="POST",
        headers={"Authorization":"Bearer "+token,"Content-Type":"application/json","Accept":"application/json"},
        data=json.dumps(dict(start_time=start.isoformat(),end_time=end.isoformat(),
            statistic_ids=list(ids),period="5minute",types=["mean","min","max"],
            units={"temperature":"°C"})).encode())
    with build_opener(NoRedirect()).open(req, timeout=15) as response:
        raw = response.read(4*1024*1024+1)
    if len(raw)>4*1024*1024:
        raise ValueError("Recorder statistics response too large")
    return parse_statistics(json.loads(raw), ids, start, end)


class TemperatureWorker:
    def __init__(self, *, db, token, options, log, clock=lambda: datetime.now(UTC), reader=read_history, statistics_reader=read_statistics):
        self.db, self.token, self.log, self.clock, self.reader = db, token, log, clock, reader
        self.start, self.entities = configuration(options)
        self.statistics_reader = statistics_reader
        self.cursor = None

    def tick(self):
        if self.start is None:
            return {"enabled": False}
        now = utc(self.clock())
        end = floor(now-GRACE)
        start = max(self.start, end-LOOKBACK)
        if start >= end:
            return {"enabled": True, "inserted": 0, "missing": 0}
        ids = tuple(self.entities.values())
        with self.db() as conn, conn.cursor() as cur:
            cur.execute("SELECT entity_id,slot_start_utc FROM "+TABLE+
                        " WHERE entity_id IN (%s,%s) AND slot_start_utc >=%s AND slot_start_utc <%s",
                        (*ids, sqltime(start), sqltime(end)))
            present = {(r["entity_id"], r["slot_start_utc"]) for r in cur.fetchall()}
        missing = {}
        t = start
        while t < end:
            needed = [eid for eid in ids if (eid,sqltime(t)) not in present]
            if needed:
                missing.setdefault(t.replace(minute=0), []).extend((t,eid) for eid in needed)
            t += SLOT
        order = sorted(missing)
        if order:
            # Always try the most recent missing hour; rotate older work.
            newest = order[-1]
            older = order[:-1]
            if self.cursor is not None:
                older = [x for x in older if x > self.cursor] + [x for x in older if x <= self.cursor]
            order = [newest, *older[:5]]
        inserted = 0
        bridged = 0
        for hour in order:
            if hour != order[0]:
                self.cursor = hour
            a,b = max(start,hour), min(end,hour+timedelta(hours=1))
            try:
                events = self.reader(self.token, self.entities, a, b)
                candidates = {}
                native = {}
                for t,eid in missing[hour]:
                    seq = events.get(eid,[])
                    v = quarter_mean(seq,t)
                    if v is not None:
                        native[t,eid] = (v,SOURCE)
                    else:
                        ms_events = [(millis(when),value) for when,value in seq]
                        if constant_gap_candidate(ms_events,millis(t)) is not None:
                            candidates[t,eid] = ms_events
                if candidates:
                    # Stats are needed only for a plausible short outage.
                    # A failed read must not block other native temperatures.
                    try:
                        stats = self.statistics_reader(self.token, sorted({eid for _,eid in candidates}), a,b)
                        for (t,eid),seq in candidates.items():
                            v = bridge_constant_quarter(seq,millis(t),stats.get(eid,{}))
                            if v is not None:
                                native[t,eid] = (v,BRIDGED_SOURCE)
                    except Exception:
                        self.log.warning("Temperature statistics recovery failed; retry scheduled")
                batch_count = 0
                batch_bridged = 0
                with self.db() as conn, conn.cursor() as cur:
                    for (t,eid),(v,source) in native.items():
                        # Duplicate primary keys are idempotent, no overwrite.
                        cur.execute("INSERT INTO "+TABLE+
                            " (entity_id,slot_start_utc,temperature_c,source,recorded_at_utc)"
                            " VALUES (%s,%s,%s,%s,UTC_TIMESTAMP(6)) ON DUPLICATE KEY UPDATE entity_id=entity_id",
                            (eid,sqltime(t),v,source))
                        batch_count += max(0,cur.rowcount)
                        if source==BRIDGED_SOURCE:
                            batch_bridged += max(0,cur.rowcount)
                inserted += batch_count
                bridged += batch_bridged
            except Exception:
                self.log.warning("Quarter temperature recovery window failed; retry scheduled")
        # Present canonical data to existing planning code. Never alter already
        # recorded temperatures, nor the energy/actual_recorded_at evidence.
        with self.db() as conn, conn.cursor() as cur:
            cur.execute("""UPDATE ems_gpt_slots s JOIN ems_gpt_core_temperature_15 t
                ON t.slot_start_utc=s.slot_start_utc
                SET s.actual_temperature_c=t.temperature_c,
                    s.actual_temperature_recorded_at=NOW(6)
                WHERE t.entity_id=%s AND t.source IN (%s,%s) AND t.slot_start_utc >=%s
                  AND t.slot_start_utc <%s AND s.actual_temperature_c IS NULL""",
                (self.entities["outdoor"], SOURCE, BRIDGED_SOURCE, sqltime(start), sqltime(end)))
        return {"enabled": True,"inserted":inserted,"bridged":bridged,"missing":max(0,sum(map(len,missing.values()))-inserted)}

    def loop(self):
        if self.start is None:
            return
        while True:
            try:
                self.log.info("Quarter temperature recovery: %s", self.tick())
            except Exception:
                self.log.warning("Quarter temperature recovery failed; technical telemetry independent")
            # Fast first attempt after each close (with Recorder grace); retries
            # and older recovery are bounded to six hours per 15-minute cycle.
            now = utc(self.clock())
            next_run = floor(now-GRACE)+SLOT+GRACE
            time.sleep(max(1,(next_run-now).total_seconds()))
