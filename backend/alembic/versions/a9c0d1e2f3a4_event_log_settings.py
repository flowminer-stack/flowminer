"""per-log settings on event logs

Adds event_logs.settings (JSON): the SLA target and step roles a person set
for one log. Null means none were set, so every log keeps the derived target
and the rule-based roles it had before.

Revision ID: a9c0d1e2f3a4
Revises: f8b9c0d1e2f3
Create Date: 2026-12-20
"""

from alembic import op
from sqlalchemy import inspect
import sqlalchemy as sa

revision = "a9c0d1e2f3a4"
down_revision = "f8b9c0d1e2f3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # [idempotent-guard] baseline create_all already builds this on fresh DBs.
    cols = {c["name"] for c in inspect(op.get_bind()).get_columns("event_logs")}
    if "settings" in cols:
        return
    op.add_column("event_logs", sa.Column("settings", sa.JSON(), nullable=True))


def downgrade() -> None:
    cols = {c["name"] for c in inspect(op.get_bind()).get_columns("event_logs")}
    if "settings" not in cols:
        return
    with op.batch_alter_table("event_logs") as batch:
        batch.drop_column("settings")
