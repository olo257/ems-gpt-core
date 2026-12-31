"""Real MariaDB SQL regression; only isolated CI temporary tables."""
import os
import pathlib
import sys
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from materialization_service import restore_published_slot_forecasts


@unittest.skipUnless(os.environ.get("EMS_TEST_MARIADB_HOST"), "isolated MariaDB not configured")
class PublishedForecastSqlTests(unittest.TestCase):
    def test_exact_run_zero_null_and_history_guards(self):
        import pymysql
        conn = pymysql.connect(host=os.environ["EMS_TEST_MARIADB_HOST"],
            port=int(os.environ.get("EMS_TEST_MARIADB_PORT", "3306")),
            user="ems_test", password="ems_test", database="ems_test")
        try:
            with conn.cursor() as cur:
                fields = ("forecast_pv1_kwh", "forecast_pv2_kwh", "forecast_pv_total_kwh",
                          "forecast_load_kwh", "forecast_heat_pump_load_kwh",
                          "forecast_heat_pump_dhw_load_kwh", "forecast_pv_source",
                          "pv_correction", "load_correction")
                columns = ",".join(f"{f} " + ("VARCHAR(40)" if f == "forecast_pv_source" else "DOUBLE")
                                   for f in fields)
                cur.execute(f"""CREATE TEMPORARY TABLE ems_gpt_slots (
                   slot_start DATETIME PRIMARY KEY, slot_end DATETIME,
                   actual_recorded_at DATETIME NULL, plan_run_id VARCHAR(20),
                   plan_published INT, plan_stage VARCHAR(20), plan_validation_status VARCHAR(20),
                   plan_published_at DATETIME, {columns})""")
                cur.execute(f"""CREATE TEMPORARY TABLE ems_gpt_plan_stage_rows (
                   slot_start DATETIME, run_id VARCHAR(20), {columns}, PRIMARY KEY(slot_start,run_id))""")
                cur.execute("""CREATE TEMPORARY TABLE ems_gpt_plan_runs (
                   run_id VARCHAR(20) PRIMARY KEY, status VARCHAR(20),
                   validation_status VARCHAR(20), published_at DATETIME)""")
                start = datetime(2026, 12, 31, 12)
                quarter = timedelta(minutes=15)
                for run, status, published in (("exact", "ACCEPTED", start-quarter),
                                               ("newer", "ACCEPTED", start-timedelta(minutes=1)),
                                               ("rejected", "REJECTED", start-quarter),
                                               ("late", "ACCEPTED", start+quarter)):
                    cur.execute("INSERT INTO ems_gpt_plan_runs VALUES (%s,'PUBLISHED',%s,%s)",
                                (run, status, published))
                original = (0, .3, .3, .2, .4, None, "profile", 1, 0)
                working = (.5,.5,1,.8,.9,.1,"refresh",1.3,1)
                for index, run, recorded in ((0,"exact",None), (1,"exact",start),
                        (2,"rejected",None), (3,"missing",None), (4,"late",None), (5,"exact",None)):
                    slot = start + index*quarter
                    published = slot-quarter if run != "late" else slot+quarter
                    cur.execute("INSERT INTO ems_gpt_slots VALUES ("+",".join(["%s"]*17)+")",
                                (slot,slot+quarter,recorded,run,1,"PUBLISHED","ACCEPTED",published,*working))
                    if run != "missing":
                        cur.execute("INSERT INTO ems_gpt_plan_stage_rows VALUES ("+",".join(["%s"]*11)+")",
                                    (slot,run,*original))
                    if index == 0:
                        cur.execute("INSERT INTO ems_gpt_plan_stage_rows VALUES ("+",".join(["%s"]*11)+")",
                                    (slot,"newer",*working))
                cutoff = start+5*quarter
                for index in range(6):
                    self.assertEqual(restore_published_slot_forecasts(cur,start+index*quarter,cutoff),int(index==0))
                cur.execute("SELECT "+",".join(fields)+" FROM ems_gpt_slots ORDER BY slot_start")
                self.assertEqual(cur.fetchall(), (original, *([working]*5)))
                cur.execute("UPDATE ems_gpt_slots SET actual_recorded_at=%s WHERE slot_start=%s",(cutoff,start))
                self.assertEqual(restore_published_slot_forecasts(cur,start,cutoff),0)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
