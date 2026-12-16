"""account security: session cutoff, SSO identity, API key scopes, email case

1. users.password_changed_at. A session token issued before it is refused,
so a password change or reset ends every other session (X-011).

2. users.sso_issuer and users.sso_subject, unique together. Once an OIDC
identity is linked, SSO finds the account by it instead of by the email
claim (X-010).

3. api_keys.scope and api_keys.expires_at (X-013). Existing keys become
"read_write" with no expiry, which is what they could do before. New keys
default to "read" in the API.

4. Emails are stored lowercased with a unique index on lower(email), so
"Dup@Example.com" and "dup@example.com" can't be two accounts (X-014).
Addresses that would collide with another account after lowercasing are
left as they are and logged, with the statement that creates the index once
the admin has resolved them; the index is created here only when no such
pair remains. Sign-in matches either way, because the API compares
lower(email), and the API refuses new case-only duplicates.

Idempotent: on a fresh database the baseline already creates the current
schema through metadata.create_all, so every step checks first.

Revision ID: c1d2e3f4a5b6
Revises: b9c0d1e2f3a4
Create Date: 2026-12-16
"""

import logging

from alembic import op
import sqlalchemy as sa

revision = "c1d2e3f4a5b6"
down_revision = "b9c0d1e2f3a4"
branch_labels = None
depends_on = None

logger = logging.getLogger("alembic.runtime.migration")


def _columns(inspector, table: str) -> set[str]:
    return {c["name"] for c in inspector.get_columns(table)}


def _indexes(inspector, table: str) -> set[str]:
    return {i["name"] for i in inspector.get_indexes(table)}


def _lowercase_emails(bind) -> bool:
    """Lowercase every email that can be lowercased without a clash.
    Returns True when no two accounts differ only in case afterwards."""
    rows = bind.execute(sa.text("SELECT id, email FROM users")).fetchall()
    by_lower: dict[str, list] = {}
    for user_id, email in rows:
        by_lower.setdefault((email or "").strip().lower(), []).append((user_id, email))
    clean = True
    for lowered, owners in by_lower.items():
        if len(owners) > 1:
            clean = False
            logger.warning(
                "users: %d accounts share the address %r apart from case; left unchanged. "
                "Rename or delete all but one, then run: "
                "CREATE UNIQUE INDEX uq_users_email_lower ON users (lower(email))",
                len(owners), lowered,
            )
            continue
        user_id, email = owners[0]
        if email != lowered:
            bind.execute(
                sa.text("UPDATE users SET email = :email WHERE id = :id"),
                {"email": lowered, "id": user_id},
            )
    return clean


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    user_cols = _columns(inspector, "users")
    if "password_changed_at" not in user_cols:
        op.add_column("users", sa.Column("password_changed_at", sa.DateTime(timezone=True), nullable=True))
    if "sso_issuer" not in user_cols:
        op.add_column("users", sa.Column("sso_issuer", sa.String(), nullable=True))
    if "sso_subject" not in user_cols:
        op.add_column("users", sa.Column("sso_subject", sa.String(), nullable=True))
    user_indexes = _indexes(inspector, "users")
    if "uq_users_sso_identity" not in user_indexes:
        op.create_index("uq_users_sso_identity", "users", ["sso_issuer", "sso_subject"], unique=True)

    key_cols = _columns(inspector, "api_keys")
    if "scope" not in key_cols:
        # Existing keys keep the power they had: read and write.
        op.add_column(
            "api_keys",
            sa.Column("scope", sa.String(16), nullable=False, server_default="read_write"),
        )
        if bind.dialect.name == "postgresql":
            # New rows get their scope from the API, which defaults to read.
            op.alter_column("api_keys", "scope", server_default=None)
    if "expires_at" not in key_cols:
        op.add_column("api_keys", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True))

    if "uq_users_email_lower" not in user_indexes:
        if _lowercase_emails(bind):
            op.execute("CREATE UNIQUE INDEX uq_users_email_lower ON users (lower(email))")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    user_indexes = _indexes(inspector, "users")
    if "uq_users_email_lower" in user_indexes:
        op.drop_index("uq_users_email_lower", table_name="users")
    key_cols = _columns(inspector, "api_keys")
    if "expires_at" in key_cols:
        op.drop_column("api_keys", "expires_at")
    if "scope" in key_cols:
        op.drop_column("api_keys", "scope")
    if "uq_users_sso_identity" in user_indexes:
        op.drop_index("uq_users_sso_identity", table_name="users")
    user_cols = _columns(inspector, "users")
    for col in ("sso_subject", "sso_issuer", "password_changed_at"):
        if col in user_cols:
            op.drop_column("users", col)
    # Lowercased emails stay lowercased: the original case isn't recorded.
