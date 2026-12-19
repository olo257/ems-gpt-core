"""Run unmodified Core regression suite with compiled solver injected."""
from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"ems_gpt_core"))
import planner_dispatch_service
from planner_dispatch_cython import optimize_energy_horizon
planner_dispatch_service.optimize_energy_horizon=optimize_energy_horizon
suite=unittest.defaultTestLoader.discover(str(ROOT/"ems_gpt_core/tests"))
result=unittest.TextTestRunner(verbosity=1).run(suite)
raise SystemExit(0 if result.wasSuccessful() else 1)
