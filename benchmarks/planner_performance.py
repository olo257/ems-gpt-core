"""Compare current optimizer against a Git baseline on identical inputs.

Run from repository root:
  python benchmarks/planner_performance.py --baseline-ref 4da6ec7247e103e9df4a46c4ee7b3f2e251db2e3 --output /tmp/perf.json
Optional --real-data accepts an EMS closed-slot capture; no private data is bundled.
CPU time is measured per solve, not end-to-end scheduler or database latency.
"""
import argparse
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta
from itertools import product
import json
from pathlib import Path
import statistics
import subprocess
import sys
import time
import types

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'ems_gpt_core'))
from planner_policy_service import solve_buy_policy
from battery_supply_policy import BatteryInventory
from planner_dispatch_service import optimize_energy_horizon

def cases():
    for days, season, peak, solar, start in product((1,2), ('winter','transition','summer'), (.45,1.2,2.4), (0.,.35,1.2), (40,85)):
        rows=[]
        for i in range(days*96):
            h=(i%96)/4
            sell=7<=h<8 or 18<=h<21
            buy=h<6 or 11<=h<14 or h>=22
            rce=peak if sell else (-.15 if 11<=h<14 else .18)
            hp=.22 if season=='winter' else (.18 if season=='transition' and 7<=h<18 else (.12 if season=='summer' and 11<=h<17 else 0.))
            if 6<=h<7: hp+=.25
            t=datetime(2026,1,1)+timedelta(minutes=15*i)
            rows.append(dict(slot_start=t,slot_end=t+timedelta(minutes=15),market_window='SELL' if sell else 'BUY' if buy else 'NEUTRAL',buy_window=buy,sale_window=sell,price_buy_pln_kwh=rce+.59,price_sell_pln_kwh=rce,forecast_load_kwh=.15,forecast_heat_pump_load_kwh=hp,forecast_pv_total_kwh=solar if 10<=h<15 else 0.))
        yield f'{days}d-{season}-{peak}-{solar}-{start}', rows, start

def audit(rows, result, required):
    flows=result['optimization']['flows']; final_rows=result['rows']; gf=result['economic_grid_feed']; errors=[]
    purchase=revenue_bat=revenue_pv=0.
    for i,(r,f) in enumerate(zip(rows,flows,strict=True)):
        g=float(f['grid_charge_kwh']); load=float(f['grid_load_kwh']); b=float(f['battery_sell_kwh']); p=float(f['pv_export_kwh']); soc=float(f['soc_end_pct'])
        purchase+=(g+load)*r['price_buy_pln_kwh']; revenue_bat+=b*r['price_sell_pln_kwh']; revenue_pv+=p*r['price_sell_pln_kwh']
        if soc<required[i]-1e-6 or soc>100+1e-6: errors.append([i,'SOC'])
        if g>1e-6 and (not final_rows[i]['buy_window'] or r['sale_window']): errors.append([i,'BUY permission'])
        if b>1e-6 and (not r['sale_window'] or r['price_sell_pln_kwh']<=0 or i in gf): errors.append([i,'SELL permission'])
        if i in gf and float(f.get('battery_discharge_internal_kwh',0))>1e-6: errors.append([i,'GRID_FEED discharge'])
        if g+load>3+1e-6: errors.append([i,'site import'])
        if float(f.get('battery_discharge_internal_kwh',0))*.9>1.25+1e-6: errors.append([i,'discharge power'])
        if g+float(f.get('pv_to_bat_kwh',0))>1.25+1e-6: errors.append([i,'charge power'])
        if float(f.get('battery_to_load_kwh',0))+load+min(r['forecast_pv_total_kwh'],r['forecast_load_kwh']+r['forecast_heat_pump_load_kwh']) < r['forecast_load_kwh']+r['forecast_heat_pump_load_kwh']-1e-5: errors.append([i,'unserved load'])
    return dict(objective=result['optimization']['objective_pln'],purchase=purchase,revenue_bat=revenue_bat,revenue_pv=revenue_pv,net=purchase-revenue_bat-revenue_pv,end_soc=flows[-1]['soc_end_pct'],min_soc=min(f['soc_end_pct'] for f in flows),grid_feed_slots=len(gf),sell_slots=sum(f['battery_sell_kwh']>1e-6 for f in flows),errors=errors)


