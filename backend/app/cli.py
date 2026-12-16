"""FlowMiner ops CLI.

A small, sync-only Typer app for routine operator tasks that previously
required hand-written SQL — listing users, promoting/demoting roles,
resetting passwords, toggling activation.

Run from inside the backend container::

    docker compose exec backend python -m app.cli user list
    docker compose exec backend python -m app.cli user promote --email alice@corp.com
    docker compose exec backend python -m app.cli user demote --email alice@corp.com
    docker compose exec backend python -m app.cli user reset-password --email alice@corp.com
    docker compose exec backend python -m app.cli user reset-password --email alice@corp.com --password 'newpw123'

The CLI uses the synchronous SQLAlchemy session factory exposed by
``app.database.SessionLocal`` (the same one Celery workers use), so
there's no asyncio event loop to manage.
"""

from __future__ import annotations

import secrets
import sys
from datetime import datetime, timezone
from typing import Optional

import typer
from passlib.context import CryptContext
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import User, UserRole
from app.services.infra.password_policy import assert_strong_password


app = typer.Typer(help="FlowMiner ops CLI.", no_args_is_help=True)
user_app = typer.Typer(help="User management.", no_args_is_help=True)
app.add_typer(user_app, name="user")


# Match app/api/auth.py — same hashing scheme, same defaults, so
# passwords set by the CLI verify cleanly via the login endpoint.
_pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


# ── Helpers ──────────────────────────────────────────────────────────


def _err(msg: str) -> None:
    """Print an error to stderr without exiting."""
    typer.echo(msg, err=True)


def _abort(msg: str, code: int = 1) -> "typer.Exit":
    """Print an error and raise Typer's Exit so the process returns
    non-zero. Returned (rather than raised) so the caller can ``raise``
    it themselves and keep type-checkers happy with control flow."""
    _err(msg)
    return typer.Exit(code=code)


def _get_user(db: Session, email: str) -> User:
    """Look up a user by email (case-insensitive). Aborts the CLI if
    no match is found."""
    needle = email.strip().lower()
    user = (
        db.execute(select(User).where(func.lower(User.email) == needle))
        .scalar_one_or_none()
    )
    if user is None:
        raise _abort(f"No user found with email {email!r}.")
    return user


def _admin_count(db: Session) -> int:
    """Count active admins. ``is_active=False`` admins don't count —
    a deactivated admin can't actually log in to do admin things."""
    return int(
        db.execute(
            select(func.count())
            .select_from(User)
            .where(User.role == UserRole.admin)
            .where(User.is_active.is_(True))
        ).scalar_one()
    )


def _format_dt(value: Optional[datetime]) -> str:
    if value is None:
        return "-"
    # Trim sub-second precision; the table doesn't need it.
    return value.replace(microsecond=0).isoformat()


def _print_table(rows: list[list[str]], headers: list[str]) -> None:
    """Plain stdlib table printer — no rich, no tabulate."""
    cols = list(zip(*([headers] + rows))) if rows else [[h] for h in headers]
    widths = [max(len(str(cell)) for cell in col) for col in cols]
    fmt = "  ".join(f"{{:<{w}}}" for w in widths)
    typer.echo(fmt.format(*headers))
    typer.echo(fmt.format(*["-" * w for w in widths]))
    for row in rows:
        typer.echo(fmt.format(*row))


def _apply_password_policy(password: str, user: User) -> None:
    """Run the registration-time password policy and translate the
    HTTPException into a clean CLI error."""
    from fastapi import HTTPException

    try:
        assert_strong_password(
            password,
            hint_fields=(user.email or "", user.full_name or ""),
        )
    except HTTPException as exc:
        # ``exc.detail`` already concatenates the violations.
        raise _abort(f"Password rejected: {exc.detail}") from exc


# ── Commands ─────────────────────────────────────────────────────────


@user_app.command("list")
def cmd_user_list() -> None:
    """List every user with id, email, role, active, MFA, created_at."""
    with SessionLocal() as db:
        users = (
            db.execute(select(User).order_by(User.created_at.asc()))
            .scalars()
            .all()
        )

    rows: list[list[str]] = []
    for u in users:
        role_value = u.role.value if hasattr(u.role, "value") else str(u.role)
        rows.append(
            [
                str(u.id),
                u.email or "",
                role_value,
                "yes" if bool(u.is_active) else "no",
                "yes" if u.mfa_secret else "no",
                _format_dt(u.created_at),
            ]
        )
    _print_table(
        rows,
        headers=["id", "email", "role", "active", "mfa", "created_at"],
    )
    typer.echo(f"\n{len(rows)} user(s).")


