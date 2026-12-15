"""security audit fixes: governance project scope, TOTP replay guard

1. governance_entries and capabilities gain project_id (FK to projects, ON
DELETE CASCADE, indexed). Before this, every governance entry and capability
was visible to and editable by every user on the instance (X-003).

Backfill:
- a governance entry takes the project of its event log;
- a capability takes the project of its linked event logs when they all sit
  in one project, otherwise its parent's project, otherwise the single
  project its children resolved to.

Rows that still have no project stay NULL, which the API treats as
admin-only. Log versions need no column: they always have an event log, and
the API scopes them through it.

2. users gains mfa_last_step, the TOTP step of the last accepted code, so a
code can't be replayed inside its 60 s window (X-008).

Idempotent: on a fresh database the baseline already creates the current
schema through metadata.create_all, so every step checks first.

Revision ID: b9c0d1e2f3a4
Revises: a8b9c0d1e2f3
Create Date: 2026-12-15
"""

import json
import uuid

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "b9c0d1e2f3a4"
down_revision = "a8b9c0d1e2f3"
branch_labels = None
depends_on = None

_SCOPED = ("governance_entries", "capabilities")


def _add_project_column(inspector, table: str) -> None:
    cols = {c["name"] for c in inspector.get_columns(table)}
    if "project_id" not in cols:
        op.add_column(table, sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=True))
    fks = inspector.get_foreign_keys(table)
    if not any(fk["constrained_columns"] == ["project_id"] for fk in fks):
        op.create_foreign_key(
            f"{table}_project_id_fkey", table, "projects", ["project_id"], ["id"], ondelete="CASCADE"
        )
    indexes = {i["name"] for i in inspector.get_indexes(table)}
    if f"ix_{table}_project_id" not in indexes:
        op.create_index(f"ix_{table}_project_id", table, ["project_id"])


def _as_uuid(value):
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def _backfill_capabilities(bind) -> None:
    # Compare ids as UUIDs: the JSON list holds dashed strings, while the
    # driver may return the uuid column as a UUID or as bare hex.
    log_project = {
        _as_uuid(row[0]): row[1]
        for row in bind.execute(sa.text("SELECT id, project_id FROM event_logs"))
    }
    caps = {}
    for cap_id, parent_id, linked, project_id in bind.execute(
        sa.text("SELECT id, parent_id, linked_event_log_ids, project_id FROM capabilities")
    ):
        if isinstance(linked, str):
            try:
                linked = json.loads(linked)
            except ValueError:
                linked = []
        caps[cap_id] = {"parent": parent_id, "linked": linked or [], "project": project_id}

    resolved = {}
    for cap_id, cap in caps.items():
        if cap["project"] is not None:
            continue
        projects = {log_project.get(_as_uuid(x)) for x in cap["linked"]} - {None}
        if len(projects) == 1:
            resolved[cap_id] = projects.pop()

    def project_of(cap_id):
        return caps[cap_id]["project"] or resolved.get(cap_id)

    changed = True
    while changed:
        changed = False
        for cap_id, cap in caps.items():
            if project_of(cap_id) is not None:
                continue
            parent = cap["parent"]
            if parent in caps and project_of(parent) is not None:
                resolved[cap_id] = project_of(parent)
                changed = True
                continue
            children = {project_of(c) for c, other in caps.items() if other["parent"] == cap_id}
            children.discard(None)
            if len(children) == 1:
                resolved[cap_id] = children.pop()
                changed = True

    for cap_id, project_id in resolved.items():
        bind.execute(
            sa.text("UPDATE capabilities SET project_id = :p WHERE id = :i"),
            {"p": project_id, "i": cap_id},
        )


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    for table in _SCOPED:
        _add_project_column(inspector, table)

    op.execute(
        "UPDATE governance_entries SET project_id = ("
        " SELECT event_logs.project_id FROM event_logs"
        " WHERE event_logs.id = governance_entries.event_log_id)"
        " WHERE project_id IS NULL AND event_log_id IS NOT NULL"
    )
    _backfill_capabilities(bind)

    user_cols = {c["name"] for c in inspector.get_columns("users")}
    if "mfa_last_step" not in user_cols:
        op.add_column("users", sa.Column("mfa_last_step", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "mfa_last_step")
    for table in reversed(_SCOPED):
        op.drop_index(f"ix_{table}_project_id", table_name=table)
        op.drop_constraint(f"{table}_project_id_fkey", table, type_="foreignkey")
        op.drop_column(table, "project_id")
