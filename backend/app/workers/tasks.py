"""
Celery tasks for background processing of event logs, statistics computation,
alert evaluation, and connector syncing.

All tasks use synchronous SQLAlchemy sessions since Celery workers do not
natively support async event loops.
"""

import asyncio
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

# Build a synchronous database URL from the async one.
# Replace asyncpg with psycopg2 if the SYNC_DATABASE_URL is not explicitly set.
_sync_url = settings.SYNC_DATABASE_URL
if not _sync_url or "asyncpg" in _sync_url:
    _sync_url = settings.DATABASE_URL.replace(
        "postgresql+asyncpg", "postgresql+psycopg2"
    ).replace("postgresql+aiopg", "postgresql+psycopg2")

# SQLite (the test suite) rejects the pool sizing args, as in app/database.py.
_sync_engine_kwargs: dict = {"pool_pre_ping": True}
if not _sync_url.startswith("sqlite"):
    _sync_engine_kwargs.update(pool_size=5, max_overflow=5)
_sync_engine = create_engine(_sync_url, **_sync_engine_kwargs)
SyncSession = sessionmaker(bind=_sync_engine, expire_on_commit=False)


def _get_sync_session() -> Session:
    """Create a new synchronous database session."""
    return SyncSession()


# ─── Runs lost with their worker (S-018) ─────────────────────────────────────
#
# celery_app sets task_acks_late + task_reject_on_worker_lost, so a task whose
# worker dies goes back on the queue. A file that kills the worker every time
# (out of memory, say) would then loop forever. Each run of a task id bumps a
# Redis counter and clears it when the run ends in any normal way (success,
# error or a scheduled retry), so the counter only grows for runs that died.
# After _LOST_RUN_LIMIT such runs the task gives up and says so on the log.

_LOST_RUN_LIMIT = 2
_RUN_KEY_PREFIX = "flowminer:task-run:"


def _run_counter_client():
    """Redis client for the run counters, or None (no Redis: no counting)."""
    url = getattr(settings, "REDIS_URL", "") or ""
    if not url:
        return None
    try:
        import redis

        return redis.from_url(url, socket_timeout=2, socket_connect_timeout=2)
    except Exception:
        return None


class _RunTracker:
    """Counts runs of one task id that started and never ended."""

    def __init__(self, task_id: str | None):
        self.key = f"{_RUN_KEY_PREFIX}{task_id}" if task_id else None
        self.client = _run_counter_client() if self.key else None

    def start(self) -> int:
        """Register this run; return how many earlier runs died mid-task."""
        if self.client is None:
            return 0
        try:
            started = int(self.client.incr(self.key))
            self.client.expire(self.key, 24 * 3600)
            return started - 1
        except Exception as e:
            logger.warning("task run counter unavailable: %s", e)
            return 0

    def finish(self) -> None:
        if self.client is None:
            return
        try:
            self.client.delete(self.key)
        except Exception as e:
            logger.warning("task run counter unavailable: %s", e)


def _lost_runs_message(what: str, lost: int) -> str:
    return (
        f"{what} stopped the background worker {lost} times, most likely because it "
        "ran out of memory. Ask an admin to raise the worker's memory limit, or "
        "upload a smaller file."
    )


def _run_async(coro):
    """Run an async coroutine synchronously for use inside Celery tasks.

    Celery workers run in sync mode; several of our services (especially
    the connector adapters) were originally written as ``async def`` for
    FastAPI. Rather than rewriting every connector to have a sync path,
    we spin up a dedicated event loop per task invocation and drive the
    coroutine on it.

    Rules:
      - NEVER ``asyncio.get_event_loop()`` inside a Celery worker — that
        returns the default loop which we don't own.
      - ALWAYS ``asyncio.new_event_loop()`` + ``set_event_loop(None)`` so
        we don't leave a loop attached to the thread.
      - Use a try/finally to close the loop even on error.

    The old implementation used ``asyncio.get_event_loop`` which emits a
    ``DeprecationWarning`` on 3.12+ and occasionally reused a loop that
    had already been closed by a previous task.
    """
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        try:
            # Cancel any pending tasks (e.g. background tasks spawned by
            # the coroutine that didn't finish) before closing the loop.
            pending = asyncio.all_tasks(loop)
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
        except Exception:
            pass
        loop.close()
        asyncio.set_event_loop(None)


def _render_report(df, report) -> dict:
    """Render a minimal HTML report for a scheduled-report email.

    There is no ``mining_engine.generate_report``; the engine exposes
    ``generate_summary`` (statistics + variants + bottlenecks) and
    ``generate_insights`` (plain-language insight dicts). This helper composes
    the two into a small self-contained HTML document: a heading, a key-metrics
    table, and the insights list. Returns ``{"html": ...}`` so the caller keeps
    the same ``.get("html")`` access pattern it used for the old call.
    """
    from app.services.mining_engine import mining_engine
    from html import escape

    report_name = getattr(report, "name", None) or "FlowMiner Report"

    try:
        summary = mining_engine.generate_summary(df)
    except Exception as exc:  # noqa: BLE001
        logger.warning("report: generate_summary failed: %s", exc)
        summary = {}
    try:
        insights_result = mining_engine.generate_insights(df)
    except Exception as exc:  # noqa: BLE001
        logger.warning("report: generate_insights failed: %s", exc)
        insights_result = {}

    stats = summary.get("statistics", {}) if isinstance(summary, dict) else {}

    def _fmt_duration(seconds) -> str:
        try:
            secs = float(seconds or 0)
        except (TypeError, ValueError):
            return "—"
        if secs <= 0:
            return "0s"
        hours = secs / 3600.0
        if hours >= 24:
            return f"{hours / 24:.1f} days"
        if hours >= 1:
            return f"{hours:.1f} hours"
        return f"{secs / 60:.0f} min"

    metric_rows = [
        ("Total cases", str(stats.get("total_cases", 0))),
        ("Total events", str(stats.get("total_events", 0))),
        ("Distinct activities", str(stats.get("total_activities", 0))),
        ("Avg case duration", _fmt_duration(stats.get("avg_case_duration", 0))),
        ("Median case duration", _fmt_duration(stats.get("median_case_duration", 0))),
        ("Avg events / case", str(stats.get("avg_events_per_case", 0))),
    ]
    metrics_html = "".join(
        f"<tr><td style='padding:4px 12px 4px 0;color:#475569'>{escape(label)}</td>"
        f"<td style='padding:4px 0;font-weight:600'>{escape(str(value))}</td></tr>"
        for label, value in metric_rows
    )

    insights = insights_result.get("insights", []) if isinstance(insights_result, dict) else []
    if insights:
        items = "".join(
            "<li style='margin-bottom:8px'>"
            f"<strong>{escape(str(ins.get('title', 'Insight')))}</strong>"
            f" <span style='color:#64748b'>({escape(str(ins.get('severity', 'info')))})</span><br/>"
            f"<span style='color:#334155'>{escape(str(ins.get('description', '')))}</span>"
            "</li>"
            for ins in insights[:10]
        )
        insights_html = f"<ul style='padding-left:18px;margin:8px 0'>{items}</ul>"
    else:
        insights_html = "<p style='color:#64748b'>No notable insights in this event log.</p>"

    summary_line = insights_result.get("summary", "") if isinstance(insights_result, dict) else ""

    html = (
        "<div style='font-family:system-ui,Segoe UI,Arial,sans-serif;color:#0f172a;max-width:680px'>"
        f"<h2 style='margin-bottom:4px'>{escape(report_name)}</h2>"
        f"<p style='color:#64748b;margin-top:0'>{escape(str(summary_line))}</p>"
        "<h3 style='margin-bottom:6px'>Key metrics</h3>"
        f"<table style='border-collapse:collapse;font-size:14px'>{metrics_html}</table>"
        "<h3 style='margin-bottom:6px'>Insights</h3>"
        f"{insights_html}"
        "<hr style='border:none;border-top:1px solid #e2e8f0;margin:16px 0'/>"
        "<p style='color:#94a3b8;font-size:12px'>— FlowMiner Process Mining Platform</p>"
        "</div>"
    )
    return {"html": html}


