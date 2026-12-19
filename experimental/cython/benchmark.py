"""Paired CPU and economics comparison against the exact Python baseline."""
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
import argparse
import hashlib
import json
import platform
import statistics
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/"benchmarks"),str(ROOT/"ems_gpt_core")]
from planner_performance import cases, audit
from planner_policy_service import solve_buy_policy
from battery_supply_policy import BatteryInventory
from planner_dispatch_service import optimize_energy_horizon as python_solver
from planner_dispatch_cython import optimize_energy_horizon as compiled_solver

def run(item):
    n, rows, start=item
    required=[15.]*len(rows)
    for i in range(95,len(rows),96): required[i]=40.
    options=dict(initial_soc_pct=start,terminal_soc_pct=40,capacity_kwh=15,
        reserve_pct=15,eta_c=.9,eta_d=.9,degradation=.08,min_margin=.03,max_power_kw=5,
        slot_minutes=15,required_soc_pcts=required,sale_floor_pcts=required,
        initial_inventory=BatteryInventory(grid_kwh=15*start/100*.75,
            grid_cost_pln=15*start/100*.75*1.6,pv_kwh=15*start/100*.25,
            pv_cost_pln=15*start/100*.25*.1))
    results={}
    solvers=[("python",python_solver),("cython",compiled_solver)]
    if start==85: solvers.reverse()
    for label, fn in solvers:
        stages=[]
        t0=time.process_time()
        wall0=time.perf_counter()
        try:
            result=solve_buy_policy(rows,**options,optimizer=fn,checkpoint=stages.append)
        except Exception as exc:
            result=(type(exc).__name__,str(exc))
        cpu=time.process_time()-t0
        wall=time.perf_counter()-wall0
        results[label]=result,cpu,wall,stages
    old,ot,ow,os=results["python"]
    new,nt,nw,ns=results["cython"]
    return dict(case=n,python_cpu_s=ot,cython_cpu_s=nt,python_wall_s=ow,cython_wall_s=nw,
        exact=old==new,stages_equal=os==ns,python_metrics=audit(rows,old,required) if isinstance(old,dict) else old,
        cython_metrics=audit(rows,new,required) if isinstance(new,dict) else new)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--workers",type=int,default=1)
    parser.add_argument("--offset",type=int,default=0)
    parser.add_argument("--limit",type=int)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    end=None if args.limit is None else args.offset+args.limit
    items=list(cases())[args.offset:end]
    out=dict(architecture=platform.machine(),python=platform.python_version(),
        baseline_git_blob_sha1="eeb266989918965cce2f37313216f7a82d557b37",
        baseline_sha256=hashlib.sha256((ROOT/"ems_gpt_core/planner_dispatch_service.py").read_bytes()).hexdigest(),
        workers=args.workers,results=[])
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        jobs=[pool.submit(run, item) for item in items]
        for job in as_completed(jobs):
            row=job.result()
            out["results"].append(row)
            args.output.write_text(json.dumps(out,indent=2))
            print(row["case"], row["exact"], row["stages_equal"],
                round(row["python_cpu_s"],4),round(row["cython_cpu_s"],4),flush=True)
    out["results"].sort(key=lambda x:x["case"])
    records=out["results"]
    if any(not x["exact"] or not x["stages_equal"] or not isinstance(x["python_metrics"],dict)
           or not isinstance(x["cython_metrics"],dict) or x["cython_metrics"]["errors"]
           or x["python_metrics"]["errors"] for x in records):
        raise SystemExit("Mismatch, failure or safety violation")
    metrics=("objective","purchase","revenue_bat","revenue_pv","net","end_soc",
             "min_soc","grid_feed_slots","sell_slots")
    summary=[]
    for group, group_rows in [("all",records)]+[(s,[x for x in records if s in x["case"]])
          for s in ("winter","transition","summer","1d","2d")]:
        if not group_rows:
            continue
        old=sum(x["python_cpu_s"] for x in group_rows)
        new=sum(x["cython_cpu_s"] for x in group_rows)
        summary.append(dict(group=group,count=len(group_rows),python_cpu_s=old,cython_cpu_s=new,
            python_wall_s=sum(x["python_wall_s"] for x in group_rows),
            cython_wall_s=sum(x["cython_wall_s"] for x in group_rows),
            python_max_cpu_s=max(x["python_cpu_s"] for x in group_rows),
            cython_max_cpu_s=max(x["cython_cpu_s"] for x in group_rows),
            exact=sum(x["exact"] for x in group_rows),
            slower=sum(x["cython_cpu_s"]>=x["python_cpu_s"] for x in group_rows),
            max_economic_delta={k:max(abs(x["python_metrics"][k]-x["cython_metrics"][k])
                 for x in group_rows) for k in metrics},
            python_totals={k:sum(x["python_metrics"][k] for x in group_rows) for k in metrics},
            cython_totals={k:sum(x["cython_metrics"][k] for x in group_rows) for k in metrics}))
    out["summary"]=summary
    args.output.write_text(json.dumps(out,indent=2))
    print("SUMMARY_JSON",json.dumps(summary,separators=(",",":")),flush=True)
if __name__=="__main__":
    main()
