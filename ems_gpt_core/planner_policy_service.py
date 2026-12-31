"""Solve original BUY first, then admit NEUTRAL for feasibility or savings.

The economic target is an output of dispatch, never a price-blind input cap.
Every solve uses the same load/PV model and unchanged hard close requirements.
"""
from __future__ import annotations

import copy
import math

from battery_supply_policy import economical_grid_slots
from planner_dispatch_service import optimize_energy_horizon
from planner_economics_service import battery_sale_economics, assess_sale_plan_against_no_sale
from planner_validation_service import strict_database_bool


class EnergyInfeasible(RuntimeError):
    pass


def improves_dispatch(candidate, baseline):
    """Require a meaningful saving without reducing the ending battery inventory."""
    return (
        candidate["objective_pln"] < baseline["objective_pln"] - 0.001
        and candidate["flows"][-1]["soc_end_pct"] >= baseline["flows"][-1]["soc_end_pct"] - 1e-9
    )


def horizon_charge_caps(rows, required_pcts, terminal_soc_pct, capacity_kwh,
                        reserve_pct, eta_c, eta_d, max_power_kw,
                        slot_minutes, max_grid_soc_pct, soc_step_pct):
    """Ceilings justified by remaining battery demand, never by a chosen flow.

    Future grid purchases are deliberately not subtracted: an expensive later
    BUY must not block buying sufficient energy cheaply now. The same vector
    applies to every attempt/replay and cannot be shortened to enable grid load.
    """
    capacity = float(capacity_kwh)
    quantum = capacity*soc_step_pct/100
    reserve = capacity*reserve_pct/100
    need = max(reserve,capacity*terminal_soc_pct/100)
    max_charge = max_power_kw*slot_minutes/60*eta_c
    max_discharge = max_power_kw*slot_minutes/60/eta_d
    caps = [0.0]*len(rows)
    for i in range(len(rows)-1,-1,-1):
        after = max(need,capacity*float(required_pcts[i])/100)
        caps[i] = min(max_grid_soc_pct,
                      math.ceil(after/quantum-1e-9)*soc_step_pct)
        load = float(rows[i].get('forecast_load_kwh') or 0)+float(rows[i].get('forecast_heat_pump_load_kwh') or 0)
        pv = float(rows[i].get('forecast_pv_total_kwh') or 0)
        consumed = 0.0 if rows[i].get("economic_grid_feed") else min(max_discharge,max(0.0,load-pv)/eta_d)
        charged = min(max_charge,max(0.0,pv-load)*eta_c)
        need = max(reserve,after+consumed-charged)
    return caps


