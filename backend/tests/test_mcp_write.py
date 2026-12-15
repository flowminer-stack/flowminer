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


# ── Task 3: project write tools ──────────────────────────────────────


async def test_create_project_ok(mcp_ctx):
    """create_project persists a new project owned by the bound user."""
    result = await mcp_server._tool_create_project(
        {"name": "New", "description": "d"}
    )
    payload = result[0].text
    assert '"created": true' in payload
    assert '"name": "New"' in payload
    assert '"project_id"' in payload

    async with app.database.async_session() as db:
        row = (
            await db.execute(select(Project).where(Project.name == "New"))
        ).scalar_one_or_none()
    assert row is not None
    assert row.created_by == mcp_ctx.created_by


async def test_rename_project(mcp_ctx):
    """rename_project updates the name and persists it."""
    result = await mcp_server._tool_rename_project(
        {"project_id": str(mcp_ctx.id), "name": "Renamed"}
    )
    payload = result[0].text
    assert '"updated": true' in payload
    assert '"name": "Renamed"' in payload

    async with app.database.async_session() as db:
        row = await db.get(Project, mcp_ctx.id)
    assert row.name == "Renamed"


async def test_delete_project_requires_confirm(mcp_ctx):
    """delete_project without confirm is rejected and the project survives."""
    result = await mcp_server._tool_delete_project(
        {"project_id": str(mcp_ctx.id)}
    )
    payload = result[0].text
    assert '"requires_confirm": true' in payload

    async with app.database.async_session() as db:
        row = await db.get(Project, mcp_ctx.id)
    assert row is not None


async def test_delete_project_with_confirm(mcp_ctx):
    """delete_project with confirm removes the project."""
    result = await mcp_server._tool_delete_project(
        {"project_id": str(mcp_ctx.id), "confirm": True}
    )
    payload = result[0].text
    assert '"deleted": true' in payload

    async with app.database.async_session() as db:
        row = await db.get(Project, mcp_ctx.id)
    assert row is None


async def test_delete_project_foreign_denied(mcp_db, mcp_ctx):
    """An analyst who does not own the project cannot delete it."""
    from app.models import User, UserRole

    async with app.database.async_session() as db:
        foreign = User(
            id=uuid.uuid4(),
            email="foreign2@test.local",
            password_hash="$2b$12$xxxx",
            full_name="Foreign Two",
            role=UserRole.analyst,
            is_active=True,
        )
        db.add(foreign)
        await db.commit()
        await db.refresh(foreign)
        foreign_project = Project(name="Foreign Project 2", created_by=foreign.id)
        db.add(foreign_project)
        await db.commit()
        await db.refresh(foreign_project)
        foreign_id = foreign_project.id

    mcp_server._ctx.user = foreign
    try:
        # Not owned: assert_project_access raises the 404 HTTPException.
        with pytest.raises(Exception) as excinfo:
            await mcp_server._tool_delete_project(
                {"project_id": str(mcp_ctx.id), "confirm": True}
            )
        assert "not found" in str(excinfo.value).lower() or "404" in str(excinfo.value)
    finally:
        mcp_server._ctx.user = None

    async with app.database.async_session() as db:
        row = await db.get(Project, mcp_ctx.id)
    assert row is not None
    # Sanity: the foreign project still exists too.
    async with app.database.async_session() as db:
        foreign_row = await db.get(Project, foreign_id)
    assert foreign_row is not None

# Task 4: event log write tools


async def test_create_event_log_ok(mcp_ctx, tmp_path, monkeypatch):
    from app.config import settings
    from app.models import EventLog
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    result = await mcp_server._tool_create_event_log(
        {"name": "L", "project_id": str(mcp_ctx.id),
         "csv_content": "case,activity,timestamp\n1,A,2024-01-01",
         "case_id_column": "case", "activity_column": "activity",
         "timestamp_column": "timestamp"}
    )
    payload = result[0].text
    assert '"created": true' in payload
    assert '"name": "L"' in payload
    async with app.database.async_session() as db:
        row = (await db.execute(select(EventLog).where(EventLog.name == "L"))).scalar_one_or_none()
    assert row is not None
    assert str(row.status.value) in ("processing", "ready")
    assert row.case_id_column == "case"
    assert row.activity_column == "activity"
    assert row.timestamp_column == "timestamp"
    assert row.file_path
    assert os.path.exists(row.file_path)


async def test_update_event_log_columns(mcp_ctx):
    from app.models import EventLog
    async with app.database.async_session() as db:
        el = EventLog(name="Orig", project_id=mcp_ctx.id,
                      case_id_column="c", activity_column="a", timestamp_column="t")
        db.add(el)
        await db.commit()
        await db.refresh(el)
        el_id = el.id
    result = await mcp_server._tool_update_event_log_columns(
        {"event_log_id": str(el_id), "case_id_column": "case",
         "activity_column": "activity_new", "timestamp_column": "timestamp"}
    )
    payload = result[0].text
    assert '"updated": true' in payload
    async with app.database.async_session() as db:
        row = await db.get(EventLog, el_id)
    assert row.activity_column == "activity_new"
    assert row.case_id_column == "case"


