# ARM64 candidate — no release or deployment

GitHub branch: experiment/cython-arm64-20261219, based exactly on PR #268
(d6916662c80bcfce47b619efdbc56df22b4d51c2).
The addon version is unchanged; do not install this branch in production.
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