@celery_app.task(bind=True, name="app.workers.tasks.process_uploaded_file", max_retries=3)
def process_uploaded_file(self, event_log_id: str, file_path: str):
    """
    Process an uploaded event log file: detect format, load preview data,
    and update the EventLog record with column information and status.

    Args:
        event_log_id: UUID string of the EventLog record.
        file_path: Path to the uploaded file on disk.
    """
    from app.models import EventLog, EventLogStatus
    from app.services.ingestion import IngestionService

    session = _get_sync_session()
    ingestion = IngestionService()
    run = _RunTracker(self.request.id)
    lost_runs = run.start()

    try:
        # Fetch the event log record
        event_log = session.get(EventLog, uuid.UUID(event_log_id))
        if event_log is None:
            logger.error(f"EventLog {event_log_id} not found in database")
            return {"status": "error", "message": "Event log not found"}

        # A redelivered message for a log an earlier run already finished.
        if event_log.status == EventLogStatus.ready:
            return {"status": "skipped", "message": "Already processed"}

        if lost_runs >= _LOST_RUN_LIMIT:
            event_log.status = EventLogStatus.error
            event_log.error_message = _lost_runs_message("Processing this file", lost_runs)
            session.commit()
            logger.error("Giving up on EventLog %s after %d lost runs", event_log_id, lost_runs)
            return {"status": "error", "message": event_log.error_message}

        if not os.path.exists(file_path):
            event_log.status = EventLogStatus.error
            event_log.error_message = f"File not found: {file_path}"
            session.commit()
            return {"status": "error", "message": "File not found"}

        # Process the upload (async method, run synchronously)
        preview = _run_async(
            ingestion.process_upload(file_path, event_log.name)
        )

        # Update the event log with preview data
        event_log.total_events = preview.get("total_rows", 0)
        event_log.status = EventLogStatus.ready
        event_log.error_message = None

        session.commit()

        logger.info(
            f"Successfully processed event log {event_log_id}: "
            f"{preview.get('total_rows', 0)} rows, "
            f"{len(preview.get('columns', []))} columns"
        )

        return {
            "status": "ready",
            "event_log_id": event_log_id,
            "total_rows": preview.get("total_rows", 0),
            "columns": preview.get("columns", []),
        }

    except Exception as e:
        logger.error(
            f"Error processing event log {event_log_id}: {e}", exc_info=True
        )

        # Update status to error
        try:
            event_log = session.get(EventLog, uuid.UUID(event_log_id))
            if event_log is not None:
                event_log.status = EventLogStatus.error
                event_log.error_message = str(e)[:500]
                session.commit()
        except Exception:
            session.rollback()

        # Retry with exponential backoff
        try:
            self.retry(exc=e, countdown=2 ** self.request.retries * 10)
        except self.MaxRetriesExceededError:
            return {"status": "error", "message": str(e)}

    finally:
        run.finish()
        session.close()


@celery_app.task(bind=True, name="app.workers.tasks.compute_event_log_stats", max_retries=2)
def compute_event_log_stats(self, event_log_id: str):
    """
    Load an event log with its column mapping and compute basic statistics
    (total cases, total events, total activities, activities list).

    Args:
        event_log_id: UUID string of the EventLog record.
    """
    from app.models import EventLog
    from app.services.ingestion import IngestionService

    session = _get_sync_session()
    ingestion = IngestionService()
    run = _RunTracker(self.request.id)
    lost_runs = run.start()

    try:
        event_log = session.get(EventLog, uuid.UUID(event_log_id))
        if event_log is None:
            logger.error(f"EventLog {event_log_id} not found")
            return {"status": "error", "message": "Event log not found"}

        if lost_runs >= _LOST_RUN_LIMIT:
            # The log itself stays usable; its counts are just not refreshed.
            event_log.error_message = _lost_runs_message("Computing statistics for this log", lost_runs)
            session.commit()
            logger.error("Giving up on stats for EventLog %s after %d lost runs", event_log_id, lost_runs)
            return {"status": "error", "message": event_log.error_message}

        if not event_log.case_id_column:
            logger.warning(
                f"EventLog {event_log_id} has no column mapping set, skipping stats"
            )
            return {"status": "skipped", "message": "No column mapping set"}

        if not event_log.file_path or not os.path.exists(event_log.file_path):
            logger.error(f"File not found for EventLog {event_log_id}")
            return {"status": "error", "message": "File not found"}

        mapping = {
            "case_id_column": event_log.case_id_column,
            "activity_column": event_log.activity_column,
            "timestamp_column": event_log.timestamp_column,
            "resource_column": event_log.resource_column,
            "cost_column": event_log.cost_column,
        }

        stats = _run_async(
            ingestion.apply_column_mapping(event_log.file_path, mapping)
        )

        event_log.total_cases = stats["total_cases"]
        event_log.total_events = stats["total_events"]
        event_log.total_activities = stats["total_activities"]
        event_log.activities_list = stats["activities_list"]

        session.commit()

        logger.info(
            f"Computed stats for EventLog {event_log_id}: "
            f"{stats['total_cases']} cases, {stats['total_events']} events, "
            f"{stats['total_activities']} activities"
        )

        return {"status": "success", "event_log_id": event_log_id, **stats}

    except Exception as e:
        logger.error(
            f"Error computing stats for EventLog {event_log_id}: {e}",
            exc_info=True,
        )
        session.rollback()

        try:
            self.retry(exc=e, countdown=2 ** self.request.retries * 15)
        except self.MaxRetriesExceededError:
            return {"status": "error", "message": str(e)}

    finally:
        run.finish()
        session.close()


# Uploads still "processing" after this many minutes are marked failed. Normal
# processing takes seconds to a few minutes; a task that died with its worker
# comes back on its own only after the broker's visibility timeout (65 min),
# and the user shouldn't stare at a spinner that long.
_STUCK_PROCESSING_MINUTES = int(os.getenv("FLOWMINER_STUCK_PROCESSING_MINUTES", "30") or 30)


