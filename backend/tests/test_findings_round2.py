"""Second round of honest findings (UX evaluation 2, 2026-12-19).

* Time between visits stays off the bottlenecks ranking and the what-if.
* The Ask AI cards share the findings' cache version.
* Steps repeated by design (regular lab tests) are not rework.
* The default SLA target leaves out time between visits.
* Variant findings say plain, true things.
* One set of finding counts for the project page and the log page.
* Old drift tasks are rewritten or closed; deviation types have labels.
* Ask AI answers carry no em dashes.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.models  # noqa: F401  (populate Base.metadata)
from app.database import Base
from app.models.task import Task
from app.services import blueprint as bp
from app.services.bottleneck import BottleneckService
from app.services.dashboard_metrics import compute_log_summary
from app.services.evidence_rules import (
    ROUTINE_REPEAT_LABEL,
    classify_routine,
    detect_routine_repeats,
)
from app.services.ingestion import ACTIVITY_COL, CASE_COL, TIMESTAMP_COL
from app.services.mining_engine import MiningEngine

T0 = datetime(2024, 1, 1, tzinfo=timezone.utc)
EXAMPLES = Path(__file__).resolve().parents[2] / "docs" / "examples"


def _frame(rows) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=[CASE_COL, ACTIVITY_COL, TIMESTAMP_COL])
    df[TIMESTAMP_COL] = pd.to_datetime(df[TIMESTAMP_COL], utc=True)
    return df


def _clinic(n: int = 100, returns: int = 30) -> pd.DataFrame:
    """Register, Triage, Treat, Release a few hours apart. Thirty cases come
    back 60 days after Release ("Return ER") and are released again."""
    rows = []
    for i in range(n):
        t = T0 + timedelta(days=i)
        steps = [
            ("Register", t),
            ("Triage", t + timedelta(minutes=30)),
            ("Treat", t + timedelta(hours=2)),
            ("Release", t + timedelta(hours=6 + (i % 5))),
        ]
        if i < returns:
            back = t + timedelta(days=60)
            steps += [("Return ER", back), ("Release", back + timedelta(hours=3))]
        rows += [(f"c{i}", a, ts) for a, ts in steps]
    return _frame(rows)


def _monitoring(n: int = 80) -> pd.DataFrame:
    """A ward log: every case has CRP measured three times, spread over the
    stay, with treatment steps in between. Nothing is reworked."""
    rows = []
    for i in range(n):
        t = T0 + timedelta(days=i)
        steps = [
            ("Admit", t),
            ("CRP", t + timedelta(hours=1)),
            ("Antibiotics", t + timedelta(hours=2)),
            ("CRP", t + timedelta(hours=12)),
            ("Check vitals", t + timedelta(hours=13)),
            ("CRP", t + timedelta(hours=24)),
            ("Discharge", t + timedelta(hours=30)),
        ]
        rows += [(f"m{i}", a, ts) for a, ts in steps]
    return _frame(rows)


def _rework(n: int = 80) -> pd.DataFrame:
    """A request log: a third of the cases are reinitiated and go through
    the check and the decision again. That is real rework."""
    rows = []
    for i in range(n):
        t = T0 + timedelta(days=i)
        steps = [("Register", t), ("Check ticket", t + timedelta(hours=2)), ("Decide", t + timedelta(hours=5))]
        if i % 3 == 0:
            steps += [
                ("Reinitiate request", t + timedelta(hours=8)),
                ("Check ticket", t + timedelta(hours=30)),
                ("Decide", t + timedelta(hours=34)),
            ]
        steps.append(("Pay", t + timedelta(hours=40)))
        rows += [(f"r{i}", a, ts) for a, ts in steps]
    return _frame(rows)


# ─── 1. Time between visits on the bottlenecks page ─────────────────────────


def test_what_if_on_a_return_visit_saves_nothing_by_default():
    from app.api.process_analytics import _whatif

    off = _whatif(_clinic(), "Return ER", 50)
    assert off["return_visit"] is True
    assert off["saving_per_case_seconds"] == 0
    assert off["total_saving_seconds"] == 0
    assert "not a saving" in off["note"]

    on = _whatif(_clinic(), "Return ER", 50, include_return_visits=True)
    assert on["total_saving_seconds"] > 0

    normal = _whatif(_clinic(), "Treat", 50)
    assert normal["return_visit"] is False
    assert normal["saving_per_case_seconds"] > 0


def test_bottleneck_ranking_never_starts_with_a_return_visit():
    res = BottleneckService().analyze_bottlenecks(_clinic())
    ranked = sorted(res["bottlenecks"], key=lambda b: -b["avg_duration"])
    assert ranked[0]["activity"] != "Return ER"
    assert [b["activity"] for b in res["return_visit_activities"]] == ["Return ER"]


# ─── 2. Ask AI cards follow the findings' cache version ────────────────────


def test_chat_suggestions_key_carries_the_findings_versions():
    from app.services import cache_versions as cv

    assert cv.INSIGHTS_CACHE_KEY in cv.CHAT_SUGGESTIONS_CACHE_KEY
    assert cv.BOTTLENECKS_CACHE_KEY in cv.CHAT_SUGGESTIONS_CACHE_KEY


async def test_chat_suggestions_read_and_write_the_versioned_keys(monkeypatch):
    from app.api import _mining_deps, ai
    from app.services.cache_versions import CHAT_SUGGESTIONS_CACHE_KEY, INSIGHTS_CACHE_KEY

    log_id = uuid.uuid4()
    insights = {"insights": [{
        "category": "bottleneck", "severity": "critical", "title": '"Release A" is your biggest bottleneck',
        "description": "Cases take 4 days.", "related_activities": ["Release A"],
    }], "summary": ""}
    reads: list[str] = []
    writes: dict[str, dict] = {}

    def fake_get(event_log_id, kind, params=None):
        reads.append(kind)
        return insights if kind == INSIGHTS_CACHE_KEY else None

    async def no_check(*a, **k):
        return None

    async def not_ocel(*a, **k):
        return False

    async def must_not_load(*a, **k):
        raise AssertionError("the insights cache should have been used")

    monkeypatch.setattr(_mining_deps, "_get_cached", fake_get)
    monkeypatch.setattr(_mining_deps, "_set_cached", lambda i, kind, result, params=None: writes.__setitem__(kind, result))
    monkeypatch.setattr(ai, "_assert_event_log_access", no_check)
    monkeypatch.setattr(ai, "_is_ocel_log", not_ocel)
    monkeypatch.setattr(ai, "_load_event_log_and_df", must_not_load)

    res = await ai.ai_chat_suggestions(log_id, db=None, current_user=None)
    assert reads[0] == CHAT_SUGGESTIONS_CACHE_KEY
    assert INSIGHTS_CACHE_KEY in reads
    assert set(writes) == {CHAT_SUGGESTIONS_CACHE_KEY}
    assert res.top_findings[0].title == '"Release A" is your biggest bottleneck'


# ─── 3. Routine repeats are not rework ──────────────────────────────────────


def test_routine_rule_table():
    stats = {
        "CRP": {"case_share": 0.96, "median_count": 2, "spread_share": 0.86},
        "Back-to-back": {"case_share": 0.9, "median_count": 3, "spread_share": 0.1},
        "Rare": {"case_share": 0.3, "median_count": 3, "spread_share": 1.0},
        "Once": {"case_share": 1.0, "median_count": 1, "spread_share": 1.0},
    }
    assert classify_routine(stats) == {"CRP"}


def test_regular_measurement_is_a_routine_repeat():
    routine = detect_routine_repeats(_monitoring())
    assert routine.activities == {"CRP"}
    assert "3 times per case" in routine.reason("CRP")


def test_real_rework_loop_stays_rework():
    assert not detect_routine_repeats(_rework())
    res = MiningEngine().get_rework(_rework())
    assert res["routine_repeats"] == []
    # 27 of 80 cases go round the loop.
    assert res["cases_with_rework"] == 27
    assert {a["activity"] for a in res["activities"] if a["cases_with_rework"]} >= {"Check ticket", "Decide"}


def test_rework_rate_leaves_routine_repeats_out_with_a_toggle():
    df = _monitoring()
    off = MiningEngine().get_rework(df)
    assert off["overall_rework_rate"] == 0
    assert off["overall_rework_rate_with_routine"] == 100
    assert [r["activity"] for r in off["routine_repeats"]] == ["CRP"]
    assert off["routine_repeats"][0]["label"] == ROUTINE_REPEAT_LABEL
    assert all(a["activity"] != "CRP" for a in off["activities"])

    on = MiningEngine().get_rework(df, include_routine_repeats=True)
    assert on["overall_rework_rate"] == 100
    assert any(a["activity"] == "CRP" and a["routine_repeat"] for a in on["activities"])


def test_findings_do_not_call_routine_repeats_rework():
    out = MiningEngine().generate_insights(_monitoring())
    rework = [i for i in out["insights"] if i["category"] == "rework"]
    assert not any("involve rework" in i["title"] for i in rework)
    [note] = [i for i in out["insights"] if i["category"] == "routine_repeat"]
    assert note["severity"] == "info"
    assert "CRP" in note["title"]
    assert "not counted as rework" in note["description"]


def test_findings_still_report_real_rework():
    out = MiningEngine().generate_insights(_rework())
    assert any(i["category"] == "rework" and "involve rework" in i["title"] for i in out["insights"])


def test_blueprint_lists_routine_repeats_apart():
    base = bp.measure(_monitoring())
    assert base["rework_rate_pct"] == 0
    assert base["rework_rate_pct_with_routine"] == 100
    off = bp.price(base, event_log_id="x")
    assert all(i["kind"] != "rework" for i in off["items"])
    [r] = off["routine_repeats"]
    assert r["activity"] == "CRP" and r["label"] == ROUTINE_REPEAT_LABEL and r["included"] is False
    assert off["baseline"]["rework_rate_pct"] == 0

    on = bp.price(base, event_log_id="x", include_routine_repeats=True)
    [item] = [i for i in on["items"] if i["kind"] == "rework"]
    assert item["routine_repeat"] is True
    assert "repeated by design" in item["title"]
    assert not item["title"].startswith("Stop")


def test_blueprint_keeps_ranking_real_rework():
    off = bp.price(bp.measure(_rework()), event_log_id="x")
    assert off["routine_repeats"] == []
    assert any(i["kind"] == "rework" and i["title"].startswith("Stop") for i in off["items"])


def test_overview_rework_rate_leaves_routine_repeats_out():
    assert compute_log_summary(_monitoring())["rework_rate"] == 0
    assert compute_log_summary(_rework())["rework_rate"] == pytest.approx(27 / 80)


@pytest.mark.skipif(not (EXAMPLES / "running-example.csv").exists(), reason="example logs not present")
def test_running_example_reinitiate_is_still_rework():
    raw = pd.read_csv(EXAMPLES / "running-example.csv")
    df = raw[[CASE_COL, ACTIVITY_COL, TIMESTAMP_COL]].copy()
    df[TIMESTAMP_COL] = pd.to_datetime(df[TIMESTAMP_COL], utc=True)
    res = MiningEngine().get_rework(df)
    assert res["routine_repeats"] == []
    assert res["cases_with_rework"] == 2  # the two reinitiated requests


@pytest.mark.skipif(not (EXAMPLES / "farm_payments.csv").exists(), reason="example logs not present")
def test_farm_payment_starts_are_routine_and_the_rate_drops():
    from app.services.mining_engine import mining_engine

    df = mining_engine.load_event_log(
        file_path=str(EXAMPLES / "farm_payments.csv"), case_id_col="case_id",
        activity_col="activity", timestamp_col="timestamp",
    )
    res = mining_engine.get_rework(df)
    assert [r["activity"] for r in res["routine_repeats"]] == ["Begin payment"]
    assert res["overall_rework_rate_with_routine"] == 97.33
    assert res["overall_rework_rate"] == 88.13


# ─── 4. The default SLA target leaves out time between visits ──────────────


def test_default_target_skips_time_between_visits():
    s = compute_log_summary(_clinic())
    # Without the 60 days at home every case takes under a day, so the
    # 80th percentile target is hours, not two months.
    assert s["sla_days"] < 1
    assert s["sla_label"].endswith("(set from this log's typical duration without time between visits)")
    # The breach check uses the same durations: the returning cases are not
    # all over the target.
    assert s["sla_breach_rate"] < 0.3


def test_label_is_unchanged_without_return_visits():
    s = compute_log_summary(_rework())
    assert s["sla_label"].endswith("(set from this log's typical duration)")


def test_custom_target_says_time_between_visits_is_not_counted():
    s = compute_log_summary(_clinic(), sla_days=2, sla_source="custom")
    assert s["sla_label"] == "Target: 2 days (set by you for this log, not counting time between visits)"


# ─── 5. Variant findings ────────────────────────────────────────────────────


def _unique_paths(n: int = 60) -> pd.DataFrame:
    """Every case takes its own path. One case is a 6-minute two-step path,
    one takes about a year."""
    rows = []
    for i in range(n):
        t = T0 + timedelta(days=i)
        if i == 0:
            rows += [(f"u{i}", "Start", t), (f"u{i}", "End", t + timedelta(minutes=6))]
            continue
        acts = ["Start"] + [f"Step {j}" for j in range(i % 7 + 1)] + [f"Extra {i}", "End"]
        step = timedelta(days=40) if i == 1 else timedelta(days=1)
        rows += [(f"u{i}", a, t + k * step) for k, a in enumerate(acts)]
    return _frame(rows)


def test_unique_paths_are_said_plainly():
    out = MiningEngine().generate_insights(_unique_paths())
    text = " ".join(i["title"] + " " + i["description"] for i in out["insights"])
    assert "Almost every case takes its own path, 60 variants for 60 cases" in text
    assert "are required to capture" not in text
    assert "needed to cover 80%" not in text


def test_duration_spread_compares_with_the_median_variant():
    out = MiningEngine().generate_insights(_unique_paths())
    [spread] = [i for i in out["insights"] if i["title"] == "Large duration spread between variants"]
    assert "median variant" in spread["description"]
    assert "x difference" not in spread["description"]
    assert "6.0m" not in spread["description"]
    assert spread["metric_value"] <= 100


def test_coverage_finding_counts_cases_correctly():
    # 10 variants: one with 30 cases, nine with 2 or 3. The top 4 cover 80%.
    rows = []
    sizes = [30, 3, 3, 3, 2, 2, 2, 2, 2, 2]
    c = 0
    for v, size in enumerate(sizes):
        for _ in range(size):
            t = T0 + timedelta(days=c)
            acts = ["A"] + [f"B{v}"] + ["C"]
            rows += [(f"k{c}", a, t + timedelta(hours=k)) for k, a in enumerate(acts)]
            c += 1
    out = MiningEngine().generate_insights(_frame(rows))
    assert not any("No dominant path" in i["title"] for i in out["insights"])


# ─── 6. One set of counts ───────────────────────────────────────────────────


def test_insights_carry_counts_matching_the_bottleneck_badge():
    df = _clinic()
    out = MiningEngine().generate_insights(df)
    counts = out["counts"]
    assert counts["findings"] == len(out["insights"])
    assert counts["needs_attention"] == sum(1 for i in out["insights"] if i["severity"] != "info")
    flagged = [
        b for b in BottleneckService().analyze_bottlenecks(df)["bottlenecks"]
        if b["is_bottleneck"] and not b["too_few_events"]
    ]
    assert counts["performance"] == len(flagged)


def test_insights_response_keeps_counts():
    from app.schemas.discovery import InsightsResponse

    out = MiningEngine().generate_insights(_clinic())
    assert InsightsResponse(**out).model_dump()["counts"]["findings"] == len(out["insights"])


# ─── 7. Old drift tasks and deviation labels ────────────────────────────────


@pytest_asyncio.fixture
async def session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    Session = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with Session() as s:
        yield s
    await engine.dispose()


OLD_TEXT = "Drift detected: max JSD 0.513 around 2011-01-06T08:02:00+00:00."


def _logs(tmp_path, monkeypatch, decision_result):
    from app.services import demo_showcase
    from app.services.mining_engine import mining_engine

    csv = tmp_path / "log.csv"
    csv.write_text("x\n")
    log = SimpleNamespace(id=uuid.uuid4(), project_id=uuid.uuid4(), name="log.csv", file_path=str(csv),
                          case_id_column="c", activity_column="a", timestamp_column="t",
                          resource_column=None, cost_column=None)
    monkeypatch.setattr(mining_engine, "load_event_log", lambda **kw: pd.DataFrame())
    monkeypatch.setattr(mining_engine, "detect_drifts", lambda df: decision_result)
    return log, demo_showcase._Logs({"P": SimpleNamespace(id=log.project_id, name="P")}, {"P": log})


def _add(session, log, **kw):
    t = Task(project_id=log.project_id, event_log_id=log.id, title="Conformance drift detected on log.csv",
             description=kw.pop("description", OLD_TEXT), priority=kw.pop("priority", "high"),
             status=kw.pop("status", "open"), **kw)
    session.add(t)
    return t


async def test_boot_closes_old_drift_tasks_and_leaves_people_alone(session, tmp_path, monkeypatch):
    from app.services import demo_showcase

    # The log no longer passes the drift rule.
    log, logs = _logs(tmp_path, monkeypatch, {"windows": [], "jsd_series": [], "drifts": []})
    old = _add(session, log, context={"source": "conformance_drift"})
    working = _add(session, log, status="in_progress", context={"source": "conformance_drift"})
    by_user = _add(session, log, created_by=uuid.uuid4(), context={"source": "conformance_drift"})
    manual = _add(session, log, context={"seed_key": "x"})
    await session.commit()

    await demo_showcase._refresh_drift_tasks(session, SimpleNamespace(id=uuid.uuid4()), logs)
    await session.commit()
    got = {t.id: t for t in (await session.execute(select(Task))).scalars()}
    assert got[old.id].status == "closed"
    assert got[working.id].status == "in_progress"
    assert got[by_user.id].status == "open" and got[by_user.id].description == OLD_TEXT
    assert got[manual.id].status == "open" and got[manual.id].description == OLD_TEXT

    # Idempotent: a second boot changes nothing.
    await demo_showcase._refresh_drift_tasks(session, SimpleNamespace(id=uuid.uuid4()), logs)
    await session.commit()
    again = {t.id: (t.status, t.description) for t in (await session.execute(select(Task))).scalars()}
    assert again == {k: (v.status, v.description) for k, v in got.items()}


async def test_boot_rewrites_a_drift_task_that_still_passes(session, tmp_path, monkeypatch):
    from app.services import demo_showcase

    passing = {
        "windows": [{"case_count": 50}] * 5,
        "jsd_series": [0.04, 0.05, 0.513, 0.06],
        "drifts": [{"window_index": 3, "jsd": 0.513, "timestamp": "2011-01-06T08:02:00+00:00"}],
    }
    log, logs = _logs(tmp_path, monkeypatch, passing)
    old = _add(session, log, context={"source": "conformance_drift"})
    await session.commit()

    await demo_showcase._refresh_drift_tasks(session, SimpleNamespace(id=uuid.uuid4()), logs)
    await session.commit()
    t = (await session.execute(select(Task).where(Task.id == old.id))).scalar_one()
    assert t.status == "open"
    assert "JSD" not in t.description
    assert "2011-01-06T" not in t.description
    assert "6 January 2011" in t.description
    assert t.priority == "high"  # 0.513 is a large change


def test_deviation_types_have_plain_labels():
    from app.schemas.conformance import ConformanceResponse, Deviation

    labels = {
        "unexpected_activity": "Step not in the model",
        "missing_activity": "Step skipped",
        "wrong_order": "Steps out of order",
        "some_new_type": "Some new type",
    }
    for key, label in labels.items():
        assert Deviation(case_id="1", deviation_type=key).model_dump()["deviation_label"] == label
    resp = ConformanceResponse(
        fitness=0.9, conformant_cases=1, total_cases=2,
        deviations=[{"case_id": "1", "deviation_type": "missing_activity"}],
    )
    assert resp.model_dump()["deviations"][0]["deviation_label"] == "Step skipped"


# ─── 8. No em dashes in Ask AI answers ──────────────────────────────────────


def test_em_dashes_become_commas_or_periods():
    from app.services.ai.plain_text import strip_em_dashes

    assert strip_em_dashes("The wait is long \u2014 the top-ranked item is X.") == (
        "The wait is long, the top-ranked item is X."
    )
    assert strip_em_dashes("far above\u2014The rest") == "far above. The rest"
    assert strip_em_dashes("Takes 3\u20135 days") == "Takes 3\u20135 days"
    assert strip_em_dashes("Use `a \u2014 b` here \u2014 then go") == "Use `a \u2014 b` here, then go"
    assert strip_em_dashes("```\nx \u2014 y\n```\nok \u2014 fine") == "```\nx \u2014 y\n```\nok, fine"


def test_streamed_answer_has_no_em_dashes_and_keeps_follow_ups():
    from app.api.ai import _FollowUpSplitter

    s = _FollowUpSplitter()
    chunks = ["**Release A** is the top-ranked item ", "\u2014", " far above the rest.\n", "- 4 days `x\u2014y`\n",
              "Follow-ups:\n- Why is it slow \u2014 really?\n- What next?\n"]
    out = "".join(s.feed(c) for c in chunks)
    rest, follow_ups = s.finish()
    out += rest
    assert "\u2014" not in out.replace("`x\u2014y`", "")
    assert "top-ranked item, far above the rest." in out
    assert "`x\u2014y`" in out
    assert follow_ups == ["Why is it slow, really?", "What next?"]


def test_prompts_forbid_em_dashes():
    from app.api import ai

    for prompt in (ai._SYSTEM_PROMPT, ai._STREAM_SYSTEM_PROMPT, ai._CHAT_SYSTEM_PROMPT, ai._WORKSPACE_SYSTEM_PROMPT):
        assert "Never use em dashes" in prompt
