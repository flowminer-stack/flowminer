"""Conformance requests stay bounded; long alignments run as a background job.

U-001 / S-012 / A-023: GET /mining/conformance/{id} defaulted to method
"auto", which ran unbounded pm4py alignment inside the API process for logs
under 50k events. On a hospital log one run took minutes and froze every other
request. Now a request aligns only a small log, with a few-second budget.
"""

from __future__ import annotations

import asyncio
import threading
import time
import uuid

import pandas as pd
import pytest

from app.models import UserRole
from tests.conftest import auth_header
from tests.dashboard_helpers import make_log, make_project


@pytest.fixture
def larger_log(monkeypatch):
    """Treat every log as too large to align inside a request (like a log
    with 846 variants), and fail the test if a request aligns anyway."""
    from app.services import conformance
    from app.services.conformance import ConformanceService

    def boom(*_a, **_k):
        raise AssertionError("alignment ran inside a request")

    monkeypatch.setattr(conformance, "INLINE_ALIGNMENT_MAX_VARIANTS", 0)
    monkeypatch.setattr(ConformanceService, "_alignment_conformance", boom)


@pytest.fixture
def dispatched(monkeypatch):
    """Record dispatches instead of sending them to a broker."""
    from app.workers import conformance_tasks

    calls: list[dict] = []
    monkeypatch.setattr(conformance_tasks, "dispatch_alignment", lambda **kw: calls.append(kw))
    return calls


async def _setup(client, make_user, db_session, tmp_path):
    _, token = await make_user()
    project_id = await make_project(client, token)
    log_id = await make_log(db_session, project_id, tmp_path)
    return token, project_id, log_id


async def test_small_logs_are_aligned_and_say_what_they_were_checked_against(client, make_user, db_session, tmp_path):
    token, _, log_id = await _setup(client, make_user, db_session, tmp_path)
    h = auth_header(token)
    body = (await client.get(f"/api/v1/mining/conformance/{log_id}", headers=h)).json()
    assert body["method"] == "alignment"
    # No reference model is stored with this log (A-108).
    assert body["model_source"] == "discovered_from_log"
    assert "no evidence of compliance" in body["model"]
    # The same exact result answers ?method=alignment and the job panel.
    r = await client.get(f"/api/v1/mining/conformance/{log_id}?method=alignment", headers=h)
    assert r.status_code == 200 and r.json()["fitness"] == body["fitness"]
    job = (await client.get(f"/api/v1/mining/conformance/{log_id}/alignment", headers=h)).json()
    assert job["status"] == "done"


