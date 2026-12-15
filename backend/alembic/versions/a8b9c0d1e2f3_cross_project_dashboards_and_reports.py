"""cross-project dashboards and dashboard email reports

dashboards.project_id becomes nullable (NULL = cross-project dashboard).
scheduled_reports.project_id and .event_log_id become nullable, and
scheduled_reports gains dashboard_id (FK to dashboards, ON DELETE CASCADE)
for reports that render a dashboard.

Idempotent: on a fresh database the baseline already creates the current
schema through metadata.create_all, so every step checks first.

Revision ID: a8b9c0d1e2f3
Revises: f7a8b9c0d1e2
Create Date: 2026-12-15
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "a8b9c0d1e2f3"
down_revision = "f7a8b9c0d1e2"
branch_labels = None
depends_on = None

FK_NAME = "scheduled_reports_dashboard_id_fkey"
INDEX_NAME = "ix_scheduled_reports_dashboard_id"


def upgrade() -> None:
    uuid_type = postgresql.UUID(as_uuid=True)
    op.alter_column("dashboards", "project_id", existing_type=uuid_type, nullable=True)
    op.alter_column("scheduled_reports", "project_id", existing_type=uuid_type, nullable=True)
    op.alter_column("scheduled_reports", "event_log_id", existing_type=uuid_type, nullable=True)

    inspector = sa.inspect(op.get_bind())
    cols = {c["name"] for c in inspector.get_columns("scheduled_reports")}
    if "dashboard_id" not in cols:
        op.add_column("scheduled_reports", sa.Column("dashboard_id", uuid_type, nullable=True))
    fks = inspector.get_foreign_keys("scheduled_reports")
    if not any(fk["constrained_columns"] == ["dashboard_id"] for fk in fks):
        op.create_foreign_key(
            FK_NAME,
            "scheduled_reports",
            "dashboards",
            ["dashboard_id"],
            ["id"],
            ondelete="CASCADE",
        )
    indexes = {i["name"] for i in inspector.get_indexes("scheduled_reports")}
    if INDEX_NAME not in indexes:
        op.create_index(INDEX_NAME, "scheduled_reports", ["dashboard_id"])


def downgrade() -> None:
    # Rows that only exist because of this revision cannot satisfy NOT NULL
    # again: dashboard reports and cross-project dashboards are deleted.
    uuid_type = postgresql.UUID(as_uuid=True)
    op.drop_index(INDEX_NAME, table_name="scheduled_reports")
    op.drop_constraint(FK_NAME, "scheduled_reports", type_="foreignkey")
    op.execute(
        "DELETE FROM scheduled_reports"
        " WHERE dashboard_id IS NOT NULL OR project_id IS NULL OR event_log_id IS NULL"
    )
    op.drop_column("scheduled_reports", "dashboard_id")
    op.execute("DELETE FROM dashboards WHERE project_id IS NULL")
    op.alter_column("scheduled_reports", "event_log_id", existing_type=uuid_type, nullable=False)
    op.alter_column("scheduled_reports", "project_id", existing_type=uuid_type, nullable=False)
    op.alter_column("dashboards", "project_id", existing_type=uuid_type, nullable=False)
