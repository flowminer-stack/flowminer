"""Third UX evaluation (2026-12-21).

* Long waits into the step that ends the case are time until the case
  ends, not a wait to cut (rule 5 in evidence_rules).
* A drift task needs two comparable windows and skips a last, unfinished
  period.
* One health score per log, with its parts, on every page.
* The Rework page's "expected repeat" mark is the step role "routine".
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from app.services import blueprint as bp
from app.services.bottleneck import BottleneckService
from app.services.dashboard_metrics import HEALTH_WEIGHTS, compute_log_summary, health_from_parts
from app.services.drift import DriftDetector, drift_task_decision, plain_drift_text
from app.services.evidence_rules import (
    ENDING_LABEL_CLINICAL,
    ENDING_LABEL_GENERIC,
    STEP_ROLES_ATTR,
    classify_endings,
    detect_case_endings,
    resolve_step_roles,
)
from app.services.ingestion import ACTIVITY_COL, CASE_COL, TIMESTAMP_COL
from tests.conftest import auth_header
from tests.dashboard_helpers import make_project

T0 = datetime(2024, 1, 1, tzinfo=timezone.utc)


def _frame(rows, roles: dict | None = None) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=[CASE_COL, ACTIVITY_COL, TIMESTAMP_COL])
    df[TIMESTAMP_COL] = pd.to_datetime(df[TIMESTAMP_COL], utc=True)
    if roles:
        df.attrs[STEP_ROLES_ATTR] = roles
    return df


def _stay(n: int = 80, names=("ER Triage", "CRP", "IV Antibiotics", "Release A")) -> pd.DataFrame:
    """Triage, a lab test and treatment minutes apart, then the release
    days later: the hospital stay. A slow treatment step for a third of the
    cases is the real wait."""
    triage, lab, treat, release = names
    rows = []
    for i in range(n):
        t = T0 + timedelta(days=i)
        rows += [
            (f"c{i}", triage, t),
            (f"c{i}", lab, t + timedelta(minutes=10)),
            (f"c{i}", treat, t + timedelta(minutes=20 + (300 if i % 3 == 0 else 0))),
            (f"c{i}", release, t + timedelta(days=4 + i % 3, minutes=30)),
        ]
    return _frame(rows)


def _orders(n: int = 80) -> pd.DataFrame:
    """Every gap is a day or two, including the one into the closing step."""
    rows = []
    for i in range(n):
        t = T0 + timedelta(days=i)
        rows += [
            (f"o{i}", "Order placed", t),
            (f"o{i}", "Shipped", t + timedelta(days=1)),
            (f"o{i}", "Received", t + timedelta(days=3)),
        ]
    return _frame(rows)


# ─── Rule 5: time until the case ends ───────────────────────────────────────


def test_ending_rule_table():
    end_share = {"Release": 0.9, "Treat": 0.0}
    end_count = {"Release": 50}
    edges = {("Lab", "Release"): 100_000.0, ("Lab", "Treat"): 100_000.0, ("Triage", "Release"): 600.0}
    got = classify_endings(edges, end_share, end_count, 600.0)
    assert set(got) == {("Lab", "Release")}
    assert "ends 90%" in got[("Lab", "Release")]
    # A return visit is never also an ending.
    assert classify_endings(edges, end_share, end_count, 600.0, {("Lab", "Release")}) == {}


def test_waits_into_the_release_are_time_until_discharge():
    endings = detect_case_endings(_stay())
    assert endings.activities == {"Release A"}
    assert endings.label == ENDING_LABEL_CLINICAL
    assert all(t == "Release A" for _s, t in endings.edges)


def test_label_is_generic_outside_a_clinic():
    df = _stay(names=("Open ticket", "Check", "Fix", "Close ticket"))
    assert detect_case_endings(df).label == ENDING_LABEL_GENERIC


def test_ordinary_closing_step_keeps_its_wait():
    assert not detect_case_endings(_orders())


def test_person_roles_override_the_rule():
    df = _stay()
    assert not detect_case_endings(df, {"Release A": "work"})
    marked = detect_case_endings(_orders(), {"Received": "end"})
    assert marked.activities == {"Received"}
    rows = {r["activity"]: r for r in resolve_step_roles(_frame(_orders().values.tolist(), {"Received": "end"}))}
    assert rows["Received"]["role"] == "end" and rows["Received"]["source"] == "person"
    assert "ends the case" in rows["Received"]["reason"]


def test_bottlenecks_list_endings_apart_with_a_toggle():
    df = _stay()
    res = BottleneckService().analyze_bottlenecks(df)
    assert "Release A" not in [b["activity"] for b in res["bottlenecks"]]
    assert [b["activity"] for b in res["ending_activities"]] == ["Release A"]
    assert res["ending_label"] == ENDING_LABEL_CLINICAL and res["ending_note"]
    on = BottleneckService().analyze_bottlenecks(df, include_endings=True)
    row = next(b for b in on["bottlenecks"] if b["activity"] == "Release A")
    assert row["step_role"] == "end" and not row["is_bottleneck"]


def _blueprint(df, **kw):
    base = bp.measure(df, [], "none")
    return bp.price(base, event_log_id="x", **kw)


def test_blueprint_leaves_endings_out_of_the_headline():
    df = _stay()
    off = _blueprint(df)
    assert not any(i["activity"] == "Release A" for i in off["items"])
    assert {e["activity"] for e in off["case_endings"]} == {"Release A"}
    assert off["case_ending_label"] == ENDING_LABEL_CLINICAL
    assert any("ends most cases" in n for n in off["notes"])

    on = _blueprint(df, include_case_endings=True)
    ending_items = [i for i in on["items"] if i["case_ending"]]
    assert ending_items and ending_items[0]["title"].startswith(ENDING_LABEL_CLINICAL)
    assert on["summary"]["total_hours_per_year"] > off["summary"]["total_hours_per_year"]


def test_blueprint_still_ranks_an_order_logs_last_wait():
    res = _blueprint(_orders())
    assert res["case_endings"] == []
    assert any(i["activity"] == "Received" for i in res["items"])


# ─── Drift: comparable windows only ─────────────────────────────────────────


def _drift(counts, jsd_series, at, partial=False):
    windows = [{"case_count": n} for n in counts]
    if partial:
        windows[-1]["partial"] = True
    return {
        "windows": windows,
        "jsd_series": jsd_series,
        "drifts": [{"window_index": at, "jsd": jsd_series[at - 1], "timestamp": "2019-01-01T00:00:00+00:00"}],
    }


def test_tail_window_far_smaller_than_the_one_before_is_ignored():
    # The demo's BPIC task: 56,599 cases against 202.
    counts = [60_000, 67_000, 59_000, 56_599, 202]
    assert drift_task_decision(_drift(counts, [0.1, 0.12, 0.11, 0.85], 4)) is None


def test_small_window_before_a_large_one_is_ignored():
    counts = [143, 67_000, 59_000, 56_599, 60_000]
    assert drift_task_decision(_drift(counts, [0.61, 0.12, 0.11, 0.1], 1)) is None


def test_windows_under_the_case_minimum_are_ignored():
    # The demo's TPC-H task: about 50 cases a quarter.
    counts = [58, 61, 53, 48, 52, 60]
    assert drift_task_decision(_drift(counts, [0.1, 0.05, 0.08, 0.24, 0.07], 4)) is None


def test_trailing_partial_period_is_skipped():
    counts = [400, 420, 410, 430, 390]
    assert drift_task_decision(_drift(counts, [0.05, 0.06, 0.05, 0.5], 4)) is not None
    assert drift_task_decision(_drift(counts, [0.05, 0.06, 0.05, 0.5], 4, partial=True)) is None


def test_detector_marks_a_last_quarter_with_one_month_as_partial():
    rows = []
    for q, months in enumerate([(1, 2, 3), (4, 5, 6), (7,)]):
        for m in months:
            for d in range(1, 4):
                case = f"q{q}m{m}d{d}"
                ts = pd.Timestamp(year=2024, month=m, day=d, tz="UTC")
                rows += [(case, "A", ts), (case, "B", ts + pd.Timedelta(hours=1))]
    result = DriftDetector().detect_drifts(_frame(rows), window="quarter")
    assert result["windows"][-1].get("partial") is True
    assert not result["windows"][0].get("partial")


def test_old_drift_text_reads_plainly():
    text = plain_drift_text("Drift detected: max JSD 0.513 around 2011-01-06T08:02:00+00:00.")
    assert "JSD" not in text and "2011-01-06T" not in text
    assert "6 January 2011" in text and "0.51" in text
    assert plain_drift_text("Check the invoices") == "Check the invoices"


# ─── One health score ───────────────────────────────────────────────────────


def test_health_score_is_the_sum_of_its_parts():
    s = compute_log_summary(_stay())
    parts = s["health_parts"]
    assert [p["key"] for p in parts] == [k for k, _l, _w in HEALTH_WEIGHTS]
    assert sum(p["weight"] for p in parts) == pytest.approx(1.0)
    assert s["health_score"] == pytest.approx(round(health_from_parts(parts), 1))
    trend = next(p for p in parts if p["key"] == "trend")
    # The 2024 log ended long ago, so the trend is not scored.
    assert trend["scored"] is False and trend["value"] == 0.5
    assert trend["note"].startswith("Not scored, counted as neutral (50%).")


async def _ward_log(db_session, project_id: str, tmp_path, rows) -> str:
    from app.models import EventLog
    from app.models.event_log import EventLogStatus

    path = tmp_path / f"log-{uuid.uuid4().hex}.csv"
    frame = pd.DataFrame(rows, columns=["case", "activity", "timestamp"])
    frame["timestamp"] = frame["timestamp"].map(lambda t: t.isoformat())
    frame.to_csv(path, index=False)
    log_id = uuid.uuid4()
    db_session.add(EventLog(
        id=log_id, project_id=uuid.UUID(project_id), name="ward.csv", file_path=str(path),
        source_type="upload", case_id_column="case", activity_column="activity", timestamp_column="timestamp",
        total_cases=frame["case"].nunique(), status=EventLogStatus.ready,
    ))
    await db_session.commit()
    return str(log_id)


def _rework_rows(n: int = 60):
    """Admit, a lab test, a recheck of the lab half the time, discharge."""
    rows = []
    for i in range(n):
        t = T0 + timedelta(days=i)
        steps = [("Admit", t), ("Lab", t + timedelta(hours=1)), ("Treat", t + timedelta(hours=2))]
        if i % 2 == 0:
            steps.append(("Lab", t + timedelta(hours=3)))
        steps.append(("Discharge", t + timedelta(hours=4)))
        rows += [(f"c{i}", a, ts) for a, ts in steps]
    return rows


@pytest.mark.asyncio
async def test_log_health_matches_the_overview(client, db_session, make_user, tmp_path):
    _user, token = await make_user()
    h = auth_header(token)
    log_id = await _ward_log(db_session, await make_project(client, token, "Health"), tmp_path, _rework_rows())

    one = (await client.get(f"/api/v1/overview/metrics/logs/{log_id}", headers=h)).json()
    overview = (await client.get("/api/v1/overview/metrics", headers=h)).json()
    entry = next(e for e in overview["logs"] if e["event_log_id"] == log_id)
    assert one["health_score"] == entry["health_score"]
    assert one["health_band"] == entry["health_band"]
    assert one["health_parts"] == entry["health_parts"]
    assert one["health_formula"] == overview["health_formula"]
    assert one["health_score"] == pytest.approx(round(health_from_parts(one["health_parts"]), 1))

    # The Overview switch does not reach the one-log answer.
    await client.get("/api/v1/overview/metrics", params={"sla_days": 7}, headers=h)
    again = (await client.get(f"/api/v1/overview/metrics/logs/{log_id}", headers=h)).json()
    assert again["sla_source"] == "derived"


# ─── The Rework page's mark is the step role ────────────────────────────────


@pytest.mark.asyncio
async def test_marking_a_repeat_expected_writes_the_step_role(client, db_session, make_user, tmp_path):
    _user, token = await make_user()
    h = auth_header(token)
    log_id = await _ward_log(db_session, await make_project(client, token, "Rework"), tmp_path, _rework_rows())

    before = (await client.get(f"/api/v1/mining/rework/{log_id}", headers=h)).json()
    assert before["overall_rework_rate"] == pytest.approx(50.0)

    # What the Rework page sends for "Expected".
    r = await client.patch(
        f"/api/v1/event-logs/{log_id}/settings", json={"activity_roles": {"Lab": "routine"}}, headers=h,
    )
    assert r.status_code == 200, r.text
    row = next(x for x in r.json()["step_roles"] if x["activity"] == "Lab")
    assert row["role"] == "routine" and row["source"] == "person"
    assert row["set_by"] == "Test User"
    assert row["reason"] and "by a person" in row["reason"]

    after = (await client.get(f"/api/v1/mining/rework/{log_id}", headers=h)).json()
    assert after["overall_rework_rate"] == 0.0

    # "Rework" again removes the person's role.
    r = await client.patch(
        f"/api/v1/event-logs/{log_id}/settings", json={"activity_roles": {"Lab": None}}, headers=h,
    )
    assert r.json()["activity_roles"] == {}
    again = (await client.get(f"/api/v1/mining/rework/{log_id}", headers=h)).json()
    assert again["overall_rework_rate"] == pytest.approx(50.0)


# ─── Ask AI follow-ups and small-sample savings ────────────────────────────


def test_follow_ups_need_the_columns_they_ask_about():
    from app.api.ai import _FollowUpSplitter, answerable, missing_columns

    df = _stay()
    assert missing_columns(df) == {"resource", "cost"}
    qs = ["Which resources handle the most Release A events?", "How long do cases wait before Release A?",
          "What does rework cost?"]
    assert answerable(qs, {"resource", "cost"}) == ["How long do cases wait before Release A?"]
    assert answerable(qs, set()) == qs

    splitter = _FollowUpSplitter()
    splitter.missing = {"resource"}
    splitter.feed("The wait is long.\n\nFollow-ups:\n- Which resources handle the most CRP events?\n"
                  "- Which variant is slowest?\n")
    _rest, items = splitter.finish()
    assert items == ["Which variant is slowest?"]


def test_savings_claim_needs_enough_cases():
    from app.services.mining.insights import generate_insights
    from app.services.mining_engine import MiningEngine

    paths = [["A", "B", "C"], ["A", "C", "B"], ["A", "D", "C"], ["A", "B", "E", "C"], ["A", "E", "C"]]
    rows = []
    for i in range(300):
        t = T0 + timedelta(hours=i)
        for k, a in enumerate(paths[i % 5]):
            rows.append((f"c{i}", a, t + timedelta(minutes=10 * k)))
    for i in range(2):  # a rare path, 30 days a step
        t = T0 + timedelta(hours=400 + i)
        for k, a in enumerate(["A", "X", "Y", "C"]):
            rows.append((f"r{i}", a, t + timedelta(days=30 * k)))
    res = generate_insights(MiningEngine(), _frame(rows))
    rare = [i for i in res["insights"] if i["title"].startswith("Rare variant")]
    assert rare, [i["title"] for i in res["insights"]]
    assert rare[0]["impact_estimate"].startswith("Too few cases (2 cases)")
