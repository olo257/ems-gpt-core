"""ctypes boundary for the independently implemented C kernel."""
import ctypes as c
from pathlib import Path
D="capacity step unit_kwh eta_c eta_d degradation margin buy_price sell_price surplus deficit floor_pct required_pct max_grid minimum_buy minimum_charge physical_residual"
I="first last max_up max_down required requested grid_cap pv_only_up pv_upper discharge_upper full_up volume_cap grid_allowed sell_allowed economic_feed full_volume required_present preserve_minimum_buy limited_grid forbid_reserve hard_due pv_first"
class Slot(c.Structure):
    _fields_=[(k,c.c_double) for k in D.split()]+[(k,c.c_int) for k in I.split()]
lib=c.CDLL(str(Path(__file__).with_name("libems_dense.so")))
fn=lib.ems_dense_step
fn.argtypes=[c.POINTER(Slot),c.POINTER(c.c_double),c.POINTER(c.c_uint16),c.c_int,
             c.POINTER(c.c_double),c.POINTER(c.c_uint16),c.POINTER(c.c_int16)]
fn.restype=c.c_int
def advance(params,cost,order,count,next_cost,next_order,pred):
    p=Slot(*params)
    n=len(cost)
    if not (0<=count<=n and 0<=p.last<n and len(order)==len(next_cost)==len(next_order)==len(pred)==n):
        raise ValueError("invalid dense buffers")
    return fn(c.byref(p),(c.c_double*n).from_buffer(cost),(c.c_uint16*n).from_buffer(order),count,
              (c.c_double*n).from_buffer(next_cost),(c.c_uint16*n).from_buffer(next_order),
              (c.c_int16*n).from_buffer(pred))
