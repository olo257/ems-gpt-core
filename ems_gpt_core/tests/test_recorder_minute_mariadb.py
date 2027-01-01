"""Shadow Recorder archive: only MariaDB, with conservative legacy migration."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import os
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from minute_collector import Outbox
from recorder_minute_recovery import (RecorderArchive, RecorderRecovery, archive_row,
    migrate_legacy_archive, CHANNELS, TABLE, SOURCE)

START=datetime(2027,1,1,0,0,tzinfo=timezone.utc)
LATER=START+timedelta(minutes=6)

def evidence(target=START,value=5):
    return dict(source=SOURCE,estimate=True,observation_utc=(target+timedelta(seconds=3)).isoformat(),
        channels={k:dict(value=value,state_at_utc=target.isoformat()) for k in CHANNELS})

def populate_legacy(box):
    with box.connection() as c:
        c.execute("CREATE TABLE recorder_estimates (minute TEXT PRIMARY KEY, recovered_at TEXT NOT NULL, evidence_json TEXT NOT NULL)")
        c.execute("INSERT INTO recorder_estimates VALUES (?,?,?)",(START.isoformat(),LATER.isoformat(),json.dumps(evidence())))

def tables(box):
    with box.connection() as c:
        return {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}

class LocalMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.box=Outbox(Path(self.temp.name)/"buffer.db")
        self.archive=Mock()

    def test_clean_install_uses_sqlite_only_as_pending_queue(self):
        self.assertEqual(migrate_legacy_archive(self.box,self.archive),(0,True))
        self.archive.put.assert_not_called()
        self.assertEqual(tables(self.box),{"pending"})

    def test_commit_failure_preserves_legacy_and_pending(self):
        populate_legacy(self.box)
        self.box.append(START,START+timedelta(seconds=3),{"soc":{"state":"5"}})
        self.archive.put.side_effect=TimeoutError
        with self.assertRaises(TimeoutError): migrate_legacy_archive(self.box,self.archive)
        self.assertEqual(tables(self.box),{"pending","recorder_estimates"})
        with self.box.connection() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM recorder_estimates").fetchone()[0],1)
        self.assertEqual(self.box.view(),(1,START))

    def test_only_confirmed_rows_removed(self):
        populate_legacy(self.box)
        self.archive.put.return_value=set()
        self.assertEqual(migrate_legacy_archive(self.box,self.archive),(1,False))
        self.archive.put.return_value={START}
        self.assertEqual(migrate_legacy_archive(self.box,self.archive),(0,True))
        self.assertEqual(tables(self.box),{"pending"})
        self.archive.put.assert_called_with([(START,LATER,evidence())],exact=True)

    def test_schema_failure_does_not_create_local_archive(self):
        state={}
        worker=RecorderRecovery(outbox=self.box,token="test",entities={k:"sensor."+k for k in CHANNELS},
            db=Mock(),state=state,lock=threading.Lock(),log=Mock(),stop=threading.Event(),
            clock=lambda:LATER,reader=Mock())
        worker.archive=Mock()
        worker.archive.ensure.side_effect=PermissionError
        worker.tick()
        self.assertEqual(state["minute_recorder_recovery"]["state"],"RETRYING")
        self.assertEqual(state["minute_recorder_recovery"]["storage"],"MariaDB")
        self.assertFalse(state["minute_recorder_recovery"]["eligible_for_live_settlement"])
        self.assertEqual(tables(self.box),{"pending"})

    def test_shadow_row_rejects_wrong_provenance(self):
        for bad in (dict(evidence(),estimate=False),dict(evidence(),source="LIVE"),dict(evidence(),channels={})):
            with self.assertRaises(ValueError): archive_row(START,LATER,bad)
        self.assertEqual(archive_row(START,LATER,evidence())[:2],(START,LATER))
        with self.assertRaises(ValueError): archive_row(START,START,evidence())

    def test_worker_writes_only_mariadb_and_skips_pending_genuine(self):
        state={}
        worker=RecorderRecovery(outbox=self.box,token="test",entities={k:"sensor."+k for k in CHANNELS},
            db=Mock(),state=state,lock=threading.Lock(),log=Mock(),stop=threading.Event(),
            clock=lambda:LATER,reader=Mock())
        worker.archive=self.archive
        end=LATER.replace(second=0,microsecond=0)-timedelta(minutes=5)
        start=end-timedelta(days=7)
        raw={start+timedelta(minutes=i):1 for i in range(10080) if start+timedelta(minutes=i)!=START}
        self.archive.window.return_value=(set(),0)
        self.archive.put.return_value={START}
        with patch("recorder_minute_recovery.read_minute_counts",return_value=raw),patch(
                "recorder_minute_recovery.estimates",return_value={START:evidence()}) as estimate:
            worker.tick()
            self.archive.put.assert_called_with([(START,LATER,evidence())])
            self.assertEqual(state["minute_recorder_recovery"]["recovered_estimates"],1)
            self.archive.put.reset_mock()
            self.box.append(START,START+timedelta(seconds=3),{"soc":{"state":"5"}})
            worker.tick()
            self.archive.put.assert_not_called()
        self.assertEqual(tables(self.box),{"pending"})

    def test_seven_day_daily_bounds_and_recent_priority(self):
        state={}
        reader=Mock(return_value=[])
        worker=RecorderRecovery(outbox=self.box,token="test",entities={k:"sensor."+k for k in CHANNELS},
            db=Mock(),state=state,lock=threading.Lock(),log=Mock(),stop=threading.Event(),
            clock=lambda:LATER,reader=reader)
        worker.archive=self.archive
        end=LATER-timedelta(minutes=5)
        start=end-timedelta(days=7)
        historic=START-timedelta(days=6)
        raw={start+timedelta(minutes=i):1 for i in range(10080)
             if start+timedelta(minutes=i) not in (START,historic)}
        self.archive.window.return_value=(set(),0)
        self.archive.put.return_value=set()
        with patch("recorder_minute_recovery.read_minute_counts",return_value=raw) as read:
            worker.tick()
            self.assertEqual(read.call_count,7)
            for args in read.call_args_list:
                self.assertEqual(args.args[2]-args.args[1],timedelta(days=1))
            self.assertEqual(reader.call_args.args[2],START)
            self.assertEqual(state["minute_recorder_recovery"]["missing_minutes"],2)
            self.assertEqual(state["minute_recorder_recovery"]["coverage_24h"]["missing_minutes"],1)
            worker.tick()
            self.assertEqual(reader.call_args.args[2],historic)
            self.assertEqual(state["minute_recorder_recovery"]["expected_minutes"],10080)
            self.assertFalse(state["minute_recorder_recovery"]["eligible_for_live_settlement"])


@unittest.skipUnless(os.environ.get("EMS_TEST_MARIADB_HOST"),"isolated MariaDB not configured")
class RealMariaDBTests(unittest.TestCase):
    @contextmanager
    def db(self):
        import pymysql
        conn=pymysql.connect(host=os.environ["EMS_TEST_MARIADB_HOST"],
            port=int(os.environ.get("EMS_TEST_MARIADB_PORT","3306")),user="ems_test",
            password="ems_test",database="ems_test",cursorclass=pymysql.cursors.DictCursor,autocommit=False)
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback();raise
        finally:
            conn.close()

    def test_insert_only_idempotent_migration_and_conflict(self):
        arc=RecorderArchive(self.db)
        arc.ensure();arc.ensure()
        with self.temp_box() as box:
            populate_legacy(box)
            self.assertEqual(migrate_legacy_archive(box,arc),(0,True))
            self.assertEqual(tables(box),{"pending"})
            self.assertEqual(arc.window(START,START+timedelta(minutes=1)),({START},1))
            self.assertEqual(arc.put([(START,LATER+timedelta(minutes=1),evidence(value=9))]),{START})
            with self.db() as conn,conn.cursor() as c:
                c.execute(f"SELECT recovered_at_utc,source,evidence_json FROM {TABLE}")
                r=c.fetchone()
                self.assertEqual(r["recovered_at_utc"],LATER.replace(tzinfo=None))
                self.assertEqual(r["source"],SOURCE)
                self.assertEqual(json.loads(r["evidence_json"]),evidence())
            with self.assertRaises(ValueError):
                arc.put([(START,LATER,evidence(value=9))],exact=True)
            self.assertEqual(arc.window(START,START+timedelta(minutes=1)),({START},1))
        # Isolated ephemeral CI database; no shared/production table is touched.

    @contextmanager
    def temp_box(self):
        with tempfile.TemporaryDirectory() as tmp:
            yield Outbox(Path(tmp)/"queue.db")

if __name__=="__main__":unittest.main()