def solve_buy_policy(rows, *, initial_soc_pct, capacity_kwh, reserve_pct,
                     eta_c, eta_d, degradation, min_margin, max_power_kw,
                     slot_minutes, terminal_soc_pct, required_soc_pcts,
                     sale_floor_pcts, max_grid_import_kw=12.0, soc_step_pct=0.1,
                     max_soc_pct=100.0, trace=None, checkpoint=lambda stage: None,
                     optimizer=optimize_energy_horizon, budget_check=lambda stage: None,
                     initial_inventory=None):
    original = copy.deepcopy(rows)
    required = tuple(float(v) for v in required_soc_pcts)
    if len(required) != len(rows):
        raise ValueError('POLICY_REQUIRED_LENGTH_MISMATCH')

    volume_caps = horizon_charge_caps(original, required, terminal_soc_pct,
        capacity_kwh,reserve_pct,eta_c,eta_d,max_power_kw,slot_minutes,
        max_soc_pct,soc_step_pct)
    if trace:
        trace.add('BUY_VOLUME_CONTRACT','OK',caps_pct=volume_caps,
                  source='REMAINING_LOAD_PV_AND_HARD_GOALS_WITHOUT_FUTURE_GRID')

    def attempt(name, candidates, sales=False, fixed_targets=None):
        checkpoint(name)
        budget_check(name)
        # An already-low measured SOC is not fictitiously raised to reserve.
        # Recover at the earliest physical charge opportunity; only that
        # unavoidable initial recovery corridor is below the configured floor.
        effective_required = list(required)
        recovery = math.floor(float(initial_soc_pct)/soc_step_pct+1e-9)*soc_step_pct
        if recovery < reserve_pct:
            for i,row in enumerate(candidates):
                if recovery >= reserve_pct:
                    break
                load = float(row.get('forecast_load_kwh') or 0)+float(row.get('forecast_heat_pump_load_kwh') or 0)
                surplus = max(0.0,float(row.get('forecast_pv_total_kwh') or 0)-load)
                grid = max(0.0,max_grid_import_kw*slot_minutes/60-max(0,load-float(row.get('forecast_pv_total_kwh') or 0))) if row['buy_window'] else 0
                gain = min(max_power_kw*slot_minutes/60,(surplus+grid))*eta_c
                recovery += math.floor(gain/(capacity_kwh*soc_step_pct/100)+1e-9)*soc_step_pct
                effective_required[i] = max(min(reserve_pct,recovery),
                    required[i] if required[i] > reserve_pct+1e-9 else 0)
        active_caps = (horizon_charge_caps(candidates, required, terminal_soc_pct, capacity_kwh,
                       reserve_pct, eta_c, eta_d, max_power_kw, slot_minutes, max_soc_pct, soc_step_pct)
                       if any(row.get("economic_grid_feed") for row in candidates) else volume_caps)
        params = dict(initial_soc_pct=initial_soc_pct, capacity_kwh=capacity_kwh,
            reserve_pct=reserve_pct, eta_c=eta_c, eta_d=eta_d,
            degradation=degradation, min_margin=min_margin, max_power_kw=max_power_kw,
            slot_minutes=slot_minutes, sale_floor_pct=sale_floor_pcts,
            terminal_soc_pct=terminal_soc_pct, soc_step_pct=soc_step_pct,
            max_soc_pct=100.0, required_soc_pcts=effective_required,
            grid_charge_caps=[max_soc_pct]*len(candidates),
            minimum_soc_targets=fixed_targets,
            # Targets encode executable ceilings, not mandatory buys.
            target_due_indices=set(), hard_target_indices=set(),
            battery_sales_enabled=sales, allow_terminal_shortfall=False,
            max_grid_import_kw=max_grid_import_kw,
            economic_target_selection=fixed_targets is None,
            forbid_reserve_grid_load=True, preserve_buy_alternatives=True,
            minimum_grid_charge_kwh=0.02,
            # Optional export may need additional battery inventory; it still
            # buys a full physical slot, never a flow-derived token target.
            full_volume_soc_caps=([max_soc_pct]*len(candidates) if sales else active_caps),
            abort_check=lambda:budget_check(name))
        try:
            result = (trace.optimizer(optimizer,name,candidates,**params) if trace
                      else optimizer(candidates,**params))
        except RuntimeError as exc:
            # Only physical infeasibility can open NEUTRAL; programming/input
            # errors must not turn every slot into BUY.
            if str(exc).startswith(('No feasible SOC state at horizon slot ',
                    'No feasible terminal SOC state for complete horizon')):
                raise EnergyInfeasible(str(exc)) from exc
            raise
        result['effective_required_soc_pcts'] = effective_required
        return result

    def grid_opportunities(candidate_rows, plan=None):
        if initial_inventory is None:
            return {}
        flows = plan["flows"] if plan is not None else [{}] * len(candidate_rows)
        return economical_grid_slots(
            candidate_rows, flows, initial_inventory, eta_c=eta_c, eta_d=eta_d,
            capacity_kwh=capacity_kwh, max_grid_kwh=max_grid_import_kw * slot_minutes / 60)

    def neutral_indices(candidate_rows):
        return {
            i for i, row in enumerate(candidate_rows)
            if row.get("market_window") == "NEUTRAL"
            and row.get("price_buy_pln_kwh") is not None
            and not strict_database_bool(row.get("buy_window", False), "buy_window")
            and not strict_database_bool(row.get("sale_window", False), "sale_window")
        }

    def with_neutral_buys(candidate_rows, selected):
        return [dict(row, **({"buy_window": True, "market_window": "BUY"} if i in selected else {}))
                for i, row in enumerate(candidate_rows)]

    def economic_neutral(candidate_rows, baseline):
        if initial_soc_pct < reserve_pct:
            return None
        most_expensive_buy = max(
            (float(row["price_buy_pln_kwh"])
             for row, flow in zip(candidate_rows, baseline["flows"], strict=True)
             if flow["grid_charge_kwh"] > 1e-9 and row.get("price_buy_pln_kwh") is not None),
            default=-math.inf,
        )
        eligible = {i for i in neutral_indices(candidate_rows)
                    if float(candidate_rows[i]["price_buy_pln_kwh"]) < most_expensive_buy}
        if not eligible:
            return None
        try:
            trial = attempt("ECONOMIC_NEUTRAL_CANDIDATES", with_neutral_buys(candidate_rows, eligible))
            if not improves_dispatch(trial, baseline):
                return None
            selected = {i for i in eligible if trial["flows"][i]["grid_charge_kwh"] > 1e-9}
            if not selected:
                return None
            promoted_rows = with_neutral_buys(candidate_rows, selected)
            targets = [max(reserve_pct, float(flow["soc_end_pct"])) for flow in trial["flows"]]
            replay = attempt("ECONOMIC_NEUTRAL_CONTRACT", promoted_rows, fixed_targets=targets)
        except EnergyInfeasible as exc:
            if trace:
                trace.add("ECONOMIC_NEUTRAL_SELECTION", "SKIPPED", reason=str(exc))
            return None
        except RuntimeError as exc:
            if str(exc) != "ECONOMIC_NEUTRAL_BUDGET_EXHAUSTED_KEEP_BASELINE":
                raise
            if trace:
                trace.add("ECONOMIC_NEUTRAL_SELECTION", "SKIPPED", reason=str(exc))
            return None
        if replay["objective_pln"] > trial["objective_pln"] + 0.001 or not improves_dispatch(replay, baseline):
            return None
        if trace:
            trace.add("ECONOMIC_NEUTRAL_SELECTION", "OK", selected_indices=sorted(selected),
                      baseline_cost_pln=baseline["objective_pln"], selected_cost_pln=replay["objective_pln"])
        return promoted_rows, replay

    def settle_grid_feed(candidate_rows, proposed, baseline=None):
        if not proposed:
            return None
        verified = None
        try:
            for _ in range(2):
                protected = [dict(row, economic_grid_feed=i in proposed)
                             for i, row in enumerate(candidate_rows)]
                trial = attempt("ECONOMIC_GRID_FEED", protected)
                targets = [max(reserve_pct, float(f["soc_end_pct"])) for f in trial["flows"]]
                replay = attempt("ECONOMIC_GRID_FEED_CONTRACT", protected, fixed_targets=targets)
                if replay["objective_pln"] > trial["objective_pln"] + 0.001:
                    raise RuntimeError("ECONOMIC_GRID_FEED_REPLAY_DEGRADED")
                valid = grid_opportunities(protected, replay)
                if proposed.keys() <= valid.keys():
                    if baseline is None or improves_dispatch(replay, baseline):
                        verified = protected, replay, {i: valid[i] for i in proposed}
                    elif trace:
                        trace.add("ECONOMIC_GRID_FEED_COMPARISON", "REJECTED",
                                  baseline_cost_pln=baseline["objective_pln"], candidate_cost_pln=replay["objective_pln"],
                                  baseline_end_soc_pct=baseline["flows"][-1]["soc_end_pct"],
                                  candidate_end_soc_pct=replay["flows"][-1]["soc_end_pct"])
                    if proposed.keys() == valid.keys():
                        break
                    proposed = valid
                else:
                    proposed = {i: valid[i] for i in proposed.keys() & valid.keys()}
                if not proposed:
                    break
        except RuntimeError as exc:
            if trace:
                trace.add("ECONOMIC_GRID_FEED", "SKIPPED", reason=str(exc))
        # A price-valid group can still lose against the full-horizon baseline
        # (e.g. it prevents profitable use of PV). Try bounded subsets only
        # for optional dispatch, never broaden rescue permissions here.
        if baseline is not None and verified is None and len(proposed) > 1:
            ranked = sorted(proposed, key=lambda i: (
                -(float(proposed[i]["battery_ac_pln_kwh"]) -
                  float(proposed[i]["grid_pln_kwh"])), i))
            middle = (len(ranked) + 1) // 2
            chronological = sorted(proposed)
            split = (len(chronological) + 1) // 2
            options = [ranked[:middle], ranked[middle:],
                       chronological[:split], chronological[split:],
                       ranked[:1], ranked[1:2]]
            seen = set()
            for subset in options:
                key = frozenset(subset)
                if not key or key in seen or len(key) == len(proposed):
                    continue
                if len(seen) >= 4:
                    break
                seen.add(key)
                protected = [dict(row, economic_grid_feed=i in key)
                             for i, row in enumerate(candidate_rows)]
                try:
                    trial = attempt("ECONOMIC_GRID_FEED_SUBSET", protected)
                    targets = [max(reserve_pct, float(f["soc_end_pct"]))
                               for f in trial["flows"]]
                    replay = attempt("ECONOMIC_GRID_FEED_SUBSET_CONTRACT",
                                     protected, fixed_targets=targets)
                    valid = grid_opportunities(protected, replay)
                    accepted = (
                        replay["objective_pln"] <= trial["objective_pln"] + 0.001
                        and key <= valid.keys()
                        and improves_dispatch(replay, baseline)
                        and (verified is None or
                             replay["objective_pln"] < verified[1]["objective_pln"])
                    )
                    if accepted:
                        verified = protected, replay, {i: valid[i] for i in key}
                    if trace:
                        trace.add("ECONOMIC_GRID_FEED_SUBSET",
                                  "OK" if accepted else "REJECTED",
                                  indices=sorted(key),
                                  baseline_cost_pln=baseline["objective_pln"],
                                  candidate_cost_pln=replay["objective_pln"],
                                  candidate_end_soc_pct=replay["flows"][-1]["soc_end_pct"])
                except EnergyInfeasible:
                    continue
                except RuntimeError as exc:
                    if trace:
                        trace.add("ECONOMIC_GRID_FEED_SUBSET", "SKIPPED", reason=str(exc))
                    break
        return verified

    candidates, expanded, economic_slots = original, False, {}
    try:
        baseline = attempt('PRIMARY_BUY', original)
    except EnergyInfeasible as primary_error:
        if trace:
            trace.add('PRIMARY_DEFICIT','REJECTED',reason=str(primary_error),
                      required_soc_pcts=required, terminal_soc_pct=terminal_soc_pct)
        # A directly supplied load may make the original BUY set feasible.
        # Try it with the observed inventory before opening additional BUY slots.
        rescue = settle_grid_feed(original, grid_opportunities(original))
        if rescue is not None:
            candidates, baseline, economic_slots = rescue
        else:
            eligible = sorted(neutral_indices(original))
            candidates = with_neutral_buys(original, eligible)
            if not eligible:
                raise EnergyInfeasible('PRIMARY_BUY_INFEASIBLE_NO_NEUTRAL') from primary_error
            # Candidates are permissions inside the optimizer, never durable BUY
            # flags. Its full-horizon objective selects the cheapest usable energy
            # before each deficit, including power, storage and site limits.
            baseline = attempt('NEUTRAL_CANDIDATES',candidates)
            selected = {i for i in eligible if baseline['flows'][i]['grid_charge_kwh'] > 1e-9}
            candidates = with_neutral_buys(original, selected)
            baseline = attempt('NEUTRAL_SELECTED',candidates)
            expanded = True
            if trace:
                trace.add('NEUTRAL_SELECTION','OK',eligible_indices=eligible,
                          selected_indices=selected, selected_slots=[candidates[i]['slot_start'] for i in sorted(selected)],
                          required_soc_pcts=required,terminal_soc_pct=terminal_soc_pct)

    if not economic_slots:
        # Verify the no-sale trajectory under the executor's volume contract.
        targets = [max(reserve_pct, float(f['soc_end_pct'])) for f in baseline['flows']]
        baseline_replay = attempt('PRIMARY_CONTRACT' if not expanded else 'NEUTRAL_CONTRACT',
                                  candidates, fixed_targets=targets)
        if baseline_replay['objective_pln'] > baseline['objective_pln'] + 0.001:
            raise RuntimeError('ECONOMIC_TARGET_REPLAY_DEGRADED')
        baseline = baseline_replay
        if not expanded:
            cheaper_neutral = economic_neutral(candidates, baseline)
            if cheaper_neutral is not None:
                candidates, baseline = cheaper_neutral
                expanded = True
        settled = settle_grid_feed(candidates, grid_opportunities(candidates, baseline), baseline)
        if settled is not None:
            candidates, baseline, economic_slots = settled
    if trace and economic_slots:
        trace.add("ECONOMIC_GRID_FEED", "OK",
                  decisions={str(candidates[i]["slot_start"]): evidence
                             for i, evidence in economic_slots.items()})
    result = baseline
    # Optional sales cannot create new neutral permissions, relax minima or
    # increase the whole-horizon cost. The same physical model is reused.
    sale_rows = copy.deepcopy(candidates)
    for i,row in enumerate(sale_rows):
        if not battery_sale_economics(sale_rows,i,eta_c,eta_d,degradation,min_margin)['eligible']:
            row['sale_window'] = False
    if any(row['sale_window'] for row in sale_rows):
        try:
            sale = attempt('OPTIONAL_SALE',sale_rows,sales=True)
            assessment = assess_sale_plan_against_no_sale(sale,baseline,candidates,
                min_margin,capacity_kwh,eta_c,eta_d=eta_d,degradation=degradation)
            if assessment['eligible'] and sale['objective_pln'] <= baseline['objective_pln']+1e-9:
                sale_targets = [max(reserve_pct,float(f['soc_end_pct'])) for f in sale['flows']]
                replay = attempt('SALE_CONTRACT',sale_rows,sales=True,fixed_targets=sale_targets)
                final_assessment = assess_sale_plan_against_no_sale(replay,baseline,candidates,
                    min_margin,capacity_kwh,eta_c,eta_d=eta_d,degradation=degradation)
                sale_references = grid_opportunities(sale_rows, replay) if economic_slots else {}
                if (final_assessment['eligible']
                        and replay['objective_pln'] <= baseline['objective_pln']+1e-9
                        and economic_slots.keys() <= sale_references.keys()):
                    result = replay
                    economic_slots = {i: sale_references[i] for i in economic_slots}
        except RuntimeError as exc:
            if trace:
                trace.add('OPTIONAL_SALE','SKIPPED',reason=str(exc),action='KEEP_NO_SALE_PLAN')
    targets = [max(reserve_pct,float(f['soc_end_pct'])) for f in result['flows']]
    # Never broaden the durable window set merely because a candidate was
    # considered. Keep original BUY plus only neutral slots with real import.
    promoted = {i for i,row in enumerate(original) if not row['buy_window']
                and result['flows'][i]['grid_charge_kwh'] > 1e-9}
    final_rows = with_neutral_buys(original, promoted)
    return dict(rows=final_rows, optimization=result, targets=targets,
                required=result['effective_required_soc_pcts'],promoted_indices=promoted,
                expanded=expanded, economic_grid_feed=economic_slots,
                original_buy_indices=[i for i,r in enumerate(original) if r['buy_window']])


