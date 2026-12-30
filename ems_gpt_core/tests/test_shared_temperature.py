from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import Mock
from contextlib import contextmanager
import math
import temperature_service as t

START=datetime(2026,1,1,tzinfo=timezone.utc)
ENTITIES={"room":"sensor.room","outdoor":"sensor.outdoor"}
OPT={"room_temperature_entity":"sensor.room","garden_temperature_entity":"sensor.outdoor",
     "shared_temperature_from_utc":START.isoformat()}

def state(k,when,value,unit="°C"):
    return {"entity_id":ENTITIES[k],"last_updated":when.isoformat(),
            "state":str(value),"attributes":{"unit_of_measurement":unit}}

class FakeDatabase:
    def __init__(self):
        self.rows={}
        self.projections=[]
        self.statements=[]
    @contextmanager
    def __call__(self):
        yield self
    @contextmanager
    def cursor(self):
        yield self
    def execute(self,sql,params):
        self.statements.append((sql,params))
        self.rowcount=0
        if sql.startswith("SELECT"):
            ids=params[:2]
            self.result=[dict(entity_id=e,slot_start_utc=a) for e,a in self.rows
                         if e in ids and params[2]<=a<params[3]]
        elif sql.startswith("INSERT"):
            e,a,v,source=params
            if (e,a) not in self.rows:
                self.rows[e,a]=v; self.rowcount=1
        elif sql.startswith("UPDATE ems_gpt_slots"):
            self.projections.append((sql,params))
        else:
            raise AssertionError(sql)
    def fetchall(self):return self.result

