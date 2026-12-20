"""Compare full BUY/SELL policy with an identical 0.41.2 reference; one fresh
process per variant/case. Timing excludes DB, import, startup and IPC."""
import argparse,gc,json,multiprocessing as mp,platform,resource,statistics,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/"benchmarks"),str(ROOT/"ems_gpt_core")]
from planner_performance import cases,audit
from planner_policy_service import solve_buy_policy
from battery_supply_policy import BatteryInventory
from solvers import LABELS as NATIVE_LABELS, select as select_native
from planner_backend_service import select_optimizer
LABELS = ("python",) + NATIVE_LABELS

def select(label):
    if label != "python":
        return select_native(label)
    backend = select_optimizer("python")
    if backend.name != "python" or backend.reason != "FORCED_PYTHON":
        raise RuntimeError(f"unexpected backend {backend}")
    return backend.solver

def rss_kib(field="VmRSS:"):
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith(field): return int(line.split()[1])
    raise RuntimeError("Linux /proc RSS required")

def worker(send,label,item):
    try:
        name,rows,start=item
        solver=select(label)
        required=[15.]*len(rows)
        for i in range(95,len(rows),96): required[i]=40.
        options=dict(initial_soc_pct=start,terminal_soc_pct=40,capacity_kwh=15,
            reserve_pct=15,eta_c=.9,eta_d=.9,degradation=.08,min_margin=.03,max_power_kw=5,
            slot_minutes=15,required_soc_pcts=required,sale_floor_pcts=required,
            initial_inventory=BatteryInventory(grid_kwh=15*start/100*.75,
                grid_cost_pln=15*start/100*.75*1.6,pv_kwh=15*start/100*.25,
                pv_cost_pln=15*start/100*.25*.1))
        stages=[]
        gc.collect()
        before=rss_kib()
        # VmHWM describes this process, unlike inherited ru_maxrss on some
        # fork/exec combinations. Linux allows resetting HWM to current RSS.
        try:
            Path("/proc/self/clear_refs").write_text("5")
            hwm_reset=True
        except OSError:
            hwm_reset=False
        cpu=time.process_time(); wall=time.perf_counter()
        result=solve_buy_policy(rows,**options,optimizer=solver,checkpoint=stages.append)
        elapsed=time.perf_counter()-wall; cput=time.process_time()-cpu
        peak=max(rss_kib("VmHWM:"),rss_kib())
        metrics=audit(rows,result,required)
        send.send((result,stages,dict(cpu_s=cput,wall_s=elapsed,baseline_rss_kib=before,
                 peak_rss_kib=peak,hwm_reset=hwm_reset,increment_peak_kib=max(0,peak-before),economics=metrics)))
    except BaseException as e:
        send.send(("WORKER_ERROR",type(e).__name__,str(e)))
    finally: send.close()

def isolated(label,item):
    ctx=mp.get_context("spawn")
    recv,send=ctx.Pipe(duplex=False)
    p=ctx.Process(target=worker,args=(send,label,item))
    p.start();send.close()
    try:
        if not recv.poll(600): raise TimeoutError(f"{label}:{item[0]}")
        r=recv.recv()
    finally:
        recv.close();p.join(5)
        if p.is_alive(): p.terminate();p.join()
    if r[0]=="WORKER_ERROR" or p.exitcode!=0: raise RuntimeError((label,item[0],r,p.exitcode))
    return r

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--offset",type=int,default=0);ap.add_argument("--limit",type=int,default=18)
    ap.add_argument("--output",type=Path,required=True)
    ap.add_argument("--revision", default="untracked")
    args=ap.parse_args()
    out=dict(revision=args.revision,architecture=platform.machine(),python=platform.python_version(),
        baseline="85a3d192c9f7a998daf3fc3b8212af7def2b37eb",results=[])
    for idx,item in enumerate(list(cases())[args.offset:args.offset+args.limit]):
        # Rotate order to reduce systematic first/last timing bias.
        order=LABELS[idx%len(LABELS):]+LABELS[:idx%len(LABELS)]
        results={label:isolated(label,item) for label in order}
        ref=results["cython_v1"]
        row=dict(case=item[0],metrics={label:result[2] for label,result in results.items()},
                 exact={label:result[0]==ref[0] and result[1]==ref[1] for label,result in results.items()})
        out["results"].append(row)
        args.output.write_text(json.dumps(out,indent=2))
        assert all(row["exact"].values()), (item[0],row)
        assert not any(x["economics"]["errors"] for x in row["metrics"].values()),(item[0],row)
        print("CASE",item[0],json.dumps({l:[round(row["metrics"][l]["cpu_s"],4),
                 row["metrics"][l]["peak_rss_kib"]] for l in LABELS}),"exact",flush=True)
    summary={}
    for label in LABELS:
        ms=[r["metrics"][label] for r in out["results"]]
        summary[label]=dict(count=len(ms),cpu_total_s=sum(x["cpu_s"] for x in ms),
             wall_total_s=sum(x["wall_s"] for x in ms),cpu_median_s=statistics.median(x["cpu_s"] for x in ms),
             peak_max_kib=max(x["peak_rss_kib"] for x in ms),
             peak_average_kib=statistics.mean(x["peak_rss_kib"] for x in ms),
             increment_peak_average_kib=statistics.mean(x["increment_peak_kib"] for x in ms),
             exact=sum(r["exact"][label] for r in out["results"]))
    out["summary"]=summary;args.output.write_text(json.dumps(out,indent=2))
    print("SUMMARY_JSON",json.dumps(summary,separators=(",",":")),flush=True)
if __name__=="__main__": main()