async def test_delete_event_log_requires_confirm(mcp_ctx):
    from app.models import EventLog
    async with app.database.async_session() as db:
        el = EventLog(name="Del", project_id=mcp_ctx.id,
                      case_id_column="c", activity_column="a", timestamp_column="t")
        db.add(el)
        await db.commit()
        await db.refresh(el)
        el_id = el.id
    result = await mcp_server._tool_delete_event_log({"event_log_id": str(el_id)})
    payload = result[0].text
    assert '"requires_confirm": true' in payload
    async with app.database.async_session() as db:
        row = await db.get(EventLog, el_id)
    assert row is not None


async def test_delete_event_log_with_confirm(mcp_ctx, tmp_path, monkeypatch):
    from app.config import settings
    from app.models import EventLog
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    log_file = tmp_path / "del.csv"
    log_file.write_text("case,activity,timestamp\n1,A,2024-01-01", encoding="utf-8")
    async with app.database.async_session() as db:
        el = EventLog(name="DelFile", project_id=mcp_ctx.id, file_path=str(log_file),
                      case_id_column="c", activity_column="a", timestamp_column="t")
        db.add(el)
        await db.commit()
        await db.refresh(el)
        el_id = el.id
    assert os.path.exists(str(log_file))
    result = await mcp_server._tool_delete_event_log(
        {"event_log_id": str(el_id), "confirm": True}
    )
    payload = result[0].text
    assert '"deleted": true' in payload
    async with app.database.async_session() as db:
        row = await db.get(EventLog, el_id)
    assert row is None


# ── Task 5: change request + scheduled report tools ──────────────────


async def _make_cr(mcp_ctx, status="draft", reviewers=None):
    from app.models import ChangeRequest
    async with app.database.async_session() as db:
        cr = ChangeRequest(
            project_id=mcp_ctx.id,
            entity_type="dashboard",
            entity_id="builtin_1",
            title="Test CR",
            status=status,
            reviewers=reviewers,
            created_by=mcp_ctx.created_by,
        )
        db.add(cr)
        await db.commit()
        await db.refresh(cr)
        return cr.id


async def test_submit_change_request(mcp_ctx):
    """submit_change_request flips a draft CR to submitted."""
    from app.models import ChangeRequest
    cr_id = await _make_cr(mcp_ctx, status="draft")
    result = await mcp_server._tool_submit_change_request({"cr_id": str(cr_id)})
    payload = result[0].text
    assert '"submitted": true' in payload
    async with app.database.async_session() as db:
        row = await db.get(ChangeRequest, cr_id)
    assert row.status == "submitted"


async def test_approve_change_request_requires_confirm(mcp_ctx):
    """approve without confirm is rejected and the CR stays submitted."""
    from app.models import ChangeRequest
    cr_id = await _make_cr(mcp_ctx, status="submitted")
    result = await mcp_server._tool_approve_change_request({"cr_id": str(cr_id)})
    payload = result[0].text
    assert '"requires_confirm": true' in payload
    async with app.database.async_session() as db:
        row = await db.get(ChangeRequest, cr_id)
    assert row.status == "submitted"


async def test_approve_change_request_not_reviewer(mcp_ctx):
    """approve with confirm fails when the bound user is not a reviewer."""
    cr_id = await _make_cr(mcp_ctx, status="submitted", reviewers=["fremd-uuid"])
    with pytest.raises(ValueError):
        await mcp_server._tool_approve_change_request(
            {"cr_id": str(cr_id), "confirm": True}
        )


async def test_reject_change_request_with_confirm(mcp_ctx):
    """reject with confirm persists status and the rejection reason."""
    from app.models import ChangeRequest
    cr_id = await _make_cr(mcp_ctx, status="submitted")
    result = await mcp_server._tool_reject_change_request(
        {"cr_id": str(cr_id), "reason": "wrong target", "confirm": True}
    )
    payload = result[0].text
    assert '"rejected": true' in payload
    async with app.database.async_session() as db:
        row = await db.get(ChangeRequest, cr_id)
    assert row.status == "rejected"
    assert row.rejection_reason == "wrong target"


async def _make_report(mcp_ctx):
    from app.models import EventLog, ScheduledReport
    async with app.database.async_session() as db:
        el = EventLog(
            name="Report Log", project_id=mcp_ctx.id,
            case_id_column="c", activity_column="a", timestamp_column="t",
        )
        db.add(el)
        await db.flush()
        report = ScheduledReport(
            project_id=mcp_ctx.id,
            event_log_id=el.id,
            name="Weekly",
            email_recipients=["x@y"],
            report_format="html",
            is_active=True,
            created_by=mcp_ctx.created_by,
        )
        db.add(report)
        await db.commit()
        await db.refresh(report)
        return report.id


