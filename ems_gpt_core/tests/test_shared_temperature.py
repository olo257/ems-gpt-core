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
            ids=params[:-2]
            self.result=[dict(entity_id=e,slot_start_utc=a) for e,a in self.rows
                         if e in ids and params[-2]<=a<params[-1]]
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
    def test_additional_independent_temperatures(self):
        db=FakeDatabase()
        reader=Mock(side_effect=lambda token,ids,a,b:{eid:[(a,21)] for eid in ids.values()})
        opts=dict(OPT,additional_temperature_entities="sensor.a,sensor.b,sensor.c")
        worker=t.TemperatureWorker(db=db,token="test",options=opts,log=Mock(),
            clock=lambda:START+timedelta(hours=1,minutes=2),reader=reader)
        self.assertEqual(worker.tick()["inserted"],80) # 20 current + 5 older hours x 3 sensors
        self.assertEqual(len(db.rows),80)
        self.assertTrue(all(e not in ENTITIES.values() for (e,t0) in db.rows if t0<t.sqltime(START)))
        self.assertEqual(worker.tick()["inserted"],72) # rotating six older hours, no overwrites
        self.assertEqual(len(db.rows),152)
        self.assertEqual(db.projections[0][1][0],"sensor.outdoor")
        with self.assertRaises(ValueError):
            t.TemperatureWorker(db=db,token="x",options=dict(OPT,additional_temperature_entities="sensor.room"),log=Mock())
        events=t.parse_history([[dict(state("room",START,22),entity_id="sensor.a")]],
            {"room_0":"sensor.a"},START,START+t.SLOT)
        self.assertEqual(events["sensor.a"],[(START,22.)])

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

    def test_recent_recovery_priority_and_old_backlog_fairness(self):
        end=START+timedelta(days=7)
        hours=[START+timedelta(hours=i) for i in range(168)]
        recent_cursor=older_cursor=None
        visited=set()
        for _ in range(72):
            order,recent_cursor,older_cursor=t.recovery_order(hours,end,recent_cursor,older_cursor)
            self.assertEqual(len(order),6)
            self.assertEqual(len(set(order)),6)
            self.assertEqual(order[0],hours[-1])
            self.assertTrue(all(h>=end-timedelta(days=4) for h in order[1:5]))
            self.assertLess(order[-1],end-timedelta(days=4))
            visited.update(order)
        self.assertEqual(visited,set(hours))
    def test_recovery_borrows_unused_quota_and_progresses_after_failure(self):
        end=START+timedelta(days=7)
        recent=[end-timedelta(hours=h) for h in range(1,9)]
        old=[START]
        order,rc,oc=t.recovery_order(recent+old,end)
        self.assertEqual(order,[*recent[:5],*old])
        order2,_,_=t.recovery_order(recent+old,end,rc,oc)
        self.assertEqual(order2[0],recent[0])
        self.assertIn(recent[5],order2)
        self.assertEqual(len(t.recovery_order(recent,end)[0]),6)
        self.assertEqual(len(t.recovery_order(old+recent[:1],end)[0]),2)
        self.assertEqual(t.recovery_order([],end)[0],[])
    def test_recent_priority_in_worker_without_expanding_requests(self):
        db=FakeDatabase();reader=Mock(return_value={})
        now=START+timedelta(days=7,minutes=2)
        w=t.TemperatureWorker(db=db,token="x",options=OPT,log=Mock(),clock=lambda:now,reader=reader)
        w.tick()
        calls=[c.args[2] for c in reader.call_args_list]
        self.assertEqual(calls[:5],[START+timedelta(hours=h) for h in range(167,162,-1)])
        self.assertEqual(calls[-1],START)
        reader.reset_mock();w.tick()
        calls=[c.args[2] for c in reader.call_args_list]
        self.assertEqual(calls[0],START+timedelta(hours=167))
        self.assertEqual(calls[1],START+timedelta(hours=162))
        self.assertEqual(calls[-1],START+timedelta(hours=1))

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
