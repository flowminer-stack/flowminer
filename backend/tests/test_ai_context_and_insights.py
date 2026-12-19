"""Numbers the AI assistant and the insight cards show (M-009, U-004, A-021, A-022)."""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timedelta, timezone

import pandas as pd

from app.services.ingestion import ACTIVITY_COL, CASE_COL, TIMESTAMP_COL
from tests.dashboard_helpers import CASES, make_log


async def test_ai_context_matches_the_variants_and_uses_readable_durations(db_session, make_user, tmp_path):
    from app.api.ai import _build_log_context
    from app.models import Project

    owner, _ = await make_user()
    project_id = uuid.uuid4()
    db_session.add(Project(id=project_id, name="AI context", created_by=owner.id))
    await db_session.commit()
    log_id = await make_log(db_session, str(project_id), tmp_path)

    context = await _build_log_context(uuid.UUID(log_id), db_session, owner)
    # Cases 1 and 5 of CASES follow A -> B -> C, the top variant.
    assert "A → B → C (2 cases), 40.0% of all cases" in context
    assert "Average case duration: " in context and "Median case duration: " in context
    # No raw second counts such as "avg 7063079s".
    assert not re.search(r"\b\d{4,}s\b", context), context


def _frame(cases: dict[str, list[tuple[str, str]]]) -> pd.DataFrame:
    return pd.DataFrame([
        {CASE_COL: c, ACTIVITY_COL: a, TIMESTAMP_COL: pd.Timestamp(f"2024-{day}", tz="UTC")}
        for c, events in cases.items() for a, day in events
    ])


def test_chat_variant_chart_counts_cases():
    import uuid

    from app.services.ai.chat_tools import ToolContext, _variants

    chart = _variants(ToolContext(log_id=uuid.uuid4(), df=_frame(CASES)), {"top_n": 5})
    counts = [row["cases"] for row in chart["render"]["data"]]
    assert sum(counts) == len(CASES)
    assert counts[0] == 2


def _handoff_log() -> pd.DataFrame:
    """Nine cases go A -> C in an hour; one goes A -> X -> C and waits ten
    days between X and C, about 95% of that case's duration."""
    t0 = datetime(2024, 1, 1, tzinfo=timezone.utc)
    rows = []
    for i in range(9):
        start = t0 + timedelta(days=i)
        rows += [(f"c{i}", "A", start), (f"c{i}", "C", start + timedelta(hours=1))]
    start = t0 + timedelta(days=20)
    rows += [("slow", "A", start), ("slow", "X", start + timedelta(hours=12)),
             ("slow", "C", start + timedelta(days=10, hours=12))]
    return pd.DataFrame(
        [{CASE_COL: c, ACTIVITY_COL: a, TIMESTAMP_COL: pd.Timestamp(t)} for c, a, t in rows]
    )


def test_handoff_share_is_measured_on_the_cases_that_have_the_handoff():
    from app.services.mining_engine import mining_engine

    insights = mining_engine.generate_insights(_handoff_log())["insights"]
    waits = [i for i in insights if i["category"] == "waiting_time"]
    assert waits, insights
    desc = waits[0]["description"]
    share = int(re.search(r"(\d+)% of total case duration", desc).group(1))
    assert 90 <= share <= 100, desc
    assert "in the 1 case of 10 that go through it" in desc


def test_bottleneck_insight_compares_durations_not_percentages():
    from app.services.mining_engine import mining_engine

    insights = mining_engine.generate_insights(_frame(CASES))["insights"]
    for ins in insights:
        assert "% longer than the median" not in ins["description"]
