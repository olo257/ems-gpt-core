"""Canonical closed UTC quarter temperatures, owned by Core.

Recorder's boundary state plus all transitions define a time-weighted mean.
No report-age expiry. A single missing closed quarter may be recovered
from two adjacent direct Recorder quarters, with explicit estimated provenance.
Independent from technical telemetry and device control.
"""
from datetime import datetime, timedelta, timezone
from math import isfinite, fsum
import json
import re
import time
from urllib.parse import quote, urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler

UTC = timezone.utc
SLOT = timedelta(minutes=15)
GRACE = timedelta(minutes=2)
LOOKBACK = timedelta(days=7)
SOURCE = "HA_RECORDER_TIME_WEIGHTED_V1"
ESTIMATED_SOURCE = "NEIGHBOR_MEAN_15M_V1"
TABLE = "ems_gpt_core_temperature_15"
LIMITS = {"room": (-5, 55), "outdoor": (-50, 55)}
SCHEMA = """CREATE TABLE IF NOT EXISTS ems_gpt_core_temperature_15 (
  entity_id VARCHAR(255) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  slot_start_utc DATETIME(6) NOT NULL, temperature_c DOUBLE NOT NULL,
  source VARCHAR(48) NOT NULL, recorded_at_utc DATETIME(6) NOT NULL,
  PRIMARY KEY(entity_id,slot_start_utc), INDEX ix_temperature_utc(slot_start_utc)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"""


MAPPING_TABLE = "ems_gpt_core_temperature_source_history"
MAPPING_SCHEMA = """CREATE TABLE IF NOT EXISTS ems_gpt_core_temperature_source_history (
  effective_from_utc DATETIME(6) NOT NULL,
  effective_until_utc DATETIME(6) NULL,
  room_entity_id VARCHAR(255) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  outdoor_entity_id VARCHAR(255) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  recorded_at_utc DATETIME(6) NOT NULL,
  source VARCHAR(48) NOT NULL,
  evidence VARCHAR(255) NOT NULL,
  PRIMARY KEY(effective_from_utc)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci"""


def record_mapping(db, entities, observed):
    """Append configuration observations only; never infer or backdate a switch.

    Bounded historical intervals may be inserted by a DBA only from dated
    configuration evidence. A subsequent observation ends the prior mapping.
    """
    with db() as conn, conn.cursor() as cur:
        cur.execute("SELECT room_entity_id,outdoor_entity_id,effective_until_utc,source FROM "
                    +MAPPING_TABLE+" WHERE effective_from_utc<=%s"
                    " ORDER BY effective_from_utc DESC LIMIT 1", (sqltime(observed),))
        last = cur.fetchone()
        if (last and last["source"] == "CONFIG_OBSERVED_V1"
                and last["effective_until_utc"] is None
                and last["room_entity_id"] == entities["room"]
                and last["outdoor_entity_id"] == entities["outdoor"]):
            return False
        cur.execute("INSERT INTO "+MAPPING_TABLE+
                    " (effective_from_utc,effective_until_utc,room_entity_id,outdoor_entity_id,"
                    "recorded_at_utc,source,evidence) VALUES (%s,NULL,%s,%s,UTC_TIMESTAMP(6),%s,%s)",
                    (sqltime(observed),entities["room"],entities["outdoor"],
                     "CONFIG_OBSERVED_V1","Core configured sensor roles at runtime"))
        return True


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
            values.append((t, temperature(state, LIMITS.get(reverse[eid], LIMITS["room"]))))
        result[eid] = values
    return result


def quarter_mean(events, start):
    """Continuous valid state for all 900 seconds, otherwise missing."""
    end = start + SLOT
    initial = [v for t,v in events if t <= start]
    if not initial or initial[-1] is None:
        return None
    v = initial[-1]
    cursor = start
    parts = []
    for t, value in events:
        if not start < t < end:
            continue
        if value is None:
            return None
        parts.append(v * (t-cursor).total_seconds())
        cursor, v = t, value
    parts.append(v * (end-cursor).total_seconds())
    return fsum(parts) / 900


def neighbor_mean(rows, start, limits):
    """Only immediate, directly measured neighbors; never chain estimates."""
    direct = {}
    for row in rows:
        t = row["slot_start_utc"]
        v = row["temperature_c"]
        if (row["source"] == SOURCE and type(v) in (float, int)
                and isfinite(v) and limits[0] <= v <= limits[1]):
            direct[t] = v
    a, b = direct.get(sqltime(start-SLOT)), direct.get(sqltime(start+SLOT))
    return fsum((a,b))/2 if a is not None and b is not None else None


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


