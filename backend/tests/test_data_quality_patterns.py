"""Data-quality checks for event-log imperfection patterns (R-002).

Suriadi et al. (Information Systems 64, 2017) name the recurring problems
in real event logs. The report now checks the ones a flat log shows
reliably: events of a case that share a timestamp (form-based capture),
dates without a time of day, one activity spelled several ways, and ids
inside activity names. A clean log must raise none of them.
"""

from __future__ import annotations

import pandas as pd
import pytest

from app.services.data_quality import compute_data_quality, imperfection_pattern_issues, load_report
from app.services.ingestion import ACTIVITY_COL, CASE_COL, TIMESTAMP_COL
from tests.conftest import auth_header
from tests.dashboard_helpers import make_log, make_project


def _log(rows: list[tuple[str, str, str]]) -> pd.DataFrame:
    """(case, activity, ISO timestamp) rows, as the loader leaves them."""
    df = pd.DataFrame(rows, columns=[CASE_COL, ACTIVITY_COL, TIMESTAMP_COL])
    df[TIMESTAMP_COL] = pd.to_datetime(df[TIMESTAMP_COL], utc=True, format="ISO8601")
    return df.sort_values([CASE_COL, TIMESTAMP_COL], kind="stable").reset_index(drop=True)


def _clean(cases: int = 30) -> list[tuple[str, str, str]]:
    rows = []
    for c in range(cases):
        day = 1 + c % 27
        rows += [
            (f"c{c}", "Receive order", f"2024-03-{day:02d}T09:{c % 60:02d}:11Z"),
            (f"c{c}", "Check stock", f"2024-03-{day:02d}T10:{c % 60:02d}:42Z"),
            (f"c{c}", "Ship order", f"2024-03-{day:02d}T15:{c % 60:02d}:05Z"),
        ]
    return rows


def _patterns(df: pd.DataFrame) -> dict[str, dict]:
    return {i.pattern: i.model_dump() for i in imperfection_pattern_issues(df)}


def test_a_clean_log_raises_no_pattern():
    assert _patterns(_log(_clean())) == {}
    out = compute_data_quality(_log(_clean()))
    assert out["issues"] == [] and out["overall_score"] == 100.0


def test_events_sharing_a_timestamp_are_form_based_capture():
    rows = _clean(10)
    # Case x: a form writes three lab results at once; case y: two events tie.
    rows += [
        ("x", "Register", "2024-03-01T08:00:00Z"),
        ("x", "Leucocytes", "2024-03-01T08:30:00Z"),
        ("x", "CRP", "2024-03-01T08:30:00Z"),
        ("x", "LacticAcid", "2024-03-01T08:30:00Z"),
        ("y", "Register", "2024-03-02T08:00:00Z"),
        ("y", "Triage", "2024-03-02T08:00:00Z"),
    ]
    issue = _patterns(_log(rows))["form-based event capture"]
    assert issue["affected_count"] == 5
    assert issue["category"] == "timestamps"
    assert "(2 cases)" in issue["message"]
    assert "3 of them come in groups of three or more" in issue["message"]
    # 5 of 36 events is over 5%, enough to change process maps.
    assert issue["severity"] == "warning"
    assert "Repair timestamps" in issue["fix"]


def test_a_few_ties_in_a_large_log_are_only_noted():
    rows = _clean(40) + [("y", "Register", "2024-03-02T08:00:00Z"), ("y", "Triage", "2024-03-02T08:00:00Z")]
    assert _patterns(_log(rows))["form-based event capture"]["severity"] == "info"


def test_a_log_with_dates_only_says_durations_are_whole_days():
    rows = [(c, a, t[:10]) for c, a, t in _clean(5)]
    issue = _patterns(_log(rows))["coarse timestamps"]
    assert issue["severity"] == "info"
    assert issue["affected_count"] == 15


def test_dates_mixed_with_times_are_flagged():
    rows = _clean(30)
    # Every "Check stock" event lost its time of day: 30 of 90 events.
    rows = [(c, a, t[:10] if a == "Check stock" else t) for c, a, t in rows]
    issue = _patterns(_log(rows))["mixed timestamp precision"]
    assert issue["severity"] == "warning"
    assert issue["affected_count"] == 30


def test_hour_precision_is_not_mistaken_for_missing_times():
    # Events on the hour, round the clock: 1 in 24 lands on midnight by chance.
    rows = [(f"c{i}", "Step", f"2024-03-{1 + i // 24:02d}T{i % 24:02d}:00:00Z") for i in range(240)]
    assert "mixed timestamp precision" not in _patterns(_log(rows))


def test_one_activity_spelled_several_ways_is_flagged():
    rows = _clean(10) + [
        ("z", "Check Stock", "2024-03-05T10:00:00Z"),
        ("w", "check-stock", "2024-03-06T10:00:00Z"),
    ]
    issue = _patterns(_log(rows))["synonymous labels"]
    assert issue["category"] == "labels"
    assert issue["affected_count"] == 12  # 10 + 1 + 1 events of the three spellings
    assert issue["examples"] and "'Check stock'" in issue["examples"][0]
    assert "1 activities are written in more than one way" in issue["message"]


def test_ids_inside_activity_names_are_polluted_labels():
    rows = _clean(5) + [
        ("p1", "Call customer 4711", "2024-03-05T10:00:00Z"),
        ("p2", "Call customer 4712", "2024-03-05T11:00:00Z"),
        ("p3", "Call customer 4713", "2024-03-05T12:00:00Z"),
    ]
    issue = _patterns(_log(rows))["polluted label"]
    assert issue["affected_count"] == 3
    assert issue["examples"] == ["Call customer <number>"]


def test_numbered_steps_are_not_polluted_labels():
    rows = [(f"c{i}", f"Stage {s}", f"2024-03-01T{8 + s:02d}:{i:02d}:07Z") for i in range(5) for s in range(1, 6)]
    rows += [(f"c{i}", f"Report {y}", f"2024-03-02T09:{i:02d}:07Z") for i, y in enumerate((2023, 2024))]
    assert "polluted label" not in _patterns(_log(rows))


def test_rows_without_a_case_id_are_elusive_cases():
    raw = pd.DataFrame({
        "case": ["a", "a", None, "b", "b"],
        "ts": pd.to_datetime(["2024-01-01T09:01:00Z", "2024-01-01T10:02:00Z", "2024-01-01T11:03:00Z",
                              "2024-01-02T09:04:00Z", "2024-01-02T10:05:00Z"], utc=True),
    })
    report = load_report(raw, "case", "ts")
    df = _log([("a", "X", "2024-01-01T09:01:00Z"), ("a", "Y", "2024-01-01T10:02:00Z"),
               ("b", "X", "2024-01-02T09:04:00Z"), ("b", "Y", "2024-01-02T10:05:00Z")])
    issue = next(i for i in compute_data_quality(df, report)["issues"] if i["pattern"] == "elusive case")
    assert issue["affected_count"] == 1 and issue["fix"]


@pytest.mark.asyncio
async def test_quality_route_returns_patterns_and_fixes(client, make_user, db_session, tmp_path):
    _, token = await make_user()
    project_id = await make_project(client, token)
    # The shared helper log has dates only, and case 2 has no tie.
    log_id = await make_log(db_session, project_id, tmp_path)
    r = await client.get(f"/api/v1/mining/quality/{log_id}", headers=auth_header(token))
    assert r.status_code == 200, r.text
    issues = {i["pattern"]: i for i in r.json()["issues"]}
    assert "coarse timestamps" in issues
    assert issues["coarse timestamps"]["fix"]
