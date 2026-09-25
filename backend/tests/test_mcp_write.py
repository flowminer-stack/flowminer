"""P3 MCP write tools: isolated-DB bootstrap for tool handler tests.

The MCP handlers are going to be async ``_tool_*`` functions that import the
module-level ``async_session`` singleton directly from ``app.database``, not
the FastAPI ``get_db`` dependency that ``conftest.py`` patches. So this file
sets up its own engine and rewires ``app.database.async_session`` onto a
sessionmaker bound to it.

In-memory SQLite gives every *connection* a fresh database, so the engine
must be backed by ``StaticPool`` (one shared connection for the whole test)
or the fixture session and the handler sessions would never see each other's
writes.
"""

from __future__ import annotations

import os
import uuid

# ── Env bootstrap ── MUST run before any app import: app.config (and thus
# app.database) read env vars at import time.
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"
os.environ["SYNC_DATABASE_URL"] = "sqlite:///:memory:"
os.environ["SECRET_KEY"] = "test-secret-key-at-least-sixteen-chars"
os.environ["ENV"] = "development"
os.environ["FLOWMINER_MCP_USER_EMAIL"] = "mcp@test.local"

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

import app.database
import app.models  # noqa: F401  # populate Base.metadata for create_all
from app.database import Base
from app.models import AuditLog, Project, User, UserRole
from app.mcp import server as mcp_server


@pytest_asyncio.fixture
async def mcp_db():
    """Engine + schema + rewired ``app.database.async_session``.

    One StaticPool-backed engine so every session (the fixture's and any
    handler's ``async_session()``) shares the same in-memory connection.
    Yields the sessionmaker; tears down the engine afterwards.
    """
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    sessionmaker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    app.database.async_session = sessionmaker

    yield sessionmaker

    await engine.dispose()


@pytest_asyncio.fixture
async def mcp_ctx(mcp_db):
    """A user + project matching the MCP-bound user, with server ctx set.

    Creates the records via the (rewired) singletion ``async_session`` and
    points ``app.mcp.server._ctx`` at the user so later handler access checks
    run against a real row.
    """
    async with mcp_db() as db:
        user = User(
            id=uuid.uuid4(),
            email="mcp@test.local",
            password_hash="$2b$12$xxxx",
            full_name="MCP Test User",
            role=UserRole.analyst,
            is_active=True,
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)

        project = Project(name="Test Project", created_by=user.id)
        db.add(project)
        await db.commit()
        await db.refresh(project)

    mcp_server._ctx.user = user
    mcp_server._ctx.user_email = user.email

    return project


def test_mcp_ctx_ready(mcp_ctx):
    """Smoke: context is wired to the analyst user this test created."""
    assert mcp_server._ctx.user is not None
    assert mcp_server._ctx.user.email == "mcp@test.local"
    assert mcp_server._ctx.user_email == "mcp@test.local"
    assert mcp_server._ctx.user.role is UserRole.analyst


async def test_staticpool_shares_data_with_new_session(mcp_db, mcp_ctx):
    """Prove StaticPool: a fresh session sees the project mcp_ctx wrote.

    If each session got its own connection, this fresh in-memory DB would be
    empty and the project would not be found.
    """
    async with app.database.async_session() as db:
        result = await db.execute(
            select(Project).where(Project.name == "Test Project")
        )
        project = result.scalar_one_or_none()

    assert project is not None
    assert project.id == mcp_ctx.id


def test_confirm_required_payload():
    """A confirm-required write without confirm gets a rejection payload."""
    result = mcp_server._confirm_required("delete_project")
    payload = result[0].text
    assert '"requires_confirm": true' in payload
    assert '"tool": "delete_project"' in payload


async def test_audit_writes_row(mcp_ctx):
    """_audit persists exactly one MCP audit row via the shared session."""
    await mcp_server._audit(
        "test_alert", "alert", "abc-123", {"key": "x"}
    )

    async with app.database.async_session() as db:
        result = await db.execute(select(AuditLog).where(AuditLog.method == "MCP"))
        rows = result.scalars().all()

    assert len(rows) == 1
    assert rows[0].path == "mcp/test_alert"
    assert rows[0].user_email == "mcp@test.local"


# ── Task 2: list tool ────────────────────────────────────────────────


async def test_list_projects(mcp_ctx):
    """list(kind=projects) returns the visible project with its id."""
    result = await mcp_server._tool_list({"kind": "projects"})
    payload = result[0].text
    assert '"name": "Test Project"' in payload
    assert str(mcp_ctx.id) in payload


async def test_list_unknown_kind(mcp_ctx):
    """An unknown kind yields an error payload, not a crash."""
    result = await mcp_server._tool_list({"kind": "nope"})
    payload = result[0].text
    assert '"error"' in payload
    assert "Unknown kind" in payload


async def test_list_connectors_scoped(mcp_ctx):
    """list(kind=connectors) shows the user's connector and hides one from a
    foreign user's project."""
    from app.models import Connector, ConnectorType, Project, User, UserRole

    async with app.database.async_session() as db:
        # Visible: connector in mcp_ctx's project.
        visible = Connector(
            project_id=mcp_ctx.id,
            name="Visible Connector",
            connector_type=ConnectorType.postgresql,
            created_by=mcp_ctx.created_by,
        )
        db.add(visible)
        # Hidden: connector in a foreign user's project.
        foreign = User(
            id=uuid.uuid4(),
            email="foreign@test.local",
            password_hash="$2b$12$xxxx",
            full_name="Foreign User",
            role=UserRole.analyst,
            is_active=True,
        )
        db.add(foreign)
        await db.flush()
        foreign_project = Project(name="Foreign Project", created_by=foreign.id)
        db.add(foreign_project)
        await db.flush()
        hidden = Connector(
            project_id=foreign_project.id,
            name="Hidden Connector",
            connector_type=ConnectorType.postgresql,
            created_by=foreign.id,
        )
        db.add(hidden)
        await db.commit()

    result = await mcp_server._tool_list({"kind": "connectors"})
    payload = result[0].text
    assert "Visible Connector" in payload
    assert "Hidden Connector" not in payload
    assert str(mcp_ctx.id) in payload