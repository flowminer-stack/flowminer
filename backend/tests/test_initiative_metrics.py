"""Initiative metrics: a baseline taken from an analysis page and the value
"Measure again" reads are the same number on an unchanged log (P1-1)."""

import uuid

import pandas as pd
import pytest

from app.services import initiative_metrics
from app.services.bottleneck import BottleneckService
from app.services.filter_engine import _evaluate_filter
from app.services.ingestion import ACTIVITY_COL, CASE_COL, RESOURCE_COL, TIMESTAMP_COL
from tests.conftest import auth_header
from tests.dashboard_helpers import CASES, make_log, make_project


def _frame(cases=CASES) -> pd.DataFrame:
    rows = []
    for case, events in cases.items():
        for i, (act, day) in enumerate(events):
            rows.append({
                CASE_COL: case,
                ACTIVITY_COL: act,
                TIMESTAMP_COL: pd.Timestamp(f"2024-{day}T00:00:00Z"),
                RESOURCE_COL: "sara" if i % 2 == 0 else "mike",
                "region": "north" if case in ("1", "2", "4") else "south",
            })
    return pd.DataFrame(rows)


def test_activity_wait_matches_bottleneck_page():
    df = _frame()
    page = {b["activity"]: b for b in BottleneckService().analyze_bottlenecks(df)["bottlenecks"]}
    for activity in ("B", "C"):
        value = initiative_metrics.measure(df, "activity_wait", {"activity": activity})
        assert value == pytest.approx(page[activity]["avg_duration"])
    # C: waits of 1, 1, 10, 7 and 2 days.
    assert initiative_metrics.measure(df, "activity_wait", {"activity": "C"}) == pytest.approx(4.2 * 86400)


def test_activity_wait_needs_an_activity_that_is_in_the_log():
    df = _frame()
    with pytest.raises(initiative_metrics.MetricError, match="needs activity"):
        initiative_metrics.measure(df, "activity_wait", {})
    with pytest.raises(initiative_metrics.MetricError, match="not in this log"):
        initiative_metrics.measure(df, "activity_wait", {"activity": "Z"})


def test_activity_rework_rate_is_the_rework_page_row():
    df = _frame()
    # B repeats in cases 2 and 4 of 5.
    assert initiative_metrics.measure(df, "activity_rework_rate", {"activity": "B"}) == pytest.approx(40.0)
    assert initiative_metrics.measure(df, "activity_rework_rate", {"activity": "C"}) == pytest.approx(0.0)


def test_segment_case_duration():
    df = _frame()
    # South: case 3 (10 days) and case 5 (3 days).
    value = initiative_metrics.measure(df, "segment_case_duration", {"attribute": "region", "value": "south"})
    assert value == pytest.approx(6.5 * 86400)
    with pytest.raises(initiative_metrics.MetricError):
        initiative_metrics.measure(df, "segment_case_duration", {"attribute": "region", "value": "east"})


def test_old_metric_name_is_an_alias():
    df = _frame()
    assert initiative_metrics.measure(df, "avg_duration", None) == initiative_metrics.measure(df, "avg_case_duration", None)


def test_wait_before_filter_expression():
    df = _frame()
    ids = set(df[CASE_COL].astype(str).unique())
    # Waits before C: case 1 1d, case 2 1d, case 3 10d, case 4 7d, case 5 2d.
    matched, warnings = _evaluate_filter('wait_before "C" > 172800', df, ids)
    assert not warnings
    assert matched == {"3", "4"}
    matched, _ = _evaluate_filter('wait_before "C" >= 2d', df, ids)
    assert matched == {"3", "4", "5"}
    matched, _ = _evaluate_filter('wait_before "Nope" > 1', df, ids)
    assert matched == set()


@pytest.mark.asyncio
async def test_track_bottleneck_then_measure_again(client, db_session, make_user, tmp_path):
    _user, token = await make_user()
    project_id = await make_project(client, token)
    log_id = await make_log(db_session, project_id, tmp_path)
    h = auth_header(token)

    r = await client.post(
        "/api/v1/initiatives/measure-preview",
        json={"event_log_id": log_id, "metric": "activity_wait", "scope": {"activity": "C"}},
        headers=h,
    )
    assert r.status_code == 200, r.text
    baseline = r.json()["value"]
    assert r.json()["kind"] == "duration"
    assert baseline == pytest.approx(4.2 * 86400)

    r = await client.post(
        "/api/v1/initiatives",
        json={
            "project_id": project_id,
            "event_log_id": log_id,
            "name": 'Reduce the wait before "C"',
            "metric": "activity_wait",
            "unit": "seconds",
            "baseline_value": baseline,
            "target_value": baseline / 2,
            "scope": {"activity": "C"},
        },
        headers=h,
    )
    assert r.status_code == 201, r.text
    init = r.json()
    assert init["scope"] == {"activity": "C"}

    r = await client.post(f"/api/v1/initiatives/{init['id']}/measure", headers=h)
    assert r.status_code == 200, r.text
    measured = r.json()
    # Same log, same number: no fake regression, 0% progress.
    assert measured["current_value"] == pytest.approx(baseline)
    assert measured["progress"] == 0


@pytest.mark.asyncio
async def test_create_refuses_a_scoped_metric_without_its_subject(client, db_session, make_user, tmp_path):
    _user, token = await make_user()
    project_id = await make_project(client, token)
    log_id = await make_log(db_session, project_id, tmp_path)
    r = await client.post(
        "/api/v1/initiatives",
        json={
            "project_id": project_id,
            "event_log_id": log_id,
            "name": "No step",
            "metric": "activity_wait",
            "baseline_value": 1,
            "target_value": 0,
        },
        headers=auth_header(token),
    )
    assert r.status_code == 422
    assert "activity" in r.json()["detail"]


@pytest.mark.asyncio
async def test_measure_preview_checks_access(client, db_session, make_user, tmp_path):
    _owner, owner_token = await make_user()
    _other, other_token = await make_user()
    project_id = await make_project(client, owner_token)
    log_id = await make_log(db_session, project_id, tmp_path)
    r = await client.post(
        "/api/v1/initiatives/measure-preview",
        json={"event_log_id": log_id, "metric": "avg_case_duration"},
        headers=auth_header(other_token),
    )
    assert r.status_code == 404
    r = await client.post(
        "/api/v1/initiatives/measure-preview",
        json={"event_log_id": str(uuid.uuid4()), "metric": "avg_case_duration"},
        headers=auth_header(owner_token),
    )
    assert r.status_code == 404