async def test_send_scheduled_report_requires_confirm(mcp_ctx):
    """send without confirm is rejected (no mail is sent)."""
    report_id = await _make_report(mcp_ctx)
    result = await mcp_server._tool_send_scheduled_report(
        {"report_id": str(report_id)}
    )
    payload = result[0].text
    assert '"requires_confirm": true' in payload


async def test_send_scheduled_report_with_confirm(mcp_ctx, monkeypatch):
    """send with confirm calls the (mocked) worker with the report id."""
    import sys
    import types

    # app.workers.tasks builds a sync engine at import time that rejects the
    # SQLite test URL, so inject a fake module instead of importing the real one.
    fake_tasks = types.ModuleType("app.workers.tasks")
    calls = []

    def stub(_id):
        calls.append(_id)

    fake_tasks.send_scheduled_report = stub
    monkeypatch.setitem(sys.modules, "app.workers.tasks", fake_tasks)

    report_id = await _make_report(mcp_ctx)
    result = await mcp_server._tool_send_scheduled_report(
        {"report_id": str(report_id), "confirm": True}
    )
    payload = result[0].text
    assert '"sent": true' in payload
    assert calls == [str(report_id)]


# ── ETL + connector sync tools ───────────────────────────────────────


async def test_run_etl_pipeline_missing(mcp_ctx):
    """run_etl_pipeline with unknown ids raises (pipeline not found)."""
    with pytest.raises(ValueError):
        await mcp_server._tool_run_etl_pipeline(
            {"pipeline_id": str(uuid.uuid4()), "event_log_id": str(uuid.uuid4())}
        )


async def test_run_etl_pipeline_ok(mcp_ctx, tmp_path, monkeypatch):
    """run_etl_pipeline transforms and persists a new event log."""
    import pandas as pd

    from app.config import settings
    from app.models import ETLPipeline, EventLog

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    in_file = tmp_path / "in.csv"
    in_file.write_text("case,activity,timestamp\n1,A,2024-01-01", encoding="utf-8")

    async with app.database.async_session() as db:
        el = EventLog(
            name="Src", project_id=mcp_ctx.id, file_path=str(in_file),
            case_id_column="case", activity_column="activity",
            timestamp_column="timestamp",
        )
        db.add(el)
        await db.flush()
        pipeline = ETLPipeline(
            project_id=mcp_ctx.id, name="P", steps=[], created_by=mcp_ctx.created_by
        )
        db.add(pipeline)
        await db.commit()
        await db.refresh(el)
        await db.refresh(pipeline)
        el_id, pipe_id = el.id, pipeline.id

    source_df = pd.DataFrame(
        {"case": [1, 2], "activity": ["A", "B"], "timestamp": ["2024-01-01", "2024-01-02"]}
    )

    def _fake_load(**kwargs):
        return source_df

    def _fake_exec(df, steps):
        return df.copy()

    monkeypatch.setattr(
        "app.services.mining_engine.mining_engine.load_event_log", _fake_load
    )
    monkeypatch.setattr("app.services.etl_executor.execute_pipeline", _fake_exec)

    result = await mcp_server._tool_run_etl_pipeline(
        {"pipeline_id": str(pipe_id), "event_log_id": str(el_id)}
    )
    payload = result[0].text
    assert '"ran": true' in payload

    async with app.database.async_session() as db:
        rows = (
            await db.execute(
                select(EventLog).where(EventLog.name.like("Src (transformed%"))
            )
        ).scalars().all()
    assert len(rows) == 1
    assert rows[0].total_events == 2
    assert str(rows[0].id) in payload


async def test_run_etl_pipeline_error_marks_status(mcp_ctx, tmp_path, monkeypatch):
    """A failing transform records last_run_status=error, no result log."""
    import pandas as pd

    from app.config import settings
    from app.models import ETLPipeline, EventLog

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    in_file = tmp_path / "in.csv"
    in_file.write_text("case,activity,timestamp\n1,A,2024-01-01", encoding="utf-8")

    async with app.database.async_session() as db:
        el = EventLog(
            name="Src2", project_id=mcp_ctx.id, file_path=str(in_file),
            case_id_column="case", activity_column="activity",
            timestamp_column="timestamp",
        )
        db.add(el)
        await db.flush()
        pipeline = ETLPipeline(
            project_id=mcp_ctx.id, name="P2", steps=[], created_by=mcp_ctx.created_by
        )
        db.add(pipeline)
        await db.commit()
        await db.refresh(el)
        await db.refresh(pipeline)
        el_id, pipe_id = el.id, pipeline.id

    def _fake_load(**kwargs):
        return pd.DataFrame()

    def _fake_exec(df, steps):
        raise ValueError("boom")

    monkeypatch.setattr(
        "app.services.mining_engine.mining_engine.load_event_log", _fake_load
    )
    monkeypatch.setattr("app.services.etl_executor.execute_pipeline", _fake_exec)

    with pytest.raises(ValueError):
        await mcp_server._tool_run_etl_pipeline(
            {"pipeline_id": str(pipe_id), "event_log_id": str(el_id)}
        )

    async with app.database.async_session() as db:
        pipe = await db.get(ETLPipeline, pipe_id)
    assert pipe.last_run_status == "error"
    assert pipe.last_run_error == "boom"


