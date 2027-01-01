"""Minute-aligned HA capture and durable FIFO SQL writer; never synthesize samples."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import sqlite3
import threading
from contextlib import closing, contextmanager

MINUTE = timedelta(minutes=1)
QUARTER = timedelta(minutes=15)
OFFSET = 3
LAST_START = 40
CAPACITY = 1440


def utc(t):
    if t.tzinfo is None:
        raise ValueError("timezone-aware capture required")
    return t.astimezone(timezone.utc)


def minute(t):
    return utc(t).replace(second=0, microsecond=0)


class Outbox:
    """One local file, atomic inserts/deletes; no SQL or network under its lock."""
    def __init__(self, path, capacity=CAPACITY):
        self.path, self.capacity = Path(path), capacity
        self.lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as c:
            c.execute("CREATE TABLE IF NOT EXISTS pending (minute TEXT PRIMARY KEY, captured TEXT NOT NULL, states TEXT NOT NULL)")

    @contextmanager
    def connection(self):
        with self.lock, closing(sqlite3.connect(self.path, timeout=2)) as c, c:
            yield c

    def append(self, target, captured, states):
        target, captured = utc(target), utc(captured)
        if target != minute(captured):
            raise ValueError("capture must belong to target minute")
        with self.connection() as c:
            if c.execute("SELECT 1 FROM pending WHERE minute=?", (target.isoformat(),)).fetchone():
                return
            n = c.execute("SELECT COUNT(*) FROM pending").fetchone()[0]
            if n >= self.capacity:
                raise RuntimeError("OUTBOX_FULL")
            c.execute("INSERT OR IGNORE INTO pending VALUES (?,?,?)",
                      (target.isoformat(), captured.isoformat(), json.dumps(states, allow_nan=False)))

    def peek(self):
        with self.connection() as c:
            r = c.execute("SELECT minute,captured,states FROM pending ORDER BY minute LIMIT 1").fetchone()
        return (datetime.fromisoformat(r[0]), datetime.fromisoformat(r[1]), json.loads(r[2])) if r else None

    def acknowledge(self, target):
        with self.connection() as c:
            c.execute("DELETE FROM pending WHERE minute=?", (target.isoformat(),))

    def view(self):
        with self.connection() as c:
            n, oldest = c.execute("SELECT COUNT(*),MIN(minute) FROM pending").fetchone()
        return n, datetime.fromisoformat(oldest) if oldest else None


class MinuteCollector:
    def __init__(self, *, collect, persist, outbox, state, lock, log, options, zone,
                 db=None, clock=lambda:datetime.now(timezone.utc), stop=None):
        self.collect, self.persist, self.outbox = collect, persist, outbox
        self.state, self.lock, self.log, self.options, self.zone = state, lock, log, options, zone
        self.db, self.clock, self.stop = db, clock, stop or threading.Event()
        self.last_target = None
        self.inflight = None
        self.last_coverage = None
        self.info = dict(contract="CORE_MINUTE_COLLECTOR_V1", state="STARTING",
                         last_attempt_utc=None, last_capture_utc=None, last_commit_utc=None,
                         last_committed_capture_utc=None, capture_error=None, writer_error=None,
                         missed_minutes=0, failed_minutes=0, pending_minutes=None,
                         oldest_pending_utc=None, consecutive_failures=0, coverage=None)
        self._publish()

    def _publish(self, **fields):
        with self.lock:
            self._publish_locked(**fields)

    def _publish_locked(self, **fields):
        self.info.update(fields)
        self.state["minute_collector"] = dict(self.info)
        self.state["last_telemetry_attempt"] = self.info["last_attempt_utc"]
        self.state["last_telemetry_success"] = self.info["last_committed_capture_utc"]
        self.state["telemetry_consecutive_failures"] = self.info["consecutive_failures"]

    def _queue_info(self):
        n, oldest = self.outbox.view()
        return dict(pending_minutes=n, oldest_pending_utc=oldest.isoformat() if oldest else None)

    def capture_tick(self):
        at = utc(self.clock())
        target = minute(at)
        seconds = (at-target).total_seconds()
        if seconds < OFFSET or self.last_target is not None and target <= self.last_target:
            return False
        # First opportunity only; no burst catchup and no backdated measurement.
        old = self.last_target
        self.last_target = target
        missed = max(0, int((target-old)/MINUTE)-1) if old else 0
        with self.lock:
            total = self.info["missed_minutes"] + missed
            failures = self.info["consecutive_failures"]
            failed = self.info["failed_minutes"]
            self.inflight = target
        self._publish(last_attempt_utc=at.isoformat(), missed_minutes=total, state="CAPTURING")
        try:
            if seconds > LAST_START:
                self._publish(missed_minutes=total+1, capture_error="MISSED_DEADLINE",
                              state="DEGRADED", consecutive_failures=failures+1)
                return False
            captured, states = self.collect()
            if minute(captured) != target:
                self._publish(missed_minutes=total+1, capture_error="CAPTURE_CROSSED_MINUTE",
                              state="DEGRADED", consecutive_failures=failures+1)
                return False
            valid = any(v is not None for v in states.values())
            with self.lock:
                self.outbox.append(target, captured, states)
                self._publish_locked(last_capture_utc=utc(captured).isoformat(),
                              capture_error=None if valid else "NO_HA_INPUT",
                              failed_minutes=self.info["failed_minutes"]+(not valid),
                              consecutive_failures=self.info["consecutive_failures"]+(not valid),
                              state="QUEUED", **self._queue_info())
            return valid
        except Exception as exc:
            self.log.warning("Core minute collector capture failure: %s", type(exc).__name__)
            self._publish(capture_error="OUTBOX_OR_CAPTURE_ERROR", state="DEGRADED",
                          failed_minutes=failed+1, consecutive_failures=failures+1)
            return False
        finally:
            with self.lock:
                self.inflight = None

    def writer_tick(self, limit=120):
        try:
            for _ in range(limit):
                if self.stop.is_set(): return
                entry = self.outbox.peek()
                if entry is None:
                    self._publish(writer_error=None, **self._queue_info())
                    break
                target, captured, states = entry
                # Restore ZoneInfo from ISO offset for DST-correct calendar metadata.
                local = utc(captured).astimezone(self.zone)
                valid = self.persist(local, states, idempotent=True)
                self.outbox.acknowledge(target)
                committed = utc(self.clock())
                fields = dict(writer_error=None,
                              **self._queue_info())
                if valid:
                    fields["last_commit_utc"] = committed.isoformat()
                    fields["last_committed_capture_utc"] = utc(captured).isoformat()
                    with self.lock:
                        # Old FIFO entries cannot clear a newer acquisition fault.
                        recent = self.info["last_capture_utc"] == utc(captured).isoformat()
                        if recent and self.info["capture_error"] is None:
                            fields.update(consecutive_failures=0, state="COLLECTING")
                        self._publish_locked(**fields)
                else:
                    # A prior process already wrote this minute or the sample had no inputs.
                    self._publish(state="DEGRADED", **fields)
        except Exception as exc:
            self.log.warning("Core minute SQL writer retry: %s", type(exc).__name__)
            self._publish(writer_error="SQL_OR_OUTBOX_ERROR", state="RETRYING")
        self.check_coverage()

    def check_coverage(self):
        if self.db is None: return
        at = utc(self.clock())
        if self.last_coverage is not None and at-self.last_coverage < MINUTE: return
        self.last_coverage = at
        end = minute(at)
        start = end-timedelta(hours=1)
        try:
            counts = read_minute_counts(self.db, start, end)
            missing = [(start+i*MINUTE).isoformat() for i in range(60) if start+i*MINUTE not in counts]
            self._publish(coverage=dict(checked_at_utc=at.isoformat(), window_start_utc=start.isoformat(),
                window_end_utc=end.isoformat(), expected_minutes=60, written_minutes=len(counts),
                missing_minutes=len(missing), duplicate_minutes=sum(n>1 for n in counts.values()),
                missing_minute_utc=missing, error=None))
        except Exception:
            self._publish(coverage=dict(checked_at_utc=at.isoformat(), error="SQL_READ_ERROR"))

    def health(self):
        """Read committed-capture freshness, not the heartbeat or a late SQL commit."""
        at = utc(self.clock())
        with self.lock:
            info = dict(self.info)
            stamp = info["last_committed_capture_utc"]
            age = (at-datetime.fromisoformat(stamp)).total_seconds() if stamp else None
            degraded = int(self.options.get("telemetry_degraded_seconds",120))
            stale = int(self.options.get("telemetry_stale_seconds",300))
            ok = age is not None and 0 <= age < min(90, degraded, stale) and not (
                info["capture_error"] or info["writer_error"] or info["state"] in {"DEGRADED","RETRYING"})
            readiness = "READY" if ok else "STALE_TELEMETRY" if age is None or age >= stale else "DEGRADED"
            self.state.update(telemetry_age_seconds=round(age,1) if age is not None else None,
                              ha_input="CONNECTED" if ok else "STALE" if readiness=="STALE_TELEMETRY" else "DEGRADED",
                              readiness=readiness)
        return bool(ok), dict(age=age, readiness=readiness)

    def closure_cutoff(self):
        """Hold closed-quarter materialization until its real captured rows commit."""
        with self.lock:
            inflight = self.inflight
        try:
            _, oldest = self.outbox.view()
        except Exception:
            # Unknown queue: do not close quarters based on potentially incomplete inputs.
            return None, False
        pending = [x for x in (oldest, inflight) if x is not None]
        if not pending: return None, True
        t = min(pending).astimezone(self.zone)
        return t.replace(minute=t.minute//15*15, second=0, microsecond=0).replace(tzinfo=None), True

    def capture_loop(self):
        while not self.stop.is_set():
            self.capture_tick()
            self.stop.wait(.5)

    def writer_loop(self):
        while not self.stop.is_set():
            self.writer_tick()
            self.stop.wait(2)


def read_minute_counts(db, start, end):
    """Bounded UTC slot query, including DST-local identity."""
    if not start < end <= start+timedelta(days=1):
        raise ValueError("coverage range")
    with db() as conn, conn.cursor() as c:
        c.execute("""SELECT slot_start_utc,slot_start_local,captured_at
            FROM ems_gpt_telemetry_snapshots WHERE slot_start_utc >= %s AND slot_start_utc < %s LIMIT 3001""",
            ((start.replace(minute=start.minute//15*15)).replace(tzinfo=None), end.replace(tzinfo=None)))
        rows = c.fetchall()
    if len(rows)>3000:
        raise ValueError("minute rows exceed bound")
    counts = {}
    for r in rows:
        if any(r[k] is None for k in ("slot_start_utc","slot_start_local","captured_at")): continue
        elapsed = r["captured_at"]-r["slot_start_local"]
        if not timedelta(0) <= elapsed < QUARTER: continue
        stamp = r["slot_start_utc"].replace(tzinfo=timezone.utc)+elapsed
        m = minute(stamp)
        if start <= m < end:
            counts[m] = counts.get(m, 0)+1
    return counts
