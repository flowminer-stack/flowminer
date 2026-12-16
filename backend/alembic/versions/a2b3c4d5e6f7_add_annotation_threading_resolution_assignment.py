"""add annotation threading, resolution, and assignment columns

Revision ID: a2b3c4d5e6f7
Revises: f6a7b8c9d0e1
Create Date: 2026-06-02 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
from sqlalchemy import inspect
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID


revision: str = "a2b3c4d5e6f7"
down_revision: Union[str, None] = "f6a7b8c9d0e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # [idempotent-guard] baseline create_all already adds these columns on fresh DBs; skip if present.
    _insp = inspect(op.get_bind())
    if _insp.has_table("annotations") and any(c["name"] == "parent_id" for c in _insp.get_columns("annotations")):
        return
    # Self-referential FK for threaded replies
    op.add_column(
        "annotations",
        sa.Column("parent_id", UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_annotations_parent_id",
        "annotations",
        "annotations",
        ["parent_id"],
        ["id"],
        ondelete="CASCADE",
    )

    # Resolution tracking
    op.add_column(
        "annotations",
        sa.Column(
            "resolved",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
    )
    op.add_column(
        "annotations",
        sa.Column("resolved_by", UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_annotations_resolved_by",
        "annotations",
        "users",
        ["resolved_by"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column(
        "annotations",
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
    )

    # Assignment
    op.add_column(
        "annotations",
        sa.Column("assignee_id", UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_annotations_assignee_id",
        "annotations",
        "users",
        ["assignee_id"],
        ["id"],
        ondelete="SET NULL",
    )


def _drop_fk_on_column(column: str) -> None:
    """Drop the foreign key on ``annotations.<column>`` whatever it is named.

    On a database the baseline built with ``metadata.create_all``, upgrade()
    returns early and the keys carry Postgres's own names (for example
    ``annotations_assignee_id_fkey``). Only a database that really ran
    upgrade() has the ``fk_annotations_*`` names. Dropping by a fixed name
    failed on every install (S-007), so look the name up.
    """
    for fk in inspect(op.get_bind()).get_foreign_keys("annotations"):
        if fk["constrained_columns"] == [column] and fk.get("name"):
            op.drop_constraint(fk["name"], "annotations", type_="foreignkey")


def downgrade() -> None:
    # Each column may be missing if an earlier, partial downgrade already
    # removed it, so check before dropping.
    columns = {c["name"] for c in inspect(op.get_bind()).get_columns("annotations")}
    for column in ("assignee_id", "resolved_by", "parent_id"):
        if column in columns:
            _drop_fk_on_column(column)
    for column in ("assignee_id", "resolved_at", "resolved_by", "resolved", "parent_id"):
        if column in columns:
            op.drop_column("annotations", column)
