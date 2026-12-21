"""Research follow-up: compare exact recorded stages and bounded joint candidates."""
import argparse, copy, csv, hashlib, json, time, sys
from pathlib import Path
from datetime import datetime
from economic_optimality import cases
from economic_constraints import stage_model, audit_stage
from planner_policy_service import solve_buy_policy, horizon_charge_caps
from battery_supply_policy import BatteryInventory
from planner_backend_service import select_optimizer
from planner_performance import real_cases

def options(start,floors,sale):
    inv=BatteryInventory(grid_kwh=15*start/100*.75,grid_cost_pln=15*start/100*.75*1.6,
                         pv_kwh=15*start/100*.25,pv_cost_pln=15*start/100*.25*.1)
    return dict(initial_soc_pct=start,terminal_soc_pct=40,capacity_kwh=15,reserve_pct=15,
                eta_c=.9,eta_d=.9,degradation=.08,min_margin=.03,max_power_kw=5,
                slot_minutes=15,required_soc_pcts=floors,sale_floor_pcts=sale,initial_inventory=inv)

def run(item,solver,time_limit,joint=False,history=False):
    name,rows,start,floors,sale=item
    opts=options(start,floors,sale)
    if history:
        opts['terminal_soc_pct']=floors[-1]
        opts['initial_inventory']=BatteryInventory(unknown_kwh=15*start/100)

    stages=[]
    def record(rows,**kw):
        result=solver(rows,**kw)
        stages.append((copy.deepcopy(rows),dict(kw),result))
        return result
    t=time.perf_counter()
    out={'case':name,'historical_perfect_foresight':history}
    try:
        result=solve_buy_policy(rows,**opts,optimizer=record)
        final=result['optimization']
        stage_rows,params,_=next(s for s in reversed(stages) if s[2] is final or s[2]['flows']==final['flows'])
        inv=vars(opts['initial_inventory'])
        out['dispatch_sha256']=hashlib.sha256(json.dumps(final['flows'],sort_keys=True,separators=(',',':')).encode()).hexdigest()
        out['ems_objective']=final['objective_pln']
        out['end_soc']=end=final['flows'][-1]['soc_end_pct']
        out['ems_audit']=audit_stage(stage_rows,final['flows'],params,inv)
        if abs(out['ems_audit']['objective_pln']-final['objective_pln'])>1e-5:
            out['ems_audit']['errors'].append('objective')
        model=stage_model(stage_rows,params,end,time_limit)
        if 'flows' in model:
            out['milp_audit']=audit_stage(stage_rows,model.pop('flows'),params,inv)
        out['milp']=model
        if model['bound'] is not None:out['conditional_upper_gap_pln']=final['objective_pln']-model['bound']
        if model['status']==0 and model['objective'] is not None:
            out['conditional_equal']=abs(final['objective_pln']-model['objective'])<1e-5
        # Bounded experiment: jointly vary neutral BUY and GRID_FEED in a no-sale
        # stage. Do not publish schedules; independently validate resulting valuation.
        if joint and not any(f['battery_sell_kwh']>1e-6 for f in final['flows']):
            # Candidate feed groups from baseline inventory evidence, then allow
            # neutral BUY simultaneously; recorded candidate replay must pass audit.
            from battery_supply_policy import economical_grid_slots
            opportunities=economical_grid_slots(rows,final['flows'],opts['initial_inventory'],
                eta_c=.9,eta_d=.9,capacity_kwh=15,max_grid_kwh=3)
            groups=[set(opportunities),set(result['economic_grid_feed'])]
            trials=[]
            for group in {frozenset(g) for g in groups}:
                candidate=[dict(r,economic_grid_feed=i in group,
                    buy_window=not r['sale_window']) for i,r in enumerate(rows)]
                p=dict(params,minimum_soc_targets=None,battery_sales_enabled=False,
                    full_volume_soc_caps=horizon_charge_caps(candidate,floors,opts['terminal_soc_pct'],15,15,.9,.9,5,15,100,.1))
                try:
                    v=solver(candidate,**p)
                    f=v['flows']
                    # Remove unused promoted permissions and validate executable replay.
                    for i,r in enumerate(candidate):
                        r['buy_window']=(rows[i]['buy_window'] or f[i]['grid_charge_kwh']>1e-8) and not r['sale_window']
                    p['minimum_soc_targets']=[max(15,f0['soc_end_pct']) for f0 in f]
                    v=solver(candidate,**p)
                    audit=audit_stage(candidate,v['flows'],p,inv)
                    same_or_higher=v['flows'][-1]['soc_end_pct']>=end-1e-8
                    if abs(audit['objective_pln']-v['objective_pln'])>1e-5:audit['errors'].append('objective')
                    saving=final['objective_pln']-v['objective_pln']
                    trials.append(dict(feed_slots=len(group),cost=v['objective_pln'],saving=saving,
                        end_soc=v['flows'][-1]['soc_end_pct'],valid=not audit['errors'] and same_or_higher,
                        errors=audit['errors']))
                except RuntimeError as exc:trials.append(dict(feed_slots=len(group),error=str(exc)))
            out['joint_trials']=trials
    except Exception as exc:
        out['error']=type(exc).__name__+': '+str(exc)
    out['seconds']=time.perf_counter()-t
    return out

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--offset',type=int,default=0);ap.add_argument('--limit',type=int,default=576)
    ap.add_argument('--stride',type=int,default=1);ap.add_argument('--backend',default='python')
    ap.add_argument('--time-limit',type=float,default=30);ap.add_argument('--joint',action='store_true')
    ap.add_argument('--output',required=True);ap.add_argument('--real-data')
    a=ap.parse_args();backend=select_optimizer(a.backend)
    if backend.name!=a.backend:raise SystemExit(backend.reason)
    path=Path(a.output);path.parent.mkdir(parents=True,exist_ok=True)
    out=[]
    selected=[(item,False) for item in list(cases())[a.offset:a.offset+a.limit*a.stride:a.stride]]
    if a.real_data:
        for name,rows,start,required,floor,terminal,reserve in real_cases(a.real_data):
            if reserve!=15 or start<15: raise ValueError('Historical fixture requires reserve 15% and initial SOC >=15%')
            selected.append(((name,rows,start,required,floor),True))
    for item,history in selected:
        rec=run(item,backend.solver,a.time_limit,a.joint,history);out.append(rec)
        print(json.dumps({k:v for k,v in rec.items() if k not in ('ems_audit','milp_audit')}),flush=True)
        tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(out,indent=2));tmp.replace(path)
        flat=[{k:v for k,v in r.items() if not isinstance(v,(dict,list))} for r in out]
        with path.with_suffix('.csv').open('w') as f:
            writer=csv.DictWriter(f,fieldnames=sorted(set().union(*(r.keys() for r in flat))))
            writer.writeheader();writer.writerows(flat)
if __name__=='__main__':main()
