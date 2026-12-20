"""A reference behavior change must not silently keep a stale dense kernel."""
import pathlib
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/"build")]
import planner_dense_driver_v2 as driver
from planner_backend_fingerprint import SOURCES,source_fingerprint

class DenseBuildGuardTests(unittest.TestCase):
    def test_reviewed_reference_is_pinned(self):
        self.assertEqual(source_fingerprint(ROOT),driver.SUPPORTED_SOURCE_SHA256)
        self.assertIn("def make_solver",driver.generate())

    def test_unreviewed_reference_change_blocks_build(self):
        with tempfile.TemporaryDirectory() as temp:
            path=pathlib.Path(temp)
            for name in SOURCES:
                shutil.copyfile(ROOT/name,path/name)
            f=path/"planner_dispatch_service.py"
            f.write_text(f.read_text()+"\n# test source drift\n")
            with patch.object(driver,"CORE",path),patch.object(driver,"SRC",f):
                with self.assertRaisesRegex(RuntimeError,"V2 source changed"):
                    driver.generate()