async def test_sync_connector_not_found(mcp_ctx):
    """sync_connector with an unknown id raises."""
    with pytest.raises(ValueError):
        await mcp_server._tool_sync_connector({"connector_id": str(uuid.uuid4())})


async def test_sync_connector_access_denied(mcp_ctx):
    """sync_connector on a foreign user's connector is denied."""
    from app.models import Connector, ConnectorType, Project, User, UserRole

    async with app.database.async_session() as db:
        foreign = User(
            id=uuid.uuid4(), email="foreign-sync@test.local",
            password_hash="$2b$12$xxxx", full_name="Foreign Sync",
            role=UserRole.analyst, is_active=True,
        )
        db.add(foreign)
        await db.flush()
        foreign_project = Project(name="Foreign Sync Project", created_by=foreign.id)
        db.add(foreign_project)
        await db.flush()
        conn = Connector(
            project_id=foreign_project.id, name="Foreign Connector",
            connector_type=ConnectorType.postgresql, created_by=foreign.id,
        )
        db.add(conn)
        await db.commit()
        await db.refresh(conn)
        conn_id = conn.id

    with pytest.raises(Exception) as excinfo:
        await mcp_server._tool_sync_connector({"connector_id": str(conn_id)})
    assert "not found" in str(excinfo.value).lower() or "404" in str(excinfo.value)


async def test_sync_connector_ok(mcp_ctx, tmp_path, monkeypatch):
    """sync_connector fetches data and persists a ready event log."""
    from app.models import Connector, ConnectorType, EventLog

    sync_csv = tmp_path / "synced.csv"
    sync_csv.write_text("case,activity,timestamp\n1,A,2024-01-01", encoding="utf-8")

    class _FakeService:
        meta = None  # non-incremental

        async def fetch_data(self, config, column_mapping, **kwargs):
            return str(sync_csv)

        def get_default_column_mapping(self, config):
            return {
                "case_id_column": "case",
                "activity_column": "activity",
                "timestamp_column": "timestamp",
            }

    monkeypatch.setattr(
        "app.services.connectors.get_connector_class", lambda _type: _FakeService
    )

    async with app.database.async_session() as db:
        conn = Connector(
            project_id=mcp_ctx.id, name="PG", connector_type=ConnectorType.postgresql,
            created_by=mcp_ctx.created_by,
        )
        db.add(conn)
        await db.commit()
        await db.refresh(conn)
        conn_id = conn.id

    result = await mcp_server._tool_sync_connector({"connector_id": str(conn_id)})
    payload = result[0].text
    assert '"synced": true' in payload

    async with app.database.async_session() as db:
        conn = await db.get(Connector, conn_id)
        rows = (
            await db.execute(
                select(EventLog).where(EventLog.name.like("Sync: PG%"))
            )
        ).scalars().all()
    assert conn is not None
    assert conn.status.value == "active"
    assert conn.last_sync is not None
    assert len(rows) == 1
    assert rows[0].case_id_column == "case"
    assert str(rows[0].id) in payload


# ── Alerts / Tasks tools ─────────────────────────────────────────────


async def _make_event_log(mcp_ctx):
    from app.models import EventLog

    async with app.database.async_session() as db:
        el = EventLog(
            name="Alert Log", project_id=mcp_ctx.id,
            case_id_column="c", activity_column="a", timestamp_column="t",
        )
        db.add(el)
        await db.commit()
        await db.refresh(el)
        return el.id


async def _make_alert(mcp_ctx, event_log_id=None):
    from app.models import Alert, AlertCondition, NotificationChannel

    if event_log_id is None:
        event_log_id = await _make_event_log(mcp_ctx)
    async with app.database.async_session() as db:
        alert = Alert(
            project_id=mcp_ctx.id,
            event_log_id=event_log_id,
            name="High Duration",
            metric="avg_case_duration",
            condition=AlertCondition.gt,
            threshold=100.0,
            notification_channel=NotificationChannel.email,
            created_by=mcp_ctx.created_by,
        )
        db.add(alert)
        await db.commit()
        await db.refresh(alert)
        return alert.id


async def test_create_alert_ok(mcp_ctx):
    """create_alert persists a new alert on the user's event log."""
    from app.models import Alert

    el_id = await _make_event_log(mcp_ctx)
    result = await mcp_server._tool_create_alert(
        {"project_id": str(mcp_ctx.id), "event_log_id": str(el_id),
         "name": "CPU High", "metric": "bottleneck_count",
         "condition": "gt", "threshold": 3}
    )
    payload = result[0].text
    assert '"created": true' in payload
    assert '"name": "CPU High"' in payload

    async with app.database.async_session() as db:
        rows = (await db.execute(select(Alert))).scalars().all()
    assert len(rows) == 1
    assert rows[0].name == "CPU High"
    assert rows[0].condition.value == "gt"
    assert rows[0].threshold == 3.0
    assert rows[0].is_active is True
    assert str(rows[0].id) in payload


