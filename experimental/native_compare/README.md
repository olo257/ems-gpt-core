# Experimental comparison – not connected to production

Pinned reference: EMS-GPT Core 0.41.2, main commit
`85a3d192c9f7a998daf3fc3b8212af7def2b37eb`.

* **cython_v1**: existing production Cython builder and solver, unmodified.
* **cython_v2**: independent native Cython transition kernel, contiguous typed
  cost/order/backpointer buffers, no boxed objects during transitions.
* **c_native**: independent ISO C transition kernel compiled as a shared library;
  ctypes bridge and the identical Python normalization/control/result wrapper.
  This is a C optimizer kernel, not a rewrite of the database/scheduler/PPD.
* Both dense variants keep frontier insertion order for deterministic tie
  breaks. Store a signed 16-bit predecessor index per slot/state (width at
  most 2001), reconstruct only the chosen trajectory; the common wrapper is
  mechanically generated from the pinned Python reference. Invalid dimensions
  and nonfinite/unsafe kernel scalar inputs are rejected, not silently switched
  to another backend. Do not select either candidate in a production build.

Run on Linux, using Cython 3.1.6 and setuptools 80.9.0:

```bash
(cd ems_gpt_core && python build/planner_cython.py --output .)
(cd experimental/native_compare && python generate_driver.py &&
 python setup.py build_ext --inplace &&
 gcc -shared -fPIC -O3 -ffp-contract=off -fno-fast-math native_kernel.c -o libems_dense.so)
python experimental/native_compare/validate.py
python experimental/native_compare/benchmark.py --offset 0 --limit 108 --output benchmark.json
for variant in cython_v1 cython_v2 c_native; do
  python experimental/native_compare/repeat.py "$variant"
done
```

All benchmarks are synthetic, use a 15 kWh / 5 kW battery and 0.1 percentage
point SOC step, compare exact full results and stages plus safety audits in
108 seasonal 24/48-hour policy scenarios. Fresh subprocess per scenario and
variant; time excludes imports, process creation and database. RSS is Linux
process RSS (not container cgroup memory); reset the process HWM where supported.
The 1000-repeat probe uses a short 12-slot horizon with fixed inputs and
measures idle RSS after deletion/GC. 400 seeded edge cases and deadline checks
compare exact Python outputs/errors/evidence. Native ARM64 Linux hosted
runner is not a Raspberry Pi 5, so hardware-specific absolute times cannot
be claimed. No HA calls, no deployment, no tag, no release, no default change.
