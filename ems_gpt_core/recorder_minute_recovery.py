"""Recorder-derived minute states are research evidence, NEVER live telemetry.

Automatic bounded recovery, separate MariaDB shadow archive. It cannot satisfy the
15/15 original-live-sample contract or feed control, SOC or materializations.
"""
from datetime import datetime, timedelta, timezone
from math import isfinite
from urllib.parse import quote, urlencode
from urllib.request import Request, build_opener
import json

from minute_collector import MINUTE, minute, utc, read_minute_counts
from temperature_service import NoRedirect

CHANNELS = ("soc", "pv", "load", "grid", "battery_direct",
            "hp_heat_consumption", "dhw_power", "hp_cool_consumption")
MAX_ROWS = 10080
LOOKBACK_DAYS = 7
DAY = timedelta(days=1)

TABLE = "ems_gpt_core_recorder_minute_shadow"
SCHEMA = f"""CREATE TABLE IF NOT EXISTS {TABLE} (
    minute_start_utc DATETIME(6) NOT NULL PRIMARY KEY,
    recovered_at_utc DATETIME(6) NOT NULL,
    source VARCHAR(48) NOT NULL,
    evidence_json LONGTEXT NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"""
SOURCE = "RECORDER_STATE_AT_MINUTE"
MIGRATION_BATCH = 120


def sql_time(value):
    return utc(value).replace(tzinfo=None)


def from_sql(value):
    if not isinstance(value, datetime) or value.tzinfo is not None:
        raise ValueError("invalid MariaDB datetime")
    return value.replace(tzinfo=timezone.utc)


def archive_row(target, recovered, evidence):
    """Validate the immutable provenance before passing it to SQL."""
    target, recovered = utc(target), utc(recovered)
    if minute(target) != target or recovered < target+timedelta(seconds=3):
        raise ValueError("invalid archive timestamps")
    if (evidence.get("source") != SOURCE or evidence.get("estimate") is not True
            or evidence.get("observation_utc") != (target+timedelta(seconds=3)).isoformat()
            or set(evidence.get("channels", {})) != set(CHANNELS)):
        raise ValueError("invalid Recorder evidence")
    for item in evidence["channels"].values():
        stamp=utc(datetime.fromisoformat(item["state_at_utc"]))
        if stamp > target+timedelta(seconds=3) or type(item["value"]) not in (int,float) or not isfinite(item["value"]):
            raise ValueError("invalid channel evidence")
    return target, recovered, json.dumps(evidence, allow_nan=False, sort_keys=True, separators=(",",":"))


class RecorderArchive:
    """MariaDB-only, insert-only shadow estimates; never touches live telemetry."""
    def __init__(self, db):
        self.db=db

    def ensure(self):
        with self.db() as conn, conn.cursor() as c:
            c.execute(SCHEMA)

    def window(self, start, end):
        with self.db() as conn, conn.cursor() as c:
            c.execute(f"SELECT minute_start_utc FROM {TABLE} WHERE minute_start_utc >= %s AND minute_start_utc < %s",
                      (sql_time(start),sql_time(end)))
            stored={from_sql(r["minute_start_utc"]) for r in c.fetchall()}
            c.execute(f"SELECT COUNT(*) n FROM {TABLE}")
            total=int(c.fetchone()["n"])
        return stored,total

    def put(self, rows, *, exact=False):
        """One commit per batch. Duplicate origins are immutable, not overwritten."""
        rows=[archive_row(t,r,e) for t,r,e in rows]
        if len(rows)>MIGRATION_BATCH:
            raise ValueError("archive batch too large")
        confirmed=set()
        with self.db() as conn, conn.cursor() as c:
            c.execute(f"SELECT COUNT(*) n FROM {TABLE}")
            total=int(c.fetchone()["n"])
            for target, recovered, evidence in rows:
                c.execute(f"SELECT recovered_at_utc,source,evidence_json FROM {TABLE} WHERE minute_start_utc=%s",
                          (sql_time(target),))
                existing=c.fetchone()
                if existing:
                    if (existing["source"] != SOURCE or
                        (exact and (from_sql(existing["recovered_at_utc"]) != recovered or
                         json.loads(existing["evidence_json"]) != json.loads(evidence)))):
                        raise ValueError("legacy archive conflict")
                else:
                    if total>=MAX_ROWS: break
                    c.execute(f"INSERT INTO {TABLE} (minute_start_utc,recovered_at_utc,source,evidence_json) VALUES (%s,%s,%s,%s)",
                              (sql_time(target),sql_time(recovered),SOURCE,evidence))
                    total+=1
                confirmed.add(target)
        # Reaching here requires the database context's commit to have succeeded.
        return confirmed


