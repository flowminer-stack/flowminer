"""Connector schedules: which strings are accepted, when a sync is due, and
when the next one will run.

A schedule is a free-form string stored on the connector. Accepted forms:

* empty, ``None`` or ``"off"``: no schedule, sync by hand only (the default)
* ``hourly``, ``daily``, ``weekly``
* a number of seconds (``"900"``) or ``"<N>s"``, ``"<N>m"``, ``"<N>h"``
* a five-field cron expression (``"0 6 * * *"``), evaluated in UTC

Nothing may run more often than every 5 minutes (``MIN_INTERVAL_SECONDS``).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)

_KEYWORDS = {"hourly": 3600.0, "daily": 86400.0, "weekly": 604800.0}

# The shortest gap allowed between two scheduled syncs. A "0m" interval made
# the scanner queue a sync on every pass.
MIN_INTERVAL_SECONDS = 300
_TOO_OFTEN = "Scheduled syncs can run at most every 5 minutes. Use 5m or longer."


class InvalidSchedule(ValueError):
    pass


def normalize_schedule(spec: str | None) -> str | None:
    """Return the schedule to store, ``None`` for off. Raises InvalidSchedule."""
    if spec is None:
        return None
    text = str(spec).strip()
    if not text or text.lower() in ("off", "none", "manual"):
        return None
    seconds = _interval_seconds(text.lower())
    if seconds is not None:
        if seconds < MIN_INTERVAL_SECONDS:
            raise InvalidSchedule(_TOO_OFTEN)
        return text.lower()
    if len(text.split()) == 5:
        try:
            from croniter import croniter  # type: ignore
        except ImportError:
            # Can't check it here; the scheduler logs and skips a bad one.
            return text
        if croniter.is_valid(text):
            if _cron_min_gap(croniter, text) < MIN_INTERVAL_SECONDS:
                raise InvalidSchedule(_TOO_OFTEN)
            return text
    raise InvalidSchedule(
        f"Unknown schedule {spec!r}. Use off, hourly, daily, weekly, an interval "
        "such as 30m, or a five-field cron expression."
    )


def _cron_min_gap(croniter, spec: str) -> float:
    """The shortest gap in seconds between firings of a cron expression,
    over its next few days of firings. A minute field such as ``0-4`` only
    shows its short gaps within the hour, so a run of firings is checked,
    not just the first two."""
    it = croniter(spec, datetime(2026, 1, 1, tzinfo=timezone.utc))
    prev = it.get_next(datetime)
    smallest = float("inf")
    for _ in range(300):
        nxt = it.get_next(datetime)
        smallest = min(smallest, (nxt - prev).total_seconds())
        if smallest < MIN_INTERVAL_SECONDS:
            break
        prev = nxt
    return smallest


def _interval_seconds(spec: str) -> float | None:
    if spec in _KEYWORDS:
        return _KEYWORDS[spec]
    if spec.isdigit():
        return float(spec)
    for suffix, factor in (("s", 1.0), ("m", 60.0), ("h", 3600.0)):
        if spec.endswith(suffix) and spec[:-1].isdigit():
            return float(spec[:-1]) * factor
    return None


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def next_run_at(schedule: str | None, last_sync: datetime | None, now: datetime) -> datetime | None:
    """When the scheduler will next sync, or None when there is no schedule
    (or it can't be read). A connector never synced is due now."""
    spec = (schedule or "").strip().lower()
    if not spec or spec in ("off", "none", "manual"):
        return None
    now = _aware(now)
    if last_sync is None:
        return now
    last_sync = _aware(last_sync)
    if len(spec.split()) == 5:
        try:
            from croniter import croniter  # type: ignore

            nxt = croniter(spec, last_sync).get_next(datetime)
            return _aware(nxt)
        except ImportError:
            logger.debug("croniter not installed, cannot evaluate cron schedule %r", spec)
            return None
        except Exception as e:
            logger.warning("Invalid cron schedule %r: %s", spec, e)
            return None
    seconds = _interval_seconds(spec)
    if seconds is None:
        logger.warning("Unparseable connector schedule %r, not syncing", spec)
        return None
    return last_sync + timedelta(seconds=seconds)


def is_due(schedule: str | None, last_sync: datetime | None, now: datetime) -> bool:
    nxt = next_run_at(schedule, last_sync, now)
    return nxt is not None and nxt <= _aware(now)
