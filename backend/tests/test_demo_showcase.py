"""The demo seeder fills every page and never duplicates on a second run."""

from __future__ import annotations

from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.models  # noqa: F401
from app.config import settings
from app.database import Base
from app.models import Alert, CaseTag, EventLog, Project
from app.models.action_rule import ActionRule, ActionRuleExecution
from app.models.custom_kpi import CustomKPI
from app.models.dashboard import Dashboard
from app.models.governance import Capability, GovernanceEntry, GovernanceTransition, LogVersion
from app.models.initiative import Initiative
from app.models.process_template import ProcessTemplate
from app.models.scheduled_report import ScheduledReport
from app.models.task import Task
from app.services import demo_seeder

EXAMPLES = Path(__file__).resolve().parents[2] / "docs" / "examples"
MODELS = (
    Project, EventLog, ActionRule, ActionRuleExecution, Alert, CustomKPI, Initiative, Task,
    CaseTag, Dashboard, GovernanceEntry, GovernanceTransition, Capability, LogVersion,
    ScheduledReport, ProcessTemplate,
)


@pytest_asyncio.fixture
async def session(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DEMO_MODE", True)
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(demo_seeder, "_EXAMPLES_DIR", EXAMPLES)
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with Session() as s:
        yield s
    await engine.dispose()


async def _counts(db: AsyncSession) -> dict[str, int]:
    return {m.__name__: (await db.execute(select(func.count()).select_from(m))).scalar_one() for m in MODELS}


@pytest.mark.skipif(not (EXAMPLES / "farm_payments.csv").exists(), reason="example logs not present")
async def test_seeding_twice_adds_nothing(session):
    await demo_seeder.seed_demo_data(session)
    first = await _counts(session)

    # Every page has content.
    assert first["Project"] == 5
    assert first["ActionRule"] == 6
    assert first["ActionRuleExecution"] >= 10
    assert first["Alert"] == 5
    assert first["CustomKPI"] == 7
    assert first["Initiative"] == 4
    assert 8 <= first["Task"] <= 16
    assert first["CaseTag"] >= 8
    assert first["Dashboard"] == 2
    assert first["GovernanceEntry"] == 4
    assert first["Capability"] == 10
    assert first["LogVersion"] == 2
    assert first["ScheduledReport"] == 1
    assert first["ProcessTemplate"] == 2
    # The OCEL flattened once per object type, as hidden logs.
    hidden = (await session.execute(select(func.count()).select_from(EventLog).where(EventLog.hidden.is_(True)))).scalar_one()
    assert hidden == 7

    await demo_seeder.seed_demo_data(session)
    assert await _counts(session) == first

    # The hourly job is the same top-up.
    await demo_seeder.reset_demo_data(session)
    assert await _counts(session) == first


@pytest.mark.skipif(not (EXAMPLES / "farm_payments.csv").exists(), reason="example logs not present")
async def test_seeded_content_is_consistent(session):
    await demo_seeder.seed_demo_data(session)

    statuses = {t.status for t in (await session.execute(select(Task))).scalars()}
    assert {"open", "in_progress", "snoozed", "resolved"} <= statuses

    for kpi in (await session.execute(select(CustomKPI))).scalars():
        history = kpi.filters["history"]
        assert 6 <= len(history) <= 12
        assert history[-1]["value"] == kpi.last_value
        assert [h["at"] for h in history] == sorted(h["at"] for h in history)

    for init in (await session.execute(select(Initiative))).scalars():
        history = init.scope["history"]
        assert 6 <= len(history) <= 12
        assert history[0]["value"] == init.baseline_value
        assert history[-1]["value"] == init.current_value

    # Rule-made tasks point back at their rule and the case.
    rule_tasks = (await session.execute(select(Task).where(Task.source_rule_id.is_not(None)))).scalars().all()
    assert rule_tasks and all(t.case_id and t.context.get("case") for t in rule_tasks)

    # The scheduled report never sends from the demo.
    report = (await session.execute(select(ScheduledReport))).scalar_one()
    assert report.is_active is False


async def test_retired_project_goes_with_everything_attached(session, tmp_path):
    """A demo database from before the sepsis log was dropped loses that
    project, its rows and its files; other people's projects stay."""
    from sqlalchemy import text

    from app.models import User
    from app.models.task import Task

    await session.execute(text("PRAGMA foreign_keys=ON"))
    demo = await demo_seeder.ensure_demo_user(session)
    other = User(email="someone@example.com", password_hash="x", full_name="Someone")
    session.add(other)
    await session.flush()
    old = Project(name=demo_seeder.RETIRED_PROJECTS[0], created_by=demo.id)
    theirs = Project(name=demo_seeder.RETIRED_PROJECTS[0], created_by=other.id)
    session.add_all([old, theirs])
    await session.flush()
    log = EventLog(project_id=old.id, name="old.csv", file_path="x", source_type="upload", log_type="standard", status="ready")
    session.add(log)
    await session.flush()
    rule = ActionRule(project_id=old.id, event_log_id=log.id, name="r", condition={}, action={}, created_by=demo.id)
    session.add_all([
        rule, CaseTag(event_log_id=log.id, case_id="1", tag="t", created_by=demo.id),
        LogVersion(event_log_id=log.id, name="v", filter_payload={}, created_by=demo.id),
        GovernanceEntry(project_id=old.id, event_log_id=log.id, name="g", created_by=demo.id),
        ProcessTemplate(name=demo_seeder.RETIRED_TEMPLATES[0], category="healthcare"),
    ])
    await session.flush()
    session.add_all([
        ActionRuleExecution(rule_id=rule.id, case_id="1"),
        Task(project_id=old.id, event_log_id=log.id, source_rule_id=rule.id, title="t"),
    ])
    await session.commit()
    files = tmp_path / str(old.id)
    files.mkdir()

    await demo_seeder._retire_demo_projects(session, demo)

    counts = await _counts(session)
    assert counts.pop("Project") == 1
    assert not any(counts.values()), counts
    assert not files.exists()
    assert (await session.execute(select(Project.created_by))).scalar_one() == other.id


async def test_showcase_is_off_outside_demo_mode(session, monkeypatch):
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    await demo_seeder.seed_demo_data(session)
    counts = await _counts(session)
    assert counts["Task"] == counts["Alert"] == counts["ActionRule"] == 0


def test_initiative_that_got_worse_saves_nothing():
    from app.api.initiatives import _savings

    lower = Initiative(baseline_value=20.0, target_value=10.0, current_value=24.0, value_per_unit_improvement=100.0)
    assert _savings(lower) == 0
    lower.current_value = 15.0
    assert _savings(lower) == 500
    higher = Initiative(baseline_value=0.6, target_value=0.9, current_value=0.8, value_per_unit_improvement=1000.0)
    assert round(_savings(higher), 6) == 200