async def test_create_alert_missing_event_log(mcp_ctx):
    """create_alert fails when the event log does not exist."""
    with pytest.raises(ValueError):
        await mcp_server._tool_create_alert(
            {"project_id": str(mcp_ctx.id), "event_log_id": str(uuid.uuid4()),
             "name": "X", "metric": "m", "condition": "gt", "threshold": 1}
        )


async def test_update_alert(mcp_ctx):
    """update_alert changes the fields the PATCH route accepts."""
    from app.models import Alert

    alert_id = await _make_alert(mcp_ctx)
    result = await mcp_server._tool_update_alert(
        {"alert_id": str(alert_id), "threshold": 250.0, "is_active": False}
    )
    payload = result[0].text
    assert '"updated": true' in payload
    assert '"is_active": false' in payload

    async with app.database.async_session() as db:
        row = await db.get(Alert, alert_id)
    assert row.threshold == 250.0
    assert row.is_active is False


async def test_delete_alert_requires_confirm(mcp_ctx):
    """delete_alert without confirm is rejected and the alert survives."""
    from app.models import Alert

    alert_id = await _make_alert(mcp_ctx)
    result = await mcp_server._tool_delete_alert({"alert_id": str(alert_id)})
    payload = result[0].text
    assert '"requires_confirm": true' in payload

    async with app.database.async_session() as db:
        row = await db.get(Alert, alert_id)
    assert row is not None


async def test_delete_alert_with_confirm(mcp_ctx):
    """delete_alert with confirm removes the alert."""
    from app.models import Alert

    alert_id = await _make_alert(mcp_ctx)
    result = await mcp_server._tool_delete_alert(
        {"alert_id": str(alert_id), "confirm": True}
    )
    payload = result[0].text
    assert '"deleted": true' in payload

    async with app.database.async_session() as db:
        row = await db.get(Alert, alert_id)
    assert row is None


async def test_delete_alert_foreign_denied(mcp_ctx):
    """An analyst cannot delete an alert on a foreign user's project."""
    from app.models import Alert, AlertCondition, NotificationChannel, Project, User, UserRole

    async with app.database.async_session() as db:
        foreign = User(
            id=uuid.uuid4(), email="foreign-alert@test.local",
            password_hash="$2b$12$xxxx", full_name="Foreign Alert",
            role=UserRole.analyst, is_active=True,
        )
        db.add(foreign)
        await db.flush()
        foreign_project = Project(name="Foreign Alert Project", created_by=foreign.id)
        db.add(foreign_project)
        await db.flush()
        alert = Alert(
            project_id=foreign_project.id,
            event_log_id=await _make_event_log(mcp_ctx),
            name="Foreign Alert",
            metric="m",
            condition=AlertCondition.gt,
            threshold=1.0,
            notification_channel=NotificationChannel.email,
            created_by=foreign.id,
        )
        db.add(alert)
        await db.commit()
        await db.refresh(alert)
        alert_id = alert.id

    with pytest.raises(Exception) as excinfo:
        await mcp_server._tool_delete_alert(
            {"alert_id": str(alert_id), "confirm": True}
        )
    assert "not found" in str(excinfo.value).lower() or "404" in str(excinfo.value)


async def test_test_alert_requires_confirm(mcp_ctx):
    """test_alert without confirm sends nothing and is rejected."""
    alert_id = await _make_alert(mcp_ctx)
    result = await mcp_server._tool_test_alert({"alert_id": str(alert_id)})
    payload = result[0].text
    assert '"requires_confirm": true' in payload


