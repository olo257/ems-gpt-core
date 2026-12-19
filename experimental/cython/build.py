"""Convenience entry point for the add-on image's native build generator."""
from pathlib import Path
import runpy

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).resolve().parents[2] /
                       "ems_gpt_core/build/planner_cython.py"), run_name="__main__")
