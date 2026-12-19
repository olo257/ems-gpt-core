"""Seeded edge-case comparison of direct solver incl. exceptions and evidence."""
from pathlib import Path
import random
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"ems_gpt_core"))
from planner_dispatch_service import optimize_energy_horizon as python_solver
from planner_dispatch_cython import optimize_energy_horizon as compiled_solver

def compare(func, rows, options):
    try:
        return func(rows,**options)
    except Exception as exc:
        return (type(exc).__name__,str(exc),getattr(exc,"planner_evidence",None))

def main():
    r=random.Random(231219)
    success=reject=0
    for i in range(400):
        n=r.randrange(1,10); step=r.choice([.1,.25,1,2]); reserve=r.choice([10,15,20])
        start=r.choice([5,12,20,50,90,100]); eta_c=r.choice([.9,.95,1]); eta_d=r.choice([.9,.95,1])
        quantum=15*step/100
        rows=[]
        for j in range(n):
            mode=r.choice(["BUY","NEUTRAL","SELL"])
            pv=r.choice([0,.1,.3,1,quantum/eta_c,quantum/eta_c+1e-10])
            load=r.choice([0,.1,.3,1.3,quantum*eta_d,quantum*eta_d+1e-10])
            rows.append(dict(buy_window=mode=="BUY",sale_window=mode=="SELL",forecast_pv_total_kwh=pv,
                forecast_load_kwh=load,forecast_heat_pump_load_kwh=r.choice([0,.2]),
                price_buy_pln_kwh=r.choice([-.1,0,.7,1.2]),price_sell_pln_kwh=r.choice([-.1,0,.7,1.2]),
                economic_grid_feed=r.choice([False,False,True])))
        options=dict(initial_soc_pct=start,capacity_kwh=15,reserve_pct=reserve,eta_c=eta_c,eta_d=eta_d,
            degradation=.08,min_margin=.03,max_power_kw=5,slot_minutes=15,
            sale_floor_pct=[r.choice([reserve,40,90]) for _ in rows],
            terminal_soc_pct=r.choice([reserve,40,70]),soc_step_pct=step,
            minimum_soc_targets=r.choice([None,[r.choice([reserve,60,100]) for _ in rows]]),
            hard_target_indices=r.choice([None,set(range(0,n,2))]),target_due_indices=r.choice([None,set(range(1,n,2))]),
            required_soc_pcts=r.choice([None,[r.choice([reserve,30,50]) for _ in rows]]),
            battery_sales_enabled=r.choice([True,False]),allow_terminal_shortfall=r.choice([True,False]),
            max_grid_import_kw=r.choice([2,5,12]),grid_charge_caps=r.choice([None,[r.choice([reserve,75,100]) for _ in rows]]),
            minimum_grid_charge_kwh=r.choice([0,.02]),allow_buy_target_shortfall=r.choice([True,False]),
            economic_target_selection=r.choice([True,False]),forbid_reserve_grid_load=r.choice([True,False]),
            preserve_buy_alternatives=r.choice([True,False]),full_volume_soc_caps=r.choice([None,[r.choice([reserve,75,100]) for _ in rows]]))
        a=compare(python_solver,rows,options)
        b=compare(compiled_solver,rows,options)
        assert a==b, (i,options,rows,a,b)
        if isinstance(a,dict): success+=1
        else: reject+=1
    print(f"400 comparisons exact: {success} feasible, {reject} identical rejections")

if __name__=="__main__":
    main()