class CanonicalTests(TestCase):
    def test_constant_no_expiry(self):
        for age in (0,1,7,40,365):
            rows=t.parse_history([[state("room",START-timedelta(days=age),22)]],ENTITIES,START,START+t.SLOT)
            self.assertEqual(t.quarter_mean(rows["sensor.room"],START),22)
    def test_time_weighted_not_average_of_events(self):
        events=[(START,20),(START+timedelta(minutes=5),23)]
        self.assertEqual(t.quarter_mean(events,START),22)
    def test_invalid_span_or_missing_initial_is_not_backfilled(self):
        for ev in ([],[(START+timedelta(seconds=1),22)],
            [(START,22),(START+timedelta(minutes=2),None),(START+timedelta(minutes=3),22)]):
            self.assertIsNone(t.quarter_mean(ev,START))
    def test_boundary_does_not_spoil_prior_quarter(self):
        ev=[(START,22),(START+t.SLOT,None)]
        self.assertEqual(t.quarter_mean(ev,START),22)
        self.assertIsNone(t.quarter_mean(ev,START+t.SLOT))
    def test_units_nan_range_unknown(self):
        for value,unit in [("unavailable","°C"),("unknown","°C"),("nan","°C"),(56,"°C"),(22,"°F")]:
            self.assertIsNone(t.temperature(state("room",START,value,unit),t.LIMITS["room"]))
        self.assertEqual(t.temperature(state("outdoor",START,0),t.LIMITS["outdoor"]),0)
    def test_bad_order_wrong_entity(self):
        a=state("room",START,22);b=state("room",START,23)
        with self.assertRaises(ValueError):t.parse_history([[a,b]],ENTITIES,START,START+t.SLOT)
        with self.assertRaises(ValueError):t.parse_history([[a,state("outdoor",START+t.SLOT/2,0)]],ENTITIES,START,START+t.SLOT)
    def test_cutover_must_be_explicit_utc_hour_and_distinct(self):
        for invalid in ("2026-01-01T00:00:00","2026-01-01T00:15:00Z"):
            with self.assertRaises(ValueError):t.activation(invalid)
        with self.assertRaises(ValueError):t.configuration(dict(OPT,room_temperature_entity="sensor.outdoor"))
        self.assertEqual(t.configuration({}),(None,{}))
    def test_recovery_idempotent_closed_quarters_core_projection(self):
        db=FakeDatabase()
        reader=Mock(side_effect=lambda token,ids,a,b:{eid:[(a,22 if k=="room" else -2)] for k,eid in ids.items()})
        clock=lambda:START+timedelta(hours=1,minutes=2)
        worker=t.TemperatureWorker(db=db,token="test",options=OPT,log=Mock(),clock=clock,reader=reader)
        self.assertEqual(worker.tick()["inserted"],8)
        self.assertEqual(len(db.rows),8)
        # New process and a different later response cannot overwrite data.
        worker=t.TemperatureWorker(db=db,token="test",options=OPT,log=Mock(),clock=clock,reader=reader)
        self.assertEqual(worker.tick()["inserted"],0)
        self.assertEqual(reader.call_count,1)
        self.assertIn("actual_temperature_c IS NULL",db.projections[-1][0])
        self.assertNotIn("actual_recorded_at=",db.projections[-1][0])
    def test_outage_and_retry_independent_sensors(self):
        db=FakeDatabase();log=Mock()
        reader=Mock(return_value={"sensor.room":[(START,22)],"sensor.outdoor":[(START,None)]})
        worker=t.TemperatureWorker(db=db,token="test",options=OPT,log=log,
             clock=lambda:START+timedelta(hours=1,minutes=2),reader=reader)
        self.assertEqual(worker.tick()["inserted"],4)
        reader.return_value={"sensor.room":[(START,23)],"sensor.outdoor":[(START,-2)]}
        self.assertEqual(worker.tick()["inserted"],4)
        self.assertEqual(db.rows["sensor.room",t.sqltime(START)],22)
        self.assertEqual(db.rows["sensor.outdoor",t.sqltime(START)],-2)
    def test_bounded_scan_prioritizes_latest(self):
        db=FakeDatabase();reader=Mock(return_value={})
        now=START+timedelta(days=7,minutes=2)
        worker=t.TemperatureWorker(db=db,token="x",options=OPT,log=Mock(),clock=lambda:now,reader=reader)
        worker.tick()
        self.assertEqual(reader.call_count,6)
        self.assertEqual(reader.call_args_list[0].args[2],now-timedelta(hours=1,minutes=2))

    def test_core_minute_telemetry_omits_outdoor_and_keeps_complete(self):
        from telemetry_service import TelemetryAdapters, build_telemetry
        from entity_mapping_service import ENTITY_KEYS
        mapping={k:"sensor."+k for k in ENTITY_KEYS}
        mapping["outside_temperature"]="sensor.outdoor"
        cur=Mock()
        cur.fetchone.return_value={}
        conn=Mock()
        @contextmanager
        def db():
            @contextmanager
            def cursor():yield cur
            conn.cursor=cursor
            yield conn
        ha=Mock(return_value={"state":"1","attributes":{"unit_of_measurement":"W"}})
        service=build_telemetry(TelemetryAdapters(
            options=OPT,entities=mapping,db=db,local_now=lambda:START,
            slot_start=lambda a:a,canonical_slots_for_day=lambda _:[],
            number=lambda state:float(state["state"]) if state else None,ha_state=ha))
        self.assertTrue(service.capture_telemetry())
        self.assertNotIn("sensor.outdoor",[a.args[0] for a in ha.call_args_list])
        sql,params=cur.execute.call_args.args
        self.assertIn("outside_temperature_c",sql)
        self.assertIsNone(params[26])
        self.assertEqual(params[29],"COMPLETE")
        self.assertNotIn("outside_temperature",params[30])

    def test_temperature_available_at_publication_not_energy_timestamp(self):
        import sqlite3
        from hp_profile_service import heating_profile, temperature_counts

        # Run the actual qualification SELECT against a tiny SQL fixture.
        # Older legacy records inherit the energy timestamp; recovered
        # canonical temperatures have their own later availability.
        with sqlite3.connect(":memory:") as conn:
            conn.row_factory=sqlite3.Row
            conn.execute("""CREATE TABLE ems_gpt_slots (
                slot_start TEXT, actual_temperature_c REAL,
                actual_recorded_at TEXT, actual_temperature_recorded_at TEXT)""")
            day=datetime(2026,1,2)
            profile=heating_profile({"hp_heating_season":"shoulder"})
            lower,_=profile.temperature_bounds(day)
            publication=lower+timedelta(hours=1)
            now=publication+timedelta(hours=1)
            def as_sql(values):
                return tuple(v.isoformat(sep=" ") if isinstance(v,datetime) else v for v in values)
            conn.executemany("INSERT INTO ems_gpt_slots VALUES (?,?,?,?)",map(as_sql,[
                (lower,0,lower+timedelta(minutes=20),None),
                (lower+timedelta(minutes=15),0,lower+timedelta(minutes=35),
                 publication+timedelta(minutes=10)),
                (lower+timedelta(minutes=30),0,lower+timedelta(minutes=50),
                 publication-timedelta(minutes=1)),
            ]))
            class Cursor:
                def execute(self,sql,params):
                    self.result=conn.execute(sql.replace("%s","?"), as_sql(params))
                def fetchone(self):
                    return dict(self.result.fetchone())
            count=temperature_counts(Cursor(),profile,[day],now,publication)[day]
            self.assertEqual(count,{"qualifying_now":3,"qualifying_at_publication":2})

