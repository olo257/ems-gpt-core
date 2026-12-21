"""Research-only independent MILP and audits of one recorded dispatch stage.

The result is a conditional optimum, not a proof of global policy optimality.
No production logic is imported here.
"""
import math
import numpy as np
from scipy.optimize import milp, Bounds, LinearConstraint
from scipy.sparse import lil_matrix

EPS=1e-8
def units(value): return math.ceil(value*10-EPS)
def floor_units(value): return math.floor(value+EPS)

def stage_model(rows, params, ending_soc, time_limit=30):
    # This investigation is explicitly scoped to the 15 kWh / 5 kW fixture.
    for key,value in dict(capacity_kwh=15,max_power_kw=5,slot_minutes=15,
                          eta_c=.9,eta_d=.9,soc_step_pct=.1,reserve_pct=15,
                          max_grid_import_kw=12,max_soc_pct=100).items():
        if abs(params[key]-value)>EPS: raise ValueError('unsupported '+key)
    if params['initial_soc_pct'] < 15: raise ValueError('unsupported recovery corridor')
    n=len(rows); k=16; m=n*k
    c=np.zeros(m); lo=np.zeros(m); hi=np.zeros(m); integ=np.zeros(m)
    constraints=[]
    def add(d,a=-np.inf,b=np.inf): constraints.append((d,a,b))
    # implication when binary equals one
    def le(d,b,flag,M=2000):
        d=dict(d); d[flag]=d.get(flag,0)+M; add(d,b=b+M)
    def ge(d,a,flag,M=2000): le({j:-v for j,v in d.items()},-a,flag,M)
    for i,r in enumerate(rows):
        j=i*k
        g,p,h,d,e,x,u,q,charging,buying,selling,cap_hit,pv_full,residual,power_hit,reserve_hit=range(j,j+k)
        prior=q-k if i else None
        start=math.floor(params['initial_soc_pct']*10+EPS) if i==0 else 0
        delta={q:1}
        if prior is not None: delta[prior]=-1
        load=max(0,r.get('forecast_load_kwh',0))+max(0,r.get('forecast_heat_pump_load_kwh',0))
        pv=max(0,r.get('forecast_pv_total_kwh',0))
        deficit=max(0,load-pv); surplus=max(0,pv-load)
        buy=float(r['price_buy_pln_kwh']); sell=float(r['price_sell_pln_kwh'])
        allowed=r['buy_window'] and not r['sale_window']
        sale=params['battery_sales_enabled'] and r['sale_window'] and sell>0
        gf=bool(r.get('economic_grid_feed'))
        hi[j:j+k]=[1.25 if allowed else 0,min(1.25,surplus),deficit,
                   0 if gf else min(1.25,deficit),1.25 if sale and not gf else 0,
                   surplus if sell>0 else 0,surplus if sell<=0 else 0,1000,1,1,1,1,1,1,1,1]
        lo[q]=max(150,units(params['required_soc_pcts'][i]))
        if i==n-1: lo[q]=hi[q]=units(ending_soc)
        integ[q:j+k]=1
        c[j:j+k]=[buy,0,buy,params['degradation'],params['degradation']+params['min_margin']-sell,-sell,0,0,0,0,0,0,0,0,0,0]
        add({h:1,d:1},deficit,deficit); add({p:1,x:1,u:1},surplus,surplus)
        add({**{a:v*.015 for a,v in delta.items()},g:-.9,p:-.9,d:1/.9,e:1/.9},start*.015,start*.015)
        add({g:1,p:1,charging:-1.25},b=0)
        add({d:1,e:1,charging:1.25},b=1.25)
        add({g:1,h:1},b=3)
        # Grid charging activation and PV-first allocation.
        add({g:1,buying:-1.25},b=0)
        add({g:1,buying:-.02000001},a=0)
        ge({p:1},surplus,buying)
        # If exporting battery energy, native demand is supplied first.
        add({e:1,selling:-1.25},b=0)
        ge({d:1},deficit,selling)
        ge({q:1},units(params['sale_floor_pct'][i]),selling)
        # Full-volume BUY: next SOC is min(previous + reachable charge, cap).
        cap=units(params['full_volume_soc_caps'][i])
        target=params.get('minimum_soc_targets')
        target_cap=units(target[i]) if target is not None else 1000
        up=floor_units(min(1.25*.9,(surplus+max(0,3-deficit))*.9)/.015)
        le({q:1},min(cap,target_cap),buying)
        le(delta,start+up,buying)
        # buying requires one of the two bounds to bind.
        add({cap_hit:1,buying:-1},b=0)
        ge({q:1},cap,cap_hit)
        expr=dict(delta); expr[buying]=expr.get(buying,0)-2000; expr[cap_hit]=expr.get(cap_hit,0)+2000
        add(expr,a=start+up-2000)
        # PV must fill reachable capacity before positive-price export.
        pv_up=floor_units(min(1.25*.9,surplus*.9)/.015)
        if sell>0 and pv_up:
            ge({q:1},1000,pv_full)
            expr=dict(delta);expr[pv_full]=2000
            add(expr,a=start+pv_up)
        # No voluntary native import outside actual BUY or verified GRID_FEED.
        if not gf:
            max_down=floor_units(1.25/.9/.015)
            tol=.015*.9+1e-9
            remainder=max(0,deficit-max_down*.015*.9)
            add({h:1,buying:-deficit},b=remainder+tol)
            add({h:1,buying:-deficit,residual:-deficit},b=tol)
            add({power_hit:1,reserve_hit:1,residual:-1},a=0)
            le(delta,start-max_down,power_hit)
            le({q:1},150,reserve_hit)
        if gf: add(delta,a=start)
    A=lil_matrix((len(constraints),m));low=[];high=[]
    for i,(dd,a,b) in enumerate(constraints):
        for j,v in dd.items(): A[i,j]=v
        low.append(a);high.append(b)
    result=milp(c,integrality=integ,bounds=Bounds(lo,hi),
        constraints=LinearConstraint(A.tocsr(),low,high),
        options={'time_limit':time_limit,'mip_rel_gap':1e-5})
    out=dict(status=int(result.status),objective=result.fun,
             bound=getattr(result,'mip_dual_bound',None),gap=getattr(result,'mip_gap',None))
    if result.x is not None:
        out['flows']=[dict(zip(('grid_charge_kwh','pv_to_bat_kwh','grid_load_kwh','battery_to_load_kwh','battery_sell_kwh','pv_export_kwh','pv_curtail_kwh','soc_end_unit'),map(float,v[:8]))) for v in result.x.reshape(-1,k)]
    return out

