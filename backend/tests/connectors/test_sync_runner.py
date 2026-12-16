"""The shared sync runner as the Celery tasks drive it, the scheduler scan,
and the helpers behind them (mapping fallback, schedules, de-duplication,
progress)."""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Connector, ConnectorStatus, ConnectorSyncRun, ConnectorType, EventLog, Project, User, UserRole
from app.services.connectors.mapping import effective_mapping, split_legacy_mapping
from app.services.connectors.schedule import InvalidSchedule, is_due, next_run_at, normalize_schedule
from app.services.connectors.sync_runner import merge_rows


# ─── Helpers ─────────────────────────────────────────────────────────────────


class _Jiraish:
    def get_default_column_mapping(self, config):
        return {"case_id_column": "Issue Key", "activity_column": "Activity", "timestamp_column": "Timestamp"}


def test_mapping_prefers_column_mapping_then_legacy_config_then_default():
    full = {"case_id_column": "a", "activity_column": "b", "timestamp_column": "c"}
    assert effective_mapping(full, {"case_id_column": "x"}, _Jiraish()) == full
    legacy_cfg = {"host": "h", "case_id_column": "o", "activity_column": "s", "timestamp_column": "t"}
    assert effective_mapping({}, legacy_cfg, None)["case_id_column"] == "o"
    assert effective_mapping({}, {}, _Jiraish())["case_id_column"] == "Issue Key"
    # A partial user mapping overrides the default key by key.
    assert effective_mapping({"resource_column": "who"}, {}, _Jiraish())["resource_column"] == "who"


def test_split_legacy_mapping_moves_keys_out_of_config():
    cfg, found = split_legacy_mapping({"host": "h", "case_id_column": "o", "cost_column": ""})
    assert cfg == {"host": "h"} and found == {"case_id_column": "o"}


def test_schedules():
    assert normalize_schedule(None) is None
    assert normalize_schedule("off") is None
    assert normalize_schedule("Hourly") == "hourly"
    assert normalize_schedule("30m") == "30m"
    assert normalize_schedule("0 6 * * *") == "0 6 * * *"
    with pytest.raises(InvalidSchedule):
        normalize_schedule("now and then")
    now = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
    assert next_run_at(None, now, now) is None
    assert next_run_at("hourly", None, now) == now  # never synced: due now
    assert next_run_at("hourly", now - timedelta(minutes=20), now) == now + timedelta(minutes=40)
    assert is_due("daily", now - timedelta(days=2), now)
    assert not is_due("daily", now - timedelta(hours=2), now)


def test_merge_rows_drops_only_exact_repeats_of_old_rows():
    old = pd.DataFrame({"c": ["1", "1"], "a": ["x", "y"], "t": ["t1", "t2"], "note": ["", ""]})
    new = pd.DataFrame({"c": ["1", "2", "1"], "a": ["y", "x", "x"], "t": ["t2", "t3", "t1"], "note": ["edited", "", ""]})
    merged = merge_rows(old, new, {"case_id_column": "c", "activity_column": "a", "timestamp_column": "t"})
    # The edited row differs in a column, so it is a separate row; the exact
    # repeat of (1, x, t1) is dropped.
    assert len(merged) == 4
    assert merged["note"].tolist() == ["", "", "edited", ""]
    # Rows within the old log are never compared with each other.
    assert len(merge_rows(old, old, {})) == 2
    assert len(merge_rows(pd.concat([old, old]), new.iloc[:0], {})) == 4


async def test_progress_reports_reach_the_callback():
    from app.services.connectors.progress import progress_callback, report_rows

    seen = []

    async def cb(n):
        seen.append(n)

    await report_rows(5)  # no callback: nothing happens
    with progress_callback(cb):
        await report_rows(10)
        await report_rows(25)
    await report_rows(99)
    assert seen == [10, 25]


# ─── Celery path ─────────────────────────────────────────────────────────────