@celery_app.task(name="app.workers.tasks.fail_stuck_event_logs")
def fail_stuck_event_logs(max_minutes: int | None = None):
    """Mark uploads that never finished processing as failed (S-018).

    Only logs with a file are considered: project imports create placeholder
    logs without one, and those wait for their file, not for a worker. If the
    lost task does come back later and succeeds, it sets the log to ready
    again and clears the message.
    """
    from app.models import EventLog, EventLogStatus

    minutes = max_minutes if max_minutes is not None else _STUCK_PROCESSING_MINUTES
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    session = _get_sync_session()
    try:
        stuck = session.execute(
            select(EventLog).where(
                EventLog.status == EventLogStatus.processing,
                EventLog.file_path.is_not(None),
                EventLog.created_at < cutoff,
            )
        ).scalars().all()
        for event_log in stuck:
            event_log.status = EventLogStatus.error
            event_log.error_message = (
                f"Processing didn't finish within {minutes} minutes. The background "
                "worker may have restarted or run out of memory while reading this "
                "file. Upload it again; if it fails the same way, an admin can check "
                "the worker logs (docker compose logs worker)."
            )
            logger.warning("Marked EventLog %s failed: stuck in processing since %s", event_log.id, event_log.created_at)
        session.commit()
        return {"status": "success", "failed": len(stuck)}
    except Exception as e:
        logger.error(f"fail_stuck_event_logs failed: {e}", exc_info=True)
        session.rollback()
        return {"status": "error", "message": str(e)}
    finally:
        session.close()


@celery_app.task(name="app.workers.tasks.delete_unbuilt_uploads")
def delete_unbuilt_uploads(max_age_days: int | None = None):
    """Delete uploads left at the column mapping step (P2-2).

    An upload saves the file and a row before the user maps the columns.
    When they leave instead of pressing "Build the event log", the row and
    the file stay. The project page lists them as "Not built yet" with
    Resume and Delete; after ``UNBUILT_UPLOAD_MAX_AGE_DAYS`` this job removes
    both.
    """
    from app.models import EventLog
    from app.models.event_log import UNBUILT_UPLOAD_MAX_AGE_DAYS, unbuilt_clause

    days = max_age_days if max_age_days is not None else UNBUILT_UPLOAD_MAX_AGE_DAYS
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    session = _get_sync_session()
    try:
        old = session.execute(
            select(EventLog).where(unbuilt_clause(), EventLog.created_at < cutoff)
        ).scalars().all()
        for event_log in old:
            if event_log.file_path:
                try:
                    os.remove(event_log.file_path)
                except FileNotFoundError:
                    pass
                except OSError as e:
                    logger.warning("Could not remove unbuilt upload %s: %s", event_log.file_path, e)
            session.delete(event_log)
        session.commit()
        if old:
            logger.info("Deleted %d uploads never built since %s", len(old), cutoff)
        return {"status": "success", "deleted": len(old)}
    except Exception as e:
        logger.error(f"delete_unbuilt_uploads failed: {e}", exc_info=True)
        session.rollback()
        return {"status": "error", "message": str(e)}
    finally:
        session.close()


@celery_app.task(name="app.workers.tasks.evaluate_alerts")
def evaluate_alerts(project_id: str):
    """
    Load all active alerts for a project, evaluate each one against its
    associated event log, send notifications for triggered alerts, and
    update the alert record.

    Args:
        project_id: UUID string of the Project.
    """
    from app.models import Alert, EventLog
    from app.services.alert_evaluator import AlertEvaluator
    from app.services.infra.notifier import Notifier
    from app.services.mining_engine import mining_engine

    session = _get_sync_session()
    evaluator = AlertEvaluator()
    notifier = Notifier()

    try:
        # Load all active alerts for this project
        result = session.execute(
            select(Alert).where(
                Alert.project_id == uuid.UUID(project_id),
                Alert.is_active == True,
            )
        )
        alerts = result.scalars().all()

        if not alerts:
            logger.info(f"No active alerts for project {project_id}")
            return {"status": "success", "evaluated": 0, "triggered": 0}

        evaluated = 0
        triggered = 0

        for alert in alerts:
            try:
                # Load associated event log
                event_log = session.get(EventLog, alert.event_log_id)
                if event_log is None:
                    logger.warning(
                        f"Event log {alert.event_log_id} not found for alert {alert.id}"
                    )
                    continue

                if not event_log.case_id_column or not event_log.file_path:
                    logger.warning(
                        f"Event log {alert.event_log_id} missing column mapping or file"
                    )
                    continue

                if not os.path.exists(event_log.file_path):
                    logger.warning(f"File not found: {event_log.file_path}")
                    continue

                df = mining_engine.load_event_log(
                    file_path=event_log.file_path,
                    case_id_col=event_log.case_id_column,
                    activity_col=event_log.activity_column,
                    timestamp_col=event_log.timestamp_column,
                    resource_col=event_log.resource_column,
                    cost_col=event_log.cost_column,
                )

                evaluation = evaluator.evaluate(alert, df)

                alert.last_value = evaluation["current_value"]
                evaluated += 1

                if evaluation["triggered"]:
                    alert.last_triggered = datetime.now(timezone.utc)
                    triggered += 1
                    logger.info(
                        f"Alert '{alert.name}' (ID: {alert.id}) TRIGGERED: "
                        f"metric={alert.metric}, value={evaluation['current_value']}, "
                        f"threshold={alert.threshold}"
                    )
                    notifier.send(alert, evaluation)
                else:
                    logger.debug(
                        f"Alert '{alert.name}' (ID: {alert.id}) OK: "
                        f"metric={alert.metric}, value={evaluation['current_value']}"
                    )

            except Exception as e:
                logger.error(
                    f"Error evaluating alert {alert.id}: {e}", exc_info=True
                )
                continue

        session.commit()

        logger.info(
            f"Alert evaluation for project {project_id}: "
            f"{evaluated} evaluated, {triggered} triggered"
        )

        return {
            "status": "success",
            "project_id": project_id,
            "evaluated": evaluated,
            "triggered": triggered,
        }

    except Exception as e:
        logger.error(
            f"Error evaluating alerts for project {project_id}: {e}",
            exc_info=True,
        )
        session.rollback()
        return {"status": "error", "message": str(e)}

    finally:
        session.close()


def _task_db_engine():
    """An async engine for one task. NullPool because every task runs on a
    fresh event loop, and pooled connections can't move between loops.
    Tests replace this."""
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    return create_async_engine(settings.DATABASE_URL, poolclass=NullPool)


# A scheduled sync tries a fetch this many more times after a network blip
# (connection refused or reset, timeout, HTTP 5xx) before it fails.
SCHEDULED_SYNC_RETRIES = 2


async def _run_sync_in_task(run_id: str | None = None, connector_id: str | None = None,
                            trigger: str = "manual", transient_retries: int = 0) -> dict:
    """Open a session and run one connector sync through the shared runner
    (app.services.connectors.sync_runner), the same code the API runs when
    no worker is available."""
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.models import Connector
    from app.services.connectors import sync_runner

    engine = _task_db_engine()
    try:
        async with AsyncSession(engine, expire_on_commit=False) as db:
            if run_id is None:
                connector = await db.get(Connector, uuid.UUID(connector_id))
                if connector is None:
                    return {"status": "failed", "message": "Connector not found"}
                if await sync_runner.active_run(db, connector.id) is not None:
                    return {"status": "skipped", "message": "A sync is already running"}
                run = await sync_runner.create_run(db, connector, trigger=trigger)
                run_id = str(run.id)
            run = await sync_runner.run_sync(db, run_id, transient_retries=transient_retries)
            return sync_runner.run_payload(run)
    finally:
        await engine.dispose()


