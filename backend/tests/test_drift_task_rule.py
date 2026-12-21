"""When the nightly drift job may open an Inbox task, and how it cleans up.

The demo inbox had a High priority "Conformance drift detected" task for
every log, including the static six-case running example. A task now needs
enough windows, enough cases per window and a change that stands out.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pandas as pd
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401  (populate Base.metadata)
from app.database import Base
from app.models import EventLog, EventLogStatus
from app.models.task import Task
from app.services.drift import (
    DRIFT_TASK_HIGH_PRIORITY_JSD,
    DRIFT_TASK_MIN_CASES_PER_WINDOW,
    DRIFT_TASK_MIN_JSD,
    DriftDetector,
    drift_task_decision,
    drift_task_description,
)
from app.workers import tasks


def _result(jsd_series, case_counts=None, drift_at=None, jsd=None):
    case_counts = case_counts or [250] * (len(jsd_series) + 1)
    drifts = []
    if drift_at is not None:
        drifts.append({"window_index": drift_at, "jsd": jsd if jsd is not None else jsd_series[drift_at - 1],
                       "timestamp": "2024-03-04T10:00:00+00:00"})
    return {
        "windows": [{"case_count": n} for n in case_counts],
        "jsd_series": jsd_series,
        "drifts": drifts,
        "summary": {"total_drifts": len(drifts), "max_jsd": max(jsd_series or [0])},
    }


# ─── The gating rule ────────────────────────────────────────────────────────


def test_clear_change_on_enough_data_opens_a_medium_task():
    decision = drift_task_decision(_result([0.04, 0.05, 0.3, 0.06], drift_at=3))
    assert decision is not None
    assert decision["priority"] == "medium"
    assert decision["jsd"] == 0.3
    assert decision["cases_before"] == 250 and decision["cases_after"] == 250


def test_large_change_is_high_priority():
    jsd = DRIFT_TASK_HIGH_PRIORITY_JSD + 0.1
    decision = drift_task_decision(_result([0.04, 0.05, jsd, 0.06], drift_at=3))
    assert decision["priority"] == "high"


def test_too_few_windows_never_raises_one():
    assert drift_task_decision(_result([0.04, 0.6], drift_at=2)) is None


def test_small_windows_never_raise_one():
    small = DRIFT_TASK_MIN_CASES_PER_WINDOW - 1
    result = _result([0.04, 0.05, 0.6, 0.06], case_counts=[small] * 5, drift_at=3)
    assert drift_task_decision(result) is None


def test_drift_next_to_a_small_window_is_ignored():
    # Window 3 has 5 cases, so the 0.6 jump into it is chance.
    result = _result([0.04, 0.05, 0.6, 0.06, 0.05], case_counts=[250, 250, 250, 5, 250, 250], drift_at=3)
    assert drift_task_decision(result) is None


def test_change_below_the_threshold_is_noise():
    jsd = DRIFT_TASK_MIN_JSD - 0.01
    assert drift_task_decision(_result([0.01, 0.01, jsd, 0.01], drift_at=3)) is None


def test_log_that_is_noisy_all_the_time_does_not_raise_one():
    # Every comparison is around 0.3, so 0.35 is a normal night.
    assert drift_task_decision(_result([0.3, 0.32, 0.35, 0.31], drift_at=3)) is None


def test_static_six_case_log_never_raises_one():
    """The running example: six cases in a few days, real detector."""
    rows = []
    start = pd.Timestamp("2011-01-01", tz="UTC")
    for c in range(6):
        acts = ["register", "check", "decide", "pay"] if c % 2 else ["register", "examine", "decide", "reject"]
        for k, a in enumerate(acts):
            rows.append({"case:concept:name": str(c), "concept:name": a,
                         "time:timestamp": start + pd.Timedelta(days=c * 2, hours=k)})
    result = DriftDetector().detect_drifts(pd.DataFrame(rows), window="day")
    assert result["drifts"], "the raw detector does flag this log"
    assert drift_task_decision(result) is None


def test_description_is_plain():
    decision = drift_task_decision(_result([0.04, 0.05, 0.513, 0.06], drift_at=3))
    text = drift_task_description(decision)
    assert "JSD" not in text
    assert "0.51" in text
    assert "how much the mix of paths changed, on a scale of 0 to 1" in text
    assert "4 March 2024" in text
    assert "250 cases" in text


# ─── The job: create, refresh, clean up ─────────────────────────────────────


@pytest.fixture
def sync_db(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'worker.db'}")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(tasks, "_get_sync_session", lambda: Session())
    yield Session
    engine.dispose()


@pytest.fixture
def ready_log(sync_db, tmp_path, monkeypatch):
    from app.services.mining_engine import mining_engine

    csv = tmp_path / "log.csv"
    csv.write_text("case,activity,ts\n")
    with sync_db() as s:
        log = EventLog(id=uuid.uuid4(), project_id=uuid.uuid4(), name="log.csv", file_path=str(csv),
                       status=EventLogStatus.ready, case_id_column="case", activity_column="activity",
                       timestamp_column="ts")
        s.add(log)
        s.commit()
    monkeypatch.setattr(mining_engine, "load_event_log", lambda **kw: object())
    return log


def _detect_returns(monkeypatch, result):
    from app.services.mining_engine import mining_engine

    monkeypatch.setattr(mining_engine, "detect_drifts", lambda df: result)


def _task(session, log, **kw):
    t = Task(project_id=log.project_id, event_log_id=log.id, title=kw.pop("title", "Drift"),
             priority=kw.pop("priority", "high"), status=kw.pop("status", "open"), **kw)
    session.add(t)
    session.commit()
    return t


def test_job_opens_no_task_for_a_tiny_log(sync_db, ready_log, monkeypatch):
    _detect_returns(monkeypatch, _result([0.5], case_counts=[3, 3], drift_at=1))
    assert tasks.check_conformance_drift()["drifts"] == 0
    with sync_db() as s:
        assert s.execute(select(Task)).scalars().all() == []


def test_job_opens_a_medium_task_for_a_real_change(sync_db, ready_log, monkeypatch):
    _detect_returns(monkeypatch, _result([0.04, 0.05, 0.3, 0.06], drift_at=3))
    assert tasks.check_conformance_drift()["drifts"] == 1
    with sync_db() as s:
        (t,) = s.execute(select(Task)).scalars().all()
    assert t.priority == "medium"
    assert t.context["source"] == "conformance_drift"
    assert "JSD" not in t.description


def test_job_closes_its_stale_tasks_and_leaves_others_alone(sync_db, ready_log, monkeypatch):
    user_id = uuid.uuid4()
    with sync_db() as s:
        stale = _task(s, ready_log, context={"source": "conformance_drift"})
        snoozed = _task(s, ready_log, status="snoozed", context={"source": "conformance_drift"})
        working = _task(s, ready_log, status="in_progress", context={"source": "conformance_drift"})
        by_user = _task(s, ready_log, created_by=user_id, context={"source": "conformance_drift"})
        manual = _task(s, ready_log, title="Check invoices")

    # Tonight the log does not pass the rule.
    _detect_returns(monkeypatch, _result([0.5], case_counts=[3, 3], drift_at=1))
    result = tasks.check_conformance_drift()
    assert result["closed"] == 2

    with sync_db() as s:
        got = {t.id: t for t in s.execute(select(Task)).scalars()}
    assert got[stale.id].status == "closed"
    assert got[stale.id].resolved_at is not None
    assert got[snoozed.id].status == "closed"
    assert got[working.id].status == "in_progress"
    assert got[by_user.id].status == "open"
    assert got[manual.id].status == "open"


def test_job_lowers_priority_it_set_but_not_one_a_person_set(sync_db, ready_log, monkeypatch):
    with sync_db() as s:
        old = _task(s, ready_log, context={"source": "conformance_drift"})  # old job task, always high
    _detect_returns(monkeypatch, _result([0.04, 0.05, 0.3, 0.06], drift_at=3))
    tasks.check_conformance_drift()
    with sync_db() as s:
        t = s.get(Task, old.id)
        assert t.priority == "medium"
        t.priority = "urgent"  # a person bumps it
        s.commit()
    tasks.check_conformance_drift()
    with sync_db() as s:
        assert s.get(Task, old.id).priority == "urgent"
        assert len(s.execute(select(Task)).scalars().all()) == 1
