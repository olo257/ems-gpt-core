"""Exact result and exception comparison against the Python reference."""
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/"ems_gpt_core"),str(ROOT/"experimental/cython")]
from solvers import LABELS,select
import equivalence
from planner_dispatch_service import optimize_energy_horizon

def main():
    for label in LABELS:
        equivalence.compiled_solver=select(label)
        print(label,flush=True)
        equivalence.main()
        # Explicit cancellation check: same exception and same slot chronology.
        rows=[dict(buy_window=True,sale_window=False,forecast_load_kwh=.1,
                   forecast_pv_total_kwh=.1,price_buy_pln_kwh=.7,price_sell_pln_kwh=.1)]*8
        options=dict(initial_soc_pct=60.,capacity_kwh=15.,reserve_pct=15.,eta_c=.9,eta_d=.9,
                     degradation=.08,min_margin=.03,max_power_kw=5.,slot_minutes=15,
                     sale_floor_pct=[15.]*len(rows),terminal_soc_pct=15.,soc_step_pct=.1)
        def run(fn):
            calls=[]
            def abort():
                calls.append(len(calls))
                if len(calls)==3: raise TimeoutError("deadline")
            try: fn(rows,**options,abort_check=abort)
            except TimeoutError as e: return type(e),str(e),calls
            raise AssertionError("abort swallowed")
        assert run(select(label))==run(optimize_energy_horizon)
    print("ALL_EDGE_CASES_AND_DEADLINES_EXACT",flush=True)
if __name__=="__main__": main()