async def test_test_alert_ok(mcp_ctx, tmp_path, monkeypatch):
    """test_alert with confirm runs the (mocked) evaluation and delivery."""
    import pandas as pd

    from app.models import Alert, AlertCondition, EventLog, NotificationChannel

    log_file = tmp_path / "alert.csv"
    log_file.write_text("case,activity,timestamp\n1,A,2024-01-01", encoding="utf-8")

    async with app.database.async_session() as db:
        el = EventLog(
            name="Alert Log", project_id=mcp_ctx.id, file_path=str(log_file),
            case_id_column="case", activity_column="activity",
            timestamp_column="timestamp",
        )
        db.add(el)
        await db.flush()
        alert = Alert(
            project_id=mcp_ctx.id, event_log_id=el.id, name="High Duration",
            metric="avg_case_duration", condition=AlertCondition.gt,
            threshold=100.0,
            notification_channel=NotificationChannel.webhook,
            webhook_url="https://example.invalid/hook",
            created_by=mcp_ctx.created_by,
        )
        db.add(alert)
        await db.commit()
        await db.refresh(alert)
        alert_id = alert.id

    sent = []

    def _fake_load(**kwargs):
        return pd.DataFrame({"case": [1], "activity": ["A"], "timestamp": ["2024-01-01"]})

    def _fake_evaluate(self, alert, df):
        return {"current_value": 200.0, "message": "avg duration above threshold"}

    def _fake_send(self, alert, result):
        sent.append(result)

    monkeypatch.setattr(
        "app.services.mining_engine.mining_engine.load_event_log", _fake_load
    )
    monkeypatch.setattr(
        "app.services.alert_evaluator.AlertEvaluator.evaluate", _fake_evaluate
    )
    monkeypatch.setattr(
        "app.services.infra.notifier.Notifier.send", _fake_send
    )

    result = await mcp_server._tool_test_alert(
        {"alert_id": str(alert_id), "confirm": True}
    )
    payload = result[0].text
    assert '"success": true' in payload
    assert '"channel": "webhook"' in payload
    assert len(sent) == 1
    assert sent[0]["current_value"] == 200.0


async def test_test_alert_not_ready(mcp_ctx, tmp_path, monkeypatch):
    """test_alert reports an honest failure when the channel is misconfigured."""
    import pandas as pd

    from app.models import Alert, AlertCondition, EventLog, NotificationChannel

    log_file = tmp_path / "alert2.csv"
    log_file.write_text("case,activity,timestamp\n1,A,2024-01-01", encoding="utf-8")

    async with app.database.async_session() as db:
        el = EventLog(
            name="Alert Log", project_id=mcp_ctx.id, file_path=str(log_file),
            case_id_column="case", activity_column="activity",
            timestamp_column="timestamp",
        )
        db.add(el)
        await db.flush()
        alert = Alert(
            project_id=mcp_ctx.id, event_log_id=el.id, name="No URL",
            metric="m", condition=AlertCondition.gt, threshold=1.0,
            notification_channel=NotificationChannel.webhook,
            created_by=mcp_ctx.created_by,
        )
        db.add(alert)
        await db.commit()
        await db.refresh(alert)
        alert_id = alert.id

    monkeypatch.setattr(
        "app.services.mining_engine.mining_engine.load_event_log",
        lambda **kwargs: pd.DataFrame(),
    )
    monkeypatch.setattr(
        "app.services.alert_evaluator.AlertEvaluator.evaluate",
        lambda self, alert, df: {"current_value": 1.0},
    )

    result = await mcp_server._tool_test_alert(
        {"alert_id": str(alert_id), "confirm": True}
    )
    payload = result[0].text
    assert '"success": false' in payload


async def test_create_task_ok(mcp_ctx):
    """create_task persists a new task in the user's project."""
    from app.models import Task

    result = await mcp_server._tool_create_task(
        {"project_id": str(mcp_ctx.id), "title": "Review SLA breach"}
    )
    payload = result[0].text
    assert '"created": true' in payload
    assert '"Review SLA breach"' in payload

    async with app.database.async_session() as db:
        rows = (await db.execute(select(Task))).scalars().all()
    assert len(rows) == 1
    assert rows[0].title == "Review SLA breach"
    assert rows[0].priority == "medium"
    assert rows[0].status == "open"
    assert str(rows[0].id) in payload


async def test_create_task_missing_title(mcp_ctx):
    """create_task without a title raises ValueError."""
    with pytest.raises(ValueError):
        await mcp_server._tool_create_task({"project_id": str(mcp_ctx.id)})


async def test_update_task(mcp_ctx):
    """update_task flips status and resolves the task."""
    from app.models import Task

    async with app.database.async_session() as db:
        task = Task(
            project_id=mcp_ctx.id, title="Follow up", priority="high",
            status="open", created_by=mcp_ctx.created_by,
        )
        db.add(task)
        await db.commit()
        await db.refresh(task)
        task_id = task.id

    result = await mcp_server._tool_update_task(
        {"task_id": str(task_id), "status": "resolved"}
    )
    payload = result[0].text
    assert '"updated": true' in payload
    assert '"status": "resolved"' in payload

    async with app.database.async_session() as db:
        row = await db.get(Task, task_id)
    assert row.status == "resolved"
    assert row.resolved_at is not None


async def test_update_task_invalid_status(mcp_ctx):
    """update_task rejects an unknown status."""
    from app.models import Task

    async with app.database.async_session() as db:
        task = Task(
            project_id=mcp_ctx.id, title="T", priority="medium",
            status="open", created_by=mcp_ctx.created_by,
        )
        db.add(task)
        await db.commit()
        await db.refresh(task)
        task_id = task.id

    with pytest.raises(ValueError):
        await mcp_server._tool_update_task(
            {"task_id": str(task_id), "status": "nonsense"}
        )