@celery_app.task(name="app.workers.tasks.run_connector_sync")
def run_connector_sync(run_id: str):
    """Run a sync the API queued (POST /connectors/{id}/sync). The run row
    carries the progress the UI polls. No automatic retry: the run records the
    failure and the user, or the next scheduled run, tries again."""
    try:
        return _run_async(_run_sync_in_task(run_id=run_id))
    except Exception as e:
        logger.error("run_connector_sync %s crashed: %s", run_id, e, exc_info=True)
        return {"status": "failed", "message": type(e).__name__}


@celery_app.task(name="app.workers.tasks.sync_connector")
def sync_connector(connector_id: str):
    """Scheduled sync of one connector. Creates a run and goes through the
    same runner as a manual sync, so both apply the column mapping (falling
    back to the connector's default) and refresh the connector's one event
    log. Connector types resolve through get_connector_class in the runner,
    the same registry the API uses.

    A fetch that fails on a network blip is retried twice with a wait in
    between before the run is marked failed."""
    try:
        return _run_async(_run_sync_in_task(
            connector_id=connector_id, trigger="scheduled", transient_retries=SCHEDULED_SYNC_RETRIES))
    except Exception as e:
        logger.error("sync_connector %s crashed: %s", connector_id, e, exc_info=True)
        return {"status": "failed", "message": type(e).__name__}


def _demo_project_ids(session) -> set:
    """Projects of the shared demo account when DEMO_MODE is on, else empty.

    The demo's rules and alerts are showcase content with their run history
    seeded from the logs. Running them on the schedule would add a task per
    matching case every hour and load the 1.6M-event P2P log every five
    minutes, so the periodic jobs skip them.
    """
    if not settings.DEMO_MODE:
        return set()
    from app.models import Project, User

    return {
        row[0]
        for row in session.execute(
            select(Project.id).join(User, Project.created_by == User.id).where(
                User.email == settings.DEMO_USER_EMAIL
            )
        ).all()
    }


@celery_app.task(name="app.workers.tasks.scheduled_alert_check")
def scheduled_alert_check():
    """
    Periodic task that loads all active alerts across all projects and
    evaluates each one. This is intended to be run on a schedule
    (e.g., every 15 minutes via Celery Beat).
    """
    from app.models import Alert, Project

    session = _get_sync_session()

    try:
        # Get all distinct project IDs that have active alerts
        result = session.execute(
            select(Alert.project_id).where(Alert.is_active == True).distinct()
        )
        skip = _demo_project_ids(session)
        project_ids = [row[0] for row in result.all() if row[0] not in skip]

        if not project_ids:
            logger.info("No projects with active alerts found")
            return {"status": "success", "projects_checked": 0}

        logger.info(f"Running scheduled alert check for {len(project_ids)} projects")

        for project_id in project_ids:
            try:
                evaluate_alerts.delay(str(project_id))
            except Exception as e:
                logger.error(
                    f"Error dispatching alert evaluation for project {project_id}: {e}"
                )

        return {
            "status": "success",
            "projects_checked": len(project_ids),
        }

    except Exception as e:
        logger.error(f"Error in scheduled alert check: {e}", exc_info=True)
        return {"status": "error", "message": str(e)}

    finally:
        session.close()


def _legacy_report_frame(session, event_log):
    """The event log's frame as a log-based scheduled report may show it.

    Recipients are outside the app, so the project's privacy config applies
    with the viewer role's rules, the same as the dashboard report (A-019).
    Without this the email named the resources the config hides.
    """
    from app.models import PrivacyConfig
    from app.services.dashboard_access import redact_for_public
    from app.services.mining_engine import mining_engine

    df = mining_engine.load_event_log(
        file_path=event_log.file_path,
        case_id_col=event_log.case_id_column,
        activity_col=event_log.activity_column,
        timestamp_col=event_log.timestamp_column,
        resource_col=event_log.resource_column,
        cost_col=event_log.cost_column,
    )
    privacy = session.execute(
        select(PrivacyConfig).where(PrivacyConfig.project_id == event_log.project_id)
    ).scalar_one_or_none()
    return redact_for_public(df, privacy)


@celery_app.task(name="app.workers.tasks.send_scheduled_report")
def send_scheduled_report(report_id: str):
    """Generate and email a scheduled report for a single ScheduledReport record.

    A report with ``dashboard_id`` renders that dashboard's KPI and table
    widgets (see ``app.services.dashboard_report``). Otherwise it summarises
    its event log.
    """
    from app.models import Dashboard, ScheduledReport, EventLog
    import smtplib
    from email.mime.multipart import MIMEMultipart
    from email.mime.text import MIMEText
    from app.config import settings

    session = _get_sync_session()
    try:
        report = session.get(ScheduledReport, uuid.UUID(report_id))
        if not report or not report.is_active:
            return {"status": "skipped", "reason": "inactive or not found"}

        recipients = report.email_recipients or []
        if not recipients:
            return {"status": "skipped", "reason": "no recipients"}

        if report.dashboard_id is not None:
            from app.services.dashboard_report import render_dashboard_report

            dashboard = session.get(Dashboard, report.dashboard_id)
            if dashboard is None:
                return {"status": "skipped", "reason": "dashboard not found"}
            report_result = render_dashboard_report(session, dashboard, report)
        else:
            event_log = session.get(EventLog, report.event_log_id) if report.event_log_id else None
            if not event_log or not event_log.file_path or not event_log.case_id_column:
                return {"status": "skipped", "reason": "event log not ready"}

            report_result = _render_report(_legacy_report_frame(session, event_log), report)
        html_content = report_result.get("html", "<p>Report generation failed.</p>")

        msg = MIMEMultipart()
        msg["Subject"] = f"[FlowMiner] Scheduled Report: {report.name}"
        msg["From"] = getattr(settings, "SMTP_FROM", "reports@flowminer.io")
        msg["To"] = ", ".join(recipients)
        msg.attach(MIMEText(html_content, "html"))

        smtp_host = getattr(settings, "SMTP_HOST", "localhost")
        smtp_port = int(getattr(settings, "SMTP_PORT", 587))
        smtp_user = getattr(settings, "SMTP_USER", "")
        smtp_pass = getattr(settings, "SMTP_PASS", "")

        # Dev fallback: if SMTP isn't configured, write the rendered email
        # to /data/uploads/_outbox/<report_id>.eml instead of sending.
        # This lets contributors verify the scheduled-report pipeline
        # end-to-end without a real mail server.
        if smtp_host in ("", "localhost") and not smtp_user:
            outbox_dir = os.path.join(settings.UPLOAD_DIR, "_outbox")
            os.makedirs(outbox_dir, exist_ok=True)
            outbox_path = os.path.join(outbox_dir, f"{report_id}_{int(datetime.now(timezone.utc).timestamp())}.eml")
            with open(outbox_path, "wb") as fh:
                fh.write(msg.as_bytes())
            logger.info("SMTP not configured — wrote scheduled report to %s", outbox_path)
        else:
            with smtplib.SMTP(smtp_host, smtp_port, timeout=30) as server:
                if smtp_user and smtp_pass:
                    server.starttls()
                    server.login(smtp_user, smtp_pass)
                server.send_message(msg)

        report.last_sent_at = datetime.now(timezone.utc)
        report.send_count = (report.send_count or 0) + 1
        session.commit()

        logger.info(f"Scheduled report {report_id} sent to {recipients}")
        return {"status": "sent", "recipients": recipients}

    except Exception as e:
        logger.error(f"Scheduled report {report_id} failed: {e}", exc_info=True)
        return {"status": "error", "message": str(e)}
    finally:
        session.close()


