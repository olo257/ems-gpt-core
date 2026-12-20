#include "dense_params.h"
#define MIN(a,b) ((a)<(b)?(a):(b))
#define MAX(a,b) ((a)>(b)?(a):(b))
/* No fast-math or contraction: preserve baseline float operation order. */
int ems_dense_step(const Slot *p, const double *cost, const uint16_t *order,
                  int count, double *next_cost, uint16_t *next_order, int16_t *pred) {
    int n = 0;
    for (int j=0; j<count; ++j) {
        int cur=order[j];
        double accumulated=cost[cur], current_energy=cur*p->unit_kwh;
        int lower=MAX(MIN(cur,p->first),cur-p->max_down);
        int upper=MIN(p->last,cur+p->max_up);
        if (p->required_present) lower=MAX(lower,p->required);
        if (p->economic_feed) lower=MAX(lower,cur);
        if (!p->sell_allowed) lower=MAX(lower,cur-p->discharge_upper);
        int pv_bound=cur+p->pv_upper;
        if (!p->grid_allowed) upper=MIN(upper,pv_bound);
        int full_next=MIN(MIN(p->last,cur+p->full_up),MAX(cur,p->volume_cap));
        int pv_target=MIN(p->last,cur+p->pv_only_up);
        int ordinary_upper=upper, include_full=0;
        if (p->grid_allowed && p->full_volume) {
            ordinary_upper=MIN(upper,pv_bound);
            include_full=(ordinary_upper<full_next && full_next<=upper && full_next>=lower);
        }
        int ordinary_count=MAX(0,ordinary_upper-lower+1);
        for (int off=0; off<ordinary_count+include_full; ++off) {
            int nx=off<ordinary_count ? lower+off : full_next;
            double delta=(nx-cur)*p->unit_kwh;
            if (p->economic_feed && delta<0) continue;
            double pv_to_bat=0, grid_charge=0, battery_to_load=0, battery_sell=0;
            double grid_load,pv_export;
            if (delta>=0.0) {
                double charge_input=delta/p->eta_c;
                pv_to_bat=MIN(p->surplus,charge_input);
                grid_charge=MAX(0.0,charge_input-pv_to_bat);
                if (grid_charge>1e-9 && !p->grid_allowed) continue;
                if (p->preserve_minimum_buy && 1e-9<grid_charge && grid_charge<=p->minimum_charge) continue;
                if (p->limited_grid && grid_charge>1e-9 && nx>MAX(cur,p->grid_cap)) continue;
                if (grid_charge>1e-9 && p->full_volume && nx!=full_next) continue;
                grid_load=p->deficit;
                pv_export=p->sell_price>0 ? MAX(0.0,p->surplus-pv_to_bat) : 0.0;
            } else {
                double delivered=(-delta)*p->eta_d;
                battery_to_load=MIN(p->deficit,delivered);
                battery_sell=MAX(0.0,delivered-battery_to_load);
                if (battery_sell>1e-9 && !p->sell_allowed) continue;
                if (battery_sell>1e-9 && current_energy-battery_sell/p->eta_d<p->capacity*p->floor_pct/100-1e-9) continue;
                grid_load=MAX(0.0,p->deficit-battery_to_load);
                pv_export=p->sell_price>0 ? p->surplus : 0.0;
            }
            double tol=p->unit_kwh*p->eta_d+1e-9;
            int discharged=cur-nx;
            int unavoidable=grid_load>tol && ((cur>=p->first && nx==p->first && discharged>=0) ||
                (cur<p->first && nx==cur) || (discharged>0 && discharged>=p->max_down));
            int charging=p->grid_allowed && grid_charge>p->minimum_buy;
            if (grid_load>tol && !unavoidable && !charging && !p->economic_feed) continue;
            if (p->forbid_reserve && !(charging||p->economic_feed) &&
                grid_load>p->physical_residual+p->unit_kwh*p->eta_d+1e-9) continue;
            if (grid_load+grid_charge>p->max_grid+1e-9) continue;
            if (battery_sell>1e-9 && nx*p->step<MAX(p->floor_pct,p->required_pct)-1e-9) continue;
            if (p->required_present && nx<p->required) continue;
            if (p->hard_due && nx<p->requested) continue;
            if (p->pv_first && pv_export>1e-9 && nx<pv_target) continue;
            double slot_cost=((grid_load+grid_charge)*p->buy_price
                -(pv_export+battery_sell)*p->sell_price
                +battery_to_load*p->degradation
                +battery_sell*(p->degradation+p->margin));
            double total=accumulated+slot_cost;
            if (pred[nx]==-1) next_order[n++]=(uint16_t)nx;
            else if (!(total<next_cost[nx]-1e-10)) continue;
            next_cost[nx]=total; pred[nx]=(int16_t)cur;
        }
    }
    return n;
}
