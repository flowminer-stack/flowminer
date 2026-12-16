"""Leave a trace when the container runs short of memory or dies.

The kernel kills a container that goes past its memory limit with SIGKILL.
The process gets no chance to log anything, and after Docker restarts the
container the OOMKilled flag is cleared, so nothing says why the API
stopped answering (S-024). Two things here make the cause readable:

* A sampler thread reads the container's memory every ``SAMPLE_SECONDS``
  from the cgroup files. It logs a warning at 85 percent of the limit and
  an error at 95 percent, and an error when the kernel's own OOM counter
  goes up (a worker child killed for memory shows up there).
* A small marker file on the upload volume records the last sample and
  whether the last run shut down cleanly. When a container starts and the
  marker from the run before says it did not shut down, the new process
  logs that, with the last memory reading, and counts it. ``make doctor``
  reads the count.

``docs/ops/memory.md`` explains how to read all of this.
"""

from __future__ import annotations

import atexit
import json
import logging
import os
import socket
import threading
import time
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

SAMPLE_SECONDS = 15.0
WARN_FRACTION = 0.85
CRITICAL_FRACTION = 0.95
# While memory stays above a threshold, repeat the log line this often.
REPEAT_SECONDS = 300.0
# Marker files of containers that were removed long ago are deleted.
MARKER_MAX_AGE_SECONDS = 30 * 24 * 3600

_CGROUP_V2 = Path("/sys/fs/cgroup")
_CGROUP_V1 = Path("/sys/fs/cgroup/memory")
# cgroup v1 reports "no limit" as a number close to 2**63.
_V1_UNLIMITED = 1 << 60


@dataclass(frozen=True)
class MemorySample:
    used_bytes: int
    limit_bytes: int | None
    oom_kills: int

    @property
    def fraction(self) -> float | None:
        if not self.limit_bytes:
            return None
        return self.used_bytes / self.limit_bytes


def _read_int(path: Path) -> int | None:
    try:
        text = path.read_text().strip()
    except OSError:
        return None
    if text == "max":
        return None
    try:
        return int(text)
    except ValueError:
        return None


def _read_keyed(path: Path) -> dict[str, int]:
    out: dict[str, int] = {}
    try:
        for line in path.read_text().splitlines():
            key, _, value = line.partition(" ")
            if value.strip().isdigit():
                out[key] = int(value)
    except OSError:
        pass
    return out


def read_memory(cgroup_v2: Path = _CGROUP_V2, cgroup_v1: Path = _CGROUP_V1) -> MemorySample | None:
    """The container's memory use and limit, or None outside a cgroup.

    Use is the working set, the figure ``docker stats`` shows: the cgroup's
    total minus file cache the kernel can drop. The cache fills with every
    file read and would otherwise look like pressure.
    """
    current = _read_int(cgroup_v2 / "memory.current")
    if current is not None:
        inactive = _read_keyed(cgroup_v2 / "memory.stat").get("inactive_file", 0)
        events = _read_keyed(cgroup_v2 / "memory.events")
        return MemorySample(
            used_bytes=max(current - inactive, 0),
            limit_bytes=_read_int(cgroup_v2 / "memory.max"),
            oom_kills=events.get("oom_kill", 0),
        )
    current = _read_int(cgroup_v1 / "memory.usage_in_bytes")
    if current is not None:
        inactive = _read_keyed(cgroup_v1 / "memory.stat").get("total_inactive_file", 0)
        limit = _read_int(cgroup_v1 / "memory.limit_in_bytes")
        if limit is not None and limit >= _V1_UNLIMITED:
            limit = None
        events = _read_keyed(cgroup_v1 / "memory.oom_control")
        return MemorySample(
            used_bytes=max(current - inactive, 0),
            limit_bytes=limit,
            oom_kills=events.get("oom_kill", 0),
        )
    return None


def container_started_at(proc: Path = Path("/proc")) -> float | None:
    """When process 1 of this container started, as a Unix time.

    It differs for every run of a container, including a restart after an
    OOM kill, and is the same for every process inside one run.
    """
    try:
        stat = (proc / "1" / "stat").read_text()
        # Field 22 is the start time in clock ticks since boot. The command
        # name in field 2 can contain spaces, so count from the closing ")".
        fields = stat.rsplit(")", 1)[1].split()
        start_ticks = int(fields[19])
        boot = next(
            int(line.split()[1]) for line in (proc / "stat").read_text().splitlines()
            if line.startswith("btime ")
        )
        return boot + start_ticks / os.sysconf("SC_CLK_TCK")
    except (OSError, IndexError, ValueError, StopIteration):
        return None


