from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock
from zoneinfo import ZoneInfo

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from minute_collector import MinuteCollector, Outbox, MINUTE, read_minute_counts
from recorder_minute_recovery import estimates, RecorderRecovery, CHANNELS

UTC=timezone.utc
ZONE=ZoneInfo("Europe/Warsaw")
START=datetime(2027,1,1,0,0,tzinfo=UTC)
STATES={"soc":{"state":"50"}}

class TestMinuteCollector(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/"queue.db";self.outbox=Outbox(self.path)
        self.at=START+timedelta(seconds=3);self.state={};self.lock=threading.Lock()
        self.persist=Mock(return_value=True)
        self.collect=Mock(side_effect=lambda:(self.at.astimezone(ZONE),STATES))
        self.w=self.make()
    def make(self):
        return MinuteCollector(collect=self.collect,persist=self.persist,outbox=self.outbox,
            state=self.state,lock=self.lock,log=Mock(),options={},zone=ZONE,clock=lambda:self.at)
    def test_exact_minutes_not_drift(self):
        for i in range(120):
            self.at=START+i*MINUTE+timedelta(seconds=3)
            self.assertTrue(self.w.capture_tick())
            self.at+=timedelta(seconds=4)
            self.w.writer_tick()
            self.assertFalse(self.w.capture_tick())
        self.assertEqual(self.collect.call_count,120)
        self.assertEqual(self.persist.call_count,120)
        self.assertEqual(self.w.info["missed_minutes"],0)
        self.assertEqual(self.outbox.view(),(0,None))
        self.assertTrue(self.w.health()[0])
    def test_capture_before_offset_and_after_window(self):
        self.at=START+timedelta(seconds=2)
        self.assertFalse(self.w.capture_tick())
        self.at=START+timedelta(seconds=45)
        self.assertFalse(self.w.capture_tick())
        self.assertEqual(self.w.info["missed_minutes"],1)
        self.collect.assert_not_called()
        self.at=START+MINUTE+timedelta(seconds=3)
        self.assertTrue(self.w.capture_tick())
    def test_no_backdating_or_crossed_minute(self):
        self.collect.side_effect=lambda:(self.at+MINUTE,STATES)
        self.assertFalse(self.w.capture_tick())
        self.assertEqual(self.outbox.view(),(0,None))
        self.assertEqual(self.w.info["capture_error"],"CAPTURE_CROSSED_MINUTE")
    def test_skip_not_burst_after_stall(self):
        self.w.capture_tick()
        self.at+=3*MINUTE
        self.w.capture_tick()
        self.assertEqual(self.collect.call_count,2)
        self.assertEqual(self.w.info["missed_minutes"],2)
    def test_durable_queue_restart_and_retry_without_retimestamp(self):
        self.w.capture_tick()
        original=self.at
        self.persist.side_effect=TimeoutError
        self.w.writer_tick()
        self.assertEqual(self.outbox.view(),(1,START))
        self.assertFalse(self.w.health()[0])
        self.outbox=Outbox(self.path);self.w=self.make()
        self.at+=timedelta(minutes=4)
        self.persist.side_effect=None
        self.w.writer_tick()
        self.assertEqual(self.persist.call_args.args[0].astimezone(UTC),original)
        self.assertEqual(self.outbox.view(),(0,None))
        self.assertFalse(self.w.health()[0]) # late ACK is not fresh
    def test_newest_capture_clears_fault_only_after_commit(self):
        self.w.capture_tick();self.w.writer_tick()
        self.assertTrue(self.w.health()[0])
        self.at+=MINUTE;self.collect.side_effect=lambda:(self.at,{})
        self.w.capture_tick()
        self.assertFalse(self.w.health()[0])
        self.w.writer_tick()
        self.assertFalse(self.w.health()[0])
    def test_old_fifo_success_never_clears_newer_capture_error(self):
        self.w.capture_tick();self.at+=MINUTE
        self.collect.side_effect=lambda:(self.at,{})
        self.w.capture_tick();self.w.writer_tick(limit=1)
        self.assertFalse(self.w.health()[0])
        self.assertEqual(self.w.info["capture_error"],"NO_HA_INPUT")
    def test_pending_closure_and_sql_failure(self):
        self.at=START+14*MINUTE+timedelta(seconds=3)
        self.w.capture_tick()
        self.at+=MINUTE
        self.assertEqual(self.w.closure_cutoff(),(START.astimezone(ZONE).replace(tzinfo=None),True))
        self.persist.side_effect=TimeoutError
        self.w.writer_tick();self.assertIsNotNone(self.w.closure_cutoff()[0])
        self.persist.side_effect=None;self.w.writer_tick()
        self.assertEqual(self.w.closure_cutoff(),(None,True))
    def test_clock_rollback_never_recollects(self):
        self.w.capture_tick();self.at-=MINUTE
        self.assertFalse(self.w.capture_tick())
        self.assertEqual(self.collect.call_count,1)
    def test_dst_fold_distinct_utc_keys(self):
        self.at=datetime(2027,10,31,0,30,3,tzinfo=UTC)
        self.w.capture_tick();self.at+=timedelta(hours=1);self.w.capture_tick();self.w.writer_tick()
        a=self.persist.call_args_list[0].args[0];b=self.persist.call_args_list[1].args[0]
        self.assertEqual(a.replace(tzinfo=None),b.replace(tzinfo=None));self.assertNotEqual(a.fold,b.fold)
    def test_outbox_capacity_and_ack(self):
        box=Outbox(Path(self.temp.name)/"small.db",capacity=1)
        box.append(START,self.at,STATES)
        with self.assertRaises(RuntimeError): box.append(START+MINUTE,self.at+MINUTE,STATES)
        self.assertEqual(box.view(),(1,START));box.acknowledge(START)
        self.assertEqual(box.view(),(0,None))

class TestRecorderEstimates(unittest.TestCase):
    def setUp(self):
        self.entities={k:"sensor."+k for k in CHANNELS}
        self.payload=[[dict(entity_id=e,state="10",attributes={"unit_of_measurement":"%" if k=="soc" else "W"},
                            last_updated=START.isoformat())] for k,e in self.entities.items()]
    def test_provenance_exact_state_as_of_minute(self):
        v=estimates(self.payload,self.entities,[START])
        self.assertEqual(v[START]["source"],"RECORDER_STATE_AT_MINUTE")
        self.assertTrue(v[START]["estimate"]);self.assertEqual(v[START]["channels"]["soc"]["value"],10)
    def test_unavailable_missing_unit_and_future_state_are_not_imputed(self):
        for changes in ({"state":"unavailable"},{"attributes":{}},{"last_updated":(START+MINUTE).isoformat()}):
            payload=[[dict(row) for row in rows] for rows in self.payload];payload[1][0].update(changes)
            self.assertEqual(estimates(payload,self.entities,[START]),{})
    def test_state_change_unknown_prevents_recovery(self):
        self.payload[1].append(dict(self.payload[1][0],state="unavailable",last_updated=(START+timedelta(seconds=2)).isoformat()))
        self.assertEqual(estimates(self.payload,self.entities,[START]),{})
    def test_unknown_source_not_inserted(self):
        self.assertEqual(estimates(self.payload[:-1],self.entities,[START]),{})

if __name__=="__main__":unittest.main()
