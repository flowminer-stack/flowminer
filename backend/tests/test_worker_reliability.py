"""Background-job reliability (stability audit S-018, S-014).

The Celery tasks run synchronously here against a throwaway SQLite file,
with ``_get_sync_session`` pointed at it. Redis is replaced by a dict.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401  (populate Base.metadata)
from app.database import Base
from app.models import EventLog, EventLogStatus
from app.models.task import Task
from app.workers import tasks


@pytest.fixture
def sync_db(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'worker.db'}")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(tasks, "_get_sync_session", lambda: Session())
    yield Session
    engine.dispose()


class _FakeRedis:
    def __init__(self):
        self.data: dict[str, int] = {}

    def incr(self, key):
        self.data[key] = self.data.get(key, 0) + 1
        return self.data[key]

    def expire(self, key, seconds):
        return True

    def delete(self, key):
        self.data.pop(key, None)


@pytest.fixture
def fake_redis(monkeypatch):
    fake = _FakeRedis()
    monkeypatch.setattr(tasks, "_run_counter_client", lambda: fake)
    return fake


def _log(session, *, status=EventLogStatus.processing, file_path="/data/uploads/p/x.csv",
         age_minutes=0, **extra) -> EventLog:
    log = EventLog(
        id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        name="log.csv",
        file_path=file_path,
        status=status,
        created_at=datetime.now(timezone.utc) - timedelta(minutes=age_minutes),
        **extra,
    )
    session.add(log)
    session.commit()
    return log


# ─── S-018: uploads lost with their worker ───────────────────────────────────


def test_reaper_fails_only_uploads_stuck_in_processing(sync_db):
    with sync_db() as s:
        stuck = _log(s, age_minutes=120)
        fresh = _log(s, age_minutes=1)
        placeholder = _log(s, file_path=None, age_minutes=120)  # project import, waits for its file
        done = _log(s, status=EventLogStatus.ready, age_minutes=120)

    result = tasks.fail_stuck_event_logs(max_minutes=30)
    assert result == {"status": "success", "failed": 1}

    with sync_db() as s:
        got = {log.id: log for log in s.execute(select(EventLog)).scalars()}
    assert got[stuck.id].status == EventLogStatus.error
    assert "didn't finish within 30 minutes" in got[stuck.id].error_message
    assert got[fresh.id].status == EventLogStatus.processing
    assert got[placeholder.id].status == EventLogStatus.processing
    assert got[done.id].status == EventLogStatus.ready


def test_reaper_runs_on_the_beat_schedule():
    from app.workers.celery_app import celery_app

    tasks_scheduled = {entry["task"] for entry in celery_app.conf.beat_schedule.values()}
    assert "app.workers.tasks.fail_stuck_event_logs" in tasks_scheduled


def test_upload_that_keeps_killing_the_worker_fails_visibly(sync_db, fake_redis, tmp_path):
    """With late acks a crashing task comes back; after two lost runs it stops."""
    with sync_db() as s:
        log = _log(s, file_path=str(tmp_path / "never-read.csv"))
    # Two earlier deliveries of this task id started and never finished.
    fake_redis.data[f"{tasks._RUN_KEY_PREFIX}task-1"] = 2

    result = tasks.process_uploaded_file.apply(args=[str(log.id), log.file_path], task_id="task-1").get()

    assert result["status"] == "error"
    with sync_db() as s:
        got = s.get(EventLog, log.id)
    assert got.status == EventLogStatus.error
    assert "stopped the background worker 2 times" in got.error_message
    assert f"{tasks._RUN_KEY_PREFIX}task-1" not in fake_redis.data


def test_a_run_that_ends_normally_clears_its_counter(sync_db, fake_redis, tmp_path):
    with sync_db() as s:
        log = _log(s, file_path=str(tmp_path / "missing.csv"))

    result = tasks.process_uploaded_file.apply(args=[str(log.id), log.file_path], task_id="task-2").get()

    assert result == {"status": "error", "message": "File not found"}
    assert fake_redis.data == {}


def test_redelivered_upload_that_already_finished_is_skipped(sync_db, fake_redis):
    with sync_db() as s:
        log = _log(s, status=EventLogStatus.ready, total_events=42)

    result = tasks.process_uploaded_file.apply(args=[str(log.id), log.file_path], task_id="task-3").get()

    assert result["status"] == "skipped"
    with sync_db() as s:
        assert s.get(EventLog, log.id).total_events == 42


# ─── S-014: one drift task per log, however many nights it runs ──────────────


def test_nightly_drift_check_updates_its_open_task_instead_of_adding_one(sync_db, tmp_path, monkeypatch):
    from app.services.mining_engine import mining_engine

    csv = tmp_path / "log.csv"
    csv.write_text("case,activity,ts\n")
    with sync_db() as s:
        log = _log(s, status=EventLogStatus.ready, file_path=str(csv), case_id_column="case",
                   activity_column="activity", timestamp_column="ts")

    jsd = iter([0.31, 0.42, 0.5])

    def fake_detect(df):
        value = next(jsd)
        # Five windows of 50 cases, one clear change between windows 2 and 3.
        return {"windows": [{"case_count": 250}] * 5,
                "jsd_series": [0.05, 0.04, value, 0.06],
                "drifts": [{"window_index": 3, "jsd": value, "timestamp": "2024-06-01"}],
                "summary": {"total_drifts": 1, "max_jsd": value}}

    monkeypatch.setattr(mining_engine, "load_event_log", lambda **kw: object())
    monkeypatch.setattr(mining_engine, "detect_drifts", fake_detect)

    assert tasks.check_conformance_drift()["drifts"] == 1
    assert tasks.check_conformance_drift()["drifts"] == 1

    with sync_db() as s:
        drift_tasks = s.execute(select(Task).where(Task.event_log_id == log.id)).scalars().all()
    assert len(drift_tasks) == 1
    assert "change score is 0.42" in drift_tasks[0].description
    assert drift_tasks[0].priority == "high"
    assert drift_tasks[0].context["summary"]["max_jsd"] == 0.42

    # Once the task is resolved, a new drift opens a new task.
    with sync_db() as s:
        s.get(Task, drift_tasks[0].id).status = "resolved"
        s.commit()
    tasks.check_conformance_drift()
    with sync_db() as s:
        statuses = sorted(t.status for t in s.execute(select(Task).where(Task.event_log_id == log.id)).scalars())
    assert statuses == ["open", "resolved"]
