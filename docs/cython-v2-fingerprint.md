# Cython V2 fingerprint approval

The production generator's pinned source SHA-256 and ABI checks remain authoritative.
Preflight is read-only and uses the same source_fingerprint and generate functions.
The manifest records exact bytes of all three sources, not semantic equivalence.
Run from the repository root:

```sh
PYTHONPATH=ems_gpt_core python ems_gpt_core/build/check_planner_cython_v2.py
git diff <reference_commit> -- ems_gpt_core/planner_dispatch_service.py ems_gpt_core/planner_soc_service.py ems_gpt_core/planner_validation_service.py
```

On mismatch, stop. Review the diff, the generator's structural replacements, native
kernel, ABI and startup validation. Never auto-refresh the pin or bypass the guard.
With explicit approval, prepare a candidate pin and matching per-file SHA-256
manifest in an isolated branch; reference_commit must identify the reviewed source
revision. Compute the aggregate using source_fingerprint (not concatenated hex
digests). Run preflight, negative tests and the complete native ARM64 workflow.
The parity gate must pass all 108 ordered cases for Python, V1 and V2, exact
results and checkpoints, zero audit errors, and all existing regression, fallback,
edge/deadline and memory tests. Review CPU/RSS and any regression before approval.
Record the candidate SHA, workflow run URL, manifest and reviewer decision.
Any code change invalidates the run; rerun on the final candidate SHA.
Do not merge or publish without explicit maintainer approval. Configure the
parity-gate job as a required status check separately if repository policy permits;
the workflow alone cannot enforce branch protection against privileged merges.
