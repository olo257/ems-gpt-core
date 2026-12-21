"""Independent relaxed MILP bound vs pinned EMS policy. Research only."""
import argparse,csv,json,math,sys,time
from pathlib import Path
from datetime import datetime,timedelta
from itertools import product
import numpy as np
from scipy.optimize import milp,Bounds,LinearConstraint
from scipy.sparse import lil_matrix
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"ems_gpt_core"))
from planner_policy_service import solve_buy_policy
from battery_supply_policy import BatteryInventory
from planner_backend_service import select_optimizer
from planner_performance import cases as legacy_cases

def cases():
 for days,price,solar,hp,start in product((1,2),range(6),range(4),(.12,.22,.40),(15,40,85)):
  rows=[]; floors=[]
  for i in range(days*96):
   h=i%96/4; b=h<6 or 11<=h<14 or h>=22; s=7<=h<8 or 18<=h<21
   r=.18
   if s:r=[.45,1.2,2.4,.8,1.8,3.0][price]
   elif 11<=h<14:r=[-.15,-.65,.05,.18,-.35,.4][price]
   elif h<6:r=[.18,.05,.3,-.1,.4,.1][price]
   t=datetime(2026,1,1)+timedelta(minutes=15*i)
   rows.append(dict(slot_start=t,slot_end=t+timedelta(minutes=15),market_window='SELL' if s else 'BUY' if b else 'NEUTRAL',buy_window=b,sale_window=s,price_buy_pln_kwh=r+.59,price_sell_pln_kwh=r,forecast_load_kwh=.15,forecast_heat_pump_load_kwh=hp+(.25 if 6<=h<7 else 0),forecast_pv_total_kwh=[0,.35,.8,1.2][solar] if 10<=h<15 else 0))
   floors.append(40 if i%96==95 else 15)
  yield f'{days}d-p{price}-pv{solar}-hp{hp}-s{start}',rows,start,floors,[100.]*len(rows)
 for name,rows,start in legacy_cases():
  floors=[40 if i%96==95 else 15 for i in range(len(rows))]
  yield 'legacy-'+name,rows,start,floors,floors
 for price,solar,start in product(range(6),range(2),(15,40,85)):
  name,rows,_,floors,sale=next(c for c in cases_winter() if c[0]==f'1d-p{price}-pv{solar}-hp0.4-s{start}')
  rows=[dict(r) for r in rows]
  # High peak load stresses discharge power and site limit.
  rows[32]['forecast_load_kwh']=2.0
  yield 'edge-'+name,rows,start,floors,sale

def cases_winter():
 from itertools import islice
 return islice(cases(),432)

