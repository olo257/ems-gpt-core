from planner_backend_service import select_optimizer
LABELS=("cython_v1","cython_v2")
def select(label):
    backend=select_optimizer(label)
    if backend.name!=label or backend.reason!="NATIVE_VALIDATED":
        raise RuntimeError(f"unexpected backend {backend}")
    return backend.solver
