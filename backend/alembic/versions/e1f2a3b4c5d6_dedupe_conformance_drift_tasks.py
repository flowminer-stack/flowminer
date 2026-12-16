"""remove duplicate conformance drift tasks

The nightly drift job used to add a new "Conformance drift detected on ..."
task every night instead of refreshing the open one (S-014). The job is
fixed, but the copies it made are still in the Inbox. One demo log had 193.

For each event log this keeps the newest open, in progress or snoozed drift
task and deletes the older ones. It only touches tasks the job made:
context.source is "conformance_drift", no user created them (created_by is
null) and no action rule did (source_rule_id is null). Resolved and closed
tasks stay as history.

The context column is JSON, which Postgres and SQLite filter differently,
so the migration reads the candidate rows and checks the source in Python.

Downgrade does nothing: the deleted rows were copies.

Revision ID: e1f2a3b4c5d6
Revises: d9e0f1a2b3c4
Create Date: 2026-12-16
"""

import json
import logging

from alembic import op
import sqlalchemy as sa

revision = "e1f2a3b4c5d6"
down_revision = "d9e0f1a2b3c4"
branch_labels = None
depends_on = None

logger = logging.getLogger("alembic.runtime.migration")

OPEN_STATUSES = ("open", "in_progress", "snoozed")
DRIFT_SOURCE = "conformance_drift"


def _source(context) -> str | None:
    if isinstance(context, str):
        try:
            context = json.loads(context)
        except ValueError:
            return None
    if isinstance(context, dict):
        return context.get("source")
    return None


def duplicate_drift_task_ids(conn) -> list:
    """Ids of the drift tasks to delete: every open copy but the newest per log."""
    tasks = sa.table(
        "tasks",
        sa.column("id"),
        sa.column("event_log_id"),
        sa.column("status"),
        sa.column("context", sa.JSON),
        sa.column("created_by"),
        sa.column("source_rule_id"),
        sa.column("created_at"),
    )
    rows = conn.execute(
        sa.select(tasks.c.id, tasks.c.event_log_id, tasks.c.context, tasks.c.created_at).where(
            tasks.c.status.in_(OPEN_STATUSES),
            tasks.c.event_log_id.is_not(None),
            tasks.c.created_by.is_(None),
            tasks.c.source_rule_id.is_(None),
        )
    ).all()

    by_log: dict = {}
    for task_id, log_id, context, created_at in rows:
        if _source(context) != DRIFT_SOURCE:
            continue
        by_log.setdefault(str(log_id), []).append((created_at, str(task_id), task_id))

    doomed = []
    for copies in by_log.values():
        # Newest first. The id breaks ties so the choice is stable.
        copies.sort(key=lambda c: (c[0] is not None, c[0], c[1]), reverse=True)
        doomed.extend(c[2] for c in copies[1:])
    return doomed


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)
    if "tasks" not in inspector.get_table_names():
        return

    doomed = duplicate_drift_task_ids(conn)
    tasks = sa.table("tasks", sa.column("id"))
    for start in range(0, len(doomed), 500):
        conn.execute(sa.delete(tasks).where(tasks.c.id.in_(doomed[start : start + 500])))
    if doomed:
        logger.info("removed %d duplicate conformance drift tasks", len(doomed))


def downgrade() -> None:
    pass
