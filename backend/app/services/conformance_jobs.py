"""Status records for background alignment jobs.

Alignment-based conformance is exact, but on a mid-size log it runs for many
minutes (sepsis, 846 variants: about 8) and pm4py holds the GIL the whole
time. Run inside the API process, even in a thread, it froze every other
request (U-001, S-012). It now runs only in the Celery worker
(``app.workers.conformance_tasks``).

This module keeps one status record per log and result key, so a second
request joins the job that is already queued or running instead of starting
another. The finished result itself lives in the mining result cache, under
the key ``GET /mining/conformance/{id}?method=alignment`` reads.

Records live in Redis under the event log's result-cache prefix, so changing
the column mapping (which clears that prefix) also forgets the job. Without
Redis (tests, a bare dev run) they fall back to a dict in this process.

Other background analyses keep their records here too, under their own
``kind`` (the OCEL improvement report uses ``ocel_improvement_job``). The
default kind is the alignment job's.
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from datetime import datetime, timezone
from typing import Any

from app.config import settings

logger = logging.getLogger(__name__)

QUEUED = "queued"
RUNNING = "running"
DONE = "done"
FAILED = "failed"

# The Celery task stops itself after SOFT_TIME_LIMIT seconds and is killed
# after HARD_TIME_LIMIT. pm4py's own alignment budget is 10 minutes, so a
# normal run ends well before either.
SOFT_TIME_LIMIT = 15 * 60
HARD_TIME_LIMIT = SOFT_TIME_LIMIT + 60

# A record still "running" this long after it started lost its worker (killed
# or restarted mid-task); one still "queued" this long was never picked up.
_RUNNING_GRACE_S = HARD_TIME_LIMIT + 120
_QUEUED_GRACE_S = 60 * 60

# Same lifetime as a cached mining result.
RECORD_TTL_S = 12 * 60 * 60


CONFORMANCE_KIND = "conformance_job"


def _key(event_log_id: str, params_hash: str, kind: str = CONFORMANCE_KIND) -> str:
    return f"flowminer:cache:{event_log_id}:{kind}:{params_hash}"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat()


class _MemoryStore:
    def __init__(self) -> None:
        self._data: dict[str, str] = {}
        self._lock = threading.Lock()

    def get(self, key: str) -> str | None:
        with self._lock:
            return self._data.get(key)

    def set(self, key: str, value: str) -> None:
        with self._lock:
            self._data[key] = value

    def set_nx(self, key: str, value: str) -> bool:
        with self._lock:
            if key in self._data:
                return False
            self._data[key] = value
            return True

    def delete_if(self, key: str, expected: str) -> None:
        with self._lock:
            if self._data.get(key) == expected:
                del self._data[key]


# Delete the key only while it still holds the value the caller read.
_DELETE_IF_SCRIPT = """
if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) end
return 0
"""


class _RedisStore:
    def __init__(self, client) -> None:
        self._client = client

    def get(self, key: str) -> str | None:
        return self._client.get(key)

    def set(self, key: str, value: str) -> None:
        self._client.set(key, value, ex=RECORD_TTL_S)

    def set_nx(self, key: str, value: str) -> bool:
        return bool(self._client.set(key, value, ex=RECORD_TTL_S, nx=True))

    def delete_if(self, key: str, expected: str) -> None:
        self._client.eval(_DELETE_IF_SCRIPT, 1, key, expected)


_store: _MemoryStore | _RedisStore | None = None
_store_lock = threading.Lock()


def _get_store():
    global _store
    if _store is not None:
        return _store
    with _store_lock:
        if _store is None:
            store: _MemoryStore | _RedisStore = _MemoryStore()
            url = getattr(settings, "REDIS_URL", "") or ""
            if url:
                try:
                    import redis

                    client = redis.from_url(url, decode_responses=True, socket_timeout=2)
                    client.ping()
                    store = _RedisStore(client)
                except Exception as e:  # noqa: BLE001
                    logger.warning("Alignment job records fall back to process memory: %s", e)
            _store = store
    return _store


def _read_raw(key: str) -> str | None:
    try:
        return _get_store().get(key)
    except Exception as e:  # noqa: BLE001
        logger.warning("Could not read alignment job record %s: %s", key, e)
        return None


def _parse(raw: str | None) -> dict | None:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return None


def _read(key: str) -> dict | None:
    return _parse(_read_raw(key))


def _write(key: str, record: dict) -> None:
    _get_store().set(key, json.dumps(record))


def _is_stale(record: dict, now: datetime) -> bool:
    status = record.get("status")
    if status == RUNNING:
        since, grace = record.get("started_at"), _RUNNING_GRACE_S
    elif status == QUEUED:
        since, grace = record.get("queued_at"), _QUEUED_GRACE_S
    else:
        return False
    try:
        started = datetime.fromisoformat(since)
    except (TypeError, ValueError):
        return True
    return (now - started).total_seconds() > grace


def _with_staleness(record: dict | None) -> dict | None:
    if record is not None and _is_stale(record, _now()):
        record = {
            **record,
            "status": FAILED,
            "error": "The background job stopped without a result, probably because the worker restarted. Start it again.",
        }
    return record


def get_job(event_log_id: str, params_hash: str, kind: str = CONFORMANCE_KIND) -> dict | None:
    """The job record, with a job whose worker vanished reported as failed."""
    return _with_staleness(_read(_key(event_log_id, params_hash, kind)))


def is_active(record: dict | None) -> bool:
    return record is not None and record.get("status") in (QUEUED, RUNNING)


def start_job(
    event_log_id: str,
    params_hash: str,
    method: str,
    dispatch,
    kind: str = CONFORMANCE_KIND,
    what: str = "alignment",
) -> tuple[dict, bool]:
    """Queue a job unless one is already queued or running for this key.

    ``dispatch(job_id)`` sends the task to the worker. Returns the record
    and whether this call started it. A failed dispatch (no broker) leaves a
    failed record that says why; ``what`` names the job in that message.
    """
    key = _key(event_log_id, params_hash, kind)
    raw = _read_raw(key)
    current = _with_staleness(_parse(raw))
    if is_active(current):
        return current, False

    record = {
        "job_id": uuid.uuid4().hex,
        "status": QUEUED,
        "method": method,
        "queued_at": _iso(_now()),
        "started_at": None,
        "finished_at": None,
        "error": None,
    }
    store = _get_store()
    if raw is not None:
        # A finished, failed or stale record: replace it. Two requests can
        # both get here. Only the first delete matches what both read, and
        # set_nx then lets exactly one of them in.
        store.delete_if(key, raw)
    if not store.set_nx(key, json.dumps(record)):
        winner = get_job(event_log_id, params_hash, kind)
        return (winner or record), False

    try:
        dispatch(record["job_id"])
    except Exception as e:  # noqa: BLE001
        logger.warning("Could not queue %s for %s: %s", what, event_log_id, e)
        record = {
            **record,
            "status": FAILED,
            "finished_at": _iso(_now()),
            "error": f"The background worker could not be reached, so {what} did not start. Try again later.",
        }
        _write(key, record)
    return record, True


def _owned(event_log_id: str, params_hash: str, job_id: str, kind: str = CONFORMANCE_KIND) -> dict | None:
    record = _read(_key(event_log_id, params_hash, kind))
    if record is None or record.get("job_id") != job_id:
        return None
    return record


def mark_running(event_log_id: str, params_hash: str, job_id: str, kind: str = CONFORMANCE_KIND) -> bool:
    """Called by the worker when it starts. False when the job was replaced
    or its record cleared (the column mapping changed), so it should stop."""
    record = _owned(event_log_id, params_hash, job_id, kind)
    if record is None:
        return False
    record.update(status=RUNNING, started_at=_iso(_now()))
    _write(_key(event_log_id, params_hash, kind), record)
    return True


def mark_done(
    event_log_id: str, params_hash: str, job_id: str, store_result, kind: str = CONFORMANCE_KIND
) -> bool:
    """Store the result (``store_result()``) and mark the job done, unless
    the record was cleared or replaced meanwhile: then the result describes
    a mapping that no longer exists and is dropped."""
    record = _owned(event_log_id, params_hash, job_id, kind)
    if record is None:
        return False
    store_result()
    record.update(status=DONE, finished_at=_iso(_now()), error=None)
    _write(_key(event_log_id, params_hash, kind), record)
    return True


def mark_failed(
    event_log_id: str, params_hash: str, job_id: str, error: str, kind: str = CONFORMANCE_KIND
) -> None:
    record = _owned(event_log_id, params_hash, job_id, kind)
    if record is None:
        return
    record.update(status=FAILED, finished_at=_iso(_now()), error=error)
    _write(_key(event_log_id, params_hash, kind), record)


def public_view(record: dict | None) -> dict[str, Any]:
    """The fields the API returns, without the internal job id."""
    record = record or {}
    return {
        "method": record.get("method"),
        "queued_at": record.get("queued_at"),
        "started_at": record.get("started_at"),
        "finished_at": record.get("finished_at"),
        "error": record.get("error"),
    }