async def test_delete_task_requires_confirm(mcp_ctx):
    """delete_task without confirm is rejected and the task survives."""
    from app.models import Task

    async with app.database.async_session() as db:
        task = Task(
            project_id=mcp_ctx.id, title="T", priority="medium",
            status="open", created_by=mcp_ctx.created_by,
        )
        db.add(task)
        await db.commit()
        await db.refresh(task)
        task_id = task.id

    result = await mcp_server._tool_delete_task({"task_id": str(task_id)})
    payload = result[0].text
    assert '"requires_confirm": true' in payload

    async with app.database.async_session() as db:
        row = await db.get(Task, task_id)
    assert row is not None


async def test_delete_task_with_confirm(mcp_ctx):
    """delete_task with confirm removes the task."""
    from app.models import Task

    async with app.database.async_session() as db:
        task = Task(
            project_id=mcp_ctx.id, title="T", priority="medium",
            status="open", created_by=mcp_ctx.created_by,
        )
        db.add(task)
        await db.commit()
        await db.refresh(task)
        task_id = task.id

    result = await mcp_server._tool_delete_task(
        {"task_id": str(task_id), "confirm": True}
    )
    payload = result[0].text
    assert '"deleted": true' in payload

    async with app.database.async_session() as db:
        row = await db.get(Task, task_id)
    assert row is None


async def test_delete_task_foreign_denied(mcp_ctx):
    """An analyst cannot delete a task on a foreign user's project."""
    from app.models import Project, Task, User, UserRole

    async with app.database.async_session() as db:
        foreign = User(
            id=uuid.uuid4(), email="foreign-task@test.local",
            password_hash="$2b$12$xxxx", full_name="Foreign Task",
            role=UserRole.analyst, is_active=True,
        )
        db.add(foreign)
        await db.flush()
        foreign_project = Project(name="Foreign Task Project", created_by=foreign.id)
        db.add(foreign_project)
        await db.flush()
        task = Task(
            project_id=foreign_project.id, title="Foreign Task",
            priority="medium", status="open", created_by=foreign.id,
        )
        db.add(task)
        await db.commit()
        await db.refresh(task)
        task_id = task.id

    with pytest.raises(Exception) as excinfo:
        await mcp_server._tool_delete_task(
            {"task_id": str(task_id), "confirm": True}
        )
    assert "not found" in str(excinfo.value).lower() or "404" in str(excinfo.value)


# ── check_timed_declare ────────────────────────────────────────────────


async def test_check_timed_declare_ok_persists_nothing(mcp_ctx, tmp_path, monkeypatch):
    """check_timed_declare computes a result and writes no rows to the DB."""
    import pandas as pd

    from app.models import AuditLog, EventLog

    in_file = tmp_path / "td.csv"
    in_file.write_text("case,activity,timestamp\n1,A,2024-01-01", encoding="utf-8")

    async with app.database.async_session() as db:
        el = EventLog(
            name="TD Log", project_id=mcp_ctx.id, file_path=str(in_file),
            case_id_column="case", activity_column="activity",
            timestamp_column="timestamp",
        )
        db.add(el)
        await db.commit()
        await db.refresh(el)
        el_id = el.id

    source_df = pd.DataFrame(
        {"case": [1, 2], "activity": ["A", "B"], "timestamp": ["2024-01-01", "2024-01-02"]}
    )

    def _fake_load(**kwargs):
        return source_df

    def _fake_check(df, constraints):
        return {
            "total_cases": 2,
            "results": [
                {
                    "type": constr["type"],
                    "activity_a": constr["activity_a"],
                    "activity_b": constr.get("activity_b"),
                    "bound_value": constr["bound_value"],
                    "bound_unit": constr["bound_unit"],
                    "business_days": constr.get("business_days", False),
                    "label": constr.get("label"),
                    "narrative": "ok",
                    "evaluated_cases": 2,
                    "satisfied_cases": 2,
                    "violating_cases": 0,
                    "violation_rate": 0.0,
                    "violating_case_ids": [],
                    "time_to_violation": {"count": 0, "unit": "hours"},
                }
                for constr in constraints
            ],
        }

    monkeypatch.setattr(
        "app.services.mining_engine.mining_engine.load_event_log", _fake_load
    )
    monkeypatch.setattr(
        "app.services.mining_engine.mining_engine.check_timed_declare", _fake_check
    )
    # Make sure the threadpool dispatch doesn't actually spawn a thread for the mock.
    async def _no_thread(func, *a, **k):
        return func(*a, **k)

    monkeypatch.setattr("app.api._mining_deps._run_in_thread", _no_thread)

    result = await mcp_server._tool_check_timed_declare(
        {
            "event_log_id": str(el_id),
            "constraints": [
                {
                    "type": "response",
                    "activity_a": "A",
                    "activity_b": "B",
                    "bound_value": 4.0,
                    "bound_unit": "hours",
                }
            ],
        }
    )
    payload = result[0].text
    assert '"total_cases": 2' in payload
    assert '"violating_cases": 0' in payload

    # Nothing persisted: still exactly one EventLog row, and no audit rows.
    async with app.database.async_session() as db:
        assert (
            await db.execute(select(EventLog).where(EventLog.id == el_id))
        ).scalars().all()
        assert (await db.execute(select(AuditLog))).scalars().all() == []


