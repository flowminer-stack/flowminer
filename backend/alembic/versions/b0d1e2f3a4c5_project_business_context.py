"""What a company does, for the AI that looks for its processes

Revision ID: b0d1e2f3a4c5
Revises: a9c0d1e2f3b4
Create Date: 2026-12-22
"""

import sqlalchemy as sa
from alembic import op

revision = "b0d1e2f3a4c5"
down_revision = "a9c0d1e2f3b4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # [idempotent-guard] baseline create_all already builds this on fresh DBs.
    if "business_context" in {c["name"] for c in sa.inspect(op.get_bind()).get_columns("projects")}:
        return
    op.add_column("projects", sa.Column("business_context", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("projects", "business_context")
