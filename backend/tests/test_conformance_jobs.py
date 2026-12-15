"""Conformance requests stay bounded; alignment runs only as a background job.

U-001 / S-012: GET /mining/conformance/{id} defaulted to method "auto", which
ran full pm4py alignment inside the API process for logs under 50k events.
On sepsis one run took minutes and froze every other request.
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
def no_alignment_inline(monkeypatch):
    """Fail the test if a request runs alignment."""
    from app.services.conformance import ConformanceService

    def boom(*_a, **_k):
        raise AssertionError("alignment ran inside a request")

    monkeypatch.setattr(ConformanceService, "_alignment_conformance", boom)
    monkeypatch.setattr(ConformanceService, "_decomposed_alignment_conformance", boom)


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


async def test_conformance_page_defaults_to_token_replay(client, make_user, db_session, tmp_path, no_alignment_inline):
    token, _, log_id = await _setup(client, make_user, db_session, tmp_path)
    r = await client.get(f"/api/v1/mining/conformance/{log_id}", headers=auth_header(token))
    assert r.status_code == 200, r.text
    assert r.json()["method"] == "token_replay"
    r = await client.get(f"/api/v1/mining/conformance/{log_id}?method=auto", headers=auth_header(token))
    assert r.json()["method"] == "token_replay"


async def test_alignment_is_not_computed_in_a_request(client, make_user, db_session, tmp_path, no_alignment_inline):
    token, _, log_id = await _setup(client, make_user, db_session, tmp_path)
    for method in ("alignment", "decomposed"):
        r = await client.get(f"/api/v1/mining/conformance/{log_id}?method={method}", headers=auth_header(token))
        assert r.status_code == 409, r.text
        assert "background job" in r.json()["detail"]
    r = await client.get(f"/api/v1/mining/conformance/{log_id}/pdf?method=alignment", headers=auth_header(token))
    assert r.status_code == 409, r.text


async def test_alignment_job_runs_once_and_serves_its_result(client, make_user, db_session, tmp_path, dispatched):
    from app.workers.conformance_tasks import run_alignment_job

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
    import pm4py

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
    assert runs == ["token_replay"]