def reference(rows,start,floors,sale_floor,terminal,permission_rows=None,feed=None,relaxed=False):
 n=len(rows); k=11; c=np.zeros(n*k); lo=np.zeros(n*k); hi=np.zeros(n*k); integ=np.zeros(n*k); cons=[]
 def add(d,a,b):cons.append((d,a,b))
 for i,r in enumerate(rows):
  j=i*k;g,p,h,d,e,x,u,z,q,y,w=range(j,j+k)
  load=r['forecast_load_kwh']+r['forecast_heat_pump_load_kwh'];pv=r['forecast_pv_total_kwh'];buy=r['price_buy_pln_kwh'];sell=r['price_sell_pln_kwh']
  deficit=max(0,load-pv);surplus=max(0,pv-load)
  perm=(permission_rows or rows)[i]
  b=perm['buy_window'] and not r['sale_window']
  s=r['sale_window'] and sell>0 and i+1<n and sell>=min(a['price_buy_pln_kwh'] for a in rows[i+1:])/.81+.11-1e-10
  if relaxed: b=not r['sale_window'];s=r['sale_window'] and sell>0
  gf=feed is None or i in feed
  hi[j:j+k]=[1.25 if b else 0,min(1.25,surplus),deficit,min(1.25,deficit),1.25 if s else 0,surplus if sell>0 else 0,surplus,1,1000,1,1]
  lo[q]=max(150,math.ceil(floors[i]*10-1e-8));integ[z]=integ[q]=integ[y]=integ[w]=1
  if i==n-1:lo[q]=hi[q]=round(terminal*10)
  c[j:j+k]=[buy,0,buy,.08,.11-sell,-sell,0,0,0,0,0]
  add({h:1,d:1},deficit,deficit);add({p:1,x:1,u:1},surplus,surplus)
  add({g:1,p:1,z:-1.25},-np.inf,0);add({d:1,e:1,z:1.25},-np.inf,1.25);add({g:1,h:1},-np.inf,3)
  add({e:1,y:-1.25},-np.inf,0);add({q:1,y:-1000},math.ceil(sale_floor[i]*10-1e-8)-1000,np.inf)
  add({g:1,w:-1.25},-np.inf,0)
  if not relaxed:add({g:1,w:-.020000001},0,np.inf)
  if not gf and not relaxed:
   residual=max(0,deficit-math.floor(1.25/.9/.015+1e-9)*.015*.9)+.0135
   add({h:1,w:-deficit},-np.inf,residual)
  if feed is not None and i in feed and not relaxed:add({d:1,e:1},0,0)
  if not relaxed and sell>0:
   # PV priority: exported PV implies full reachable PV charge or full SOC.
   # Omitted here; this is a relaxation, never a certified executable optimum.
   pass
  bal={q:.015,g:-.9,p:-.9,d:1/.9,e:1/.9}
  if i:bal[q-k]=-.015
  add(bal,0 if i else start*.15,0 if i else start*.15)
 A=lil_matrix((len(cons),n*k));lower=[];upper=[]
 for i,(dd,a,b) in enumerate(cons):
  for j,v in dd.items():A[i,j]=v
  lower.append(a);upper.append(b)
 res=milp(c,integrality=integ,bounds=Bounds(lo,hi),constraints=LinearConstraint(A.tocsr(),lower,upper),options={'time_limit':30,'mip_rel_gap':.0001})
 out=dict(status=int(res.status),bound=float(res.mip_dual_bound) if getattr(res,'mip_dual_bound',None) is not None else None,objective=float(res.fun) if res.fun is not None else None,gap=float(res.mip_gap) if getattr(res,'mip_gap',None) is not None else None)
 if res.x is not None:
  v=res.x.reshape(-1,k);buy=sum((a[0]+a[2])*r['price_buy_pln_kwh'] for a,r in zip(v,rows));pv=sum(a[5]*r['price_sell_pln_kwh'] for a,r in zip(v,rows));bat=sum(a[4]*r['price_sell_pln_kwh'] for a,r in zip(v,rows))
  out.update(purchase=buy,revenue_pv=pv,revenue_bat=bat,net=buy-pv-bat,end_soc=float(v[-1,8]/10))
 return out

