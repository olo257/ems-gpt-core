# Published optimizer evidence (Core 0.41.7)

This addition is diagnostic only. The existing schema-v1 JSON gains optional
`publication_evidence` and `runtime_provenance` objects. No database upgrade,
new grants, planner policy/fingerprint modification, PPD changes or actuation.
Older archives are unchanged and cannot retrospectively acquire a selected-call
identity.

After the plan transaction commits, the planner passes the exact optimization
result object used in the published slot writes to the trace. Successful calls
are tracked by object identity, with strong references until post-commit
selection to avoid identity reuse. Deliberately do not infer selection from
the last call, equal costs, or equal flow arrays. References are released when
the diagnostic is generated. This adds bounded retention of solver result
objects during a planning attempt, not a second solver execution.
Only the policy's known `effective_required_soc_pcts` augmentation matching
the bound `required_soc_pcts` input is permitted. Other mutation fails closed.

A unique link requires an OK call, matching number of rows and flows, successful
database commit, published row count equal to expected slot count, and matching
published result run ID and row count. The marker contains the exact sequence,
stage, run ID and count, plus SHA-256 of canonical JSON for the four fields
sequence, stage, optimizer_inputs and optimizer_result. Canonicalization uses the
same JSON conversion as existing trace persistence; ASCII escapes are disabled,
keys sorted, separators comma/colon, non-finite numbers rejected. If evidence
cannot be obtained the plan remains committed and the marker is UNAVAILABLE.
Non-published attempts never expose a LINKED marker.

The startup runtime descriptor hashes sorted Python source file names and bytes
in the application's runtime directory (name + NUL + unsigned 8-byte big-endian
length + bytes), and the actual selected solver module file. For Cython V2 also hash its loaded native kernel separately. It records app and
planner version, backend, architecture and Python version. This is a declared
runtime artifact fingerprint, not a signed build or whole-container/dependency
identity. No complete configuration or credentials are collected; existing
bound optimizer arguments remain the source of physical/economic parameters.

This identifies the solver call used to publish the dispatch and its inputs.
It does not prove that all downstream rounded SQL fields equal the solver
result, does not capture separate finalized PPD flows or actual meter
measurements, and does not prove optimality or savings. Those require subsequent
independent evidence. Existing schema-v1 consumers may ignore the two fields.

## Committed flow projection (0.41.8)
After successful commit and a unique selected optimizer link, a separate read
of ems_gpt_slots selects only published, accepted rows for the same run ID,
ordered by slot_start_utc (maximum 288, with 289 as overflow sentinel).
Seven fields are recorded: start and end SOC; BUY, SELL, internal charge,
internal discharge and PV-to-battery energy. The SHA-256 binds run ID, selected
optimizer digest and the actual database projection. This is not a copy of
inferred stage rows. Superseded/partial/failed read is explicitly unavailable;
the already committed plan is not changed. The HP reader checks the horizon
and rounding to 2 SOC decimals and 6 energy decimals independently.
The planner diagnostics UI shows capture, not independent correctness.
No PPD allocation, realized cost, whole-plan equality or optimality claimed.