def optimistic_close_soc_caps(rows, *, initial_soc_pct, capacity_kwh,
                              eta_c, max_power_kw, slot_minutes,
                              max_grid_import_kw=12.0, soc_step_pct=0.1,
                              max_soc_pct=100.0, **_):
    """Upper bound, deliberately optimistic: no discharge and all priced
    NEUTRAL slots may charge. Never count grid charge in a SELL window.

    A bound below a historical target proves it cannot be achieved; a bound
    above the target does NOT prove feasibility. The actual optimizer must
    still verify any replacement floor and every flow.
    """
    quantum = capacity_kwh * soc_step_pct / 100
    units = math.floor(initial_soc_pct / soc_step_pct + 1e-9)
    maximum = math.floor(100 / soc_step_pct + 1e-9)
    grid_cap = min(maximum, math.ceil(max_soc_pct / soc_step_pct - 1e-9))
    charge_limit = max_power_kw * slot_minutes / 60
    site_limit = max_grid_import_kw * slot_minutes / 60
    caps = []
    for row in rows:
        load = float(row.get("forecast_load_kwh") or 0) + float(row.get("forecast_heat_pump_load_kwh") or 0)
        pv = float(row.get("forecast_pv_total_kwh") or 0)
        surplus, deficit = max(0., pv-load), max(0., load-pv)
        pv_units = math.floor(min(charge_limit, surplus)*eta_c/quantum+1e-9)
        best = units + pv_units
        can_buy = not strict_database_bool(row.get("sale_window", False), "sale_window") and (
            strict_database_bool(row.get("buy_window", False), "buy_window") or (
                row.get("market_window") == "NEUTRAL" and row.get("price_buy_pln_kwh") is not None))
        if can_buy:
            all_units = math.floor(min(charge_limit, surplus + max(0., site_limit-deficit))
                                   * eta_c / quantum + 1e-9)
            best = max(best, min(grid_cap, units + all_units))
        units = min(maximum, best)
        caps.append(round(units*soc_step_pct, 8))
    return caps