class ShortGapRecoveryTests(TestCase):
    def events(self, value=21.5, gap=64, state="unavailable"):
        return [(START-timedelta(days=40),value),
                (START+timedelta(seconds=588),state),
                (START+timedelta(seconds=588+gap),value)]

    def evidence(self,value=21.5):
        return {t.millis(START)+i*300000:(value,value,value) for i in range(3)}

    def test_explicit_availability_and_invalid_value_distinguished(self):
        for state_value,expected in (("unavailable","unavailable"),("unknown","unknown"),("nan",None),("99",None)):
            payload=[[state("room",START,21.5),state("room",START+timedelta(seconds=1),state_value)]]
            events=t.parse_history(payload,ENTITIES,START,START+t.SLOT)["sensor.room"]
            self.assertEqual(events[-1][1],expected)
            self.assertIsNone(t.quarter_mean(events,START))

    def test_certified_gap_is_inserted_with_source_and_other_sensor_unchanged(self):
        db=FakeDatabase()
        reader=Mock(return_value={"sensor.room":self.events(),"sensor.outdoor":[(START,2)]})
        stats=Mock(return_value={"sensor.room":self.evidence()})
        w=t.TemperatureWorker(db=db,token="test",options=OPT,log=Mock(),
            clock=lambda:START+t.SLOT+t.GRACE,reader=reader,statistics_reader=stats)
        self.assertEqual(w.tick(),{"enabled":True,"inserted":2,"bridged":1,"missing":0})
        self.assertEqual(db.rows["sensor.room",t.sqltime(START)],21.5)
        self.assertEqual(db.rows["sensor.outdoor",t.sqltime(START)],2)
        insert_sources={p[0]:p[3] for sql,p in db.statements if sql.startswith("INSERT")}
        self.assertEqual(insert_sources,{"sensor.room":t.BRIDGED_SOURCE,"sensor.outdoor":t.SOURCE})
        self.assertIn(t.BRIDGED_SOURCE,db.projections[-1][1])
        self.assertEqual(w.tick()["inserted"],0)
        stats.assert_called_once()

    def test_bad_evidence_or_long_open_or_changed_gap_stays_missing(self):
        for reason in ("long","open","bad_state","change","missing","varying","boundary","multiple","stats_failure"):
            with self.subTest(reason=reason):
                ev=self.events();evidence=self.evidence()
                if reason=="long":ev=self.events(gap=121)
                if reason=="open":ev.pop()
                if reason=="bad_state":ev=self.events(state=None)
                if reason=="change":ev[-1]=(ev[-1][0],22)
                if reason=="missing":evidence.pop(t.millis(START))
                if reason=="varying":evidence[t.millis(START)]=(21.5,21.4,21.6)
                if reason=="boundary":ev.pop(0)
                if reason=="multiple":ev.extend([(START+timedelta(seconds=700),"unknown"),(START+timedelta(seconds=757),21.5)])
                db=FakeDatabase()
                stats=Mock(return_value={"sensor.room":evidence})
                if reason=="stats_failure":stats.side_effect=ValueError("stats unavailable")
                w=t.TemperatureWorker(db=db,token="test",options=OPT,log=Mock(),
                    clock=lambda:START+t.SLOT+t.GRACE,reader=Mock(return_value={"sensor.room":ev,"sensor.outdoor":[(START,2)]}),
                    statistics_reader=stats)
                self.assertEqual(w.tick(),{"enabled":True,"inserted":1,"bridged":0,"missing":1})
                self.assertNotIn(("sensor.room",t.sqltime(START)),db.rows)

    def test_statistics_parser_rejects_duplicate_wrong_scope_and_alignment(self):
        def row(at):
            return dict(start=at.isoformat(),end=(at+timedelta(minutes=5)).isoformat(),
                        mean=21.5,min=21.5,max=21.5)
        def payload(ids):
            return {"service_response":{"statistics":ids}}
        valid=[row(START+timedelta(minutes=5*i)) for i in range(3)]
        self.assertEqual(t.parse_statistics(payload({"sensor.room":valid}),["sensor.room"],START,START+t.SLOT),
                         {"sensor.room":self.evidence()})
        for bad in ({"sensor.room":valid+[valid[0]]},{"sensor.other":valid},
                    {"sensor.room":[row(START+timedelta(seconds=1))]}):
            with self.assertRaises(ValueError):
                t.parse_statistics(payload(bad),["sensor.room"],START,START+t.SLOT)
