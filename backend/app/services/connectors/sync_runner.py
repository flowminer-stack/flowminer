"""The connector sync, shared by the manual sync (API) and the scheduled one
(Celery), so the two can't drift apart again (B1, B3).

One run:

1. connecting       decrypt the config and check where it points
2. fetching         the connector reads its source into a file
3. building_log     the rows go into the connector's one event log: a full
                    sync replaces its data, an incremental sync appends the
                    new rows that don't repeat a row already in the log
4. computing_stats  case, event and activity counts for the log
5. done

Progress is written to the ``connector_sync_runs`` row as it goes, so the UI
can poll it. The event log keeps its id across syncs, so dashboards and links
built on it survive a refresh (B5).
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import time
import uuid
from datetime import datetime, timedelta, timezone

import pandas as pd
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Connector,
    ConnectorStatus,
    ConnectorSyncRun,
    EventLog,
    EventLogStatus,
    SourceType,
    SyncRunStatus,
)
from app.services.connectors.incremental import compute_since, next_sync_state
from app.services.connectors.mapping import effective_mapping, is_complete
from app.services.connectors.progress import progress_callback
from app.services.infra.secret_box import decrypt_connector_config

logger = logging.getLogger(__name__)

STAGES = ("connecting", "fetching", "building_log", "computing_stats", "done")
ACTIVE = (SyncRunStatus.queued.value, SyncRunStatus.running.value)
# A run still queued or running after this long lost its worker.
STALE_AFTER = timedelta(hours=2)
# Progress writes at most this often while rows come in.
_PROGRESS_EVERY_SECONDS = 1.0
# Waits before each retry of a fetch that hit a network blip, for runs that
# retry (scheduled ones). Two retries, then the run fails.
TRANSIENT_RETRY_DELAYS = (10.0, 60.0)


class SyncRefused(ValueError):
    """The stored config is refused before anything is fetched."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def connector_service(connector: Connector):
    from app.services.connectors import get_connector_class

    cls = get_connector_class(connector.connector_type.value)
    if cls is None:
        raise SyncRefused(f"Unsupported connector type: {connector.connector_type.value}")
    return cls()


def plain_config(connector: Connector) -> dict:
    """The decrypted config, with the database dialect taken from the
    connector type when the config doesn't name one."""
    ctype = connector.connector_type.value
    cfg = dict(decrypt_connector_config(connector.config, ctype) or {})
    if ctype in ("postgresql", "mysql", "sqlserver", "oracle") and not cfg.get("dialect"):
        cfg["dialect"] = ctype
    return cfg


async def checked_config(connector: Connector, service=None) -> dict:
    """Decrypt and check the stored config. Raises SyncRefused."""
    service = service or connector_service(connector)
    cfg = plain_config(connector)
    try:
        return await asyncio.to_thread(
            lambda: service.validate_config(cfg, project_id=connector.project_id, at_create=False)
        )
    except ValueError as e:
        raise SyncRefused(str(e)) from None


# ─── Runs ─────────────────────────────────────────────────────────────────────


async def active_run(db: AsyncSession, connector_id) -> ConnectorSyncRun | None:
    """The run in progress for a connector, if any. A run left queued or
    running past ``STALE_AFTER`` is marked failed instead."""
    rows = (await db.execute(
        select(ConnectorSyncRun)
        .where(ConnectorSyncRun.connector_id == connector_id, ConnectorSyncRun.status.in_(ACTIVE))
        .order_by(ConnectorSyncRun.created_at.desc())
    )).scalars().all()
    live = None
    changed = False
    for run in rows:
        started = _aware(run.started_at or run.created_at)
        if started is not None and _now() - started > STALE_AFTER:
            run.status = SyncRunStatus.failed.value
            run.error = run.message = "The sync stopped without finishing. Start it again."
            run.finished_at = _now()
            changed = True
        elif live is None:
            live = run
    if changed:
        await db.commit()
    return live


