"""Recorder-derived minute states are research evidence, NEVER live telemetry.

Automatic bounded recovery, separate local archive. It cannot satisfy the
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
        with outbox.connection() as c:
            c.execute("""CREATE TABLE IF NOT EXISTS recorder_estimates (
                minute TEXT PRIMARY KEY, recovered_at TEXT NOT NULL, evidence_json TEXT NOT NULL)""")

    def publish(self,**status):
        with self.lock: self.state["minute_recorder_recovery"]=dict(contract="CORE_RECORDER_MINUTE_SHADOW_V1",
            research_only=True,eligible_for_live_settlement=False,**status)

    def tick(self):
        at=utc(self.clock());end=minute(at)-timedelta(minutes=5);start=end-timedelta(hours=24)
        try:
            raw=read_minute_counts(self.db,start,end)
            with self.outbox.connection() as c:
                stored={datetime.fromisoformat(r[0]) for r in c.execute("SELECT minute FROM recorder_estimates WHERE minute>=? AND minute<?",(start.isoformat(),end.isoformat()))}
                total=c.execute("SELECT COUNT(*) FROM recorder_estimates").fetchone()[0]
            missing=[start+i*MINUTE for i in range(1440) if start+i*MINUTE not in raw]
            # Do not recover pending genuine captures; they will be replayed.
            _,oldest=self.outbox.view()
            targets=[x for x in missing if x not in stored and (oldest is None or x<oldest)]
            if targets and total<MAX_ROWS:
                older=[x for x in targets if self.cursor is None or x<self.cursor]
                chosen=(older or targets)[-1]
                upper=chosen.replace(minute=0,second=0,microsecond=0)+timedelta(hours=1)
                lower=upper-timedelta(hours=1)
                group=[x for x in targets if lower<=x<upper]
                self.cursor=lower
                payload=self.reader(self.token,self.entities,lower,min(end,upper))
                found=estimates(payload,self.entities,group)
                with self.outbox.connection() as c:
                    for m,e in list(found.items())[:max(0,MAX_ROWS-total)]:
                        c.execute("INSERT OR IGNORE INTO recorder_estimates VALUES (?,?,?)",
                                  (m.isoformat(),at.isoformat(),json.dumps(e,allow_nan=False)))
                        stored.add(m)
            recovered=sum(m in stored for m in missing)
            self.publish(state="IDLE" if recovered==len(missing) else "FULL" if total>=MAX_ROWS else "PARTIAL",
                         checked_at_utc=at.isoformat(),missing_minutes=len(missing),
                         recovered_estimates=recovered,unrecovered_minutes=len(missing)-recovered,
                         archive_capacity=MAX_ROWS,error=None)
        except Exception as exc:
            self.log.warning("Core Recorder shadow recovery: %s",type(exc).__name__)
            self.publish(state="RETRYING",checked_at_utc=at.isoformat(),error="RECORDER_OR_SQL_ERROR")

    def loop(self):
        while not self.stop.is_set():
            self.tick();self.stop.wait(300)
