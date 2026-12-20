def select(label):
    if label=="cython_v1":
        from planner_dispatch_cython import optimize_energy_horizon
        return optimize_energy_horizon
    from dense_driver import make_solver
    if label=="cython_v2":
        from array_kernel import advance
    elif label=="c_native":
        from native_bridge import advance
    else:
        raise ValueError(label)
    return make_solver(advance)
LABELS=("cython_v1","cython_v2","c_native")
