"""Blueprint: the ranked list of what to fix or automate first.

The synthetic log has known numbers. Ten cases A -> B -> C over 73 days, so
a year is 365 / 73 = 5 times the log.

* A -> B waits 2 days in every case: 10 x 48 h = 480 h.
* Cases 0 to 4 do B again 12 hours after the first B, then C 12 hours later.
  Cases 5 to 9 go B -> C in 24 hours. So the first-time B -> C hand-off
  waits 5 x 12 h + 5 x 24 h = 180 h, and the five repeats of B add 60 h.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from app.services import blueprint as bp
from app.services.ingestion import ACTIVITY_COL, CASE_COL, COST_COL, TIMESTAMP_COL
from tests.conftest import auth_header
from tests.dashboard_helpers import make_project

T0 = datetime(2024, 1, 1, tzinfo=timezone.utc)
STARTS = [0, 7, 14, 21, 28, 35, 42, 49, 56, 70]  # days; the last case ends on day 73


def _events(costs: bool = False) -> list[dict]:
    rows = []
    for i, d in enumerate(STARTS):
        t = T0 + timedelta(days=d)
        steps = [("A", t), ("B", t + timedelta(days=2))]
        if i < 5:
            steps.append(("B", t + timedelta(days=2, hours=12)))
        steps.append(("C", t + timedelta(days=3)))
        for act, ts in steps:
            row = {"case": f"c{i}", "activity": act, "timestamp": ts}
            if costs:
                row["cost"] = 10.0 if act == "B" else 1.0
            rows.append(row)
    return rows


def _df(costs: bool = False) -> pd.DataFrame:
    df = pd.DataFrame(_events(costs)).rename(
        columns={"case": CASE_COL, "activity": ACTIVITY_COL, "timestamp": TIMESTAMP_COL, "cost": COST_COL}
    )
    df[TIMESTAMP_COL] = pd.to_datetime(df[TIMESTAMP_COL], utc=True)
    return df


def _by_kind(result: dict, kind: str) -> list[dict]:
    return [i for i in result["items"] if i["kind"] == kind]


# ─── Maths on the service ────────────────────────────────────────────────────


def test_annualisation_and_span():
    base = bp.measure(_df())
    assert base["total_cases"] == 10
    assert base["span"]["days"] == pytest.approx(73.0)
    out = bp.price(base, event_log_id="x")
    assert out["span"]["annual_factor"] == pytest.approx(5.0)
    assert "365 / 73" in out["span"]["note"]
    assert out["span"]["start"].startswith("2024-01-01")


def test_wait_maths():
    out = bp.price(bp.measure(_df()), event_log_id="x")
    waits = {(i["source_activity"], i["activity"]): i for i in _by_kind(out, "wait")}
    ab, bc = waits[("A", "B")], waits[("B", "C")]
    assert ab["type"] == "process_fix"
    assert ab["hours_kind"] == "case"
    assert ab["hours_per_year"] == pytest.approx(480 * 5 * 0.5)
    assert bc["hours_per_year"] == pytest.approx(180 * 5 * 0.5)
    assert ab["cases_affected"] == 10 and ab["case_share"] == pytest.approx(1.0)
    assert "480 hours waited" in ab["hours_formula"] and "50% removed" in ab["hours_formula"]
    assert ab["evidence"] == {"label": "Bottlenecks", "route": "/bottlenecks/x", "query": {"activity": "B"}}
    assert ab["effort"] == "high"  # every case


def test_rework_maths():
    out = bp.price(bp.measure(_df()), event_log_id="x")
    (rework,) = _by_kind(out, "rework")
    assert rework["activity"] == "B"
    assert rework["cases_affected"] == 5 and rework["case_share"] == pytest.approx(0.5)
    assert rework["hours_per_year"] == pytest.approx(60 * 5 * 0.5)
    assert rework["effort"] == "medium"
    assert rework["evidence"]["route"] == "/rework/x"
    assert rework["initiative"]["metric"] == "rework_rate"
    assert rework["initiative"]["baseline_value"] == pytest.approx(50.0)
    assert rework["initiative"]["target_value"] == pytest.approx(25.0)


def test_no_money_without_a_rate():
    out = bp.price(bp.measure(_df()), event_log_id="x")
    assert out["rates"]["configured"] is False
    assert out["summary"]["ranked_by"] == "hours"
    assert out["summary"]["total_saving_per_year"] is None
    for item in out["items"]:
        assert item["saving_per_year"] is None
        assert item["saving_formula"] is None
        assert "Set a cost of delay" in item["saving_missing"]
    assert any("No cost rate is set" in n for n in out["notes"])


def test_delay_rate_prices_case_hours():
    out = bp.price(bp.measure(_df()), event_log_id="x", delay_cost_per_day=240)
    ab = next(i for i in _by_kind(out, "wait") if i["source_activity"] == "A")
    assert ab["saving_per_year"] == pytest.approx(1200 / 24 * 240)
    assert ab["saving_basis"] == "delay_rate"
    (rework,) = _by_kind(out, "rework")
    assert rework["saving_per_year"] == pytest.approx(150 / 24 * 240)
    assert out["summary"]["ranked_by"] == "money"
    assert {"label": "Cost of delay", "value": "240 per case per day", "source": "your input"} in ab["assumptions"]


def test_staff_rate_does_not_price_case_hours():
    out = bp.price(bp.measure(_df()), event_log_id="x", hourly_cost=60)
    assert all(i["saving_per_year"] is None for i in out["items"])


def test_logged_cost_prices_rework():
    out = bp.price(bp.measure(_df(costs=True)), event_log_id="x")
    (rework,) = _by_kind(out, "rework")
    # 5 repeats x 5 (a year) x 50% removed x 10 logged cost of B
    assert rework["saving_per_year"] == pytest.approx(125.0)
    assert rework["saving_basis"] == "logged_cost"
    assert out["rates"]["has_cost_column"] is True


def test_ranking_order_by_hours():
    out = bp.price(bp.measure(_df()), event_log_id="x")
    titles = [i["title"] for i in out["items"]]
    assert titles == [
        'Cut the wait between "A" and "B"',
        'Cut the wait between "B" and "C"',
        'Stop "B" being done again',
    ]
    assert [i["rank"] for i in out["items"]] == [1, 2, 3]
    assert out["summary"]["total_hours_per_year"] == pytest.approx(1200 + 450 + 150)
    assert out["summary"]["top3_share"] == pytest.approx(1.0)


def _automation_base(**overrides) -> dict:
    base = bp.measure(_df())
    base["automation"] = [{
        "activity": "Key in order", "frequency": 100, "cases": 10, "measured_runs": 100,
        "avg_work_seconds": 600.0, "avg_gap_to_next_seconds": None, "readiness_score": 80.0,
        "mean_logged_cost": None, **overrides,
    }]
    return base


def test_automation_maths_and_money_ranks_first():
    out = bp.price(_automation_base(), event_log_id="x", hourly_cost=60)
    (auto,) = _by_kind(out, "automation")
    hours = 100 * 600 / 3600 * 5 * 0.8
    assert auto["type"] == "automation" and auto["hours_kind"] == "staff"
    assert auto["hours_per_year"] == pytest.approx(hours)
    assert auto["saving_per_year"] == pytest.approx(hours * 60)
    assert auto["effort"] == "medium"
    assert auto["evidence"]["query"] == {"view": "automation", "activity": "Key in order"}
    # The only priced item ranks first, ahead of items with more hours.
    assert out["items"][0]["id"] == auto["id"]
    assert out["summary"]["ranked_by"] == "money"
    assert out["summary"]["staff_hours_per_year"] == pytest.approx(hours)


def test_automation_needs_work_time():
    out = bp.price(_automation_base(avg_work_seconds=None), event_log_id="x")
    assert not _by_kind(out, "automation")
    assert out["skipped"] and "minutes per run" in out["skipped"][0]["reason"]
    out = bp.price(_automation_base(avg_work_seconds=None), event_log_id="x", minutes_per_run=5)
    (auto,) = _by_kind(out, "automation")
    assert auto["hours_per_year"] == pytest.approx(100 * 300 / 3600 * 5 * 0.8)
    assert {"label": "Hands-on time per run", "value": "5 minutes", "source": "your input"} in auto["assumptions"]


def test_automation_skips_low_readiness():
    out = bp.price(_automation_base(readiness_score=30.0), event_log_id="x", hourly_cost=60)
    assert not _by_kind(out, "automation")


def test_overrides():
    out = bp.price(
        bp.measure(_df()), event_log_id="x",
        factors={"wait_reduction": 0.25, "rework_reduction": 1.0, "automation_share": None},
    )
    ab = next(i for i in _by_kind(out, "wait") if i["source_activity"] == "A")
    assert ab["hours_per_year"] == pytest.approx(480 * 5 * 0.25)
    (rework,) = _by_kind(out, "rework")
    assert rework["hours_per_year"] == pytest.approx(60 * 5 * 1.0)
    factors = {f["key"]: f for f in out["factors"]}
    assert factors["wait_reduction"]["value"] == 0.25 and factors["wait_reduction"]["source"] == "your input"
    assert factors["automation_share"]["value"] == 0.8 and factors["automation_share"]["source"] == "default, editable"
    assert {"label": "Share of the wait removed", "value": "25%", "source": "your input"} in ab["assumptions"]


def test_conformance_skipped_step():
    """25 cases A -> B -> D -> C in 3 days. Five skip D and take 5 days."""
    rows = []
    for i in range(25):
        t = T0 + timedelta(days=i)
        skip = i < 5
        steps = [("A", t), ("B", t + timedelta(days=1))]
        if not skip:
            steps.append(("D", t + timedelta(days=2)))
        steps.append(("C", t + timedelta(days=5 if skip else 3)))
        rows += [{CASE_COL: f"c{i}", ACTIVITY_COL: a, TIMESTAMP_COL: ts} for a, ts in steps]
    df = pd.DataFrame(rows)
    df[TIMESTAMP_COL] = pd.to_datetime(df[TIMESTAMP_COL], utc=True)
    base = bp.measure(df)
    out = bp.price(base, event_log_id="x", delay_cost_per_day=100)
    (conf,) = _by_kind(out, "conformance")
    annual = 365 / base["span"]["days"]
    assert conf["type"] == "policy_conformance"
    assert conf["title"] == 'Stop cases skipping "D"'
    assert conf["cases_affected"] == 5
    assert conf["hours_per_year"] == pytest.approx(5 * 48 * annual * 0.5)
    assert conf["saving_per_year"] == pytest.approx(conf["hours_per_year"] / 24 * 100)
    assert conf["effort"] == "low"
    assert conf["evidence"]["route"] == "/conformance/x"


def test_conformance_out_of_order():
    """50 cases do B before C in a day; five do C first and take 4 days."""
    rows = []
    for i in range(50):
        t = T0 + timedelta(days=i)
        swap = i < 5
        order = ["A", "C", "B", "E"] if swap else ["A", "B", "C", "E"]
        gaps = [0, 1, 2, 4] if swap else [0, 0.25, 0.5, 1]
        rows += [{CASE_COL: f"c{i}", ACTIVITY_COL: a, TIMESTAMP_COL: t + timedelta(days=g)} for a, g in zip(order, gaps)]
    df = pd.DataFrame(rows)
    df[TIMESTAMP_COL] = pd.to_datetime(df[TIMESTAMP_COL], utc=True)
    out = bp.price(bp.measure(df), event_log_id="x")
    titles = [i["title"] for i in _by_kind(out, "conformance")]
    assert 'Do "B" before "C"' in titles


def test_empty_log():
    out = bp.price(bp.measure(_df().iloc[0:0]), event_log_id="x")
    assert out["items"] == [] and out["summary"]["items"] == 0


# ─── The endpoint ────────────────────────────────────────────────────────────


async def _make_log(db_session, project_id: str, tmp_path, *, costs: bool = False) -> str:
    from app.models import EventLog
    from app.models.event_log import EventLogStatus

    path = tmp_path / f"bp-{uuid.uuid4().hex}.csv"
    frame = pd.DataFrame(_events(costs))
    frame["timestamp"] = frame["timestamp"].map(lambda t: t.isoformat())
    frame.to_csv(path, index=False)
    log_id = uuid.uuid4()
    db_session.add(EventLog(
        id=log_id,
        project_id=uuid.UUID(project_id),
        name="blueprint.csv",
        file_path=str(path),
        case_id_column="case",
        activity_column="activity",
        timestamp_column="timestamp",
        cost_column="cost" if costs else None,
        total_cases=10,
        status=EventLogStatus.ready,
    ))
    await db_session.commit()
    return str(log_id)


@pytest.mark.asyncio
async def test_endpoint_ranks_and_prices(client, db_session, make_user, tmp_path):
    _user, token = await make_user()
    project = await make_project(client, token, "Blueprint")
    log_id = await _make_log(db_session, project, tmp_path)

    r = await client.get(f"/api/v1/mining/blueprint/{log_id}", headers=auth_header(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total_cases"] == 10
    assert body["span"]["days"] == pytest.approx(73.0)
    assert [i["rank"] for i in body["items"]] == list(range(1, len(body["items"]) + 1))
    assert body["items"][0]["title"] == 'Cut the wait between "A" and "B"'
    assert body["items"][0]["evidence"]["route"] == f"/bottlenecks/{log_id}"
    assert all(i["saving_per_year"] is None for i in body["items"])
    assert body["cases_at_risk"] is None
    assert body["filtered"] is False

    r = await client.get(
        f"/api/v1/mining/blueprint/{log_id}",
        params={"delay_cost_per_day": 240, "wait_reduction": 0.25, "currency": "EUR"},
        headers=auth_header(token),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    top = body["items"][0]
    assert top["hours_per_year"] == pytest.approx(480 * 5 * 0.25)
    assert top["saving_per_year"] == pytest.approx(480 * 5 * 0.25 / 24 * 240)
    assert "EUR 240 per case per day" in top["saving_formula"]
    assert body["summary"]["ranked_by"] == "money"

    r = await client.get(f"/api/v1/mining/blueprint/{log_id}", params={"wait_reduction": 2}, headers=auth_header(token))
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_endpoint_logged_cost(client, db_session, make_user, tmp_path):
    _user, token = await make_user()
    project = await make_project(client, token, "Blueprint cost")
    log_id = await _make_log(db_session, project, tmp_path, costs=True)
    r = await client.get(f"/api/v1/mining/blueprint/{log_id}", headers=auth_header(token))
    assert r.status_code == 200, r.text
    rework = next(i for i in r.json()["items"] if i["kind"] == "rework")
    assert rework["saving_per_year"] == pytest.approx(125.0)


@pytest.mark.asyncio
async def test_endpoint_filters(client, db_session, make_user, tmp_path):
    _user, token = await make_user()
    project = await make_project(client, token, "Blueprint filters")
    log_id = await _make_log(db_session, project, tmp_path)
    # Cases 0 to 4 start in January: they are the ones that repeat B.
    filters = {"time_start": "2024-01-01T00:00:00Z", "time_end": "2024-01-31T00:00:00Z", "time_mode": "started"}
    r = await client.get(
        f"/api/v1/mining/blueprint/{log_id}", params={"filters": json.dumps(filters)}, headers=auth_header(token),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["filtered"] is True
    assert body["total_cases"] == 5
    rework = next(i for i in body["items"] if i["kind"] == "rework")
    assert rework["case_share"] == pytest.approx(1.0)

    r = await client.get(
        f"/api/v1/mining/blueprint/{log_id}", params={"filters": "{not json"}, headers=auth_header(token),
    )
    assert r.status_code == 400


@pytest.mark.asyncio
async def test_endpoint_access_control(client, db_session, make_user, tmp_path):
    _owner, owner_token = await make_user()
    project = await make_project(client, owner_token, "Private")
    log_id = await _make_log(db_session, project, tmp_path)
    _other, other_token = await make_user()

    # Warm the cache as the owner, so the check can't be skipped on a hit.
    r = await client.get(f"/api/v1/mining/blueprint/{log_id}", headers=auth_header(owner_token))
    assert r.status_code == 200
    for path in (f"/api/v1/mining/blueprint/{log_id}", f"/api/v1/mining/blueprint/{log_id}/pdf"):
        r = await client.get(path, headers=auth_header(other_token))
        assert r.status_code == 404, path
    r = await client.get(f"/api/v1/mining/blueprint/{uuid.uuid4()}", headers=auth_header(owner_token))
    assert r.status_code == 404
    r = await client.get(f"/api/v1/mining/blueprint/{log_id}")
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_endpoint_pdf(client, db_session, make_user, tmp_path):
    pytest.importorskip("reportlab")
    _user, token = await make_user()
    project = await make_project(client, token, "Blueprint pdf")
    log_id = await _make_log(db_session, project, tmp_path)
    r = await client.get(
        f"/api/v1/mining/blueprint/{log_id}/pdf", params={"delay_cost_per_day": 100}, headers=auth_header(token),
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF")
    # Named after the log, without its file extension.
    assert r.headers["content-disposition"] == 'attachment; filename="blueprint_blueprint.pdf"'