@user_app.command("promote")
def cmd_user_promote(
    email: str = typer.Option(..., "--email", "-e", help="User email."),
) -> None:
    """Set the user's role to admin. Idempotent."""
    with SessionLocal() as db:
        user = _get_user(db, email)
        if user.role == UserRole.admin:
            typer.echo(f"{user.email} is already an admin. Nothing to do.")
            return
        user.role = UserRole.admin
        db.commit()
        typer.echo(f"Promoted {user.email} to admin.")


@user_app.command("demote")
def cmd_user_demote(
    email: str = typer.Option(..., "--email", "-e", help="User email."),
    to: UserRole = typer.Option(
        UserRole.analyst,
        "--to",
        help="Target role (analyst or viewer). Default: analyst.",
        case_sensitive=False,
    ),
) -> None:
    """Demote an admin to a non-admin role. Refuses to demote the last
    remaining active admin."""
    if to == UserRole.admin:
        raise _abort("--to admin doesn't make sense for demote. Use 'promote' instead.")

    with SessionLocal() as db:
        user = _get_user(db, email)
        if user.role != UserRole.admin:
            current = user.role.value if hasattr(user.role, "value") else str(user.role)
            typer.echo(
                f"{user.email} is currently {current}, not admin. Setting to {to.value}."
            )
            user.role = to
            db.commit()
            return

        # Demoting an admin — make sure at least one active admin remains.
        remaining = _admin_count(db) - (1 if user.is_active else 0)
        if remaining < 1:
            raise _abort(
                f"Refusing to demote {user.email}: they are the last active admin. "
                "Promote another user first."
            )
        user.role = to
        db.commit()
        typer.echo(f"Demoted {user.email} to {to.value}.")


@user_app.command("reset-password")
def cmd_user_reset_password(
    email: str = typer.Option(..., "--email", "-e", help="User email."),
    password: Optional[str] = typer.Option(
        None,
        "--password",
        "-p",
        help="New password. If omitted, a strong random one is generated.",
    ),
) -> None:
    """Reset a user's password. If --password is omitted, generate a
    strong random one and print it once at the end."""
    generated = False
    if password is None:
        password = secrets.token_urlsafe(16)
        generated = True

    with SessionLocal() as db:
        user = _get_user(db, email)
        _apply_password_policy(password, user)
        user.password_hash = _pwd_context.hash(password)
        # Signs out every session issued before the reset (X-011).
        user.password_changed_at = datetime.now(timezone.utc)
        db.commit()
        typer.echo(f"Password reset for {user.email}. Their other sessions are signed out.")

    if generated:
        # Printed AFTER the commit so we never claim success then fail.
        # Single line, no log decoration — the operator copies this once.
        typer.echo("")
        typer.echo("Generated password (copy now, it will not be shown again):")
        typer.echo(f"  {password}")


@user_app.command("activate")
def cmd_user_activate(
    email: str = typer.Option(..., "--email", "-e", help="User email."),
) -> None:
    """Mark the user active (allow login)."""
    with SessionLocal() as db:
        user = _get_user(db, email)
        if bool(user.is_active):
            typer.echo(f"{user.email} is already active. Nothing to do.")
            return
        user.is_active = True
        db.commit()
        typer.echo(f"Activated {user.email}.")


@user_app.command("deactivate")
def cmd_user_deactivate(
    email: str = typer.Option(..., "--email", "-e", help="User email."),
) -> None:
    """Mark the user inactive (block login). Refuses to deactivate the
    last remaining active admin."""
    with SessionLocal() as db:
        user = _get_user(db, email)
        if not bool(user.is_active):
            typer.echo(f"{user.email} is already inactive. Nothing to do.")
            return

        if user.role == UserRole.admin:
            remaining = _admin_count(db) - 1
            if remaining < 1:
                raise _abort(
                    f"Refusing to deactivate {user.email}: they are the last "
                    "active admin. Promote or activate another admin first."
                )
        user.is_active = False
        db.commit()
        typer.echo(f"Deactivated {user.email}.")


# ── Encryption key checks ────────────────────────────────────────────


def key_fingerprint() -> str | None:
    """First 16 hex chars of the SHA-256 of the key secret_box encrypts with
    (FLOWMINER_ENCRYPTION_KEY, or the SECRET_KEY-derived fallback). Two
    installs with the same fingerprint can read each other's secrets. It
    doesn't reveal the key."""
    import hashlib

    from app.services.infra import secret_box

    if secret_box._KEY is None:
        return None
    return hashlib.sha256(secret_box._KEY).hexdigest()[:16]


