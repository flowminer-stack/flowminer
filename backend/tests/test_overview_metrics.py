"""GET /api/v1/overview/metrics: per-log health numbers and the rollup."""

import pytest

from app.api import overview
from app.services.dashboard_metrics import HEALTH_FORMULA
from tests.conftest import auth_header
from tests.dashboard_helpers import make_log, make_project


@pytest.fixture
def period_arithmetic(monkeypatch):
    """test_overview_metrics checks the period arithmetic on tiny 2024 logs.

    The product hides those changes (fewer than 30 cases per period, and the
    logs ended long ago, A-016); test_overview_hides_noise_trends covers
    that. Turn the gate off so the arithmetic stays checked.
    """
    import pandas as pd

    from app.services import dashboard_metrics

    monkeypatch.setattr(dashboard_metrics, "MIN_PERIOD_CASES", 0)
    monkeypatch.setattr(dashboard_metrics, "_now", lambda: pd.Timestamp("2024-01-21", tz="UTC"))


@pytest.mark.asyncio
async def test_overview_metrics(client, db_session, make_user, tmp_path, period_arithmetic):
    _user, token = await make_user()
    project_id = await make_project(client, token, "Overview P")
    log_a = await make_log(db_session, project_id, tmp_path, name="a.csv")
    log_b = await make_log(
        db_session, project_id, tmp_path, name="b.csv",
        cases={"9": [("A", "03-01"), ("B", "03-03")], "8": [("A", "03-02"), ("A", "03-20")]},
    )
    broken = await make_log(db_session, project_id, tmp_path, name="gone.csv",
                            file_path=str(tmp_path / "missing.csv"))
    await make_log(db_session, project_id, tmp_path, name="ocel", log_type="ocel")

    _other, other_token = await make_user()
    other_project = await make_project(client, other_token, "Hidden from you")
    foreign = await make_log(db_session, other_project, tmp_path)

    r = await client.get("/api/v1/overview/metrics", headers=auth_header(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sla_days"] == 7
    assert body["health_formula"] == HEALTH_FORMULA
    assert body["generated_at"]

    logs = {row["event_log_id"]: row for row in body["logs"]}
    assert set(logs) == {log_a, log_b}
    a = logs[log_a]
    assert a["name"] == "a.csv" and a["project_name"] == "Overview P"
    assert a["cases"] == 5
    assert a["median_cycle_time_s"] == 4 * 86400
    assert a["throughput_current"] == 2 and a["throughput_previous"] == 1
    assert a["throughput_change_pct"] == 100.0
    assert a["period_days"] == 5
    assert a["sla_breach_rate"] == 0.4 and a["rework_rate"] == 0.4
    assert a["total_cost"] == 170.0 and a["cost_per_case"] == 34.0
    assert a["health_score"] == 68.0
    # Current period: cases 4 and 5 (10 and 3 days), previous: case 3 (10 days).
    assert a["median_cycle_time_current_s"] == 6.5 * 86400
    assert a["median_cycle_time_previous_s"] == 10 * 86400
    assert a["cycle_time_change_pct"] == -35.0
    assert sum(p["value"] for p in a["sparkline"]) == 5

    skipped = {row["event_log_id"]: row for row in body["skipped"]}
    assert broken in skipped and skipped[broken]["reason"]
    assert foreign not in skipped and foreign not in logs

    rollup = body["rollup"]
    b = logs[log_b]
    assert rollup["logs_measured"] == 2
    assert rollup["cases"] == 7
    assert rollup["throughput_current"] == a["throughput_current"] + b["throughput_current"]
    assert rollup["throughput_previous"] == a["throughput_previous"] + b["throughput_previous"]
    expected_typical = (a["median_cycle_time_s"] * 5 + b["median_cycle_time_s"] * 2) / 7
    assert rollup["typical_cycle_time_s"] == pytest.approx(expected_typical)
    expected_sla = (a["sla_breach_rate"] * 5 + b["sla_breach_rate"] * 2) / 7
    assert rollup["sla_breach_rate"] == pytest.approx(expected_sla)
    assert rollup["total_cost"] == a["total_cost"] + b["total_cost"]
    prev_pairs = [
        (e["median_cycle_time_previous_s"], e["throughput_previous"])
        for e in (a, b) if e["median_cycle_time_previous_s"] is not None and e["throughput_previous"]
    ]
    cur_pairs = [
        (e["median_cycle_time_current_s"], e["throughput_current"])
        for e in (a, b) if e["median_cycle_time_current_s"] is not None and e["throughput_current"]
    ]
    prev = sum(v * w for v, w in prev_pairs) / sum(w for _, w in prev_pairs)
    cur = sum(v * w for v, w in cur_pairs) / sum(w for _, w in cur_pairs)
    assert rollup["typical_cycle_time_previous_s"] == pytest.approx(prev)
    assert rollup["typical_cycle_time_current_s"] == pytest.approx(cur)
    assert rollup["cycle_time_change_pct"] == round((cur - prev) / prev * 100, 1)
    assert rollup["health_score"] == pytest.approx(
        round((a["health_score"] * 5 + b["health_score"] * 2) / 7, 1)
    )

    # A different SLA changes the breach rate.
    r = await client.get("/api/v1/overview/metrics", params={"sla_days": 3.5}, headers=auth_header(token))
    assert {row["event_log_id"]: row for row in r.json()["logs"]}[log_a]["sla_breach_rate"] == 0.6

    # The original payload still works.
    r = await client.get("/api/v1/overview", headers=auth_header(token))
    assert r.status_code == 200
    assert "totals" in r.json()


@pytest.mark.asyncio
async def test_overview_metrics_limit(client, db_session, make_user, tmp_path, monkeypatch):
    monkeypatch.setattr(overview, "OVERVIEW_METRICS_MAX_LOGS", 1)
    _user, token = await make_user()
    project_id = await make_project(client, token)
    await make_log(db_session, project_id, tmp_path, name="first.csv")
    await make_log(db_session, project_id, tmp_path, name="second.csv")
    r = await client.get("/api/v1/overview/metrics", headers=auth_header(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rollup"]["logs_measured"] == 1
    assert [s["reason"] for s in body["skipped"]] == ["limit"]


@pytest.mark.asyncio
async def test_overview_metrics_empty(client, make_user):
    _user, token = await make_user()
    r = await client.get("/api/v1/overview/metrics", headers=auth_header(token))
    assert r.status_code == 200
    body = r.json()
    assert body["logs"] == [] and body["skipped"] == []
    assert body["rollup"]["health_score"] is None
    assert body["rollup"]["throughput_change_pct"] is None
    assert body["rollup"]["typical_cycle_time_previous_s"] is None
    assert body["rollup"]["cycle_time_change_pct"] is None


@pytest.mark.asyncio
async def test_overview_metrics_requires_auth(client):
    r = await client.get("/api/v1/overview/metrics")
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_overview_hides_noise_trends(client, db_session, make_user, tmp_path):
    """A 5-case log from 2024: both reasons apply, so no change is shown, the
    health score counts the trend as neutral and the note says why."""
    _user, token = await make_user()
    project_id = await make_project(client, token, "Noise P")
    log_id = await make_log(db_session, project_id, tmp_path, name="a.csv")
    r = await client.get("/api/v1/overview/metrics", headers=auth_header(token))
    assert r.status_code == 200, r.text
    body = r.json()
    a = {row["event_log_id"]: row for row in body["logs"]}[log_id]
    assert a["throughput_change_pct"] is None and a["cycle_time_change_pct"] is None
    assert "at least 30" in a["trend_note"]
    assert a["throughput_current"] == 2 and a["throughput_previous"] == 1  # the counts stay
    # 100 x (0.5 x 0.6 + 0.3 x 0.6 + 0.2 x 0.5)
    assert a["health_score"] == 58.0
    assert body["rollup"]["throughput_change_pct"] is None
    assert body["rollup"]["cycle_time_change_pct"] is None
    assert body["rollup"]["trend_note"]
