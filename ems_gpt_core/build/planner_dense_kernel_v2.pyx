# cython: language_level=3, boundscheck=True, wraparound=False, initializedcheck=True, cdivision=True
"""Independent Cython implementation using typed buffers, no Python objects in transitions."""
from libc.stdint cimport uint16_t, int16_t
cdef extern from "planner_dense_params_v2.h":
    ctypedef struct Slot:
        double capacity, step, unit_kwh, eta_c, eta_d, degradation, margin
        double buy_price, sell_price, surplus, deficit, floor_pct, required_pct
        double max_grid, minimum_buy, minimum_charge, physical_residual
        int first, last, max_up, max_down, required, requested, grid_cap
        int pv_only_up, pv_upper, discharge_upper, full_up, volume_cap
        int grid_allowed, sell_allowed, economic_feed, full_volume, required_present
        int preserve_minimum_buy, limited_grid, forbid_reserve, hard_due, pv_first

cdef int _step(Slot p, const double[::1] cost, const uint16_t[::1] order, int count,
               double[::1] next_cost, uint16_t[::1] next_order, int16_t[::1] pred) except -1 nogil:
    cdef int n=0, j, cur, lower, upper, pv_bound, full_next, pv_target
    cdef int ordinary_upper, ordinary_count, off, nx, discharged
    cdef bint include_full, unavoidable, charging
    cdef double accumulated, current_energy, delta, pv_to_bat, grid_charge, battery_to_load
    cdef double battery_sell, grid_load, pv_export, charge_input, delivered, tol, slot_cost, total
    for j in range(count):
        cur=order[j]
        accumulated=cost[cur]
        current_energy=cur*p.unit_kwh
        lower=max(min(cur,p.first),cur-p.max_down)
        upper=min(p.last,cur+p.max_up)
        if p.required_present:
            lower=max(lower,p.required)
        if p.economic_feed:
            lower=max(lower,cur)
        if not p.sell_allowed:
            lower=max(lower,cur-p.discharge_upper)
        pv_bound=cur+p.pv_upper
        if not p.grid_allowed:
            upper=min(upper,pv_bound)
        full_next=min(p.last,cur+p.full_up,max(cur,p.volume_cap))
        pv_target=min(p.last,cur+p.pv_only_up)
        ordinary_upper=upper
        include_full=False
        if p.grid_allowed and p.full_volume:
            ordinary_upper=min(upper,pv_bound)
            include_full=ordinary_upper<full_next<=upper and full_next>=lower
        ordinary_count=max(0,ordinary_upper-lower+1)
        for off in range(ordinary_count+include_full):
            nx=lower+off if off<ordinary_count else full_next
            delta=(nx-cur)*p.unit_kwh
            if p.economic_feed and delta<0:
                continue
            pv_to_bat=grid_charge=battery_to_load=battery_sell=0.0
            if delta>=0.0:
                charge_input=delta/p.eta_c
                pv_to_bat=min(p.surplus,charge_input)
                grid_charge=max(0.0,charge_input-pv_to_bat)
                if grid_charge>1e-9 and not p.grid_allowed:
                    continue
                if p.preserve_minimum_buy and 1e-9<grid_charge<=p.minimum_charge:
                    continue
                if p.limited_grid and grid_charge>1e-9 and nx>max(cur,p.grid_cap):
                    continue
                if grid_charge>1e-9 and p.full_volume and nx!=full_next:
                    continue
                grid_load=p.deficit
                pv_export=max(0.0,p.surplus-pv_to_bat) if p.sell_price>0 else 0.0
            else:
                delivered=(-delta)*p.eta_d
                battery_to_load=min(p.deficit,delivered)
                battery_sell=max(0.0,delivered-battery_to_load)
                if battery_sell>1e-9 and not p.sell_allowed:
                    continue
                if battery_sell>1e-9 and current_energy-battery_sell/p.eta_d<p.capacity*p.floor_pct/100-1e-9:
                    continue
                grid_load=max(0.0,p.deficit-battery_to_load)
                pv_export=p.surplus if p.sell_price>0 else 0.0
            tol=p.unit_kwh*p.eta_d+1e-9
            discharged=cur-nx
            unavoidable=grid_load>tol and ((cur>=p.first and nx==p.first and discharged>=0) or
                (cur<p.first and nx==cur) or (discharged>0 and discharged>=p.max_down))
            charging=p.grid_allowed and grid_charge>p.minimum_buy
            if grid_load>tol and not unavoidable and not charging and not p.economic_feed:
                continue
            if p.forbid_reserve and not (charging or p.economic_feed) and grid_load>p.physical_residual+p.unit_kwh*p.eta_d+1e-9:
                continue
            if grid_load+grid_charge>p.max_grid+1e-9:
                continue
            if battery_sell>1e-9 and nx*p.step<max(p.floor_pct,p.required_pct)-1e-9:
                continue
            if p.required_present and nx<p.required:
                continue
            if p.hard_due and nx<p.requested:
                continue
            if p.pv_first and pv_export>1e-9 and nx<pv_target:
                continue
            slot_cost=((grid_load+grid_charge)*p.buy_price
                -(pv_export+battery_sell)*p.sell_price
                +battery_to_load*p.degradation
                +battery_sell*(p.degradation+p.margin))
            total=accumulated+slot_cost
            if pred[nx]==-1:
                next_order[n]=<uint16_t>nx
                n+=1
            elif not total<next_cost[nx]-1e-10:
                continue
            next_cost[nx]=total
            pred[nx]=<int16_t>cur
    return n

def advance(tuple params, const double[::1] cost, const uint16_t[::1] order, int count,
            double[::1] next_cost, uint16_t[::1] next_order, int16_t[::1] pred):
    cdef Slot p
    (p.capacity,p.step,p.unit_kwh,p.eta_c,p.eta_d,p.degradation,p.margin,
     p.buy_price,p.sell_price,p.surplus,p.deficit,p.floor_pct,p.required_pct,
     p.max_grid,p.minimum_buy,p.minimum_charge,p.physical_residual,
     p.first,p.last,p.max_up,p.max_down,p.required,p.requested,p.grid_cap,
     p.pv_only_up,p.pv_upper,p.discharge_upper,p.full_up,p.volume_cap,
     p.grid_allowed,p.sell_allowed,p.economic_feed,p.full_volume,p.required_present,
     p.preserve_minimum_buy,p.limited_grid,p.forbid_reserve,p.hard_due,p.pv_first)=params
    if not (0<=count<=cost.shape[0] and 0<=p.last<cost.shape[0]<=2001 and 0<=p.first<=2001 and p.eta_c>0 and p.eta_d>0
            and order.shape[0]==cost.shape[0]==next_cost.shape[0]==next_order.shape[0]==pred.shape[0]):
        raise ValueError("invalid dense buffers")
    cdef int n
    with nogil:
        n=_step(p,cost,order,count,next_cost,next_order,pred)
    return n