def run_case(item):
    baseline, n, rows, start, required, floor, terminal, reserve = item
    module = types.ModuleType("baseline_dispatch")
    exec(compile(baseline, "baseline_dispatch.py", "exec"), module.__dict__)
    options = dict(initial_soc_pct=start, terminal_soc_pct=terminal,
        capacity_kwh=15, reserve_pct=reserve, eta_c=.9, eta_d=.9,
        degradation=.08, min_margin=.03, max_power_kw=5, slot_minutes=15,
        required_soc_pcts=required, sale_floor_pcts=floor,
        initial_inventory=BatteryInventory(grid_kwh=15*start/100*.75,
            grid_cost_pln=15*start/100*.75*1.6,
            pv_kwh=15*start/100*.25,pv_cost_pln=15*start/100*.25*.1))
    results = {}
    solvers = [('baseline', module.optimize_energy_horizon),
               ('candidate', optimize_energy_horizon)]
    if start >= 75:
        solvers.reverse()
    for label, fn in solvers:
        stages = []
        t = time.process_time()
        try:
            result = solve_buy_policy(rows, **options, optimizer=fn, checkpoint=stages.append)
        except Exception as exc:
            result = (type(exc).__name__, str(exc))
        results[label] = result, time.process_time()-t, stages
    old, ot, os = results['baseline']
    new, nt, ns = results['candidate']
    return dict(case=n, old_seconds=ot, new_seconds=nt, exact=old==new,
        stages_equal=os==ns, old_metrics=audit(rows,old,required) if isinstance(old,dict) else old,
        new_metrics=audit(rows,new,required) if isinstance(new,dict) else new)

def real_cases(path):
    records = [r for r in json.loads(Path(path).read_text())['records']
               if r.get('execution_status') == 'CLOSED'
               and r.get('actual_load_kwh') is not None
               and r.get('actual_pv_total_kwh') is not None]
    if not records:
        raise ValueError('No complete observed rows')
    rows = []
    for r in records:
        t = datetime.fromisoformat(r['slot_start'])
        if rows and t != rows[-1]['slot_end']:
            raise ValueError('Noncontinuous observed rows')
        rows.append(dict(slot_start=t,slot_end=datetime.fromisoformat(r['slot_end']),
            market_window=r['market_window'],buy_window=bool(r['buy_window']),
            sale_window=bool(r['sale_window']),price_buy_pln_kwh=r['price_buy_pln_kwh'],
            price_sell_pln_kwh=r['price_sell_pln_kwh'],
            forecast_load_kwh=r['actual_load_kwh'],forecast_heat_pump_load_kwh=0.,
            forecast_pv_total_kwh=r['actual_pv_total_kwh']))
    start=float(records[0]['soc_start_pct'])
    reserve=max(float(r['soc_reserve_pct']) for r in records)
    required=[float(r['soc_required_pct']) for r in records]
    floor=[float(r['soc_sale_floor_pct']) for r in records]
    terminal=required[-1]
    yield ('real_closed_slots',rows,start,required,floor,terminal,reserve)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--baseline-ref',required=True)
    parser.add_argument('--output',required=True)
    parser.add_argument('--workers',type=int,default=1)
    parser.add_argument('--limit',type=int)
    parser.add_argument('--offset',type=int,default=0)
    parser.add_argument('--real-data')
    args=parser.parse_args()
    baseline=subprocess.check_output(['git','-C',str(ROOT),'show',
        args.baseline_ref+':ems_gpt_core/planner_dispatch_service.py'],text=True)
    items=[]
    end=None if args.limit is None else args.offset+args.limit
    for n, rows, start in list(cases())[args.offset:end]:
        required=[15.]*len(rows)
        for i in range(95,len(rows),96): required[i]=40.
        items.append((baseline,n,rows,start,required,required,40.,15.))
    if args.real_data:
        items.extend((baseline,*item) for item in real_cases(args.real_data))
    results=[]
    with ProcessPoolExecutor(max_workers=args.workers) as pool, open(args.output,'w') as f:
        for record in pool.map(run_case,items):
            results.append(record)
            print(json.dumps(record),flush=True)
            f.seek(0)
            json.dump(dict(baseline_ref=args.baseline_ref,records=results),f,indent=2)
            f.truncate()
            f.flush()
    if any(not r['exact'] or not r['stages_equal'] or not isinstance(r['new_metrics'],dict)
           or r['new_metrics']['errors'] for r in results):
        raise SystemExit('Mismatch, failure or safety violation')

if __name__ == '__main__':
    main()
