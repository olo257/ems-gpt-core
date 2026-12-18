import json, sys, time, statistics, subprocess
from datetime import datetime, timedelta
from itertools import product
from pathlib import Path
sys.path.insert(0,str(Path(sys.argv[1])/"ems_gpt_core"))
from planner_policy_service import solve_buy_policy
from battery_supply_policy import BatteryInventory
records=[]
for days,season,peak,solar,start in product((1,2),("winter","transition","summer"),(.45,1.2,2.4),(0.,.35,1.2),(40,85)):
    name=f"{days}d-{season}-{peak}-{solar}-{start}"
    rows=[]
    for i in range(days*96):
        h=(i%96)/4
        sell=7<=h<8 or 18<=h<21
        buy=h<6 or 11<=h<14 or h>=22
        rce=peak if sell else (-.15 if 11<=h<14 else .18)
        hp=.22 if season=="winter" else (.18 if season=="transition" and 7<=h<18 else (.12 if season=="summer" and 11<=h<17 else 0.))
        if 6<=h<7: hp+=.25
        t=datetime(2026,1,1)+timedelta(minutes=15*i)
        rows.append(dict(slot_start=t,slot_end=t+timedelta(minutes=15),market_window="SELL" if sell else "BUY" if buy else "NEUTRAL",buy_window=buy,sale_window=sell,price_buy_pln_kwh=rce+.59,price_sell_pln_kwh=rce,forecast_load_kwh=.15,forecast_heat_pump_load_kwh=hp,forecast_pv_total_kwh=solar if 10<=h<15 else 0.))
    required=[15.]*len(rows)
    for i in range(95,len(rows),96): required[i]=40.
    try:
        times=[]
        for _ in range(3):
            stages=[]
            t=time.perf_counter()
            result=solve_buy_policy(rows,initial_soc_pct=start,terminal_soc_pct=40,capacity_kwh=15,reserve_pct=15,eta_c=.9,eta_d=.9,degradation=.08,min_margin=.03,max_power_kw=5,slot_minutes=15,required_soc_pcts=required,sale_floor_pcts=required,initial_inventory=BatteryInventory(grid_kwh=15*start/100*.75,grid_cost_pln=15*start/100*.75*1.6,pv_kwh=15*start/100*.25,pv_cost_pln=15*start/100*.25*.1),checkpoint=stages.append)
            times.append(time.perf_counter()-t)
        flows=result["optimization"]["flows"]
        gf=result["economic_grid_feed"]
        purchase=rev_bat=rev_pv=0.
        errors=[]
        for i,(r,f) in enumerate(zip(rows,flows,strict=True)):
            g=f["grid_charge_kwh"]; load=f["grid_load_kwh"]; b=f["battery_sell_kwh"]; p=f["pv_export_kwh"]; soc=f["soc_end_pct"]
            purchase+=(g+load)*r["price_buy_pln_kwh"]
            rev_bat+=b*r["price_sell_pln_kwh"]; rev_pv+=p*r["price_sell_pln_kwh"]
            if not required[i]-1e-6<=soc<=100+1e-6: errors.append([i,"SOC"])
            if g>1e-6 and (not result["rows"][i]["buy_window"] or r["sale_window"]): errors.append([i,"BUY"])
            if b>1e-6 and (not r["sale_window"] or r["price_sell_pln_kwh"]<=0 or i in gf): errors.append([i,"SELL"])
            if i in gf and f.get("battery_discharge_internal_kwh",0)>1e-6: errors.append([i,"GRID_FEED"])
            if g+load>3+1e-6 or g+f.get("pv_to_bat_kwh",0)>1.25+1e-6 or f.get("battery_discharge_internal_kwh",0)*.9>1.25+1e-6: errors.append([i,"POWER"])
            demand=r["forecast_load_kwh"]+r["forecast_heat_pump_load_kwh"]
            if f.get("battery_to_load_kwh",0)+load+min(demand,r["forecast_pv_total_kwh"])<demand-1e-5: errors.append([i,"LOAD"])
        rec=dict(case=name,objective=result["optimization"]["objective_pln"],purchase=purchase,revenue_bat=rev_bat,revenue_pv=rev_pv,net=purchase-rev_bat-rev_pv,end_soc=flows[-1]["soc_end_pct"],min_soc=min(f["soc_end_pct"] for f in flows),grid_feed_slots=len(gf),sell_slots=sum(f["battery_sell_kwh"]>1e-6 for f in flows),seconds_median=statistics.median(times),seconds_max=max(times),subset_attempts=stages.count("ECONOMIC_GRID_FEED_SUBSET"),errors=errors)
    except Exception as e:
        rec=dict(case=name,error=repr(e))
    records.append(rec)
    print(json.dumps(rec),flush=True)
Path(sys.argv[2]).write_text(json.dumps(dict(commit=subprocess.check_output(["git","-C",sys.argv[1],"rev-parse","HEAD"],text=True).strip(),records=records),indent=2))
assert len(records)==108
assert all(not r.get("error") and not r.get("errors") for r in records), "Benchmark contains errors"
