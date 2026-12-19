"""Uploads left at the column mapping step (P2-2): kept out of lists, pickers
and counts, listed apart for Resume and Delete, and cleaned up after a week."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database import Base
from app.models import EventLog
from app.models.event_log import EventLogStatus, SourceType
from app.workers import tasks
from tests.conftest import auth_header
from tests.dashboard_helpers import make_log, make_project


async def _unbuilt(db_session, project_id, path, name="log.csv", log_type="standard", source=SourceType.upload):
    log_id = uuid.uuid4()
    db_session.add(EventLog(
        id=log_id,
        project_id=uuid.UUID(project_id),
        name=name,
        file_path=str(path),
        source_type=source,
        status=EventLogStatus.ready,
        log_type=log_type,
    ))
    await db_session.commit()
    return str(log_id)


@pytest.mark.asyncio
async def test_lists_and_counts_leave_unbuilt_uploads_out(client, db_session, make_user, tmp_path):
    _user, token = await make_user()
    h = auth_header(token)
    project_id = await make_project(client, token)
    built = await make_log(db_session, project_id, tmp_path, name="log.csv")
    pending = await _unbuilt(db_session, project_id, tmp_path / "raw.csv", name="log.csv")
    # An OCEL upload has no case column and is still a real log.
    ocel = await _unbuilt(db_session, project_id, tmp_path / "o.jsonocel", name="o.jsonocel", log_type="ocel")

    r = await client.get(f"/api/v1/event-logs?project_id={project_id}", headers=h)
    assert r.status_code == 200, r.text
    listed = {row["id"]: row for row in r.json()}
    assert set(listed) == {built, ocel}
    assert listed[built]["is_built"] is True

    r = await client.get(f"/api/v1/event-logs?project_id={project_id}&unbuilt=true", headers=h)
    assert [row["id"] for row in r.json()] == [pending]
    assert r.json()[0]["is_built"] is False

    # Opening it by id still works, so the upload page can resume it.
    r = await client.get(f"/api/v1/event-logs/{pending}", headers=h)
    assert r.status_code == 200 and r.json()["is_built"] is False

    r = await client.get(f"/api/v1/projects/{project_id}", headers=h)
    assert r.json()["event_log_count"] == 2
    assert r.json()["unbuilt_log_count"] == 1


@pytest.fixture
def sync_db(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'worker.db'}")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(tasks, "_get_sync_session", lambda: Session())
    yield Session
    engine.dispose()


def test_cleanup_deletes_week_old_unbuilt_uploads_and_their_files(sync_db, tmp_path):
    def add(s, *, days, mapped=False, source=SourceType.upload, log_type="standard"):
        path = tmp_path / f"{uuid.uuid4().hex}.csv"
        path.write_text("a,b\n1,2\n")
        log = EventLog(
            id=uuid.uuid4(),
            project_id=uuid.uuid4(),
            name="x.csv",
            file_path=str(path),
            source_type=source,
            log_type=log_type,
            status=EventLogStatus.ready,
            case_id_column="a" if mapped else None,
            created_at=datetime.now(timezone.utc) - timedelta(days=days),
        )
        s.add(log)
        s.commit()
        return log, path

    with sync_db() as s:
        old, old_path = add(s, days=8)
        fresh, _ = add(s, days=1)
        built, built_path = add(s, days=30, mapped=True)
        ocel, _ = add(s, days=30, log_type="ocel")
        connector, _ = add(s, days=30, source=SourceType.connector)

    assert tasks.delete_unbuilt_uploads() == {"status": "success", "deleted": 1}
    assert not old_path.exists()
    assert built_path.exists()
    with sync_db() as s:
        left = {log.id for log in s.execute(select(EventLog)).scalars()}
    assert left == {fresh.id, built.id, ocel.id, connector.id}


def test_cleanup_runs_on_the_beat_schedule():
    from app.workers.celery_app import celery_app

    assert "app.workers.tasks.delete_unbuilt_uploads" in {e["task"] for e in celery_app.conf.beat_schedule.values()}