def audit_stage(rows, flows, params, inventory):
    """Independent arithmetic: full BUY, PV headroom, weighted GRID_FEED, FIFO.
    FIFO follows new grid lots only; initial stock is not attributed to FIFO."""
    errors=[]; buy_count=feed_count=sale_count=0; fifo_loss=load_loss=0.; objective=0.
    energy=sum(inventory[k] for k in ('grid_kwh','pv_kwh','unknown_kwh'))
    cost=inventory['grid_cost_pln']+inventory['pv_cost_pln']
    known=inventory['grid_kwh']+inventory['pv_kwh']
    lots=[]; load_lots=[]; headroom=[]; prev=math.floor(params['initial_soc_pct']*10+EPS)
    for i,(r,f) in enumerate(zip(rows,flows,strict=True)):
        g,p,h,d,e,x,u=[float(f[k]) for k in ('grid_charge_kwh','pv_to_bat_kwh','grid_load_kwh','battery_to_load_kwh','battery_sell_kwh','pv_export_kwh','pv_curtail_kwh')]
        q=round(f.get('soc_end_unit',f.get('soc_end_pct',0)*10))
        if abs(energy-prev*.015)>1e-6:
            errors.append(f'{i}:inventory_balance')
        load=r.get('forecast_load_kwh',0)+r.get('forecast_heat_pump_load_kwh',0)
        deficit=max(0,load-r['forecast_pv_total_kwh']);surplus=max(0,r['forecast_pv_total_kwh']-load)
        buy=r['price_buy_pln_kwh'];sell=r['price_sell_pln_kwh']
        objective+=(g+h)*buy-(x+e)*sell+d*params['degradation']+e*(params['degradation']+params['min_margin'])
        tol=1e-5
        checks={'load':abs(h+d-deficit),'pv':abs(p+x+u-surplus),'soc':abs((q-prev)*.015-.9*(g+p)+(d+e)/.9),
            'charge':max(0,g+p-1.25),'discharge':max(0,e+d-1.25),'site':max(0,g+h-3),'simultaneous':min(g+p,d+e),
            'reserve':max(0,units(params['required_soc_pcts'][i])-q)*.015,'buy_permission':g if not r['buy_window'] or r['sale_window'] else 0,
            'sell_permission':e if not r['sale_window'] or sell<=0 or not params['battery_sales_enabled'] else 0,
            'sale_floor':max(0,units(params['sale_floor_pct'][i])-q)*.015 if e>tol else 0,'negative_pv':x if sell<=0 else u}
        errors.extend(f'{i}:{k}' for k,v in checks.items() if v>tol)
        if min(g,p,h,d,e,x,u)<-tol or q<150 or q>1000 or abs(f.get('soc_end_unit',q)-q)>1e-5:
            errors.append(f'{i}:bounds')
        if not r.get('economic_grid_feed') and g<=.02:
            max_down=floor_units(1.25/.9/.015)
            residual=max(0,deficit-max_down*.015*.9)
            if h>residual+.015*.9+tol or (h>.015*.9+tol and q!=150 and prev-q<max_down):
                errors.append(f'{i}:voluntary_native_import')
        if e>tol and abs(d-deficit)>tol: errors.append(f'{i}:native_load_priority')
        if g>tol:
            buy_count+=1
            up=floor_units(min(1.25*.9,(surplus+max(0,3-deficit))*.9)/.015)
            cap=units(params['full_volume_soc_caps'][i])
            if q!=min(1000,prev+up,max(prev,cap)) or g<=.02 or abs(p-surplus)>tol:
                errors.append(f'{i}:full_buy')
            target=params.get('minimum_soc_targets')
            if target is not None and q>units(target[i]):errors.append(f'{i}:buy_target')
            lots.append([g*.9,buy/.9])
        if r.get('economic_grid_feed'):
            feed_count+=1
            if known<=1e-6 or energy<=1e-6 or not buy+1e-6<cost/(energy*.9) or deficit<=1e-6 or deficit>3+1e-6 or d+e>tol:
                errors.append(f'{i}:grid_feed_value')
        if sell>0 and x>tol and q<min(1000,prev+floor_units(min(1.25*.9,surplus*.9)/.015)):
            errors.append(f'{i}:pv_priority')
        if h>.05+EPS: load_lots.append([h,buy])
        def consume(queue, amount, unit_revenue=None, margin=0):
            loss=0.
            while queue and amount>EPS:
                take=min(amount,queue[0][0]);price=queue[0][1]
                if unit_revenue is not None: loss+=take*max(0,price+margin-unit_revenue)
                queue[0][0]-=take;amount-=take
                if queue[0][0]<EPS:queue.pop(0)
            return loss
        consume(lots,d/.9)
        if e>tol:
            sale_count+=1
            fifo_loss+=consume(lots,e/.9,sell*.9,(params['degradation']+params['min_margin'])*.9)
            load_loss+=consume(load_lots,e,sell,params['degradation']+params['min_margin'])
        if energy>EPS:
            fraction=max(0,1-(d+e)/(.9*energy));energy*=fraction;cost*=fraction;known*=fraction
        energy+=(g+p)*.9;known+=(g+p)*.9;cost+=g*buy+p*max(0,sell)
        if surplus>tol: headroom.append(dict(slot=i,headroom_before_kwh=(1000-prev)*.015,pv_surplus_kwh=surplus,pv_stored_kwh=p*.9,pv_export_kwh=x,pv_curtail_kwh=u))
        prev=q
    if prev<units(params['terminal_soc_pct']): errors.append('terminal_soc')
    if fifo_loss>1e-6:errors.append('fifo_loss')
    if load_loss>1e-6:errors.append('grid_load_sale_loss')
    return dict(errors=errors,objective_pln=objective,buy_slots=buy_count,grid_feed_slots=feed_count,sale_slots=sale_count,
                fifo_loss_pln=fifo_loss,grid_load_sale_loss_pln=load_loss,
                pv_headroom=headroom)