def run(item,solver):
 name,rows,start,floors,sale=item
 opts=dict(initial_soc_pct=start,terminal_soc_pct=40,capacity_kwh=15,reserve_pct=15,eta_c=.9,eta_d=.9,degradation=.08,min_margin=.03,max_power_kw=5,slot_minutes=15,required_soc_pcts=floors,sale_floor_pcts=sale,initial_inventory=BatteryInventory(grid_kwh=15*start/100*.75,grid_cost_pln=15*start/100*.75*1.6,pv_kwh=15*start/100*.25,pv_cost_pln=15*start/100*.25*.1))
 rec=dict(case=name,days=len(rows)/96)
 t=time.perf_counter()
 try:
  result=solve_buy_policy(rows,**opts,optimizer=solver)
  fs=result['optimization']['flows'];gf=set(result['economic_grid_feed']);end=fs[-1]['soc_end_pct'];errors=[];prev=start;purchase=pv=bat=wear=0.
  for i,(r,f) in enumerate(zip(rows,fs,strict=True)):
   g,p,h,d,e,x,u=[float(f[k]) for k in ('grid_charge_kwh','pv_to_bat_kwh','grid_load_kwh','battery_to_load_kwh','battery_sell_kwh','pv_export_kwh','pv_curtail_kwh')]
   soc=f['soc_end_pct'];load=r['forecast_load_kwh']+r['forecast_heat_pump_load_kwh'];solar=r['forecast_pv_total_kwh']
   purchase+=(g+h)*r['price_buy_pln_kwh'];pv+=x*r['price_sell_pln_kwh'];bat+=e*r['price_sell_pln_kwh'];wear+=.08*d+.11*e
   checks={'load':abs(h+d-max(0,load-solar)),'pv':abs(p+x+u-max(0,solar-load)),'soc':abs((soc-prev)*.15-.9*(g+p)+(d+e)/.9),'reserve':max(0,floors[i]-soc),'maxsoc':max(0,soc-100),'charge':max(0,g+p-1.25),'discharge':max(0,d+e-1.25),'site':max(0,g+h-3),'simultaneous':min(g+p,d+e),'buy':g if not result['rows'][i]['buy_window'] or r['sale_window'] else 0,'sell':e if not r['sale_window'] or r['price_sell_pln_kwh']<=0 else 0,'sale_floor':max(0,sale[i]-soc) if e>1e-7 else 0,'gf':d+e if i in gf else 0,'negative_pv':x if r['price_sell_pln_kwh']<=0 else 0}
   errors.extend(f'{i}:{k}' for k,v in checks.items() if v>1e-5);prev=soc
  obj=purchase-pv-bat+wear
  if abs(obj-result['optimization']['objective_pln'])>1e-5:errors.append('objective')
  rec.update(ems_objective=obj,ems_net=purchase-pv-bat,ems_purchase=purchase,ems_pv=pv,ems_bat=bat,end_soc=end,errors=errors,grid_feed_slots=len(gf),ems_seconds=time.perf_counter()-t)
  # Fixed permissions and terminal SOC; still a relaxation of full policy.
  a=reference(rows,start,floors,sale,end,result['rows'],gf)
  # Larger feasible set, also admits neutral charge and optional direct grid.
  b=reference(rows,start,floors,sale,end,relaxed=True)
  rec.update(conditional=a,relaxed=b)
  if a['bound'] is not None:rec['conditional_gap_upper_pln']=obj-a['bound']
  if b['bound'] is not None:rec['relaxed_gap_upper_pln']=obj-b['bound']
 except Exception as exc:rec.update(error=type(exc).__name__+': '+str(exc),ems_seconds=time.perf_counter()-t)
 return rec

def main():
 ap=argparse.ArgumentParser();ap.add_argument('--offset',type=int,default=0);ap.add_argument('--limit',type=int,default=576);ap.add_argument('--stride',type=int,default=1);ap.add_argument('--backend',default='python');ap.add_argument('--output',required=True);a=ap.parse_args()
 backend=select_optimizer(a.backend)
 assert backend.name==a.backend,(backend.name,backend.reason)
 selected=list(cases())[a.offset:a.offset+a.limit*a.stride:a.stride]
 path=Path(a.output);path.parent.mkdir(parents=True,exist_ok=True)
 out=[]
 for item in selected:
  rec=run(item,backend.solver);out.append(rec);print(json.dumps(rec),flush=True)
  tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(out,indent=2));tmp.replace(path)
  flat=[{k:v for k,v in r.items() if not isinstance(v,(dict,list))} for r in out]
  with path.with_suffix('.csv').open('w') as f:
   writer=csv.DictWriter(f,fieldnames=sorted(set().union(*(r.keys() for r in flat))));writer.writeheader();writer.writerows(flat)
if __name__=='__main__':main()
