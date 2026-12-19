"""One full policy solve per process, for Linux peak RSS comparison."""
from pathlib import Path
import resource
import sys
import time
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/"benchmarks"),str(ROOT/"ems_gpt_core")]
from planner_performance import cases
from planner_policy_service import solve_buy_policy
from battery_supply_policy import BatteryInventory
if sys.argv[1]=="python":
    from planner_dispatch_service import optimize_energy_horizon as solver
elif sys.argv[1]=="cython":
    from planner_dispatch_cython import optimize_energy_horizon as solver
else:
    raise ValueError("use python or cython")
n,rows,start=list(cases())[71]
required=[15.]*len(rows)
for i in range(95,len(rows),96): required[i]=40.
t=time.process_time()
result=solve_buy_policy(rows,initial_soc_pct=start,terminal_soc_pct=40,capacity_kwh=15,
    reserve_pct=15,eta_c=.9,eta_d=.9,degradation=.08,min_margin=.03,max_power_kw=5,
    slot_minutes=15,required_soc_pcts=required,sale_floor_pcts=required,
    initial_inventory=BatteryInventory(grid_kwh=15*start/100*.75,
        grid_cost_pln=15*start/100*.75*1.6,pv_kwh=15*start/100*.25,
        pv_cost_pln=15*start/100*.25*.1),optimizer=solver)
print(sys.argv[1],n,"CPU s",round(time.process_time()-t,4),
      "peak RSS KiB",resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
      "objective",result["optimization"]["objective_pln"])