def migrate_legacy_archive(outbox, archive):
    """Move old 0.41.18 data only after MariaDB confirms exact evidence."""
    with outbox.connection() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='recorder_estimates'").fetchone():
            return 0,True
        rows=c.execute("SELECT minute,recovered_at,evidence_json FROM recorder_estimates ORDER BY minute LIMIT ?",
                       (MIGRATION_BATCH,)).fetchall()
    if rows:
        parsed=[(datetime.fromisoformat(m),datetime.fromisoformat(r),json.loads(e)) for m,r,e in rows]
        confirmed=archive.put(parsed,exact=True)
    else:
        confirmed=set()
    # No SQLite lock is held during the SQL write. An uncertain commit leaves
    # every local row intact; retry is idempotent and verifies original evidence.
    with outbox.connection() as c:
        for m,r,e in rows:
            if datetime.fromisoformat(m) in confirmed:
                c.execute("DELETE FROM recorder_estimates WHERE minute=? AND recovered_at=? AND evidence_json=?",(m,r,e))
        remaining=c.execute("SELECT COUNT(*) FROM recorder_estimates").fetchone()[0]
        if remaining==0:
            c.execute("DROP TABLE recorder_estimates")
    return remaining,remaining==0



def read_recorder(token, entities, start, end):
    if not token: raise ValueError("no Supervisor token")
    address = "http://supervisor/core/api/history/period/"+quote(start.isoformat(), safe="")
    address += "?"+urlencode({"filter_entity_id":",".join(entities.values()),
                              "end_time":end.isoformat()})
    req = Request(address, headers={"Authorization":"Bearer "+token, "Accept":"application/json"})
    with build_opener(NoRedirect()).open(req, timeout=15) as response:
        raw = response.read(4*1024*1024+1)
    if len(raw)>4*1024*1024: raise ValueError("Recorder response too large")
    return json.loads(raw)


def estimates(payload, entities, targets):
    """The actual Recorder state at minute+3s, with evidence timestamps.
    Unknown/unavailable and missing initial states are NOT substituted."""
    if not isinstance(payload,list): raise ValueError("history shape")
    series={}
    for rows in payload:
        if not isinstance(rows,list) or not rows: continue
        entity=rows[0].get("entity_id")
        if entity not in entities.values() or entity in series: raise ValueError("accounting series")
        events=[]
        for row in rows:
            if row.get("entity_id",entity)!=entity: raise ValueError("wrong entity")
            timestamp=row.get("last_updated") or row.get("last_changed")
            if not isinstance(timestamp,str): raise ValueError("missing timestamp")
            t=utc(datetime.fromisoformat(timestamp.replace("Z","+00:00")))
            if events and t<events[-1][0]: raise ValueError("unordered history")
            try:
                value=float(row.get("state"))
                unit=str((row.get("attributes") or {}).get("unit_of_measurement","")).lower()
                if not isfinite(value): value=None
            except (TypeError,ValueError,OverflowError):
                value=None;unit=""
            events.append((t,value,unit))
        series[entity]=events
    result={}
    for target in targets:
        observation=target+timedelta(seconds=3)
        data={}
        for key,entity in entities.items():
            prior=[r for r in series.get(entity,[]) if r[0]<=observation]
            if not prior: break
            stamp,value,unit=prior[-1]
            if value is None: break
            if key=="soc":
                if unit!="%" or not 0<=value<=100: break
            else:
                factor={"w":1,"kw":1000,"mw":1000000}.get(unit)
                if factor is None: break
                value*=factor
                if not isfinite(value) or abs(value)>1000000 or (key not in {"grid","battery_direct"} and value<0): break
            data[key]={"value":value,"state_at_utc":stamp.isoformat()}
        if len(data)==len(entities):
            result[target]=dict(source="RECORDER_STATE_AT_MINUTE", estimate=True,
                                observation_utc=observation.isoformat(), channels=data)
    return result


