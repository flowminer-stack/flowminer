"""connector sync runs, one event log per connector, mapping out of config

1. connector_sync_runs: one row per manual or scheduled sync, with the stage
and row count the UI polls.

2. connectors.event_log_id: the one event log a connector keeps up to date.
Every sync refreshes it in place.

3. Data: older versions of the connector wizard stored case_id_column,
activity_column, timestamp_column, resource_column and cost_column inside
connectors.config, where the sync never read them (B1). They move into
connectors.column_mapping. A key already set in column_mapping wins.
Downgrade leaves the moved keys where they are: the old code reads
column_mapping too.

Idempotent: on a fresh database the baseline already creates the current
schema through metadata.create_all, so every step checks first.

Revision ID: d9e0f1a2b3c4
Revises: c1d2e3f4a5b6
Create Date: 2026-12-16
"""

import json
import logging

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "d9e0f1a2b3c4"
down_revision = "c1d2e3f4a5b6"
branch_labels = None
depends_on = None

logger = logging.getLogger("alembic.runtime.migration")

FK_NAME = "connectors_event_log_id_fkey"
RUNS_INDEX = "ix_connector_sync_runs_connector_created"
MAPPING_KEYS = (
    "case_id_column",
    "activity_column",
    "timestamp_column",
    "resource_column",
    "cost_column",
)


def _as_dict(value):
    if value is None:
        return {}
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return dict(value) if isinstance(value, dict) else {}


def _move_mapping_out_of_config(bind) -> int:
    connectors = sa.table(
        "connectors",
        sa.column("id", postgresql.UUID(as_uuid=True)),
        sa.column("config", sa.JSON()),
        sa.column("column_mapping", sa.JSON()),
    )
    moved = 0
    for row in bind.execute(sa.select(connectors.c.id, connectors.c.config, connectors.c.column_mapping)).all():
        config = _as_dict(row.config)
        found = {k: config.pop(k) for k in MAPPING_KEYS if k in config}
        if not found:
            continue
        mapping = _as_dict(row.column_mapping)
        for key, value in found.items():
            if isinstance(value, str) and value.strip() and not mapping.get(key):
                mapping[key] = value.strip()
        bind.execute(
            connectors.update()
            .where(connectors.c.id == row.id)
            .values(config=config, column_mapping=mapping)
        )
        moved += 1
    return moved


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    uuid_type = postgresql.UUID(as_uuid=True)

    if "connector_sync_runs" not in inspector.get_table_names():
        op.create_table(
            "connector_sync_runs",
            sa.Column("id", uuid_type, primary_key=True),
            sa.Column(
                "connector_id",
                uuid_type,
                sa.ForeignKey("connectors.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("status", sa.String(16), nullable=False),
            sa.Column("stage", sa.String(32), nullable=True),
            sa.Column("rows_fetched", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("trigger", sa.String(16), nullable=False, server_default="manual"),
            sa.Column("message", sa.Text(), nullable=True),
            sa.Column("error", sa.Text(), nullable=True),
            sa.Column(
                "event_log_id",
                uuid_type,
                sa.ForeignKey("event_logs.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        )
    indexes = {i["name"] for i in inspector.get_indexes("connector_sync_runs")} if (
        "connector_sync_runs" in inspector.get_table_names()
    ) else set()
    if RUNS_INDEX not in indexes:
        op.create_index(RUNS_INDEX, "connector_sync_runs", ["connector_id", "created_at"])

    cols = {c["name"] for c in inspector.get_columns("connectors")}
    if "event_log_id" not in cols:
        with op.batch_alter_table("connectors") as batch:
            batch.add_column(sa.Column("event_log_id", uuid_type, nullable=True))
            batch.create_foreign_key(
                FK_NAME, "event_logs", ["event_log_id"], ["id"], ondelete="SET NULL"
            )

    moved = _move_mapping_out_of_config(bind)
    if moved:
        logger.info("Moved the column mapping out of config for %d connector(s)", moved)


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    cols = {c["name"] for c in inspector.get_columns("connectors")}
    if "event_log_id" in cols:
        fks = {fk.get("name") for fk in inspector.get_foreign_keys("connectors")}
        with op.batch_alter_table("connectors") as batch:
            if FK_NAME in fks:
                batch.drop_constraint(FK_NAME, type_="foreignkey")
            batch.drop_column("event_log_id")
    if "connector_sync_runs" in inspector.get_table_names():
        op.drop_index(RUNS_INDEX, table_name="connector_sync_runs")
        op.drop_table("connector_sync_runs")
