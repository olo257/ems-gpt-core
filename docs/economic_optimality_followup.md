# Economic optimality follow-up (research only)

Pinned production baseline 0.41.3; no planner, fingerprint or HA changes.
The former reference mixed relaxed constraints with a conditional comparison.
The new model fixes the selected stage's BUY/SELL/GRID_FEED permissions,
quantized SOC, terminal SOC, full-volume charge cap, required floor and target.
It enforces PV priority, native load priority, conversion/power/site limits
and negative-price export restrictions independently of the optimizer.

The MILP does **not** solve endogenous inventory/FIFO or the global staged
policy: it reports a conditional dispatch optimum/bound. The separate audit
recalculates weighted battery cost for GRID_FEED, FIFO of new grid purchases,
direct grid-load sale losses, BUY volume and PV headroom. It flags candidates
failing these contracts even if cheaper. Initial inventory in synthetic cases
is explicitly assumed; FIFO new purchases excludes untracked initial lots.
A timeout or nonzero gap is not a certified optimum.

The joint experiment is a bounded no-battery-sale search over two feed
candidate groups and neutral BUY permissions. It replays selected targets,
rejects independently invalid candidates and compares against the same or
higher terminal SOC. This is not a proposed production change. PV headroom
is reported per surplus slot; a full battery before PV is not inherently wrong
when PV can be sold profitably. The full empirical benefit requires backtests.

Run:
- python -m unittest discover -s benchmarks -p test_economic_constraints.py
- python benchmarks/economic_followup.py --limit 24 --stride 24 --joint --output results/sample.json
- historical: use --limit 0 --real-data PATH --joint with an existing
  closed-slot capture accepted by planner_performance.real_cases (15% reserve,
  SOC >=15%). This is perfect foresight, not a live forecast backtest;
  initial inventory cost is unknown, not fabricated. Keep private captures
  outside Git. No history is bundled.
- CI runs 576 x86 cases and 24 matched ARM64 Cython V2 cases. The native
  extension is in /app and PYTHONPATH includes /app; no fallback is accepted.
  The summary verifies artifact counts, planner audits and dispatch hash parity.