def _mib(value: int | None) -> str:
    return "unlimited" if value is None else f"{value / (1024 * 1024):.0f} MiB"


class RuntimeWatch:
    """Memory sampler and clean-shutdown marker for one process."""

    def __init__(
        self,
        role: str,
        runtime_dir: str | os.PathLike[str],
        *,
        hostname: str | None = None,
        sample_seconds: float = SAMPLE_SECONDS,
        reader=read_memory,
        started_at=container_started_at,
        clock=time.time,
    ) -> None:
        self.role = role
        self._dir = Path(runtime_dir)
        self._host = hostname or socket.gethostname()
        self._path = self._dir / f"{role}-{self._host}.json"
        self._sample_seconds = sample_seconds
        self._reader = reader
        self._started_at = started_at
        self._clock = clock
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_logged: dict[str, float] = {}
        self._oom_seen = 0
        self._peak = 0
        self._state: dict = {}
        self._pid = os.getpid()

    # ── marker file ────────────────────────────────────────────────
    def _load(self) -> dict:
        try:
            return json.loads(self._path.read_text())
        except (OSError, ValueError):
            return {}

    def _save(self) -> None:
        tmp = self._path.with_name(self._path.name + f".{os.getpid()}.tmp")
        try:
            self._dir.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(self._state))
            os.replace(tmp, self._path)
        except OSError as e:
            # A full or read-only volume must not stop the app from starting.
            logger.debug("runtime marker %s not written: %s", self._path, e)

    def _prune(self) -> None:
        cutoff = self._clock() - MARKER_MAX_AGE_SECONDS
        try:
            for f in self._dir.glob("*.json"):
                if f != self._path and f.stat().st_mtime < cutoff:
                    f.unlink(missing_ok=True)
        except OSError:
            pass

    # ── lifecycle ──────────────────────────────────────────────────
    def start(self) -> None:
        """Check how the last run ended, then start sampling."""
        now = self._clock()
        run_id = self._started_at()
        previous = self._load()
        unclean = int(previous.get("unclean_exits", 0))
        last_unclean_at = previous.get("last_unclean_at")
        last_unclean_memory = previous.get("last_unclean_memory")

        same_run = (
            run_id is not None
            and previous.get("run_id") is not None
            and abs(float(previous["run_id"]) - run_id) < 2.0
        )
        # Without a run id (no /proc) a sibling process of the same run can't
        # be told from an earlier run, so say nothing rather than guess.
        if previous and run_id is not None and not same_run and previous.get("clean") is False:
            unclean += 1
            last_unclean_at = now
            last_unclean_memory = [previous.get("memory_bytes"), previous.get("memory_limit_bytes")]
            logger.error(
                "The previous run of this container (%s) did not shut down cleanly. "
                "It was killed or crashed. Its last memory reading, %s ago, was %s of %s "
                "(peak %s). If memory was near the limit, the kernel probably killed it. "
                "See docs/ops/memory.md.",
                self.role,
                _age(now - float(previous.get("heartbeat_at", now))),
                _mib(previous.get("memory_bytes")),
                _mib(previous.get("memory_limit_bytes")),
                _mib(previous.get("peak_bytes")),
            )

        self._state = {
            "role": self.role,
            "hostname": self._host,
            "run_id": run_id,
            "started_at": now,
            "heartbeat_at": now,
            "clean": False,
            "unclean_exits": unclean,
            "last_unclean_at": last_unclean_at,
            # [bytes used, limit] of the last reading before that stop.
            "last_unclean_memory": last_unclean_memory,
            "memory_bytes": None,
            "memory_limit_bytes": None,
            "peak_bytes": int(previous.get("peak_bytes", 0)) if same_run else 0,
        }
        self._peak = self._state["peak_bytes"]
        first = self._reader()
        self._oom_seen = first.oom_kills if first else 0
        self._save()
        self._prune()
        # A first reading now, so a kill in the first seconds still has one.
        try:
            self.sample(first)
        except Exception:  # noqa: BLE001
            logger.debug("first runtime watch sample failed", exc_info=True)

        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="runtime-watch", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Record a clean shutdown."""
        if os.getpid() != self._pid:
            # A forked child (a Celery pool process) inherited this object.
            # Only the process that started the watch may end it.
            return
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
        self._state["clean"] = True
        self._state["heartbeat_at"] = self._clock()
        self._save()

    def _loop(self) -> None:
        while not self._stop.wait(self._sample_seconds):
            try:
                self.sample()
            except Exception:  # noqa: BLE001  a watcher must never take the app down
                logger.debug("runtime watch sample failed", exc_info=True)

    # ── one sample ─────────────────────────────────────────────────
    def sample(self, reading: MemorySample | None = None) -> MemorySample | None:
        reading = reading or self._reader()
        now = self._clock()
        if reading is None:
            return None
        self._peak = max(self._peak, reading.used_bytes)
        self._state.update(
            heartbeat_at=now,
            clean=False,
            memory_bytes=reading.used_bytes,
            memory_limit_bytes=reading.limit_bytes,
            peak_bytes=self._peak,
        )
        self._save()

        if reading.oom_kills > self._oom_seen:
            logger.error(
                "The kernel killed %d process(es) in this container for running out of "
                "memory (%s used of %s). See docs/ops/memory.md.",
                reading.oom_kills - self._oom_seen,
                _mib(reading.used_bytes),
                _mib(reading.limit_bytes),
            )
            self._oom_seen = reading.oom_kills

        fraction = reading.fraction
        if fraction is not None:
            level = "critical" if fraction >= CRITICAL_FRACTION else "warn" if fraction >= WARN_FRACTION else None
            if level is None:
                self._last_logged.clear()
            elif now - self._last_logged.get(level, 0.0) >= REPEAT_SECONDS:
                self._last_logged[level] = now
                log = logger.error if level == "critical" else logger.warning
                log(
                    "Memory pressure in the %s container: %s of %s used (%.0f percent). "
                    "At the limit the kernel kills the container and every request in flight "
                    "fails. See docs/ops/memory.md.",
                    self.role, _mib(reading.used_bytes), _mib(reading.limit_bytes), fraction * 100,
                )
        return reading


def _age(seconds: float) -> str:
    seconds = max(seconds, 0)
    if seconds < 90:
        return f"{seconds:.0f} s"
    if seconds < 5400:
        return f"{seconds / 60:.0f} min"
    return f"{seconds / 3600:.1f} h"


def runtime_dir() -> Path:
    """Where the marker files live: a hidden folder on the upload volume,
    which every service mounts and which survives a container restart."""
    from app.config import settings

    return Path(settings.UPLOAD_DIR) / ".runtime"


def read_markers(directory: str | os.PathLike[str] | None = None) -> list[dict]:
    """Every marker file, for ``app.cli doctor``."""
    base = Path(directory) if directory is not None else runtime_dir()
    out: list[dict] = []
    try:
        for f in sorted(base.glob("*.json")):
            try:
                out.append(json.loads(f.read_text()))
            except (OSError, ValueError):
                continue
    except OSError:
        pass
    return out


_watch: RuntimeWatch | None = None


def start_watch(role: str) -> RuntimeWatch | None:
    """Start the watch for this process. Never raises."""
    global _watch
    if os.getenv("FLOWMINER_RUNTIME_WATCH", "1").lower() in ("0", "false", "no", "off"):
        return None
    try:
        _watch = RuntimeWatch(role, runtime_dir())
        _watch.start()
        # Celery and uvicorn exit through different paths; this covers the
        # ones that end the interpreter normally. SIGKILL skips it, which is
        # the case the marker exists to catch.
        atexit.register(stop_watch)
        return _watch
    except Exception:  # noqa: BLE001
        logger.warning("Could not start the runtime watch", exc_info=True)
        return None


def stop_watch() -> None:
    global _watch
    if _watch is not None:
        try:
            _watch.stop()
        except Exception:  # noqa: BLE001
            logger.debug("runtime watch did not stop cleanly", exc_info=True)
        _watch = None
