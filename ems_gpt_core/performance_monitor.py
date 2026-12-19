"""Bounded, read-only process monitoring independent of planner/database locks."""
from collections import deque
from pathlib import Path
import logging
import math
import threading
import time


def read_rss_mib():
    try:
        for line in Path("/proc/self/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return round(int(line.split()[1]) / 1024, 2)
    except (OSError, ValueError, IndexError):
        pass
    return None


def read_system_cpu():
    try:
        values = [int(x) for x in Path("/proc/stat").read_text().splitlines()[0].split()[1:9]]
        return sum(values), values[3] + values[4]
    except (OSError, ValueError, IndexError):
        return None


def read_system_ram_pct():
    try:
        values = dict((line.split(":")[0], int(line.split()[1]))
                      for line in Path("/proc/meminfo").read_text().splitlines()
                      if line.startswith(("MemTotal:", "MemAvailable:")))
        return round(100 * (1 - values["MemAvailable"] / values["MemTotal"]), 1)
    except (OSError, ValueError, IndexError, KeyError, ZeroDivisionError):
        return None


class PerformanceMonitor:
    INTERVAL = 5
    RETENTION_HOURS = 48
    MAX_POINTS = 240

    def __init__(self, backend, *, wall=time.time, monotonic=time.monotonic,
                 cpu=time.process_time, rss=read_rss_mib, system_cpu=read_system_cpu,
                 system_ram=read_system_ram_pct):
        self.backend = dict(backend)
        self.wall, self.monotonic, self.cpu = wall, monotonic, cpu
        self.rss, self.system_cpu, self.system_ram = rss, system_cpu, system_ram
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._samples = deque(maxlen=self.RETENTION_HOURS * 3600 // self.INTERVAL + 1)
        self._previous = None
        self._last_plan = None
        self._thread = None
        self.started_at = self.wall()

    def sample(self):
        stamp, mono, cpu = self.wall(), self.monotonic(), self.cpu()
        rss, sys_cpu, sys_ram = self.rss(), self.system_cpu(), self.system_ram()
        with self._lock:
            percent = system_percent = None
            if self._previous is not None:
                old_mono, old_cpu, old_system = self._previous
                if mono > old_mono and cpu >= old_cpu:
                    percent = round(100 * (cpu - old_cpu) / (mono - old_mono), 2)
                if old_system and sys_cpu:
                    total = sys_cpu[0] - old_system[0]
                    idle = sys_cpu[1] - old_system[1]
                    if total > 0 and 0 <= idle <= total:
                        system_percent = round(100 * (total - idle) / total, 2)
            self._previous = (mono, cpu, sys_cpu)
            self._samples.append((stamp, percent, rss, system_percent, sys_ram))
            cutoff = stamp - self.RETENTION_HOURS * 3600
            while self._samples and self._samples[0][0] < cutoff:
                self._samples.popleft()

    def start(self):
        if self._thread is not None:
            return
        def loop():
            while not self._stop.is_set():
                try:
                    self.sample()
                except Exception:
                    logging.getLogger(__name__).exception("performance sample failed")
                self._stop.wait(self.INTERVAL)
        self._thread = threading.Thread(target=loop, name="performance-monitor", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1)

    def record_plan(self, duration_s, status):
        with self._lock:
            self._last_plan = {"finished_at": self.wall(), "duration_s": round(duration_s, 3),
                               "status": str(status)}

    def snapshot(self, hours=1):
        if hours not in (1, 6, 24, 48):
            raise ValueError("invalid performance range")
        now = self.wall()
        cutoff = now - hours * 3600
        with self._lock:
            samples = [s for s in self._samples if cutoff <= s[0] <= now]
            last_plan = dict(self._last_plan) if self._last_plan is not None else None
        latest = samples[-1] if samples else None
        # The chart reports peaks of sampled intervals rather than hiding spikes
        # in averages. Fixed time buckets preserve gaps in the sampling history.
        bucket_seconds = max(self.INTERVAL, math.ceil(hours * 3600 / self.MAX_POINTS))
        buckets = {}
        for stamp, cpu, rss, _, _ in samples:
            index = int((stamp - cutoff) // bucket_seconds)
            # If a sample lands exactly at the range end, keep it in the final bucket.
            index = min(index, self.MAX_POINTS - 1)
            bucket = buckets.setdefault(index, [None, None, stamp])
            for i, value in enumerate((cpu, rss)):
                if value is not None:
                    bucket[i] = value if bucket[i] is None else max(bucket[i], value)
            bucket[2] = stamp
        points = [{"timestamp": stamp, "cpu_pct": cpu, "rss_mib": rss}
                  for _, (cpu, rss, stamp) in sorted(buckets.items())]
        return {
            "backend": dict(self.backend),
            "monitor_started_at": self.started_at, "range_hours": hours,
            "from": cutoff, "to": now, "sample_interval_s": self.INTERVAL,
            "bucket_seconds": bucket_seconds, "sample_count": len(samples),
            "latest": (dict(zip(("timestamp", "cpu_pct", "rss_mib", "system_cpu_pct",
                                  "system_ram_pct"), latest)) if latest else None),
            "last_plan": last_plan, "points": points,
        }
