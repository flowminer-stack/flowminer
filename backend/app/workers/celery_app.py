"""
Celery application configuration for FlowMiner background task processing.
"""

from celery import Celery
from celery.schedules import crontab
from app.config import settings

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
celery_app.conf.beat_schedule = {
    "dispatch-scheduled-reports-every-5-min": {
        "task": "app.workers.tasks.dispatch_scheduled_reports",
        "schedule": 300.0,  # every 5 minutes
    },
    "evaluate-alerts-every-5-min": {
        # scheduled_alert_check filters to projects that actually have active
        # alerts before fanning out, instead of dispatching to every project.
        "task": "app.workers.tasks.scheduled_alert_check",
        "schedule": 300.0,
    },
    "conformance-drift-nightly": {
        "task": "app.workers.tasks.check_conformance_drift",
        "schedule": crontab(hour=2, minute=0),  # 02:00 UTC daily
    },
    "database-backup-daily": {
        "task": "app.workers.tasks.backup_database",
        "schedule": crontab(hour=3, minute=0),  # 03:00 UTC daily
    },
    "stream-audit-to-siem": {
        "task": "app.workers.tasks.stream_audit_to_siem",
        "schedule": 60.0,  # every minute — no-op if SIEM_HEC_URL not set
    },
    "anomaly-subscription-check": {
        "task": "app.workers.tasks.check_anomaly_subscriptions",
        "schedule": 300.0,
    },
    "dispatch-action-rules": {
        "task": "app.workers.tasks.dispatch_all_action_rules",
        "schedule": 300.0,  # every 5 minutes
    },
    "connector-auto-sync": {
        "task": "app.workers.tasks.scan_connector_schedules",
        "schedule": 600.0,  # every 10 minutes
    },
    # Marks uploads that never finished processing as failed, with a
    # message the UI shows, instead of leaving them "processing" (S-018).
    "fail-stuck-event-logs": {
        "task": "app.workers.tasks.fail_stuck_event_logs",
        "schedule": 300.0,  # every 5 minutes
    },
    # Demo instance: wipe and re-seed every hour. The task itself
    # no-ops unless settings.DEMO_MODE is true, so this entry is safe
    # to ship on every deployment.
    "reset-demo-data-hourly": {
        "task": "app.workers.tasks.reset_demo_data",
        "schedule": crontab(minute=0),
    },
}

celery_app.autodiscover_tasks(["app.workers"])
# Task modules besides app.workers.tasks (autodiscovery only finds "tasks").
celery_app.conf.include = [*(celery_app.conf.include or ()), "app.workers.conformance_tasks"]
