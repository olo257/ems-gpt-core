"""Generate and build a typed Cython experiment from the existing Python solver.

The generated source stays in .build, and is never the default runtime solver.
Requires CPython, Cython 3.1.6, setuptools and a C compiler.
"""
from pathlib import Path
import ast
import argparse
import sys
from setuptools import Extension, setup
from Cython.Build import cythonize

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE))
from planner_backend_fingerprint import source_fingerprint, BACKEND_ABI

def function_source(path, name):
    text = path.read_text()
    node = next(x for x in ast.parse(text).body if isinstance(x, ast.FunctionDef) and x.name == name)
    return ast.get_source_segment(text, node)

def replace_one(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f"Unexpected Python source layout: {old[:90]!r}")
    return source.replace(old, new, 1)

def generate():
    src = function_source(CORE/"planner_dispatch_service.py", "optimize_energy_horizon")
    helper = function_source(CORE/"planner_soc_service.py", "_unavoidable_grid_load_allowed")
    helper_body = helper[helper.index('    """'): ]
    helper = """cdef inline bint _unavoidable_grid_load_allowed(
        double grid_load_kwh, long current_unit, long next_unit,
        long reserve_unit, long max_discharge_units,
        double unit_kwh, double eta_discharge):
    cdef double tolerance
    cdef long discharged_units
    cdef bint at_reserve, at_power_limit
""" + helper_body
    # Public inputs are intentionally untyped Python objects. Only local
    # scalars in the hot path are converted after the normal setup/validation.
    signature_end = '    """Minimize total energy cost across every available slot and SOC state."""'
    declarations = """
    cdef double capacity, reserve, step, initial_soc, unit_kwh
    cdef double max_grid_slot_kwh, max_internal_charge, max_internal_discharge
    cdef double buy_price, sell_price, pv, load, surplus, deficit, floor_pct, target_pct
    cdef double grid_cap_pct, required_pct, physical_residual, minimum_buy
    cdef double current_energy, delta, charge_input, pv_to_bat, grid_charge, grid_load
    cdef double battery_to_load, battery_sell, pv_export, pv_curtail
    cdef double battery_discharge, battery_charge_internal, delivered, voluntary_grid_load
    cdef double sale_stop_pct, slot_cost, total, accumulated
    cdef double charge_eff, discharge_eff, degradation_value, margin_value, minimum_charge
    cdef double old_cost
    cdef long first_unit, last_unit, start_unit, terminal_unit, max_up, max_down
    cdef long requested_target_unit, grid_cap_unit, required_unit, pv_only_up
    cdef long pv_upper, discharge_upper, full_up, volume_cap_unit
    cdef long current_unit, lower_state, lower, upper, pv_bound, full_next
    cdef long pv_reachable_target, ordinary_upper, ordinary_count, offset, next_unit
    cdef bint economic_grid_feed, grid_charge_allowed, battery_sale_allowed, full_volume_required
    cdef bint unavoidable_grid_load, grid_load_during_buy_charge, include_full
    cdef bint hard_due, limited_grid, preserve_minimum_buy, pv_first, forbid_reserve
    cdef dict costs, next_costs, next_predecessors
"""
    src = replace_one(src, signature_end, signature_end + declarations)
    src = replace_one(src, '    costs = {start_unit: 0.0}', '''    charge_eff = float(eta_c)
    discharge_eff = float(eta_d)
    degradation_value = float(degradation)
    margin_value = float(min_margin)
    minimum_charge = float(minimum_grid_charge_kwh)
    costs = {start_unit: 0.0}''')
    old = '''            if grid_charge_allowed and full_volume_required:
                # Any grid charge beyond the PV-only range must be the single
                # full-volume transition. Keep ascending order for DP ties.
                ordinary_upper = min(upper, pv_bound)
                next_units = range(lower, ordinary_upper+1)
                if ordinary_upper < full_next <= upper and full_next >= lower:
                    next_units = chain(next_units, (full_next,))
            else:
                next_units = range(lower, upper+1)
            for next_unit in next_units:'''
    new = '''            if grid_charge_allowed and full_volume_required:
                ordinary_upper = min(upper, pv_bound)
                include_full = ordinary_upper < full_next <= upper and full_next >= lower
            else:
                ordinary_upper = upper
                include_full = False
            ordinary_count = max(0, ordinary_upper-lower+1)
            for offset in range(ordinary_count + include_full):
                # Same insertion order and tie-breaking as Python.
                next_unit = lower+offset if offset < ordinary_count else full_next'''
    src = replace_one(src, old, new)
    src = replace_one(src, '        next_costs, next_predecessors = {}, {}', '''        hard_due = (minimum_soc_targets is not None and hard_target_indices is not None
                    and index in hard_target_indices and index not in target_due_indices)
        limited_grid = minimum_soc_targets is not None or grid_charge_caps is not None
        preserve_minimum_buy = bool(economic_target_selection or preserve_buy_alternatives)
        pv_first = minimum_soc_targets is not None or bool(economic_target_selection)
        forbid_reserve = bool(forbid_reserve_grid_load)
        next_costs, next_predecessors = {}, {}''')
    a = src.index('        for current_unit, accumulated in costs.items():')
    b = src.index('        if not next_costs:',a)
    hot = src[a:b]
    for old,new in [('eta_c','charge_eff'),('eta_d','discharge_eff'),
                    ('minimum_grid_charge_kwh','minimum_charge'),
                    ('degradation','degradation_value'),('min_margin','margin_value')]:
        import re
        hot = re.sub(r'\b'+old+r'\b',new,hot)
    hot=replace_one(hot,'(economic_target_selection or preserve_buy_alternatives)','preserve_minimum_buy')
    hot=replace_one(hot,'(minimum_soc_targets is not None or grid_charge_caps is not None)','limited_grid')
    hot=replace_one(hot,'if forbid_reserve_grid_load and not','if forbid_reserve and not')
    hot=replace_one(hot,'''(minimum_soc_targets is not None and hard_target_indices is not None
                        and index in hard_target_indices and index not in target_due_indices
                        and next_unit < requested_target_unit)''','''(hard_due and next_unit < requested_target_unit)''')
    hot=replace_one(hot,'(minimum_soc_targets is not None or economic_target_selection)','pv_first')
    # Avoid arithmetic on a boxed value, while preserving the original
    # comparison tolerance and dictionary insertion order for equal costs.
    hot=replace_one(hot,'''                if next_unit not in next_costs or total < next_costs[next_unit]-1e-10:
                    next_costs[next_unit] = total''','''                if next_unit in next_costs:
                    old_cost = next_costs[next_unit]
                    if not total < old_cost-1e-10:
                        continue
                if True:
                    next_costs[next_unit] = total''')
    src=src[:a]+hot+src[b:]
    return ('# cython: language_level=3, annotation_typing=False, binding=True\n'
            'import math\nfrom planner_validation_service import strict_database_bool\n\n'
            + f'BACKEND_ABI = {BACKEND_ABI!r}\nSOURCE_SHA256 = {source_fingerprint(CORE)!r}\n\n'
            + helper + '\n\n' + src + '\n')

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=CORE)
    args = parser.parse_args()
    build = Path(__file__).resolve().parent / ".build"
    build.mkdir(exist_ok=True)
    source = build/"planner_dispatch_cython.pyx"
    source.write_text(generate())
    extension = Extension("planner_dispatch_cython", [str(source)],
                          extra_compile_args=["-O3","-ffp-contract=off","-fno-fast-math"])
    setup(name="ems-gpt-cython-experiment", ext_modules=cythonize([extension],
          compiler_directives={"language_level":3,"annotation_typing":False,"binding":True}),
          script_args=["build_ext","--build-lib",str(args.output.resolve()),
                       "--build-temp",str(build/"temp")])

if __name__ == "__main__":
    main()