@pytest.fixture
def worker_db(tmp_path, monkeypatch, upload_dir):
    """A file-backed SQLite database the task code opens on its own, plus a
    project with a CSV-watch connector whose mapping is in the old place."""
    from app.config import settings
    from app.workers import tasks

    db_file = tmp_path / "worker.sqlite"
    sync_engine = create_engine(f"sqlite:///{db_file}")
    Base.metadata.create_all(sync_engine)
    Session = sessionmaker(bind=sync_engine, expire_on_commit=False)

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path / "uploads"))
    user_id, project_id, connector_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    folder = tmp_path / "uploads" / str(project_id)
    folder.mkdir(parents=True)
    pd.DataFrame({
        "ticket": ["T1", "T1", "T2"], "state": ["open", "solved", "open"],
        "at": ["2026-01-01 10:00", "2026-01-02 10:00", "2026-01-03 10:00"],
    }).to_csv(folder / "tickets.csv", index=False)

    with Session() as s:
        s.add(User(id=user_id, email=f"{user_id.hex[:8]}@example.com", password_hash="x",
                   full_name="W", role=UserRole.analyst, is_active=True))
        s.add(Project(id=project_id, name="p", created_by=user_id))
        s.add(Connector(
            id=connector_id, project_id=project_id, name="Tickets", connector_type=ConnectorType.csv_watch,
            config={"file_path": "tickets.csv", "case_id_column": "ticket",
                    "activity_column": "state", "timestamp_column": "at"},
            column_mapping={}, schedule="hourly", status=ConnectorStatus.active, created_by=user_id,
        ))
        s.commit()

    monkeypatch.setattr(tasks, "_task_db_engine", lambda: create_async_engine(f"sqlite+aiosqlite:///{db_file}"))
    monkeypatch.setattr(tasks, "_get_sync_session", lambda: Session())
    yield Session, connector_id
    sync_engine.dispose()


def test_scheduled_sync_uses_the_same_runner_and_mapping(worker_db):
    """B3: the scheduled sync applies the mapping (here from the legacy
    config keys) and refreshes the same log every time."""
    from app.workers.tasks import sync_connector

    Session, connector_id = worker_db
    first = sync_connector(str(connector_id))
    assert first["status"] == "succeeded", first
    second = sync_connector(str(connector_id))
    assert second["status"] == "succeeded"
    assert second["event_log_id"] == first["event_log_id"]
    with Session() as s:
        logs = s.execute(select(EventLog)).scalars().all()
        assert len(logs) == 1
        assert logs[0].case_id_column == "ticket"
        assert logs[0].total_cases == 2 and logs[0].total_events == 3
        runs = s.execute(select(ConnectorSyncRun)).scalars().all()
        assert {r.trigger for r in runs} == {"scheduled"} and len(runs) == 2


def test_queued_run_is_finished_by_the_worker_task(worker_db):
    from app.services.connectors import sync_runner
    from app.workers import tasks

    Session, connector_id = worker_db
    engine = tasks._task_db_engine()

    async def make_run():
        from sqlalchemy.ext.asyncio import AsyncSession

        async with AsyncSession(engine, expire_on_commit=False) as db:
            connector = await db.get(Connector, connector_id)
            run = await sync_runner.create_run(db, connector)
        await engine.dispose()
        return str(run.id)

    run_id = asyncio.run(make_run())
    result = tasks.run_connector_sync(run_id)
    assert result["status"] == "succeeded" and result["rows"] == 3
    assert result["stage"] == "done"


def test_scan_skips_inactive_and_never_synced_failing_connectors(worker_db, monkeypatch):
    from app.workers import tasks

    Session, connector_id = worker_db
    sent = []
    monkeypatch.setattr(tasks.sync_connector, "delay", lambda cid: sent.append(cid))
    with Session() as s:
        user_id = s.get(Connector, connector_id).created_by
        project_id = s.get(Connector, connector_id).project_id
        for status in (ConnectorStatus.inactive, ConnectorStatus.error):
            s.add(Connector(project_id=project_id, name=status.value, connector_type=ConnectorType.csv_watch,
                            config={}, column_mapping={}, schedule="hourly", status=status, created_by=user_id))
        s.add(Connector(project_id=project_id, name="unscheduled", connector_type=ConnectorType.csv_watch,
                        config={}, column_mapping={}, schedule=None, status=ConnectorStatus.active,
                        created_by=user_id))
        s.commit()
    result = tasks.scan_connector_schedules()
    # The failing one is looked at (it has a schedule) but has no sync
    # attempt to count from, so it waits for a person.
    assert result["scanned"] == 2 and sent == [str(connector_id)]
