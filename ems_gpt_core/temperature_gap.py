"""Conservative evidence gate for recovering a closed temperature quarter.

Keep identical in Core and HP. Times are integer milliseconds UTC. An old
valid boundary does not expire. Only explicit, internally bracketed
availability gaps are eligible; unknown numeric/unit errors are not.
"""
from math import isfinite
from statistics import mean

AVAILABILITY_STATES = frozenset(("unavailable", "unknown"))
MAX_GAP_MS = 120_000
FIVE_MS = 300_000
QUARTER_MS = 3 * FIVE_MS
EPSILON = 1e-6


def numeric(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


def constant_gap_candidate(events, start):
    """Return the common observed value only with a fully bracketed short gap."""
    end = start + QUARTER_MS
    boundary = [v for t, v in events if t <= start]
    if not boundary or not numeric(boundary[-1]):
        return None
    original = boundary[-1]
    gap_start = None
    total = 0
    recovered = False
    for t, v in events:
        if not start < t < end:
            continue
        if isinstance(v, str) and v in AVAILABILITY_STATES:
            if gap_start is None:
                gap_start = t
            continue
        if not numeric(v) or abs(v - original) > EPSILON:
            return None
        if gap_start is not None:
            duration = t - gap_start
            if duration <= 0:
                return None
            total += duration
            if total > MAX_GAP_MS:
                return None
            gap_start = None
            recovered = True
    return original if recovered and gap_start is None else None


def bridge_constant_quarter(events, start, stats):
    """All three native 5-min mean/min/max must confirm the same temperature."""
    anchor = constant_gap_candidate(events, start)
    if anchor is None:
        return None
    means = []
    for i in range(3):
        triple = stats.get(start + i * FIVE_MS)
        if not isinstance(triple, (tuple, list)) or len(triple) != 3:
            return None
        avg, lo, hi = triple
        if (not all(numeric(v) and abs(v - anchor) <= EPSILON for v in triple)
                or lo > avg + EPSILON or avg > hi + EPSILON or lo > hi):
            return None
        means.append(avg)
    return mean(means)