@celery_app.task(name="app.workers.tasks.dispatch_scheduled_reports")
def dispatch_scheduled_reports():
    """Periodic task: check all active scheduled reports and dispatch any that are due."""
    from app.models import ScheduledReport

    session = _get_sync_session()
    try:
        result = session.execute(
            select(ScheduledReport).where(ScheduledReport.is_active == True)
        )
        reports = result.scalars().all()
        dispatched = 0

        now = datetime.now(timezone.utc)
        for report in reports:
            last = report.last_sent_at
            freq = report.frequency.value if hasattr(report.frequency, 'value') else str(report.frequency)

            should_send = False
            if last is None:
                should_send = True
            elif freq == "daily" and (now - last).total_seconds() >= 86400:
                should_send = True
            elif freq == "weekly" and (now - last).total_seconds() >= 604800:
                should_send = True
            elif freq == "monthly" and (now - last).total_seconds() >= 2592000:
                should_send = True

            if should_send:
                send_scheduled_report.delay(str(report.id))
                dispatched += 1

        return {"status": "success", "dispatched": dispatched}
    except Exception as e:
        logger.error(f"dispatch_scheduled_reports failed: {e}", exc_info=True)
        return {"status": "error", "message": str(e)}
    finally:
        session.close()


@celery_app.task(name="app.workers.tasks.evaluate_all_alerts")
def evaluate_all_alerts():
    """Deprecated alias for ``scheduled_alert_check``.

    The old behaviour fanned out a per-project ``evaluate_alerts`` task to
    *every* project regardless of whether it had any active alerts.
    ``scheduled_alert_check`` does the same per-project fan-out but only for
    projects that actually have an active alert, so it is strictly cheaper
    with identical results. Kept as a thin alias so any lingering callers
    (or queued beat jobs) keep working.
    """
    return scheduled_alert_check()


@celery_app.task(name="app.workers.tasks.evaluate_action_rules")
def evaluate_action_rules(project_id: str):
    """Evaluate every enabled ActionRule for a project and dispatch its action
    against each matched case, inserting real Task rows / firing notifications.

    Mirrors the synchronous ``/action-rules/{id}/evaluate`` endpoint: it loads
    the rule's linked event log, builds the case snapshots via
    ``evaluate_rule``, and calls ``dispatch_action`` for every match — but with
    cooldown enforcement so the beat schedule doesn't re-fire a rule that has
    triggered within its ``cooldown_seconds`` window.

    ``dispatch_action`` is ``async`` and writes Task rows inside a SAVEPOINT on
    an ``AsyncSession``, so the whole per-project rule loop runs on a single
    async session via ONE ``_run_async`` call. This is deliberate: ``_run_async``
    creates and *closes* a fresh event loop per invocation, and asyncpg
    connections from the shared ``AsyncAdaptedQueuePool`` are bound to the loop
    that created them. Calling ``_run_async`` once per rule (the previous
    implementation) closed the loop after rule #1, then rule #2 reused a pooled
    connection on a brand-new loop → "Future attached to a different loop" /
    "Event loop is closed", silently failing every rule after the first. By
    running the entire loop inside one coroutine on one loop, every pooled
    connection lives and dies on the same loop.

    The rule-metadata bookkeeping (last_triggered_at, trigger_count,
    ActionRuleExecution rows) is committed on the same async session so it stays
    consistent with the inserted Tasks. Each rule is wrapped in its own
    try/except + per-rule commit so one rule's failure can't abort the others.
    """
    from app.models import EventLog
    from app.models.action_rule import ActionRule, ActionRuleExecution
    from app.services.action_engine import dispatch_action, evaluate_rule
    from app.services.infra.notifier import Notifier
    from app.services.mining_engine import mining_engine
    from app.database import async_session

    notifier = Notifier()

    # Snapshot the enabled rule ids on a sync session so the async dispatch
    # session below only does writes it owns. The async coroutine re-loads each
    # rule fresh on its own session.
    session = _get_sync_session()
    try:
        rule_ids = [
            row[0]
            for row in session.execute(
                select(ActionRule.id).where(
                    ActionRule.project_id == uuid.UUID(project_id),
                    ActionRule.enabled == True,  # noqa: E712
                )
            ).all()
        ]
    finally:
        session.close()

    if not rule_ids:
        logger.info("No enabled action rules for project %s", project_id)
        return {"status": "success", "evaluated": 0, "triggered": 0}

    now = datetime.now(timezone.utc)

    async def _process_all_rules() -> tuple[int, int]:
        """Run the ENTIRE per-rule loop inside one coroutine on one event loop.

        Opens a single ``async_session`` shared across all rules; each rule has
        its own try/except so one failure doesn't abort the rest, and commits
        per rule so a later rule's failure can't roll back an earlier rule's
        Tasks/executions. Returns ``(matched_cases, triggered_rules)``.
        """
        matched_total = 0
        triggered_rules = 0
        async with async_session() as db:
            for rule_id in rule_ids:
                try:
                    rule = await db.get(ActionRule, rule_id)
                    if rule is None or not rule.enabled:
                        continue

                    # Cooldown: skip if it triggered within the cooldown window.
                    last = rule.last_triggered_at
                    if last is not None:
                        if last.tzinfo is None:
                            last = last.replace(tzinfo=timezone.utc)
                        if (now - last).total_seconds() < (rule.cooldown_seconds or 0):
                            logger.debug("Rule %s skipped — within cooldown", rule.id)
                            continue

                    if not rule.event_log_id:
                        logger.debug("Rule %s has no linked event log — skipping", rule.id)
                        continue

                    event_log = await db.get(EventLog, rule.event_log_id)
                    if (
                        not event_log
                        or not event_log.file_path
                        or not event_log.case_id_column
                        or not os.path.exists(event_log.file_path)
                    ):
                        logger.debug("Rule %s: event log not ready — skipping", rule.id)
                        continue

                    # load_event_log is synchronous CPU work; running it inline
                    # on the event loop is fine (the API endpoint does the same).
                    df = mining_engine.load_event_log(
                        file_path=event_log.file_path,
                        case_id_col=event_log.case_id_column,
                        activity_col=event_log.activity_column,
                        timestamp_col=event_log.timestamp_column,
                        resource_col=event_log.resource_column,
                        cost_col=event_log.cost_column,
                    )

                    matches = evaluate_rule(df, rule.condition)

                    # Inject the firing rule's id into the action params so the
                    # downstream Task gets source_rule_id and the webhook payload
                    # gets rule_id (params alone are user-authored and carry no
                    # rule id). dispatch_action / _insert_task read params['rule_id'].
                    action = {
                        **rule.action,
                        "params": {
                            **(rule.action.get("params") or {}),
                            "rule_id": str(rule.id),
                        },
                    }

                    for case in matches:
                        detail = await dispatch_action(
                            action,
                            case,
                            dry_run=False,
                            notifier=notifier,
                            db=db,
                            event_log_id=rule.event_log_id,
                            created_by=rule.created_by,
                            project_id=rule.project_id,
                        )
                        db.add(
                            ActionRuleExecution(
                                rule_id=rule.id,
                                case_id=case["case_id"],
                                success=bool(detail.get("success", False)),
                                details=detail,
                            )
                        )

                    if matches:
                        rule.trigger_count = (rule.trigger_count or 0) + len(matches)
                        rule.last_triggered_at = now
                        triggered_rules += 1

                    matched_total += len(matches)
                    # Commit per rule so one rule's later failure can't roll back
                    # an earlier rule's Tasks/executions.
                    await db.commit()
                except Exception as e:  # noqa: BLE001
                    logger.error(
                        "Error evaluating action rule %s: %s", rule_id, e, exc_info=True
                    )
                    # Roll back this rule's partial work so the shared session is
                    # usable for the next rule.
                    try:
                        await db.rollback()
                    except Exception:  # noqa: BLE001
                        pass
                    continue
        return matched_total, triggered_rules

    # ONE _run_async call for the whole project — one event loop owns every
    # pooled asyncpg connection for the duration of the loop.
    try:
        evaluated, triggered = _run_async(_process_all_rules())
    except Exception as e:  # noqa: BLE001
        logger.error(
            "Action-rule evaluation for project %s failed: %s", project_id, e,
            exc_info=True,
        )
        return {"status": "error", "message": str(e)}

    logger.info(
        "Action-rule evaluation for project %s: %d matched cases, %d rules triggered "
        "across %d rules",
        project_id, evaluated, triggered, len(rule_ids),
    )
    return {
        "status": "success",
        "project_id": project_id,
        "rules": len(rule_ids),
        "matched_cases": evaluated,
        "triggered": triggered,
    }


