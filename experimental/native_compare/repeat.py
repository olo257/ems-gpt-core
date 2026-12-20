"""1,000 bounded direct solves per fresh process; retained RSS after collection.
Uses a short mixed input; not the 108-case policy workload."""
import gc,json,platform,resource,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"ems_gpt_core"))
from solvers import select
label=sys.argv[1]
solver=select(label)
rows=[dict(buy_window=i<6,sale_window=i>=10,price_buy_pln_kwh=.59 if i<6 else 1.2,
           price_sell_pln_kwh=1.35 if i>=10 else .15,forecast_load_kwh=.12,
           forecast_heat_pump_load_kwh=.15,forecast_pv_total_kwh=.0) for i in range(12)]
opts=dict(initial_soc_pct=60.,capacity_kwh=15.,reserve_pct=15.,eta_c=.9,eta_d=.9,degradation=.08,
    min_margin=.05,max_power_kw=5.,slot_minutes=15,sale_floor_pct=[15.]*len(rows),
    terminal_soc_pct=15.,soc_step_pct=.1,economic_target_selection=True)
def rss():
    return int(next(l for l in Path("/proc/self/status").read_text().splitlines() if l.startswith("VmRSS:")).split()[1])
gc.collect(); baseline=rss(); points={0:baseline}; start=time.process_time()
for i in range(1,1001):
    r=solver(rows,**opts); del r
    if i in (1,10,100,250,500,750,1000):
        gc.collect();points[i]=rss()
print("REPEAT_JSON",json.dumps(dict(architecture=platform.machine(),label=label,
    rss_kib=points,peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
    cpu_s=time.process_time()-start)),flush=True)