def solve_buy_policy_with_daily_recovery(rows, *, daily_close_indices,
                                         safety_required_soc_pcts, **params):
    """First keep every original goal. Only provably unreachable economic
    closes may be lowered, never the explicit technical safety requirements.

    Re-use the exact same policy and solver. If an optimistic upper bound is
    itself infeasible, bracket with a verified safety-only solution and search
    upward, earliest missed deadline first. All other goals remain unchanged.
    Every returned plan has passed the original full dispatch/replay contract.
    """
    requested = list(params["required_soc_pcts"])
    safety = list(safety_required_soc_pcts)
    if len(requested) != len(rows) or len(safety) != len(rows):
        raise ValueError("DAILY_CLOSE_RECOVERY_LENGTH_MISMATCH")
    closes = sorted(set(daily_close_indices))
    if any(i < 0 or i >= len(rows) for i in closes):
        raise ValueError("DAILY_CLOSE_RECOVERY_INDEX_INVALID")
    if any(a+1e-9 < b for a,b in zip(requested,safety)):
        raise ValueError("DAILY_CLOSE_RECOVERY_SAFETY_MISMATCH")
    try:
        result = solve_buy_policy(rows, **params)
        return dict(result, daily_close_shortfalls=[])
    except EnergyInfeasible:
        caps = optimistic_close_soc_caps(rows, **params)
        affected = [i for i in closes if requested[i] > safety[i]+1e-9
                    and caps[i] + 1e-9 < requested[i]]
        if not affected:
            raise

    trace = params.get("trace")
    step = float(params.get("soc_step_pct", .1))
    original_terminal = params["terminal_soc_pct"]
    def solve(floors):
        terminal = (min(original_terminal, floors[-1])
                    if len(rows)-1 in affected else original_terminal)
        return solve_buy_policy(rows, **dict(params, required_soc_pcts=floors,
                                             terminal_soc_pct=terminal))

    effective = list(requested)
    for i in affected:
        effective[i] = max(safety[i], caps[i])
    try:
        result = solve(effective)
    except EnergyInfeasible:
        # Exact feasibility can be lower than the optimistic bound because
        # of load discharge, replay commitments and future hard constraints.
        # Obtain a complete verified trajectory before probing higher floors.
        for i in affected:
            effective[i] = safety[i]
        result = solve(effective)
        for i in affected:
            low = max(math.ceil(safety[i]/step-1e-9), math.floor(
                float(result["optimization"]["flows"][i]["soc_end_pct"])/step+1e-9))
            high = max(low, math.floor(caps[i]/step+1e-9))
            # The known solution also meets low, so retain that proven floor.
            effective[i] = max(safety[i], low*step)
            # At most ten attempts at 0.1% resolution (0..100%). The shared
            # planner deadline still applies; unexpected errors fail closed.
            while high > low:
                mid = (low+high+1)//2
                trial = list(effective)
                trial[i] = mid*step
                try:
                    candidate = solve(trial)
                except EnergyInfeasible:
                    high = mid-1
                else:
                    low = mid
                    effective, result = trial, candidate
            # Re-solve with the proven floor even if the last successful
            # plan was generated with a lower floor (evidence consistency).
            effective[i] = max(safety[i], low*step)
        result = solve(effective)

    reports = []
    for i in affected:
        achieved = float(result["optimization"]["flows"][i]["soc_end_pct"])
        reports.append(dict(slot_index=i, slot_start=str(rows[i]["slot_start"]),
                            requested_soc_pct=requested[i], safety_soc_pct=safety[i],
                            optimistic_ceiling_pct=caps[i],
                            effective_required_soc_pct=result["required"][i],
                            planned_soc_pct=achieved,
                            shortfall_pct=max(0., requested[i]-achieved)))
    if trace:
        trace.add("DAILY_CLOSE_SOC_SHORTFALL", "WARNING", reports=reports,
                  reason="PHYSICALLY_UNREACHABLE_ECONOMIC_GOAL")
    return dict(result, daily_close_shortfalls=reports)