@celery_app.task(name="app.workers.tasks.dispatch_all_action_rules")
def dispatch_all_action_rules():
    """Periodic fan-out: enqueue ``evaluate_action_rules`` for every project
    that has at least one enabled ActionRule. Mirrors ``evaluate_all_alerts`` /
    ``scheduled_alert_check`` — one ``.delay`` per project so each project's
    evaluation runs in its own isolated worker task.
    """
    from app.models.action_rule import ActionRule

    session = _get_sync_session()
    try:
        skip = _demo_project_ids(session)
        project_ids = [
            row[0]
            for row in session.execute(
                select(ActionRule.project_id)
                .where(ActionRule.enabled == True)  # noqa: E712
                .distinct()
            ).all()
            if row[0] not in skip
        ]

        if not project_ids:
            logger.info("No projects with enabled action rules found")
            return {"status": "success", "projects_fanned_out": 0}

        for project_id in project_ids:
            try:
                evaluate_action_rules.delay(str(project_id))
            except Exception as e:
                logger.error(
                    "Error dispatching action-rule evaluation for project %s: %s",
                    project_id, e,
                )

        return {"status": "success", "projects_fanned_out": len(project_ids)}
    except Exception as e:
        logger.error("dispatch_all_action_rules failed: %s", e, exc_info=True)
        return {"status": "error", "message": str(e)}
    finally:
        session.close()


def _connector_schedule_due(schedule: str, last_sync, now: datetime) -> bool:
    """Whether a connector with this ``schedule`` is due. See
    app.services.connectors.schedule for the accepted forms."""
    from app.services.connectors.schedule import is_due

    return is_due(schedule, last_sync, now)


@celery_app.task(name="app.workers.tasks.scan_connector_schedules")
def scan_connector_schedules():
    """Periodic task: enqueue ``sync_connector`` for each scheduled connector
    that is due.

    Active connectors are due by their last successful sync. A connector
    whose sync failed (error) keeps its schedule too, counted from its last
    attempt, so a blip doesn't stop it for good but a broken source is tried
    once per interval, not on every scan. One that never synced and failed
    its test (error, no runs) and one never tested (inactive) wait for a
    person to run it first.
    """
    from sqlalchemy import func

    from app.models import Connector, ConnectorStatus, ConnectorSyncRun

    session = _get_sync_session()
    try:
        connectors = session.execute(
            select(Connector).where(
                Connector.schedule.is_not(None),
                Connector.status.in_((ConnectorStatus.active, ConnectorStatus.error)),
            )
        ).scalars().all()

        failing = [c.id for c in connectors if c.status == ConnectorStatus.error]
        last_attempt: dict = {}
        if failing:
            last_attempt = dict(session.execute(
                select(ConnectorSyncRun.connector_id, func.max(ConnectorSyncRun.created_at))
                .where(ConnectorSyncRun.connector_id.in_(failing))
                .group_by(ConnectorSyncRun.connector_id)
            ).all())

        now = datetime.now(timezone.utc)
        dispatched = 0
        for connector in connectors:
            try:
                base = connector.last_sync
                if connector.status == ConnectorStatus.error:
                    base = last_attempt.get(connector.id)
                    if base is None:
                        continue
                if _connector_schedule_due(connector.schedule, base, now):
                    sync_connector.delay(str(connector.id))
                    dispatched += 1
            except Exception as e:
                logger.error(
                    "Error scheduling connector %s: %s", connector.id, e
                )
                continue

        return {
            "status": "success",
            "scanned": len(connectors),
            "dispatched": dispatched,
        }
    except Exception as e:
        logger.error("scan_connector_schedules failed: %s", e, exc_info=True)
        return {"status": "error", "message": str(e)}
    finally:
        session.close()


