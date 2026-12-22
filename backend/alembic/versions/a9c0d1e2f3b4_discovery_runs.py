"""Runs of the process discovery agent

Revision ID: a9c0d1e2f3b4
Revises: a9c0d1e2f3a4
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "a9c0d1e2f3b4"
down_revision = "a9c0d1e2f3a4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # [idempotent-guard] baseline create_all already builds this on fresh DBs.
    if sa.inspect(op.get_bind()).has_table("discovery_runs"):
        return
    uid = postgresql.UUID(as_uuid=True)
    op.create_table(
        "discovery_runs",
        sa.Column("id", uid, primary_key=True),
        sa.Column("project_id", uid, sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("connector_id", uid, sa.ForeignKey("connectors.id", ondelete="CASCADE"), nullable=True),
        sa.Column("created_by", uid, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("files", postgresql.JSON(), nullable=True),
        sa.Column("goal", sa.Text(), nullable=True),
        sa.Column("request", sa.Text(), nullable=True),
        sa.Column("share_values", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("steps", postgresql.JSON(), nullable=False),
        sa.Column("proposal", postgresql.JSON(), nullable=True),
        sa.Column("report", postgresql.JSON(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("event_log_id", uid, sa.ForeignKey("event_logs.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_discovery_runs_project_created", "discovery_runs", ["project_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_discovery_runs_project_created", table_name="discovery_runs")
    op.drop_table("discovery_runs")