class TemperatureWorker:
    def __init__(self, *, db, token, options, log, clock=lambda: datetime.now(UTC), reader=read_history):
        self.db, self.token, self.log, self.clock, self.reader = db, token, log, clock, reader
        self.start, self.entities = configuration(options)
        # These are independent, explicitly configured physical sensors. The
        # primary room/outdoor mapping and planner projection remain unchanged.
        extra = options.get("additional_temperature_entities", "")
        if not isinstance(extra, str):
            raise ValueError("additional temperatures must be a comma separated string")
        extra = [x.strip() for x in extra.split(",") if x.strip()]
        if (len(extra)>12 or len(set(extra))!=len(extra) or
                any(not re.fullmatch(r"sensor\.[a-z0-9_]+", x) for x in extra) or
                set(extra)&set(self.entities.values())):
            raise ValueError("additional temperature sensors must be distinct")
        if self.start is not None:
            self.entities.update({f"room_{i}":eid for i,eid in enumerate(extra)})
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
        # New explicitly named sensors have their own measured Recorder history;
        # never backdate the original two-channel mapping or planner projection.
        extra_ids = {eid for role,eid in self.entities.items() if role not in ("room","outdoor")}
        scan_start = min(start,end-LOOKBACK) if extra_ids else start
        with self.db() as conn, conn.cursor() as cur:
            cur.execute("SELECT entity_id,slot_start_utc FROM "+TABLE+
                        " WHERE entity_id IN ("+",".join(["%s"]*len(ids))+") AND slot_start_utc >=%s AND slot_start_utc <%s",
                        (*ids, sqltime(scan_start), sqltime(end)))
            present = {(r["entity_id"], r["slot_start_utc"]) for r in cur.fetchall()}
        missing = {}
        t = scan_start
        while t < end:
            needed = [eid for eid in ids if (eid in extra_ids or t>=start) and (eid,sqltime(t)) not in present]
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
        unresolved = []
        for hour in order:
            if hour != order[0]:
                self.cursor = hour
            a,b = max(scan_start,hour), min(end,hour+timedelta(hours=1))
            try:
                events = self.reader(self.token, self.entities, a, b)
                batch_count = 0
                with self.db() as conn, conn.cursor() as cur:
                    for t,eid in missing[hour]:
                        v = quarter_mean(events.get(eid,[]),t)
                        if v is None:
                            unresolved.append((t,eid))
                            continue
                        # Duplicate primary keys are idempotent, no overwrite.
                        cur.execute("INSERT INTO "+TABLE+
                            " (entity_id,slot_start_utc,temperature_c,source,recorded_at_utc)"
                            " VALUES (%s,%s,%s,%s,UTC_TIMESTAMP(6)) ON DUPLICATE KEY UPDATE entity_id=entity_id",
                            (eid,sqltime(t),v,SOURCE))
                        batch_count += max(0,cur.rowcount)
                inserted += batch_count
            except Exception:
                self.log.warning("Quarter temperature recovery window failed; retry scheduled")
        # Run after direct recovery, including both sides across hour boundaries.
        # At cutover or newest closed quarter, wait rather than extrapolate.
        estimated = 0
        if unresolved:
            with self.db() as conn, conn.cursor() as cur:
                for t,eid in unresolved:
                    if t-SLOT < (scan_start if eid in extra_ids else self.start) or t+SLOT >= end:
                        continue
                    cur.execute("SELECT slot_start_utc,temperature_c,source FROM "+TABLE+
                                " WHERE entity_id=%s AND source=%s AND slot_start_utc IN (%s,%s)",
                                (eid,SOURCE,sqltime(t-SLOT),sqltime(t+SLOT)))
                    limits = LIMITS.get(next(k for k,v in self.entities.items() if v==eid), LIMITS["room"])
                    v = neighbor_mean(cur.fetchall(),t,limits)
                    if v is None:
                        continue
                    cur.execute("INSERT INTO "+TABLE+
                        " (entity_id,slot_start_utc,temperature_c,source,recorded_at_utc)"
                        " VALUES (%s,%s,%s,%s,UTC_TIMESTAMP(6)) ON DUPLICATE KEY UPDATE entity_id=entity_id",
                        (eid,sqltime(t),v,ESTIMATED_SOURCE))
                    estimated += max(0,cur.rowcount)
        inserted += estimated
        # Present canonical data to existing planning code. Never alter already
        # recorded temperatures, nor the energy/actual_recorded_at evidence.
        with self.db() as conn, conn.cursor() as cur:
            cur.execute("""UPDATE ems_gpt_slots s JOIN ems_gpt_core_temperature_15 t
                ON t.slot_start_utc=s.slot_start_utc
                SET s.actual_temperature_c=t.temperature_c,
                    s.actual_temperature_recorded_at=NOW(6)
                WHERE t.entity_id=%s AND t.source=%s AND t.slot_start_utc >=%s
                  AND t.slot_start_utc <%s AND s.actual_temperature_c IS NULL""",
                (self.entities["outdoor"], SOURCE, sqltime(start), sqltime(end)))
        return {"enabled": True,"inserted":inserted,"estimated":estimated,"missing":max(0,sum(map(len,missing.values()))-inserted)}

    def loop(self):
        if self.start is None:
            return
        while True:
            try:
                record_mapping(self.db, self.entities, utc(self.clock()))
            except Exception:
                # A metadata outage must never interrupt actual recovery.
                self.log.warning("Temperature source history unavailable; historical qualification must fail closed")
            try:
                self.log.info("Quarter temperature recovery: %s", self.tick())
            except Exception:
                self.log.warning("Quarter temperature recovery failed; technical telemetry independent")
            # Fast first attempt after each close (with Recorder grace); retries
            # and older recovery are bounded to six hours per 15-minute cycle.
            now = utc(self.clock())
            next_run = floor(now-GRACE)+SLOT+GRACE
            time.sleep(max(1,(next_run-now).total_seconds()))