@celery_app.task(name="app.workers.tasks.stream_audit_to_siem")
def stream_audit_to_siem():
    """Push new audit rows to a SIEM HEC. Set SIEM_HEC_URL to enable.

    Ships *forward* from a persisted ``(created_at, id)`` cursor so no event
    is ever permanently skipped and none is re-shipped on subsequent runs.

    On the very first run (no cursor in Redis) we start from the OLDEST
    unsent row and walk forward in batches; each successful batch advances
    the cursor to the last row shipped. ``id`` is a UUID (not monotonic), so
    ``created_at`` is the primary ordering key with ``id`` as a stable
    tiebreaker for rows sharing a timestamp.
    """
    import json as _json
    import os as _os
    import httpx as _httpx

    url = _os.getenv("SIEM_HEC_URL", "").strip()
    if not url:
        return {"status": "skipped", "reason": "SIEM_HEC_URL not set"}

    from app.models import AuditLog
    from sqlalchemy import and_, or_

    _BATCH = 500
    _CURSOR_KEY = "flowminer:siem:cursor"

    def _parse_cursor(raw):
        """Decode a ``"<created_at_iso>|<id>"`` cursor → (datetime, str) or None."""
        if not raw or "|" not in raw:
            return None
        ts_raw, id_raw = raw.split("|", 1)
        try:
            from datetime import datetime as _dt

            return _dt.fromisoformat(ts_raw), id_raw
        except Exception:
            return None

    session = _get_sync_session()
    try:
        import redis as _redis
        try:
            rc = _redis.from_url(settings.REDIS_URL, decode_responses=True)
            cursor = _parse_cursor(rc.get(_CURSOR_KEY))
        except Exception:
            rc = None
            cursor = None

        # Walk forward in created_at/id order. With no cursor we start from the
        # oldest row; otherwise we take only rows strictly after the cursor.
        stmt = select(AuditLog).order_by(
            AuditLog.created_at.asc(), AuditLog.id.asc()
        ).limit(_BATCH)
        if cursor is not None:
            cur_ts, cur_id = cursor
            stmt = stmt.where(
                or_(
                    AuditLog.created_at > cur_ts,
                    and_(
                        AuditLog.created_at == cur_ts,
                        AuditLog.id > cur_id,
                    ),
                )
            )

        ship = session.execute(stmt).scalars().all()
        if not ship:
            return {"status": "ok", "shipped": 0}

        payload = "\n".join(
            _json.dumps(
                {
                    "event": {
                        "id": str(r.id),
                        "user_id": str(r.user_id) if r.user_id else None,
                        "user_email": r.user_email,
                        "ip_address": r.ip_address,
                        "method": r.method,
                        "path": r.path,
                        "status_code": r.status_code,
                        "resource_type": r.resource_type,
                        "resource_id": r.resource_id,
                        "action": r.action,
                        "created_at": r.created_at.isoformat() if r.created_at else None,
                    },
                    "source": "flowminer",
                },
                default=str,
            )
            for r in ship
        )

        headers = {"Content-Type": "application/x-ndjson"}
        token = _os.getenv("SIEM_HEC_TOKEN", "").strip()
        if token:
            headers["Authorization"] = f"Splunk {token}"

        try:
            with _httpx.Client(timeout=15) as client:
                resp = client.post(url, content=payload, headers=headers)
                resp.raise_for_status()
        except Exception as e:
            logger.warning("SIEM shipment failed: %s", e)
            return {"status": "error", "message": str(e)}

        # Advance the cursor to the LAST row shipped (rows are ascending), so
        # the next run resumes strictly after it.
        if rc is not None:
            try:
                last = ship[-1]
                cur_ts = last.created_at.isoformat() if last.created_at else ""
                rc.set(_CURSOR_KEY, f"{cur_ts}|{last.id}")
            except Exception:
                pass

        return {"status": "ok", "shipped": len(ship)}
    finally:
        session.close()


@celery_app.task(name="app.workers.tasks.check_anomaly_subscriptions")
def check_anomaly_subscriptions():
    """Walk active alerts whose name is tagged ``streaming_anomaly``
    and fire them when conformance fitness drops below threshold.
    """
    session = _get_sync_session()
    notifier = None
    try:
        from app.models import Alert, EventLog, EventLogStatus
        from app.services.infra.notifier import Notifier
        from app.services.mining_engine import mining_engine
        from sqlalchemy import select

        notifier = Notifier()

        # Anomaly subscriptions are ordinary active alerts tagged
        # ``streaming_anomaly``. The Alert model has no ``description`` column
        # (referencing it raised AttributeError and aborted the whole sweep on
        # the first active alert), so the tag lives in ``name``. There is also
        # no AlertCondition.custom — the enum is only gt/lt/eq/gte/lte — so
        # filter on is_active and the tag.
        alerts = session.execute(
            select(Alert).where(Alert.is_active == True)  # noqa: E712
        ).scalars().all()

        fired = 0
        for alert in alerts:
            try:
                # Tag check is inside the per-alert try so one bad row can't
                # kill the entire sweep.
                if "streaming_anomaly" not in (getattr(alert, "name", "") or ""):
                    continue
                log = session.execute(
                    select(EventLog)
                    .where(EventLog.project_id == alert.project_id, EventLog.status == EventLogStatus.ready)
                    .order_by(EventLog.created_at.desc())
                ).scalars().first()
                if not log or not log.file_path or not os.path.exists(log.file_path):
                    continue
                df = mining_engine.load_event_log(
                    file_path=log.file_path,
                    case_id_col=log.case_id_column,
                    activity_col=log.activity_column,
                    timestamp_col=log.timestamp_column,
                    resource_col=log.resource_column,
                    cost_col=log.cost_column,
                )
                result = mining_engine.run_conformance(df)
                fitness = float(result.get("fitness", 0))
                # Alert.threshold (Float) holds the fitness floor; default 0.85
                # when unset. There is no .threshold_value column.
                threshold = float(alert.threshold if alert.threshold is not None else 0.85)
                alert.last_value = fitness
                if fitness < threshold:
                    alert.last_triggered = datetime.now(timezone.utc)
                    fired += 1
                    evaluation = {
                        "triggered": True,
                        "current_value": fitness,
                        "message": (
                            f"Conformance fitness {fitness:.2f} dropped below "
                            f"the anomaly threshold {threshold:.2f} on '{log.name}'."
                        ),
                    }
                    try:
                        notifier.send(alert, evaluation)
                    except Exception as send_exc:
                        logger.warning(
                            "anomaly notify failed for alert %s: %s", alert.id, send_exc
                        )
            except Exception as e:
                logger.warning("anomaly check failed for alert %s: %s", alert.id, e)
                continue
        session.commit()
        return {"status": "ok", "fired": fired}
    finally:
        session.close()


@celery_app.task(name="app.workers.tasks.backup_database")
def backup_database():
    """Nightly pg_dump (custom format) → BACKUP_DIR/flowminer-YYYYMMDD-HHMMSS.dump.

    Uses ``pg_dump -Fc`` (PostgreSQL custom format): natively compressed and
    restorable with ``pg_restore`` — which supports parallel (``--jobs``) and
    selective restore. The previous implementation wrote plain SQL and gzipped
    it in Python, which only ``psql`` could replay (no parallel/selective
    restore). Retains the last 7 dumps.

    Writes to ``settings.BACKUP_DIR`` — a dedicated path (compose ``backup_data``
    volume) rather than inside UPLOAD_DIR, so a restore of the uploads volume
    never clobbers the dumps and vice-versa.

    IMPORTANT: the dump does NOT contain ``FLOWMINER_ENCRYPTION_KEY``. Restoring
    it onto an instance with a different key leaves every stored connector
    credential / LLM key unreadable, with no error at boot. Back the key up
    separately — see docs/BACKUP.md. For off-box durability, copy BACKUP_DIR to
    object storage (see docker-compose.backup.yml / ``make backup``).
    """
    import subprocess

    from urllib.parse import urlparse

    backup_dir = settings.BACKUP_DIR
    os.makedirs(backup_dir, exist_ok=True)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    target = os.path.join(backup_dir, f"flowminer-{stamp}.dump")

    url = urlparse(_sync_url.replace("postgresql+psycopg2://", "postgresql://"))
    env = os.environ.copy()
    if url.password:
        env["PGPASSWORD"] = url.password

    cmd = [
        "pg_dump",
        "-h", url.hostname or "db",
        "-p", str(url.port or 5432),
        "-U", url.username or "flowminer",
        "-d", (url.path or "/flowminer").lstrip("/"),
        "--no-owner",
        "--no-acl",
        "-Fc",            # custom format → compressed + pg_restore-able
        "-f", target,
    ]

    try:
        proc = subprocess.run(cmd, stderr=subprocess.PIPE, env=env, timeout=600)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.decode("utf-8", errors="replace"))
    except FileNotFoundError:
        logger.warning("pg_dump not available in worker image — skipping backup")
        return {"status": "skipped", "reason": "pg_dump not installed"}
    except Exception as e:
        logger.error("Backup failed: %s", e, exc_info=True)
        if os.path.exists(target):
            try:
                os.remove(target)
            except OSError:
                pass
        return {"status": "error", "message": str(e)}

    # Retain only the last 7 dumps
    try:
        backups = sorted(
            [f for f in os.listdir(backup_dir) if f.endswith(".dump")],
            reverse=True,
        )
        for old in backups[7:]:
            try:
                os.remove(os.path.join(backup_dir, old))
            except OSError:
                pass
    except OSError:
        pass

    return {"status": "ok", "path": target, "size_bytes": os.path.getsize(target)}


