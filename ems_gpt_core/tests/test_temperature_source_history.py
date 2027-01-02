from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import MagicMock
from temperature_service import record_mapping, MAPPING_TABLE

class SourceHistoryTests(TestCase):
    def test_append_change_only_and_never_backdate(self):
        db=MagicMock()
        cur=db.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
        at=datetime(2027,1,2,7,tzinfo=timezone.utc)
        ids={"room":"sensor.room","outdoor":"sensor.outside"}
        cur.fetchone.return_value=None
        self.assertTrue(record_mapping(db,ids,at))
        sql,params=cur.execute.call_args.args
        self.assertIn("INSERT INTO "+MAPPING_TABLE,sql)
        self.assertIn("UTC_TIMESTAMP(6)",sql)
        self.assertEqual(params[0],at.replace(tzinfo=None))
        cur.fetchone.return_value={"room_entity_id":ids["room"],"outdoor_entity_id":ids["outdoor"],
                                  "effective_until_utc":None,"source":"CONFIG_OBSERVED_V1"}
        self.assertFalse(record_mapping(db,ids,at+timedelta(minutes=15)))
        self.assertTrue(cur.execute.call_args.args[0].startswith("SELECT"))
        self.assertTrue(record_mapping(db,dict(ids,outdoor="sensor.new"),at+timedelta(minutes=30)))
        self.assertEqual(cur.execute.call_args.args[1][2],"sensor.new")

    def test_audited_interval_does_not_replace_current_observation(self):
        db=MagicMock()
        cur=db.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
        at=datetime(2027,1,2,7,tzinfo=timezone.utc)
        cur.fetchone.return_value={"room_entity_id":"sensor.room","outdoor_entity_id":"sensor.outside",
                                  "effective_until_utc":at.replace(tzinfo=None),"source":"AUDITED_CONFIG_V1"}
        self.assertTrue(record_mapping(db,{"room":"sensor.room","outdoor":"sensor.outside"},at))
