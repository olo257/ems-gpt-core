#ifndef EMS_DENSE_PARAMS_H
#define EMS_DENSE_PARAMS_H
#include <stdint.h>
typedef struct {
    double capacity, step, unit_kwh, eta_c, eta_d, degradation, margin;
    double buy_price, sell_price, surplus, deficit, floor_pct, required_pct;
    double max_grid, minimum_buy, minimum_charge, physical_residual;
    int first, last, max_up, max_down, required, requested, grid_cap;
    int pv_only_up, pv_upper, discharge_upper, full_up, volume_cap;
    int grid_allowed, sell_allowed, economic_feed, full_volume, required_present;
    int preserve_minimum_buy, limited_grid, forbid_reserve, hard_due, pv_first;
} Slot;
int ems_dense_step(const Slot *p, const double *cost, const uint16_t *order,
                   int count, double *next_cost, uint16_t *next_order, int16_t *pred);
#endif
