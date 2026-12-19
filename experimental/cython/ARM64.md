# ARM64 experiment and validation for 0.41.0

GitHub branch: experiment/cython-arm64-20261219, based exactly on PR #268
(d6916662c80bcfce47b619efdbc56df22b4d51c2).
The experimental branch retains the original addon version. Release 0.41.0
includes the validated optimizer; do not install the experiment branch.
The native builder stage compiles the solver on the target architecture
using Alpine / CPython 3.13, then copies only the extension into the runtime.
The optional absolute source fingerprint covers the dispatch source, physical
load helper and input validators. No compiler or Cython dependency in runtime.

Add-on option `planner_optimizer_backend`:
- `auto`: use native module only after successful import, ABI, fingerprint,
  signature and exact small startup comparison. Otherwise retain Python.
- `python`: no native import at all; rollback on next add-on restart.

Backend name/reason are recorded in planner diagnostic payload and log.
Actual dispatch never catches native exceptions to retry another backend:
especially deadline and physical infeasibility must remain authoritative.
A fatal native signal cannot be handled by a Python exception; the forced
Python option is a recovery path. No new database columns or policy changes.

CI runs on ubuntu-24.04-arm, builds local Docker images (nothing pushed to
a registry), checks native import and forced Python, runs full regression,
400 edge-case comparisons, compares all 108 policy scenarios across six jobs,
and checks a Python-only image. Native ARM64 host is not Raspberry Pi 5;
wall time on the actual HA+MariaDB installation remains unmeasured.


## Native ARM64 results (2026-12-19)

[CI run 50501525404](https://github.com/olo257/ems-gpt-core/actions/runs/50501525404)
completed all six jobs. 108/108 exact policy outputs and stages, zero audit
violations; 108/108 faster. Total CPU: 366.093693488 s versus 39.002605668 s
(9.39×, 89.35% reduction). Peak individual CPU: 16.2667 s versus 1.3511 s.
540 tests passed with Cython; 539 passed and 1 skipped on the Python-only
image; 400 edge cases identical (158 feasible, 242 identical rejections).
Forced Python and missing-module fallback were verified in the final image.
Peak RSS for one demanding winter case: 53,364 versus 80,452 KiB.
No difference in purchase cost, export revenue, SOC or final plan.
