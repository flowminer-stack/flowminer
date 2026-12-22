"""
Celery application configuration for FlowMiner background task processing.
"""

from celery import Celery
from celery.schedules import crontab
from app.config import settings

# Queues (S-020). Each one has its own worker in docker-compose.yml and the
# Helm chart, so a long job in one can't hold up the others.
#
#   interactive  upload processing, event log stats and manual connector
#                syncs: what a person is waiting for.
#   celery       the default queue. Everything beat starts, plus the jobs
#                those start (alerts, reports, connector syncs, drift, backups).
#   heavy        long analyses, such as the conformance alignment job.
#
# The default keeps the name "celery" so a message queued before an upgrade
# still has a consumer. A worker started without --queues reads only that one.
QUEUE_INTERACTIVE = "interactive"
QUEUE_DEFAULT = "celery"
QUEUE_HEAVY = "heavy"

celery_app = Celery(
    "flowminer",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_default_queue=QUEUE_DEFAULT,
    task_routes={
        "app.workers.tasks.process_uploaded_file": {"queue": QUEUE_INTERACTIVE},
        "app.workers.tasks.compute_event_log_stats": {"queue": QUEUE_INTERACTIVE},
        # A sync someone started by hand and is watching.
        "app.workers.tasks.run_connector_sync": {"queue": QUEUE_INTERACTIVE},
        "app.workers.tasks.run_discovery_task": {"queue": QUEUE_INTERACTIVE},
        "app.workers.conformance_tasks.run_alignment": {"queue": QUEUE_HEAVY},
    },
    task_time_limit=3600,
    task_soft_time_limit=3000,
    # A task is acknowledged when it finishes, not when a worker takes it.
    # If the worker process dies mid-task (OOM kill, deploy, crash) the
    # message goes back on the queue instead of vanishing, which used to
    # leave an upload "processing" forever (S-018). Retries of a task that
    # keeps killing its worker are capped in app.workers.tasks
    # (_LOST_RUN_LIMIT), and fail_stuck_event_logs below catches whatever
    # still never finishes.
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    # With late acks a worker should only hold the task it is running,
    # not a prefetched backlog a crash would delay.
    worker_prefetch_multiplier=1,
    # When the whole worker container dies, its unacknowledged messages
    # return to the queue after this many seconds. It must exceed the
    # task time limit, or a long task still running would be handed to a
    # second worker.
    broker_transport_options={"visibility_timeout": 3600 + 300},
)

# ─── Celery Beat schedule ────────────────────────────────────────────────────
# Periodic jobs dispatched by the beat scheduler container. Each entry maps
# a schedule to a task name; actual work happens in app.workers.tasks.
#
# Every entry has "expires": a run that waited that many seconds for a free
# worker is dropped. Without it, a worker that was down or busy for an hour
# would come back to a pile of stale runs of the same job (S-020).
celery_app.conf.beat_schedule = {
    "dispatch-scheduled-reports-every-5-min": {
        "task": "app.workers.tasks.dispatch_scheduled_reports",
        "schedule": 300.0,  # every 5 minutes
        "options": {"expires": 300},
    },
    "evaluate-alerts-every-5-min": {
        # scheduled_alert_check filters to projects that actually have active
        # alerts before fanning out, instead of dispatching to every project.
        "task": "app.workers.tasks.scheduled_alert_check",
        "schedule": 300.0,
        "options": {"expires": 300},
    },
    "conformance-drift-nightly": {
        "task": "app.workers.tasks.check_conformance_drift",
        "schedule": crontab(hour=2, minute=0),  # 02:00 UTC daily
        "options": {"expires": 6 * 3600},
    },
    "database-backup-daily": {
        "task": "app.workers.tasks.backup_database",
        "schedule": crontab(hour=3, minute=0),  # 03:00 UTC daily
        "options": {"expires": 6 * 3600},
    },
    "stream-audit-to-siem": {
        "task": "app.workers.tasks.stream_audit_to_siem",
        "schedule": 60.0,  # every minute — no-op if SIEM_HEC_URL not set
        "options": {"expires": 60},
    },
    "anomaly-subscription-check": {
        "task": "app.workers.tasks.check_anomaly_subscriptions",
        "schedule": 300.0,
        "options": {"expires": 300},
    },
    "dispatch-action-rules": {
        "task": "app.workers.tasks.dispatch_all_action_rules",
        "schedule": 300.0,  # every 5 minutes
        "options": {"expires": 300},
    },
    "connector-auto-sync": {
        "task": "app.workers.tasks.scan_connector_schedules",
        "schedule": 600.0,  # every 10 minutes
        "options": {"expires": 600},
    },
    # Marks uploads that never finished processing as failed, with a
    # message the UI shows, instead of leaving them "processing" (S-018).
    "fail-stuck-event-logs": {
        "task": "app.workers.tasks.fail_stuck_event_logs",
        "schedule": 300.0,  # every 5 minutes
        "options": {"expires": 300},
    },
    # Uploads left at the column mapping step for a week (P2-2).
    "delete-unbuilt-uploads-daily": {
        "task": "app.workers.tasks.delete_unbuilt_uploads",
        "schedule": crontab(hour=4, minute=0),  # 04:00 UTC daily
        "options": {"expires": 6 * 3600},
    },
    # Demo instance: wipe and re-seed every hour. The task itself
    # no-ops unless settings.DEMO_MODE is true, so this entry is safe
    # to ship on every deployment.
    "reset-demo-data-hourly": {
        "task": "app.workers.tasks.reset_demo_data",
        "schedule": crontab(minute=0),
        "options": {"expires": 3600},
    },
}

# Memory pressure and clean-shutdown trace, as in the API (S-024). The worker
# main process samples the whole container's memory, children included.
from celery.signals import beat_init, worker_ready, worker_shutdown, worker_shutting_down  # noqa: E402


@worker_ready.connect
def _start_runtime_watch(sender=None, **_kwargs) -> None:
    from app.services.infra.runtime_watch import start_watch

    # The compose files name each worker after its queue (interactive@host),
    # so make doctor can say which one stopped.
    name = str(getattr(sender, "hostname", "") or "").split("@")[0]
    start_watch(f"worker-{name}" if name else "worker")


@beat_init.connect
def _start_beat_runtime_watch(**_kwargs) -> None:
    from app.services.infra.runtime_watch import start_watch

    start_watch("beat")


# Connected to both: worker_shutting_down fires from the SIGTERM handler, and
# worker_shutdown once the worker has stopped. On a live worker only the
# first one was seen to mark the shutdown clean.
@worker_shutting_down.connect
@worker_shutdown.connect
def _stop_runtime_watch(**_kwargs) -> None:
    from app.services.infra.runtime_watch import stop_watch

    stop_watch()


celery_app.autodiscover_tasks(["app.workers"])
# Task modules besides app.workers.tasks (autodiscovery only finds "tasks").
celery_app.conf.include = [
    *(celery_app.conf.include or ()),
    "app.workers.conformance_tasks",
    "app.workers.ocel_improvement_tasks",
]
