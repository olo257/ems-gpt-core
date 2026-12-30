"""Read-only, identical Core/HP presentation contract for canonical temperatures."""
from datetime import datetime, timedelta, timezone
from math import isfinite

UTC = timezone.utc
SLOT = timedelta(minutes=15)
GRACE = timedelta(minutes=2)
SOURCE = "HA_RECORDER_TIME_WEIGHTED_V1"
ESTIMATED_SOURCE = "NEIGHBOR_MEAN_15M_V1"
TABLE = "ems_gpt_core_temperature_15"
CONTRACT = "CORE_TEMPERATURE_VIEW_V1"
LIMITS = {"room": (-5, 55), "outdoor": (-50, 55)}


def utc(value):
    # MariaDB DATETIME columns are defined as UTC, not wall-clock time.
    if not isinstance(value, datetime):
        raise ValueError("invalid timestamp")
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def floor(value):
    return value.replace(minute=value.minute // 15 * 15, second=0, microsecond=0)


def iso(value):
    return value.isoformat() if value is not None else None


def read_temperature_view(db, cutover, entities, now, timezone_name="Europe/Warsaw"):
    """Report due UTC quarters, distinguishing direct and estimated values. No mutation.

    Late publication (>15 min after quarter end) is evidence of delayed
    availability, not proof of the cause or of a new physical sensor report.
    """
    now = utc(now)
    cutover = utc(cutover) if cutover is not None else None
    end = floor(now - GRACE)
    start = max(cutover, end - timedelta(hours=24)) if cutover else end
    start = min(start, end)
    expected = int((end - start) / SLOT)
    channels = {
        key: {"entity_id": entities.get(key), "latest": None, "expected": expected,
              "available": None, "missing": None, "late": None, "estimated": None}
        for key in LIMITS
    }
    out = {
        "contract": CONTRACT, "source": SOURCE, "checked_at_utc": iso(now), "timezone": timezone_name,
        "cutover_utc": iso(cutover), "window_start_utc": iso(start) if expected else None,
        "window_end_utc": iso(end) if expected else None,
        "expected_slot_start_utc": iso(end - SLOT) if expected else None,
        "expected_quarters": expected, "channels": channels, "quarters": [],
        "status": "LEGACY" if cutover is None else "WAITING",
        "recovery_status": "NOT_APPLICABLE",
    }
    if cutover is None or not expected:
        return out
    # Active time range, even if a database read fails. Do not equate loss
    # of access with known zero records or reuse data cached in HP.
    try:
        if not all(isinstance(entities.get(k), str) and entities[k] for k in LIMITS) or entities["room"] == entities["outdoor"]:
            raise ValueError("invalid temperature mapping")
        with db() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT entity_id,slot_start_utc,temperature_c,recorded_at_utc,source FROM " + TABLE +
                " WHERE entity_id IN (%s,%s) AND source IN (%s,'NEIGHBOR_MEAN_15M_V1') AND slot_start_utc >=%s AND slot_start_utc <%s",
                (entities["room"], entities["outdoor"], SOURCE,
                 start.replace(tzinfo=None), end.replace(tzinfo=None)),
            )
            rows = cur.fetchall()
        by_slot = {}
        by_entity = {entities[k]: k for k in LIMITS}
        for row in rows:
            source = row.get("source", SOURCE)
            if source not in (SOURCE, ESTIMATED_SOURCE):
                continue
            key = by_entity.get(row["entity_id"])
            if key is None:
                continue
            t, published = utc(row["slot_start_utc"]), utc(row["recorded_at_utc"])
            if not (start <= t < end and t == floor(t) and t + SLOT <= published <= now):
                continue
            raw = row["temperature_c"]
            if isinstance(raw, (bool, str, bytes)) or raw is None:
                continue
            value = float(raw)
            lo, hi = LIMITS[key]
            if not isfinite(value) or not lo <= value <= hi:
                continue
            by_slot.setdefault(t, {})[key] = {
                "value_c": value, "slot_start_utc": iso(t), "recorded_at_utc": iso(published),
                "late": published > t + 2 * SLOT, "source": source,
                "estimated": source == ESTIMATED_SOURCE,
            }
        for key, channel in channels.items():
            present = [v[key] for t, v in sorted(by_slot.items()) if key in v]
            channel.update(latest=present[-1] if present else None, available=len(present),
                           missing=expected-len(present), late=sum(v["late"] for v in present),
                           estimated=sum(v["estimated"] for v in present))
        for i in range(expected):
            t = start + i * SLOT
            out["quarters"].append({"slot_start_utc": iso(t), **{k: by_slot.get(t, {}).get(k) for k in LIMITS}})
        gaps = any(c["missing"] for c in channels.values())
        out.update(status="GAPS" if gaps else "OK",
                   recovery_status="GAPS_REMAIN" if gaps else "NO_GAPS")
    except Exception:
        # Diagnostic endpoint only; do not expose SQL, credentials, or
        # fabricated coverage when a connection/permission/row fault occurs.
        out.update(status="UNAVAILABLE", recovery_status="UNKNOWN", quarters=[])
        for channel in channels.values():
            channel.update(latest=None, available=None, missing=None, late=None, estimated=None)
    return out