# Inbox task statuses that still need someone (see app/models/task.py).
_OPEN_TASK_STATUSES = ("open", "in_progress", "snoozed")


DRIFT_TASK_SOURCE = "conformance_drift"


def _is_job_drift_task(task) -> bool:
    """A drift task the nightly job made. The job marks its tasks with
    context.source; a person (created_by) or an action rule (source_rule_id)
    never made one of these, so the job may refresh or close it."""
    return (
        (task.context or {}).get("source") == DRIFT_TASK_SOURCE
        and task.created_by is None
        and task.source_rule_id is None
    )


@celery_app.task(name="app.workers.tasks.check_conformance_drift")
def check_conformance_drift():
    """Nightly job: for every ready event log with mapping, run the JSD-based
    DriftDetector over the log and, when a drift passes
    ``drift_task_decision`` (enough windows, enough cases per window, a
    change that stands out from the log's usual noise), put a task in the
    project inbox describing the change.

    Medium priority by default, High only for a large change (see
    ``DRIFT_TASK_HIGH_PRIORITY_JSD``). When a log no longer passes, the job
    closes the open or snoozed drift tasks it made for that log earlier.
    Tasks a person or an action rule created are never touched.

    Delivery is an inbox Task (the same surface the action engine writes
    to). The sync Celery session can insert a Task directly, and an Alert
    would need a non-null event_log_id and a valid AlertCondition anyway.
    """
    from app.models import EventLog, EventLogStatus
    from app.models.task import Task
    from app.services.drift import drift_task_decision, drift_task_description
    from app.services.mining_engine import mining_engine

    session = _get_sync_session()
    try:
        logs = session.execute(
            select(EventLog).where(
                EventLog.status == EventLogStatus.ready,
                EventLog.case_id_column.is_not(None),
                EventLog.hidden == False,  # noqa: E712
            )
        ).scalars().all()

        checked = 0
        drifts = 0
        closed = 0
        for event_log in logs:
            if not event_log.file_path or not os.path.exists(event_log.file_path):
                continue
            try:
                df = mining_engine.load_event_log(
                    file_path=event_log.file_path,
                    case_id_col=event_log.case_id_column,
                    activity_col=event_log.activity_column,
                    timestamp_col=event_log.timestamp_column,
                    resource_col=event_log.resource_column,
                    cost_col=event_log.cost_column,
                )
                drift_result = mining_engine.detect_drifts(df)
            except Exception as e:
                logger.warning("drift check failed for %s: %s", event_log.id, e)
                continue

            checked += 1
            # One open drift task per log. The job runs every night, and it
            # used to add another copy of the same task each time (S-014).
            job_tasks = [
                t
                for t in session.execute(
                    select(Task)
                    .where(
                        Task.event_log_id == event_log.id,
                        Task.status.in_(_OPEN_TASK_STATUSES),
                    )
                    .order_by(Task.created_at.desc())
                ).scalars()
                if _is_job_drift_task(t)
            ]

            decision = drift_task_decision(drift_result)
            if decision is None:
                # Too little data or no real change. Close what an earlier,
                # looser run raised. Leave in-progress ones to the person
                # working on them.
                for t in job_tasks:
                    if t.status in ("open", "snoozed"):
                        t.status = "closed"
                        t.resolved_at = datetime.now(timezone.utc)
                        t.context = {
                            **(t.context or {}),
                            "closed_by_job": "The latest drift check found no change big enough to report.",
                        }
                        closed += 1
                continue

            drifts += 1
            summary = drift_result.get("summary", {}) if isinstance(drift_result, dict) else {}
            description = drift_task_description(decision)
            context = {
                "source": DRIFT_TASK_SOURCE,
                "summary": summary,
                "top_drift": decision["drift"],
                "auto_priority": decision["priority"],
            }
            existing = job_tasks[0] if job_tasks else None
            if existing is not None:
                # Refresh with tonight's numbers. Only move the priority if
                # nobody changed it since the job set it (tasks from before
                # auto_priority existed were always "high").
                last_auto = (existing.context or {}).get("auto_priority", "high")
                if existing.priority == last_auto:
                    existing.priority = decision["priority"]
                existing.description = description
                existing.context = {**(existing.context or {}), **context}
                continue
            session.add(
                Task(
                    project_id=event_log.project_id,
                    event_log_id=event_log.id,
                    title=f"Conformance drift detected on {event_log.name}",
                    description=description,
                    priority=decision["priority"],
                    status="open",
                    context=context,
                )
            )

        session.commit()
        return {"status": "success", "checked": checked, "drifts": drifts, "closed": closed}
    except Exception as e:
        logger.error(f"check_conformance_drift failed: {e}", exc_info=True)
        session.rollback()
        return {"status": "error", "message": str(e)}
    finally:
        session.close()


@celery_app.task(name="app.workers.tasks.reset_demo_data")
def reset_demo_data():
    """Hourly demo reset.

    Re-runs the seeder, which adds any missing demo content and changes
    nothing that exists. No-op when
    ``settings.DEMO_MODE`` is off so the task is safe to register
    unconditionally in the beat schedule — on normal deployments it
    fires every hour and immediately returns.
    """
    if not settings.DEMO_MODE:
        return {"status": "skipped", "reason": "DEMO_MODE off"}

    from app.database import async_session
    from app.services.demo_seeder import reset_demo_data as _reset

    async def _inner():
        async with async_session() as session:
            await _reset(session)

    # Same advisory lock as API startup (app.main._startup_lock), so this
    # top-up never runs alongside a booting API's seeder and adds rows twice.
    from sqlalchemy import text

    from app.database import sync_engine

    try:
        if sync_engine.dialect.name == "postgresql":
            with sync_engine.connect() as conn:
                conn.execute(text("SELECT pg_advisory_lock(:key)"), {"key": 0x666C6F776D696E65})
                try:
                    _run_async(_inner())
                finally:
                    conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": 0x666C6F776D696E65})
        else:
            _run_async(_inner())
        return {"status": "reset"}
    except Exception as e:
        logger.exception("demo reset failed")
        return {"status": "error", "message": str(e)[:500]}