async def create_run(db: AsyncSession, connector: Connector, trigger: str = "manual") -> ConnectorSyncRun:
    run = ConnectorSyncRun(
        id=uuid.uuid4(),
        connector_id=connector.id,
        status=SyncRunStatus.queued.value,
        stage=None,
        rows_fetched=0,
        trigger=trigger,
        event_log_id=connector.event_log_id,
        created_at=_now(),
    )
    db.add(run)
    await db.commit()
    await db.refresh(run)
    return run


async def fail_run(db: AsyncSession, run: ConnectorSyncRun, message: str) -> ConnectorSyncRun:
    """Mark a run failed, for example when it can't be handed to a worker."""
    run.status = SyncRunStatus.failed.value
    run.error = run.message = message[:1000]
    run.finished_at = _now()
    await db.commit()
    return run


def run_payload(run: ConnectorSyncRun) -> dict:
    """The JSON shape of a run, the same for queued, running, done and failed."""
    return {
        "run_id": str(run.id),
        "connector_id": str(run.connector_id),
        "status": run.status,
        "stage": run.stage,
        "rows": int(run.rows_fetched or 0),
        "event_log_id": str(run.event_log_id) if run.event_log_id else None,
        "message": run.message,
        "error": run.error,
        "trigger": run.trigger,
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
    }


# ─── Building the log ─────────────────────────────────────────────────────────


def _load(path: str) -> pd.DataFrame:
    from app.services.log_builder import _load_dataframe

    return _load_dataframe(path)


def _write_parquet(df: pd.DataFrame, path: str) -> None:
    try:
        df.to_parquet(path, index=False)
    except Exception:
        # Mixed types in one column (an id that is sometimes a number) trip
        # Arrow. Text keeps every value.
        fixed = df.copy()
        for col in fixed.columns:
            if fixed[col].dtype == object:
                fixed[col] = fixed[col].map(lambda v: None if v is None or (isinstance(v, float) and pd.isna(v)) else str(v))
        fixed.to_parquet(path, index=False)


def merge_rows(old: pd.DataFrame, new: pd.DataFrame, mapping: dict | None = None) -> pd.DataFrame:
    """Append ``new`` to ``old``, leaving out the new rows that repeat a row
    already in ``old``.

    A repeat matches the old row in every column. Matching on case,
    activity and timestamp alone would drop real events (two approvals of
    the same case in the same second by different people). Rows are never
    compared within ``old`` or within ``new``: identical rows there are
    whatever the source holds. ``mapping`` is accepted for callers but not
    used."""
    both = pd.concat([old, new], ignore_index=True, sort=False)
    if len(old) == 0 or len(new) == 0:
        return both
    marker = pd.util.hash_pandas_object(both.astype(str), index=False)
    old_keys = set(marker.iloc[: len(old)])
    is_new = pd.Series([False] * len(old) + [True] * len(new), index=both.index)
    repeat = is_new & marker.isin(old_keys)
    return both.loc[~repeat].reset_index(drop=True)


def _remove_file(path: str | None, keep: str | None = None) -> None:
    if not path or path == keep:
        return
    try:
        os.remove(path)
    except OSError:
        pass


def _clear_log_caches(event_log_id) -> None:
    try:
        from app.services.infra.result_cache import cache_clear_event_log

        cache_clear_event_log(str(event_log_id))
    except Exception as e:  # never fail a sync over a cache
        logger.warning("cache clear failed for %s: %s", event_log_id, e)
    try:
        from app.services.model_store import clear_models

        clear_models(event_log_id)
    except Exception as e:
        logger.debug("model cache clear failed for %s: %s", event_log_id, e)


async def log_stats(file_path: str, mapping: dict) -> dict:
    """Case, event and activity counts for a log file under a mapping.
    Raises ValueError when the mapping doesn't fit the file."""
    from app.services.ingestion import IngestionService

    return await IngestionService().apply_column_mapping(file_path, mapping)


