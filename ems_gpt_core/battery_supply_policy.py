"""Value the mixed battery inventory before authorizing direct grid supply."""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite

GRID_FEED = "GRID_FEED"
MIN_ENERGY = 1e-6


def finite_number(value):
    if value is None:
        return None
    result = float(value)
    return result if isfinite(result) else None


def energy(value):
    return max(0.0, finite_number(value) or 0.0)


@dataclass
class BatteryInventory:
    """Weighted-average valuation, in internal battery kWh and PLN."""
    grid_kwh: float = 0.0
    grid_cost_pln: float = 0.0
    pv_kwh: float = 0.0
    pv_cost_pln: float = 0.0
    unknown_kwh: float = 0.0

    @property
    def kwh(self):
        return self.grid_kwh + self.pv_kwh + self.unknown_kwh

    def remove(self, amount):
        if self.kwh <= MIN_ENERGY:
            return
        fraction = max(0.0, 1.0 - energy(amount) / self.kwh)
        self.grid_kwh *= fraction
        self.grid_cost_pln *= fraction
        self.pv_kwh *= fraction
        self.pv_cost_pln *= fraction
        self.unknown_kwh *= fraction

    def align(self, measured_kwh):
        difference = measured_kwh - self.kwh
        if difference < -MIN_ENERGY:
            self.remove(-difference)
        elif difference > MIN_ENERGY:
            self.unknown_kwh += difference

    def charge(self, grid_kwh, pv_kwh, buy, sell, charge_efficiency):
        if buy is None:
            self.unknown_kwh += grid_kwh * charge_efficiency
        else:
            self.grid_kwh += grid_kwh * charge_efficiency
            self.grid_cost_pln += grid_kwh * buy
        self.pv_kwh += pv_kwh * charge_efficiency
        self.pv_cost_pln += pv_kwh * max(0.0, sell or 0.0)

    def delivered_price(self, discharge_efficiency):
        if self.kwh <= MIN_ENERGY or self.grid_kwh + self.pv_kwh <= MIN_ENERGY:
            return None
        # Unattributed inventory carries no assumed purchase cost.
        return (self.grid_cost_pln + self.pv_cost_pln) / (self.kwh * discharge_efficiency)


def observed_inventory(rows, *, capacity_kwh, initial_soc_pct, eta_c):
    inventory = BatteryInventory()
    for row in rows:
        soc = finite_number(row.get("soc_end_pct"))
        before = finite_number(row.get("soc_start_pct"))
        if before is not None and 0 <= before <= 100:
            inventory.align(capacity_kwh * before / 100)
        inventory.remove(energy(row.get("actual_battery_discharge_kwh")))
        pv, load = energy(row.get("actual_pv_total_kwh")), energy(row.get("actual_load_kwh"))
        measured_charge = energy(row.get("actual_battery_charge_kwh")) / eta_c
        pv_input = min(measured_charge,
                       max(0., pv - load - energy(row.get("actual_pv_export_kwh"))))
        grid_input = min(measured_charge - pv_input,
                         max(0., energy(row.get("actual_buy_kwh")) - max(0., load - pv)))
        inventory.charge(grid_input, pv_input, finite_number(row.get("price_buy_pln_kwh")),
                         finite_number(row.get("price_sell_pln_kwh")), eta_c)
        inventory.unknown_kwh += (measured_charge - pv_input - grid_input) * eta_c
        if soc is not None and 0 <= soc <= 100:
            inventory.align(capacity_kwh * soc / 100)
    inventory.align(capacity_kwh * initial_soc_pct / 100)
    return inventory


def battery_slot_valuations(rows, flows, initial_inventory, *, eta_c, eta_d, capacity_kwh):
    """Yield the value of the battery at the start of each planned slot."""
    inventory = BatteryInventory(**vars(initial_inventory))
    for row, flow in zip(rows, flows, strict=True):
        buy = finite_number(row.get("price_buy_pln_kwh"))
        sell = finite_number(row.get("price_sell_pln_kwh"))
        start_soc = finite_number(flow.get("soc_start_pct"))
        if start_soc is not None:
            inventory.align(start_soc * capacity_kwh / 100)
        yield {
            "grid_pln_kwh": buy,
            "battery_ac_pln_kwh": inventory.delivered_price(eta_d),
            "stored_grid_kwh": inventory.grid_kwh,
            "stored_pv_kwh": inventory.pv_kwh,
            "stored_unknown_kwh": inventory.unknown_kwh,
        }
        inventory.remove(energy(flow.get("battery_discharge_internal_kwh")))
        inventory.charge(energy(flow.get("grid_charge_kwh")), energy(flow.get("pv_to_bat_kwh")),
                         buy, sell, eta_c)


def economical_grid_slots(rows, flows, initial_inventory, *, eta_c, eta_d,
                          capacity_kwh, max_grid_kwh):
    valuations = battery_slot_valuations(rows, flows, initial_inventory, eta_c=eta_c,
                                        eta_d=eta_d, capacity_kwh=capacity_kwh)
    qualifying = {}
    for index, (row, valuation) in enumerate(zip(rows, valuations, strict=True)):
        buy, value = valuation["grid_pln_kwh"], valuation["battery_ac_pln_kwh"]
        deficit = (energy(row.get("forecast_load_kwh"))
                   + energy(row.get("forecast_heat_pump_load_kwh"))
                   - energy(row.get("forecast_pv_total_kwh")))
        if (buy is not None and value is not None and buy + MIN_ENERGY < value
                and MIN_ENERGY < deficit <= max_grid_kwh + MIN_ENERGY):
            qualifying[index] = {key: round(amount, 6) for key, amount in valuation.items()}
    return qualifying
