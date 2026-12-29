# Cython V2 required parity gate

All pull requests targeting main run classification, existing fingerprint preflight,
and the final parity-gate. Only explicitly listed neutral paths may skip the
six native ARM64 matrix jobs. Unknown paths, empty diffs, mixed changes, benchmark
inputs, Python modules, build files and CI changes require the full matrix.
Git errors block the gate. Manual dispatch and existing migration branch pushes
always run the full benchmark. The tested PR merge tree is compared to the base
SHA without rename detection. The gate checks classification, preflight and
matrix results; when required it validates all 108 cases / 324 backend results
using the existing report validator and the current tested revision.

## Administrator procedure (not performed by this change)

After validating this workflow and merging it by separate approval, open Settings
> Rules > Rulesets > Protect main (22903308). Keep existing rules. Add Require
status checks to pass, select the exact parity-gate check emitted by GitHub
Actions (verify source app and context in a real PR), and require branches to
be up to date. Do not add bypass actors. Verify on a neutral PR and an affected
PR; test failure on a disposable branch before relying on enforcement.
Restrict modifications of workflow/classifier/gate and their tests through
review policy (e.g. CODEOWNERS and required owner review where available).
A PR able to rewrite its own gate is not a tamper-proof security boundary.
Do not enable a required check before the always-running workflow is available
on main. If merge queue is introduced, add and verify merge_group support first.
No fingerprint update or relaxation is authorized here.