async def test_check_timed_declare_access_denied(mcp_ctx):
    """check_timed_declare on a foreign user's log is denied."""
    from app.models import EventLog, Project, User, UserRole

    async with app.database.async_session() as db:
        foreign = User(
            id=uuid.uuid4(), email="foreign-td@test.local",
            password_hash="$2b$12$xxxx", full_name="Foreign TD",
            role=UserRole.analyst, is_active=True,
        )
        db.add(foreign)
        await db.flush()
        foreign_project = Project(name="Foreign TD Project", created_by=foreign.id)
        db.add(foreign_project)
        await db.flush()
        el = EventLog(
            name="Foreign TD Log", project_id=foreign_project.id,
            case_id_column="case", activity_column="activity",
            timestamp_column="timestamp",
        )
        db.add(el)
        await db.commit()
        await db.refresh(el)
        el_id = el.id

    with pytest.raises(Exception) as excinfo:
        await mcp_server._tool_check_timed_declare(
            {"event_log_id": str(el_id), "constraints": []}
        )
    assert "not found" in str(excinfo.value).lower() or "404" in str(excinfo.value)


# ── create_annotation ──────────────────────────────────────────────────


async def test_create_annotation_ok(mcp_ctx):
    """create_annotation persists a row and read-backs its id."""
    from app.models import Annotation

    el_id = await _make_event_log(mcp_ctx)
    result = await mcp_server._tool_create_annotation(
        {
            "project_id": str(mcp_ctx.id),
            "event_log_id": str(el_id),
            "content": "Delivery step is slow",
            "activity_name": "Ship",
            "edge_source": "Pick",
            "edge_target": "Ship",
        }
    )
    payload = result[0].text
    assert '"created": true' in payload
    assert '"content": "Delivery step is slow"' in payload
    assert '"activity_name": "Ship"' in payload

    async with app.database.async_session() as db:
        rows = (await db.execute(select(Annotation))).scalars().all()
    assert len(rows) == 1
    assert rows[0].content == "Delivery step is slow"
    assert rows[0].activity_name == "Ship"
    assert str(rows[0].id) in payload


async def test_create_annotation_missing_content(mcp_ctx):
    """create_annotation rejects empty/missing content."""
    el_id = await _make_event_log(mcp_ctx)
    with pytest.raises(ValueError):
        await mcp_server._tool_create_annotation(
            {"project_id": str(mcp_ctx.id), "event_log_id": str(el_id), "content": ""}
        )


# ── create_case_tag ────────────────────────────────────────────────────


async def test_create_case_tag_ok(mcp_ctx):
    """create_case_tag persists a row and read-backs its id."""
    from app.models import CaseTag

    el_id = await _make_event_log(mcp_ctx)
    result = await mcp_server._tool_create_case_tag(
        {
            "event_log_id": str(el_id),
            "case_id": "C-42",
            "tag": "VIP",
            "color": "#ff0000",
            "note": "priority customer",
        }
    )
    payload = result[0].text
    assert '"created": true' in payload
    assert '"case_id": "C-42"' in payload
    assert '"tag": "VIP"' in payload

    async with app.database.async_session() as db:
        rows = (await db.execute(select(CaseTag))).scalars().all()
    assert len(rows) == 1
    assert rows[0].case_id == "C-42"
    assert rows[0].tag == "VIP"
    assert rows[0].color == "#ff0000"
    assert rows[0].note == "priority customer"
    assert str(rows[0].id) in payload


async def test_create_case_tag_access_denied(mcp_ctx):
    """create_case_tag on a foreign user's log is denied."""
    from app.models import EventLog, Project, User, UserRole

    async with app.database.async_session() as db:
        foreign = User(
            id=uuid.uuid4(), email="foreign-tag@test.local",
            password_hash="$2b$12$xxxx", full_name="Foreign Tag",
            role=UserRole.analyst, is_active=True,
        )
        db.add(foreign)
        await db.flush()
        foreign_project = Project(name="Foreign Tag Project", created_by=foreign.id)
        db.add(foreign_project)
        await db.flush()
        el = EventLog(
            name="Foreign Tag Log", project_id=foreign_project.id,
            case_id_column="case", activity_column="activity",
            timestamp_column="timestamp",
        )
        db.add(el)
        await db.commit()
        await db.refresh(el)
        el_id = el.id

    with pytest.raises(Exception) as excinfo:
        await mcp_server._tool_create_case_tag(
            {
                "event_log_id": str(el_id),
                "case_id": "X",
                "tag": "T",
            }
        )
    assert "not found" in str(excinfo.value).lower() or "404" in str(excinfo.value)
