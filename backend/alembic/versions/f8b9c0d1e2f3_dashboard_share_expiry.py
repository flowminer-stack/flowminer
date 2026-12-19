"""dashboard share links expire

Adds dashboards.share_expires_at. A public link stops working after it; null
means the link does not expire. Links shared before this migration keep
working with no expiry, as before (P2-8).

Revision ID: f8b9c0d1e2f3
Revises: e1f2a3b4c5d6
Create Date: 2026-12-19
"""

from alembic import op
import sqlalchemy as sa

revision = "f8b9c0d1e2f3"
down_revision = "e1f2a3b4c5d6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("dashboards", sa.Column("share_expires_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("dashboards", "share_expires_at")