async def test_larger_logs_use_token_replay_and_never_align_in_a_request(
    client, make_user, db_session, tmp_path, larger_log
):
    token, _, log_id = await _setup(client, make_user, db_session, tmp_path)
    h = auth_header(token)
    r = await client.get(f"/api/v1/mining/conformance/{log_id}", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["method"] == "token_replay"
    for method in ("alignment", "decomposed"):
        r = await client.get(f"/api/v1/mining/conformance/{log_id}?method={method}", headers=h)
        assert r.status_code == 409, r.text
        assert "background job" in r.json()["detail"]
    r = await client.get(f"/api/v1/mining/conformance/{log_id}/pdf?method=alignment", headers=h)
    assert r.status_code == 409, r.text
    r = await client.get(f"/api/v1/mining/conformance/{log_id}/pdf", headers=h)
    assert r.status_code == 200


async def test_an_inline_alignment_that_runs_out_of_time_falls_back(
    client, make_user, db_session, tmp_path, monkeypatch
):
    from app.services.conformance import ConformanceService

    budgets = []

    def partial(self, df, net, im, fm, max_time_total=600):
        budgets.append(max_time_total)
        return {"fitness": 0.5, "precision": None, "generalization": None, "deviations": [],
                "conformant_cases": 1, "total_cases": 5, "method": "alignment", "unaligned_cases": 4}

    monkeypatch.setattr(ConformanceService, "_alignment_conformance", partial)
    token, _, log_id = await _setup(client, make_user, db_session, tmp_path)
    h = auth_header(token)
    body = (await client.get(f"/api/v1/mining/conformance/{log_id}", headers=h)).json()
    assert body["method"] == "token_replay"
    assert "did not finish within 5 seconds" in body["note"]
    assert budgets == [5]
    # An explicit alignment request then needs the background job.
    r = await client.get(f"/api/v1/mining/conformance/{log_id}?method=alignment", headers=h)
    assert r.status_code == 409


async def test_alignment_job_runs_once_and_serves_its_result(client, make_user, db_session, tmp_path, dispatched, monkeypatch):
    from app.workers.conformance_tasks import run_alignment_job

    from app.services import conformance

    # Too large to align inside a request, so only the job can.
    monkeypatch.setattr(conformance, "INLINE_ALIGNMENT_MAX_VARIANTS", 0)
    token, _, log_id = await _setup(client, make_user, db_session, tmp_path)
    url = f"/api/v1/mining/conformance/{log_id}/alignment"

    r = await client.get(url, headers=auth_header(token))
    assert r.json()["status"] == "not_started"

    r = await client.post(url, headers=auth_header(token))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "queued"
    # A second click, or a second user with the same role, joins the job.
    r = await client.post(url, headers=auth_header(token))
    assert r.json()["status"] == "queued"
    assert len(dispatched) == 1

    # The worker side, with the frame the API would load for this user.
    from app.api._mining_deps import _load_event_log_and_df
    from app.models import User
    from sqlalchemy import select

    user_id = dispatched[0]["user_id"]
    user = (await db_session.execute(select(User).where(User.id == uuid.UUID(user_id)))).scalar_one()
    _, df = await _load_event_log_and_df(uuid.UUID(log_id), db_session, user)
    job = dispatched[0]
    status = await asyncio.to_thread(
        run_alignment_job,
        job["event_log_id"], job["params_hash"], job["job_id"], job["reference_model"],
        lambda: df,
    )
    assert status == "done"

    r = await client.get(url, headers=auth_header(token))
    body = r.json()
    assert body["status"] == "done"
    assert body["result"]["method"] == "alignment"
    assert body["finished_at"]
    r = await client.get(f"/api/v1/mining/conformance/{log_id}?method=alignment", headers=auth_header(token))
    assert r.status_code == 200
    assert r.json()["method"] == "alignment"
    # Done means done: asking again returns the result, no new job.
    r = await client.post(url, headers=auth_header(token))
    assert r.json()["status"] == "done"
    assert len(dispatched) == 1


async def test_viewers_cannot_start_alignment(client, make_user, db_session, tmp_path, dispatched):
    _, _, log_id = await _setup(client, make_user, db_session, tmp_path)
    _, viewer_token = await make_user(role=UserRole.viewer)
    r = await client.post(f"/api/v1/mining/conformance/{log_id}/alignment", headers=auth_header(viewer_token))
    assert r.status_code == 403
    assert dispatched == []


async def test_unreachable_worker_is_reported_and_retryable(client, make_user, db_session, tmp_path, monkeypatch):
    from app.workers import conformance_tasks

    def no_broker(**_kw):
        raise ConnectionError("redis down")

    monkeypatch.setattr(conformance_tasks, "dispatch_alignment", no_broker)
    token, _, log_id = await _setup(client, make_user, db_session, tmp_path)
    url = f"/api/v1/mining/conformance/{log_id}/alignment"
    r = await client.post(url, headers=auth_header(token))
    body = r.json()
    assert body["status"] == "failed"
    assert "worker could not be reached" in body["error"]

    calls = []
    monkeypatch.setattr(conformance_tasks, "dispatch_alignment", lambda **kw: calls.append(kw))
    r = await client.post(url, headers=auth_header(token))
    assert r.json()["status"] == "queued"
    assert len(calls) == 1


async def test_large_logs_do_not_offer_alignment(client, make_user, db_session, tmp_path, dispatched):
    from app.models import EventLog

    token, _, log_id = await _setup(client, make_user, db_session, tmp_path)
    row = await db_session.get(EventLog, uuid.UUID(log_id))
    row.total_events = 200_000
    await db_session.commit()

    url = f"/api/v1/mining/conformance/{log_id}/alignment"
    r = await client.get(url, headers=auth_header(token))
    assert r.json()["status"] == "unavailable"
    assert "150,000" in r.json()["message"]
    r = await client.post(url, headers=auth_header(token))
    assert r.status_code == 422
    assert dispatched == []


def test_a_job_whose_worker_died_is_reported_as_failed(monkeypatch):
    from app.services import conformance_jobs as jobs

    log_id, key = str(uuid.uuid4()), "hash"
    record, started = jobs.start_job(log_id, key, "alignment", lambda _job_id: None)
    assert started and record["status"] == jobs.QUEUED
    assert jobs.mark_running(log_id, key, record["job_id"])

    later = jobs._now() + pd.Timedelta(seconds=jobs.HARD_TIME_LIMIT + 600).to_pytimedelta()
    monkeypatch.setattr(jobs, "_now", lambda: later)
    stale = jobs.get_job(log_id, key)
    assert stale["status"] == jobs.FAILED
    assert "without a result" in stale["error"]
    # ... and can be started again.
    fresh, started = jobs.start_job(log_id, key, "alignment", lambda _job_id: None)
    assert started and fresh["job_id"] != record["job_id"]


def test_a_replaced_job_does_not_store_its_result():
    from app.services import conformance_jobs as jobs
    from app.workers.conformance_tasks import run_alignment_job

    log_id, key = str(uuid.uuid4()), "hash"
    record, _ = jobs.start_job(log_id, key, "alignment", lambda _job_id: None)
    loaded = []
    status = run_alignment_job(log_id, key, "some-other-job", None, lambda: loaded.append(1))
    assert status == "skipped"
    assert loaded == []  # it stopped before loading anything
    assert jobs.get_job(log_id, key)["job_id"] == record["job_id"]


def test_alignment_labels_each_case_with_its_own_id():
    """pm4py orders traces by case id, not by first appearance in the frame.
    Deviations used to be labelled in frame order, so they named the wrong
    cases."""
    pm4py = pytest.importorskip("pm4py")

    from app.services.conformance import ConformanceService
    from app.services.ingestion import ACTIVITY_COL, CASE_COL, TIMESTAMP_COL

    t0 = pd.Timestamp("2024-01-01", tz="UTC")
    cases = {"z": ["a", "b", "c"], "b": ["a", "c"], "m": ["a", "b", "c", "c"]}
    df = pd.DataFrame([
        {CASE_COL: c, ACTIVITY_COL: a, TIMESTAMP_COL: t0 + pd.Timedelta(hours=i)}
        for c, acts in cases.items() for i, a in enumerate(acts)
    ])
    net, im, fm = pm4py.discover_petri_net_inductive(df[df[CASE_COL] == "z"])
    result = ConformanceService()._alignment_conformance(df, net, im, fm)
    by_case = {}
    for d in result["deviations"]:
        by_case.setdefault(d["case_id"], []).append(d["deviation_type"])
    assert set(by_case) == {"b", "m"}  # "z" is the model itself
    assert by_case["b"] == ["missing_activity"]
    assert by_case["m"] == ["unexpected_activity"]
    assert result["conformant_cases"] == 1
    assert result["fitness"] == pytest.approx(pm4py.fitness_alignments(df, net, im, fm)["average_trace_fitness"])


async def test_concurrent_requests_share_one_run(client, make_user, db_session, tmp_path, monkeypatch):
    """A second request for the same result waits for the first run instead
    of starting its own."""
    from app.services.mining_engine import mining_engine

    real = mining_engine.run_conformance
    runs = []
    lock = threading.Lock()

    def slow(*args, **kwargs):
        with lock:
            runs.append(kwargs.get("method"))
        time.sleep(0.5)
        return real(*args, **kwargs)

    monkeypatch.setattr(mining_engine, "run_conformance", slow)
    token, _, log_id = await _setup(client, make_user, db_session, tmp_path)
    url = f"/api/v1/mining/conformance/{log_id}"
    responses = await asyncio.gather(*(client.get(url, headers=auth_header(token)) for _ in range(3)))
    assert [r.status_code for r in responses] == [200, 200, 200]
    assert runs == ["auto"]


async def test_footprints_jsd_and_decomposed_answer(client, make_user, db_session, tmp_path):
    """A-111: footprints answered 500 on every call. A-112: jsd answered 500
    when a log path was missing from the model sample, and called 1 - JSD
    "fitness". A-110: decomposed silently ran token replay."""
    token, _, log_id = await _setup(client, make_user, db_session, tmp_path)
    h = auth_header(token)
    url = f"/api/v1/mining/conformance/{log_id}"

    r = await client.get(url, params={"method": "footprints"}, headers=h)
    assert r.status_code == 200, r.text
    fp = r.json()
    assert fp["method"] == "footprints" and 0 <= fp["conformant_cases"] <= fp["total_cases"] == 5

    seq = {
        "places": [{"name": "p0"}, {"name": "p1"}, {"name": "p2"}],
        "transitions": [{"name": "tA", "label": "A"}, {"name": "tC", "label": "C"}],
        "arcs": [{"source": "p0", "target": "tA"}, {"source": "tA", "target": "p1"},
                 {"source": "p1", "target": "tC"}, {"source": "tC", "target": "p2"}],
        "initial_marking": ["p0"], "final_marking": ["p2"],
    }
    import json

    r = await client.get(url, params={"method": "jsd", "reference_model": json.dumps(seq)}, headers=h)
    assert r.status_code == 200, r.text
    jsd = r.json()
    # Only case 3 (A -> C) is a path the model produces.
    assert jsd["conformant_cases"] == 1 and jsd["fitness"] == pytest.approx(1 / 5)
    assert 0 < jsd["jsd"] <= 1
    assert any(d["case_id"] is None for d in jsd["deviations"])
    assert jsd["model_source"] == "reference_model"

    r = await client.get(url, params={"method": "decomposed"}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["method"] == "alignment"