class RecorderRecovery:
    def __init__(self, *, outbox, token, entities, db, state, lock, log, stop,
                 clock=lambda:datetime.now(timezone.utc), reader=read_recorder):
        self.outbox,self.token,self.entities,self.db=outbox,token,{k:entities[k] for k in CHANNELS},db
        self.state,self.lock,self.log,self.stop,self.clock,self.reader=state,lock,log,stop,clock,reader
        self.cursor=None
        self.recent_cursor=None
        self.prefer_recent=True
        self.archive=RecorderArchive(db)
        self.schema_ready=False
        self.legacy_done=False

    def publish(self,**status):
        with self.lock: self.state["minute_recorder_recovery"]=dict(contract="CORE_RECORDER_MINUTE_SHADOW_V1",
            research_only=True,eligible_for_live_settlement=False,storage="MariaDB",
            archive_table=TABLE,**status)

    def tick(self):
        at=utc(self.clock());end=minute(at)-timedelta(minutes=5);start=end-LOOKBACK_DAYS*DAY
        try:
            if not self.schema_ready:
                self.archive.ensure()
                self.schema_ready=True
            if not self.legacy_done:
                remaining,self.legacy_done=migrate_legacy_archive(self.outbox,self.archive)
                if not self.legacy_done:
                    self.publish(state="MIGRATING_LEGACY",checked_at_utc=at.isoformat(),
                                 legacy_remaining=remaining,archive_capacity=MAX_ROWS,error=None)
                    return
            # Preserve the existing daily query bound and avoid a large raw read.
            raw={}
            for day in range(LOOKBACK_DAYS):
                left=start+day*DAY;right=left+DAY
                raw.update({m:n for m,n in read_minute_counts(self.db,left,right).items() if left<=m<right})
            stored,total=self.archive.window(start,end)
            missing=[start+i*MINUTE for i in range(LOOKBACK_DAYS*1440) if start+i*MINUTE not in raw]
            # Do not recover pending genuine captures; they will be replayed.
            _,oldest=self.outbox.view()
            targets=[x for x in missing if x not in stored and (oldest is None or x<oldest)]
            if targets and total<MAX_ROWS:
                # Alternate recent and older work so a seven-day backlog cannot
                # starve new gaps. Each tick reads at most one hour of Recorder.
                recent=[x for x in targets if x>=end-DAY]
                historic=[x for x in targets if x<end-DAY]
                use_recent=bool(recent) and (self.prefer_recent or not historic)
                pool=recent if use_recent else historic
                cursor=self.recent_cursor if use_recent else self.cursor
                older=[x for x in pool if cursor is None or x<cursor]
                chosen=(older or pool)[-1]
                self.prefer_recent=not use_recent
                upper=chosen.replace(minute=0,second=0,microsecond=0)+timedelta(hours=1)
                lower=upper-timedelta(hours=1)
                group=[x for x in pool if lower<=x<upper]
                if use_recent:self.recent_cursor=lower
                else:self.cursor=lower
                payload=self.reader(self.token,self.entities,lower,min(end,upper))
                found=estimates(payload,self.entities,group)
                confirmed=self.archive.put([(m,at,e) for m,e in found.items()])
                stored.update(confirmed)
                total+=len(confirmed)
            recovered=sum(m in stored for m in missing)
            recent_missing=[m for m in missing if m>=end-DAY]
            recent_recovered=sum(m in stored for m in recent_missing)
            self.publish(state="IDLE" if recovered==len(missing) else "FULL" if total>=MAX_ROWS else "PARTIAL",
                         checked_at_utc=at.isoformat(),window_start_utc=start.isoformat(),window_end_utc=end.isoformat(),
                         lookback_days=LOOKBACK_DAYS,expected_minutes=LOOKBACK_DAYS*1440,
                         coverage_24h=dict(expected_minutes=1440,missing_minutes=len(recent_missing),
                                           recovered_estimates=recent_recovered,
                                           unrecovered_minutes=len(recent_missing)-recent_recovered),
                         missing_minutes=len(missing),
                         recovered_estimates=recovered,unrecovered_minutes=len(missing)-recovered,
                         archive_capacity=MAX_ROWS,archive_rows=total,error=None)
        except Exception as exc:
            self.schema_ready=False
            self.log.warning("Core Recorder shadow recovery: %s",type(exc).__name__)
            self.publish(state="RETRYING",checked_at_utc=at.isoformat(),error="RECORDER_OR_SQL_ERROR")

    def loop(self):
        while not self.stop.is_set():
            self.tick();self.stop.wait(300)