def stored_secret_check(db: Session) -> tuple[int, list[str]]:
    """Try to decrypt every encrypted value in the database with this key.

    Returns (how many encrypted values there are, labels of the ones this
    key can't decrypt). A database restored next to a different
    FLOWMINER_ENCRYPTION_KEY passes every other check, but each stored
    LLM key and connector password then comes back as ciphertext and gets
    sent to the provider as if it were the secret (S-010).
    """
    from cryptography.fernet import InvalidToken

    from app.models import Connector, SystemSetting
    from app.services.infra import secret_box

    prefix = secret_box._PREFIX
    found: list[tuple[str, str]] = []
    for key, value in db.execute(select(SystemSetting.key, SystemSetting.value_encrypted)):
        if isinstance(value, str) and value.startswith(prefix):
            found.append((f"setting {key}", value))
    for name, config in db.execute(select(Connector.name, Connector.config)):
        for field, value in (config or {}).items():
            if isinstance(value, str) and value.startswith(prefix):
                found.append((f"connector '{name}' {field}", value))

    unreadable: list[str] = []
    for label, value in found:
        if secret_box._FERNET is None:
            unreadable.append(label)
            continue
        try:
            secret_box._FERNET.decrypt(value[len(prefix):].encode())
        except (InvalidToken, ValueError):
            unreadable.append(label)
    return len(found), unreadable


@app.command("key-fingerprint")
def cmd_key_fingerprint() -> None:
    """Print the encryption key's fingerprint (`make backup` stores it next
    to each dump, so a restore can be checked against it)."""
    fp = key_fingerprint()
    if fp is None:
        raise _abort("No encryption key: set FLOWMINER_ENCRYPTION_KEY or SECRET_KEY.")
    typer.echo(fp)


# ── Doctor (preflight / health) ──────────────────────────────────────


