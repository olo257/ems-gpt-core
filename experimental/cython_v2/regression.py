"""Run unmodified full Core suite with validated V2 injected into direct tests."""
from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"ems_gpt_core"))
from planner_dispatch_cython_v2 import optimize_energy_horizon
import planner_dispatch_service
planner_dispatch_service.optimize_energy_horizon=optimize_energy_horizon
suite=unittest.defaultTestLoader.discover(str(ROOT/"ems_gpt_core/tests"))
result=unittest.TextTestRunner(verbosity=1).run(suite)
raise SystemExit(0 if result.wasSuccessful() else 1)