def _set_stats(event_log: EventLog, stats: dict) -> None:
    event_log.total_cases = stats["total_cases"]
    event_log.total_events = stats["total_events"]
    event_log.total_activities = stats["total_activities"]
    event_log.activities_list = stats["activities_list"]


async def compute_stats(event_log: EventLog) -> None:
    """Fill the log's counts from its file and mapping. Raises ValueError when
    the mapping doesn't fit the file."""
    mapping = {
        "case_id_column": event_log.case_id_column,
        "activity_column": event_log.activity_column,
        "timestamp_column": event_log.timestamp_column,
        "resource_column": event_log.resource_column,
        "cost_column": event_log.cost_column,
    }
    _set_stats(event_log, await log_stats(event_log.file_path, mapping))


_EMPTY_WORDING = re.compile(
    r"no results|no records|no rows|returned no|\bno\b[^.]*\bfound\b", re.IGNORECASE
)


def _is_empty_result(err: Exception) -> bool:
    """True when a fetch found nothing. Connectors raise EmptyResultError;
    the wording check covers a connector (or a plugin) that still raises a
    plain ValueError such as "No orders found for ..."."""
    from app.services.connectors.base import EmptyResultError

    return isinstance(err, EmptyResultError) or bool(_EMPTY_WORDING.search(str(err)))


def is_transient(err: BaseException) -> bool:
    """A failure that may pass on its own: a refused or dropped connection,
    a timeout, an HTTP 5xx or 429, a database connection lost mid-query.
    Config errors, sign-in refusals (4xx) and empty results are not."""
    if isinstance(err, ValueError):
        return False
    if isinstance(err, (ConnectionError, TimeoutError, asyncio.TimeoutError)):
        return True
    try:
        import httpx

        if isinstance(err, httpx.TransportError):
            return True
        if isinstance(err, httpx.HTTPStatusError):
            code = err.response.status_code
            return code >= 500 or code == 429
    except ImportError:  # pragma: no cover
        pass
    try:
        from sqlalchemy.exc import DBAPIError, OperationalError

        if isinstance(err, OperationalError):
            return True
        if isinstance(err, DBAPIError) and err.connection_invalidated:
            return True
    except ImportError:  # pragma: no cover
        pass
    return False


# ─── The run ──────────────────────────────────────────────────────────────────


