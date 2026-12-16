"""The drift-task cleanup migration keeps one open drift task per log."""

from __future__ import annotations

import importlib.util
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

import app.models  # noqa: F401  (fills Base.metadata)
from app.database import Base
from app.models import EventLog, Project, User, UserRole
from app.models.task import Task

_PATH = next(
    (Path(__file__).resolve().parents[1] / "alembic" / "versions").glob(
        "e1f2a3b4c5d6_*.py"
    )
)
_spec = importlib.util.spec_from_file_location("dedupe_drift_tasks", _PATH)
migration = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(migration)


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def _run_upgrade(session: Session) -> None:
    conn = session.connection()
    with Operations.context(MigrationContext.configure(conn)):
        migration.upgrade()
    session.commit()


def _setup(session: Session):
    user = User(email=f"{uuid.uuid4().hex}@example.com", password_hash="x", full_name="U", role=UserRole.analyst)
    session.add(user)
    session.flush()
    project = Project(name="p", created_by=user.id)
    session.add(project)
    session.flush()
    logs = []
    for name in ("a.csv", "b.csv"):
        log = EventLog(project_id=project.id, name=name, file_path="/x", source_type="upload")
        session.add(log)
        logs.append(log)
    session.flush()
    return user, project, logs


def _drift(project, log, at, status="open", **extra):
    return Task(
        project_id=project.id,
        event_log_id=log.id,
        title=f"Conformance drift detected on {log.name}",
        priority="high",
        status=status,
        context={"source": "conformance_drift", "summary": {}},
        created_at=at,
        **extra,
    )


def test_keeps_newest_open_drift_task_per_log(db):
    user, project, (log_a, log_b) = _setup(db)
    base = datetime(2026, 6, 1, 2, 0, tzinfo=timezone.utc)
    # 20 nightly copies on log A, 3 on log B, one of them snoozed.
    a_tasks = [_drift(project, log_a, base + timedelta(days=i)) for i in range(20)]
    b_tasks = [
        _drift(project, log_b, base + timedelta(days=1)),
        _drift(project, log_b, base + timedelta(days=5), status="snoozed"),
        _drift(project, log_b, base + timedelta(days=3), status="in_progress"),
    ]
    # Never touched: resolved history, a user's own task with the same
    # context, and tasks about something else.
    keep = [
        _drift(project, log_a, base - timedelta(days=3), status="resolved"),
        _drift(project, log_a, base - timedelta(days=2), created_by=user.id),
        Task(project_id=project.id, event_log_id=log_a.id, title="Chase Return ER", status="open",
             context={"source": "manual"}, created_at=base),
        Task(project_id=project.id, event_log_id=log_a.id, title="No context", status="open",
             created_at=base),
    ]
    db.add_all(a_tasks + b_tasks + keep)
    db.commit()
    newest_a = a_tasks[-1].id
    newest_b = b_tasks[1].id
    kept_ids = {t.id for t in keep}

    _run_upgrade(db)

    remaining = {t.id for t in db.execute(select(Task)).scalars()}
    assert remaining == kept_ids | {newest_a, newest_b}

    # Running it again changes nothing.
    _run_upgrade(db)
    assert {t.id for t in db.execute(select(Task)).scalars()} == remaining


def test_leaves_rule_made_tasks_alone(db):
    user, project, (log_a, _log_b) = _setup(db)
    from app.models.action_rule import ActionRule

    rule = ActionRule(project_id=project.id, name="r", condition={}, action={}, created_by=user.id)
    db.add(rule)
    db.flush()
    base = datetime(2026, 6, 1, tzinfo=timezone.utc)
    rows = [
        _drift(project, log_a, base + timedelta(days=i), source_rule_id=rule.id) for i in range(3)
    ]
    db.add_all(rows)
    db.commit()

    _run_upgrade(db)

    assert len(db.execute(select(Task)).scalars().all()) == 3