@app.command("doctor")
def cmd_doctor() -> None:
    """Preflight check: validate config, secrets, DB, Redis, storage, and
    migration state. Exits non-zero if anything is broken — run it before
    `docker compose up`, after an upgrade, or in CI::

        docker compose run --rm backend python -m app.cli doctor
    """
    import os

    from app.config import _INSECURE_DEFAULTS, settings

    # (level, name, detail) — level in {"OK", "WARN", "FAIL"}
    results: list[tuple[str, str, str]] = []

    def check(level: str, name: str, detail: str = "") -> None:
        results.append((level, name, detail))

    check("OK", "version", settings.APP_VERSION)

    if settings.ENV.lower() == "production":
        check("OK", "ENV", "production")
    else:
        check("WARN", "ENV",
              f"{settings.ENV}: error responses show exception text and password-reset "
              "tokens go to the log. Set ENV=production in .env unless this is a "
              "development machine")

    # ── Secrets ──
    if settings.SECRET_KEY == _INSECURE_DEFAULTS["SECRET_KEY"]:
        check("FAIL", "SECRET_KEY", "still the insecure default 'change-me-in-production'")
    elif len(settings.SECRET_KEY) < 16:
        check("FAIL", "SECRET_KEY", f"too short ({len(settings.SECRET_KEY)} chars; need >= 16)")
    else:
        check("OK", "SECRET_KEY", "set")

    check("OK" if settings.DATABASE_URL else "FAIL", "DATABASE_URL",
          "set" if settings.DATABASE_URL else "unset")

    if not os.getenv("FLOWMINER_ENCRYPTION_KEY"):
        check("WARN", "FLOWMINER_ENCRYPTION_KEY",
              "unset — encryption falls back to a SECRET_KEY-derived key. Set an "
              "explicit key BEFORE rotating SECRET_KEY, or every stored secret "
              "becomes unreadable")
    else:
        check("OK", "FLOWMINER_ENCRYPTION_KEY", f"set (fingerprint {key_fingerprint()})")

    # ── Database connectivity ──
    try:
        from sqlalchemy import text

        from app.database import sync_engine

        with sync_engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        check("OK", "database", "reachable")
    except Exception as e:
        check("FAIL", "database", f"{type(e).__name__}: {str(e)[:120]}")

    # ── Stored secrets readable with this key ──
    try:
        with SessionLocal() as db:
            total, unreadable = stored_secret_check(db)
        if not total:
            check("OK", "stored secrets", "none stored yet")
        elif not unreadable:
            check("OK", "stored secrets", f"all {total} decrypt with this key")
        else:
            shown = ", ".join(unreadable[:5]) + (" and more" if len(unreadable) > 5 else "")
            check("FAIL", "stored secrets",
                  f"{len(unreadable)} of {total} can't be decrypted with this key ({shown}). "
                  "The database was encrypted with a different FLOWMINER_ENCRYPTION_KEY "
                  "(or, without one, a different SECRET_KEY), as happens after restoring a "
                  "backup next to a fresh .env. Put back the .env that belongs to the backup "
                  "(make backup writes the key's fingerprint next to each dump). If that key "
                  "is lost, enter these secrets again in Settings and on each connector")
    except Exception as e:
        check("WARN", "stored secrets", f"could not check: {type(e).__name__}: {str(e)[:100]}")

    # ── Redis ──
    try:
        import redis as _redis

        _redis.from_url(settings.REDIS_URL, socket_timeout=3).ping()
        check("OK", "redis", "reachable")
    except Exception as e:
        check("FAIL", "redis", f"{type(e).__name__}: {str(e)[:120]}")

    # ── Storage writable ──
    for label, path in (("upload_dir", settings.UPLOAD_DIR), ("backup_dir", settings.BACKUP_DIR)):
        try:
            os.makedirs(path, exist_ok=True)
            probe = os.path.join(path, ".doctor-write-test")
            with open(probe, "w") as fh:
                fh.write("ok")
            os.remove(probe)
            check("OK", label, f"{path} writable")
        except Exception as e:
            check("FAIL", label, f"{path} not writable: {type(e).__name__}")

    # ── Earlier crashes and OOM kills, from the markers each service writes ──
    try:
        import time

        from app.services.infra.runtime_watch import read_markers

        week_ago = time.time() - 7 * 24 * 3600
        recent = [
            m for m in read_markers()
            if m.get("unclean_exits") and (m.get("last_unclean_at") or 0) >= week_ago
        ]
        if recent:
            for m in recent:
                when = datetime.fromtimestamp(float(m["last_unclean_at"]), timezone.utc).strftime("%Y-%m-%d %H:%M")
                mem, lim = (m.get("last_unclean_memory") or [None, None])[:2]
                seen = (
                    f"last memory reading before it {mem // 2**20} of {lim // 2**20} MiB"
                    if mem and lim else "no memory reading before it"
                )
                check("WARN", f"restarts ({m.get('role')})",
                      f"{m['unclean_exits']} unclean stop(s) on {m.get('hostname')}, "
                      f"latest {when} UTC, {seen}. See docs/ops/memory.md")
        else:
            check("OK", "restarts", "no unclean stops recorded in the last 7 days")
    except Exception as e:
        check("WARN", "restarts", f"could not check: {type(e).__name__}: {str(e)[:100]}")

    # ── Migrations: DB head vs the image's migration heads ──
    try:
        from pathlib import Path

        from alembic.config import Config
        from alembic.runtime.migration import MigrationContext
        from alembic.script import ScriptDirectory

        from app.database import _sync_url, sync_engine

        ini = Path(__file__).resolve().parents[1] / "alembic.ini"
        cfg = Config(str(ini))
        cfg.set_main_option("sqlalchemy.url", _sync_url)
        script_heads = set(ScriptDirectory.from_config(cfg).get_heads())
        with sync_engine.connect() as conn:
            db_heads = set(MigrationContext.configure(conn).get_current_heads())

        if not db_heads:
            check("WARN", "migrations", "database has no alembic stamp (fresh / not yet migrated?)")
        elif db_heads == script_heads:
            check("OK", "migrations", f"at head ({', '.join(sorted(script_heads)) or 'none'})")
        elif db_heads.issubset(script_heads):
            check("FAIL", "migrations",
                  f"DB behind image — at {sorted(db_heads)}, head is {sorted(script_heads)}. "
                  "Run `alembic upgrade head`")
        else:
            check("FAIL", "migrations",
                  f"DB schema is NEWER than this image (DB at {sorted(db_heads)}, image knows "
                  f"{sorted(script_heads)}). Upgrade the image or restore a matching backup")
    except Exception as e:
        check("WARN", "migrations", f"could not determine: {type(e).__name__}: {str(e)[:100]}")

    # ── Report ──
    icons = {"OK": "[ OK ]", "WARN": "[WARN]", "FAIL": "[FAIL]"}
    fails = sum(1 for lvl, _, _ in results if lvl == "FAIL")
    warns = sum(1 for lvl, _, _ in results if lvl == "WARN")
    for lvl, name, detail in results:
        line = f"{icons[lvl]} {name}"
        if detail:
            line += f": {detail}"
        typer.echo(line)
    typer.echo("")
    typer.echo(f"{len(results)} checks — {fails} failed, {warns} warning(s).")
    if fails:
        raise typer.Exit(code=1)


# ── Entry point ──────────────────────────────────────────────────────


def main() -> None:
    """Entry point for ``python -m app.cli``."""
    try:
        app()
    except typer.Exit:
        raise
    except Exception as e:  # pragma: no cover — last-resort safety net
        _err(f"Unexpected error: {type(e).__name__}: {e}")
        sys.exit(2)


if __name__ == "__main__":
    main()