async def run_sync(db: AsyncSession, run_id, *, transient_retries: int = 0) -> ConnectorSyncRun:
    """Run one queued sync to the end. Never raises for a sync failure: the
    run row records it. Returns the run.

    With ``transient_retries`` a fetch that fails on a network blip (see
    ``is_transient``) is tried again that many times, waiting
    ``TRANSIENT_RETRY_DELAYS`` in between, before the run fails."""
    run = await db.get(ConnectorSyncRun, run_id if isinstance(run_id, uuid.UUID) else uuid.UUID(str(run_id)))
    if run is None:
        raise LookupError(f"sync run {run_id} not found")
    if run.status not in ACTIVE:
        return run
    connector = await db.get(Connector, run.connector_id)
    if connector is None:
        return await fail_run(db, run, "The connector was deleted.")
    run_pk, connector_pk = run.id, connector.id
    trigger, created_at = run.trigger, run.created_at
    stage_name = [None]

    async def stage(name: str) -> None:
        run.stage = stage_name[0] = name
        await db.commit()

    run.status = SyncRunStatus.running.value
    run.started_at = started_at = _now()
    await stage("connecting")

    fetched_path: str | None = None
    old_path: str | None = None
    try:
        service = connector_service(connector)
        config = await checked_config(connector, service)
        mapping = effective_mapping(connector.column_mapping, config, service)

        # The connector's own log, if it still exists with its file.
        event_log = await db.get(EventLog, connector.event_log_id) if connector.event_log_id else None
        has_data = bool(event_log and event_log.file_path and os.path.exists(event_log.file_path))

        # A log the discovery agent put together from several tables. Its
        # plan says what to read; every sync reads it in full.
        plan = config.get("log_plan")
        supports_incremental = bool(service.meta and service.meta.supports_incremental) and not plan
        since = None
        if has_data:
            since = compute_since(
                supports_incremental=supports_incremental,
                sync_state=connector.sync_state,
                last_sync=connector.last_sync,
                config=config,
            )
        fetch_kwargs = {"since": since} if supports_incremental else {}

        await stage("fetching")
        last_write = [0.0]

        async def on_rows(n: int) -> None:
            run.rows_fetched = n
            if time.monotonic() - last_write[0] >= _PROGRESS_EVERY_SECONDS:
                last_write[0] = time.monotonic()
                await db.commit()

        incremental = since is not None and has_data
        attempt = 0
        while True:
            try:
                with progress_callback(on_rows):
                    if plan:
                        from app.services.process_finder.extract import extract_log

                        fetched_path = await extract_log(config, service, plan)
                    else:
                        fetched_path = await service.fetch_data(config=config, column_mapping=mapping, **fetch_kwargs)
                break
            except ValueError as e:
                # Connectors refuse an empty result. On an incremental sync
                # that just means nothing changed since the last one.
                if not (incremental and _is_empty_result(e)):
                    raise
                fetched_path = None
                break
            except Exception as e:
                if attempt >= transient_retries or not is_transient(e):
                    raise
                delay = TRANSIENT_RETRY_DELAYS[min(attempt, len(TRANSIENT_RETRY_DELAYS) - 1)]
                attempt += 1
                logger.warning("Connector %s fetch failed (%s), retry %d of %d in %.0fs",
                               connector_pk, type(e).__name__, attempt, transient_retries, delay)
                run.message = f"The source didn't answer. Trying again ({attempt} of {transient_retries})."
                run.rows_fetched = 0
                await db.commit()
                await asyncio.sleep(delay)

        await stage("building_log")
        new_rows = await asyncio.to_thread(_load, fetched_path) if fetched_path else pd.DataFrame()
        run.rows_fetched = int(len(new_rows))
        await db.commit()

        old_path = event_log.file_path if event_log else None
        if incremental and not len(new_rows):
            # Nothing new: the log keeps its file as it is.
            old_rows = await asyncio.to_thread(_load, old_path)
            log_rows = int(len(old_rows))
            _remove_file(fetched_path, keep=old_path)
            fetched_path = old_path
        elif incremental:
            old_rows = await asyncio.to_thread(_load, old_path)
            merged = merge_rows(old_rows, new_rows, mapping)
            target = os.path.join(
                os.path.dirname(fetched_path or old_path),
                f"connector_{connector.id.hex}_{uuid.uuid4().hex[:8]}.parquet",
            )
            await asyncio.to_thread(_write_parquet, merged, target)
            log_rows = int(len(merged))
            _remove_file(fetched_path)
            fetched_path = target
        else:
            log_rows = int(len(new_rows))
        # ``fetched_path`` is the log's new file from here on. It stays this
        # run's to clean up until the final commit points the log at it; the
        # old file is only removed after that commit, so a failure anywhere
        # before it leaves the log on its old, intact file.
        new_path = fetched_path

        # Counts come from the new file before the log row changes, so the
        # progress commits below never publish a half-swapped log.
        await stage("computing_stats")
        total = int(len(new_rows))
        verb = f"Added {total:,} new rows" if incremental else f"Synced {total:,} rows"
        stats = None
        if is_complete(mapping):
            try:
                stats = await log_stats(new_path, mapping)
                message = (
                    f"{verb}. The log has {stats['total_cases']:,} cases and "
                    f"{stats['total_events']:,} events."
                )
            except (ValueError, KeyError) as e:
                stats = {"total_cases": 0, "total_events": 0, "total_activities": 0, "activities_list": []}
                message = f"{verb}, but the column mapping doesn't fit the data: {e}"
        else:
            message = f"{verb}. Map the case, activity and timestamp columns to see the process."

        if event_log is None:
            event_log = EventLog(
                id=uuid.uuid4(),
                project_id=connector.project_id,
                name=connector.name,
                source_type=SourceType.connector,
                status=EventLogStatus.ready,
            )
            db.add(event_log)
        event_log.name = connector.name
        event_log.file_path = new_path
        event_log.status = EventLogStatus.ready
        event_log.error_message = None
        for key in ("case_id_column", "activity_column", "timestamp_column", "resource_column", "cost_column"):
            setattr(event_log, key, mapping.get(key))
        if stats is not None:
            _set_stats(event_log, stats)
        else:
            event_log.total_cases = event_log.total_activities = 0
            event_log.total_events = log_rows
        # Write the log row first: nothing tells the unit of work that the
        # connector row points at it, and Postgres checks the foreign key.
        await db.flush()
        connector.event_log_id = event_log.id
        run.event_log_id = event_log.id
        run.message = message

        now = _now()
        connector.status = ConnectorStatus.active
        connector.last_sync = now
        connector.sync_state = next_sync_state(now)
        connector.error_message = None
        run.status = SyncRunStatus.succeeded.value
        run.stage = "done"
        run.finished_at = now
        await db.commit()
        fetched_path = None  # the log owns it now
        if old_path and old_path != new_path:
            _remove_file(old_path, keep=new_path)
        _clear_log_caches(event_log.id)
    except Exception as e:
        await db.rollback()
        _remove_file(fetched_path, keep=old_path)
        if isinstance(e, SyncRefused):
            shown = f"Sync refused: {e}"
        elif isinstance(e, (ValueError, ConnectionError)):
            # The connector's own message (bad config, no rows, blocked
            # host), with socket errors in plain words.
            from app.services.connectors.errors import plain_connection_error

            shown = f"Sync failed: {plain_connection_error(e)}"
        else:
            # Anything else may quote a remote server; the log keeps detail.
            shown = f"Sync failed: {type(e).__name__}"
        run = await db.get(ConnectorSyncRun, run_pk)
        connector = await db.get(Connector, connector_pk)
        if run is None or connector is None:
            # The connector was deleted while this ran (deleting it deletes
            # its runs too). Nothing is left to record the failure on, so
            # hand back a run that isn't saved.
            logger.info("Connector %s was deleted during its sync (%s)", connector_pk, type(e).__name__)
            await db.rollback()
            gone = "The source was deleted during the sync."
            return ConnectorSyncRun(
                id=run_pk, connector_id=connector_pk, status=SyncRunStatus.failed.value,
                stage=stage_name[0], rows_fetched=0, trigger=trigger, error=gone, message=gone,
                created_at=created_at, started_at=started_at, finished_at=_now(),
            )
        logger.error("Connector %s sync failed: %s", connector_pk, e, exc_info=True)
        connector.status = ConnectorStatus.error
        connector.error_message = shown[:1000]
        run.status = SyncRunStatus.failed.value
        run.error = run.message = shown[:1000]
        run.finished_at = _now()
        await db.commit()
        return run

    if connector is not None:
        await _record_usage(db, connector, run)
    return run


async def _record_usage(db: AsyncSession, connector: Connector, run: ConnectorSyncRun) -> None:
    """Meter the sync for the /usage endpoint, on this run's own session (a
    worker's event loop can't share the app's connection pool). Never fails
    the sync."""
    try:
        from app.models import User
        from app.models.usage_event import UsageEvent

        owner = await db.get(User, connector.created_by)
        db.add(UsageEvent(
            team_id=getattr(owner, "team_id", None),
            user_id=getattr(owner, "id", None),
            kind="connector_sync",
            quantity=float(run.rows_fetched or 1),
            resource_type="project",
            resource_id=str(connector.project_id),
        ))
        await db.commit()
    except Exception as e:
        await db.rollback()
        logger.debug("connector_sync usage metering failed: %s", e)
