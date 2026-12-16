"""The OCEL improvement report runs as a background job.

The report flattens every object type and runs the insight engine on each,
which takes seconds to minutes on a large OCEL. The OCPM page used to wait
on ``GET /ocel/{id}/improvement-report`` while the API process did that work.
Now the page starts a worker job and polls it; the finished report lands in
the cache the GET route reads, so both answer from the same result.
"""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path

import pytest

from app.models import Project, UserRole
from tests.conftest import auth_header
from tests.dashboard_helpers import make_log, make_project

PLANTED = Path(__file__).resolve().parent / "audit" / "ground_truth" / "ocel" / "planted_orders.json"


@pytest.fixture
def upload_dir(tmp_path, monkeypatch):
    from app.config import settings

    root = tmp_path / "uploads"
    root.mkdir()
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(root), raising=False)
    return root


@pytest.fixture
def dispatched(monkeypatch):
    """Record dispatches instead of sending them to a broker."""
    from app.workers import ocel_improvement_tasks

    calls: list[dict] = []
    monkeypatch.setattr(ocel_improvement_tasks, "dispatch_improvement_report", lambda **kw: calls.append(kw))
    return calls


async def _upload(client, token: str, project_id: str) -> str:
    with open(PLANTED, "rb") as fh:
        r = await client.post(
            "/api/v1/ocel/upload",
            files={"file": (PLANTED.name, fh.read(), "application/json")},
            data={"project_id": project_id},
            headers=auth_header(token),
        )
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _ocel(client, make_user, upload_dir):
    user, token = await make_user()
    project_id = await make_project(client, token)
    return token, project_id, await _upload(client, token, project_id)


async def test_job_runs_once_and_its_report_is_what_the_get_route_serves(
    client, make_user, upload_dir, dispatched, monkeypatch
):
    from app.api import ocel_improvements
    from app.workers.ocel_improvement_tasks import run_improvement_report_job

    token, _, oid = await _ocel(client, make_user, upload_dir)
    h = auth_header(token)
    url = f"/api/v1/ocel/{oid}/improvement-report/job"

    r = await client.get(url, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "not_started"

    r = await client.post(url, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "queued" and r.json()["queued_at"]
    # A second click joins the job that is already queued.
    r = await client.post(url, headers=h)
    assert r.json()["status"] == "queued"
    assert len(dispatched) == 1
    job = dispatched[0]
    assert job["ocel_id"] == oid

    status = await asyncio.to_thread(run_improvement_report_job, job["ocel_id"], job["params_hash"], job["job_id"])
    assert status == "done"

    body = (await client.get(url, headers=h)).json()
    assert body["status"] == "done"
    assert body["finished_at"] and body["error"] is None
    report = body["result"]
    assert report["ocel_event_count"] == 9 and report["ocel_object_count"] == 6

    # The plain GET answers from the job's cached result without computing.
    def boom(_ocel_id):
        raise AssertionError("the report was computed again")

    monkeypatch.setattr(ocel_improvements, "build_improvement_report", boom)
    r = await client.get(f"/api/v1/ocel/{oid}/improvement-report", headers=h)
    assert r.status_code == 200, r.text
    assert r.json() == report
    # Done means done: asking again returns the report, no new job.
    r = await client.post(url, headers=h)
    assert r.json()["status"] == "done"
    assert len(dispatched) == 1


async def test_a_report_the_get_route_computed_counts_as_done(client, make_user, upload_dir, dispatched):
    token, _, oid = await _ocel(client, make_user, upload_dir)
    h = auth_header(token)
    assert (await client.get(f"/api/v1/ocel/{oid}/improvement-report", headers=h)).status_code == 200
    body = (await client.post(f"/api/v1/ocel/{oid}/improvement-report/job", headers=h)).json()
    assert body["status"] == "done" and body["result"]["ocel_event_count"] == 9
    assert dispatched == []


async def test_a_failing_report_says_why_and_can_be_retried(client, make_user, upload_dir, dispatched):
    from app.workers.ocel_improvement_tasks import run_improvement_report_job

    token, _, oid = await _ocel(client, make_user, upload_dir)
    h = auth_header(token)
    url = f"/api/v1/ocel/{oid}/improvement-report/job"
    await client.post(url, headers=h)
    job = dispatched[0]

    def broken(_ocel_id):
        raise ValueError("flattening exploded")

    status = await asyncio.to_thread(
        run_improvement_report_job, job["ocel_id"], job["params_hash"], job["job_id"], broken
    )
    assert status == "failed"
    body = (await client.get(url, headers=h)).json()
    assert body["status"] == "failed"
    assert "flattening exploded" in body["error"]
    # Starting again queues a new job.
    assert (await client.post(url, headers=h)).json()["status"] == "queued"
    assert len(dispatched) == 2


async def test_unreachable_worker_is_reported(client, make_user, upload_dir, monkeypatch):
    from app.workers import ocel_improvement_tasks

    def no_broker(**_kw):
        raise ConnectionError("broker down")

    monkeypatch.setattr(ocel_improvement_tasks, "dispatch_improvement_report", no_broker)
    token, _, oid = await _ocel(client, make_user, upload_dir)
    body = (await client.post(f"/api/v1/ocel/{oid}/improvement-report/job", headers=auth_header(token))).json()
    assert body["status"] == "failed"
    assert body["error"] == "The background worker could not be reached, so the report did not start. Try again later."


async def test_other_users_cannot_see_or_start_the_job(client, make_user, upload_dir, dispatched):
    _, _, oid = await _ocel(client, make_user, upload_dir)
    _, stranger = await make_user()
    url = f"/api/v1/ocel/{oid}/improvement-report/job"
    assert (await client.get(url, headers=auth_header(stranger))).status_code == 404
    assert (await client.post(url, headers=auth_header(stranger))).status_code == 404
    assert dispatched == []


async def test_viewers_can_start_the_report_they_can_read(
    client, db_session, make_user, upload_dir, dispatched
):
    viewer, viewer_token = await make_user(role=UserRole.viewer)
    _, admin_token = await make_user(role=UserRole.admin)
    project_id = uuid.uuid4()
    db_session.add(Project(id=project_id, name="Viewer project", created_by=viewer.id))
    await db_session.commit()
    oid = await _upload(client, admin_token, str(project_id))
    r = await client.post(f"/api/v1/ocel/{oid}/improvement-report/job", headers=auth_header(viewer_token))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "queued"


async def test_standard_logs_are_refused(client, make_user, db_session, tmp_path, dispatched):
    _, token = await make_user()
    project_id = await make_project(client, token)
    log_id = await make_log(db_session, project_id, tmp_path)
    r = await client.post(f"/api/v1/ocel/{log_id}/improvement-report/job", headers=auth_header(token))
    assert r.status_code == 400
    assert "object-centric" in r.json()["detail"]
    assert dispatched == []


def test_a_replaced_job_does_not_store_its_report():
    from app.services import conformance_jobs as jobs
    from app.services.infra.result_cache import cache_get
    from app.workers.ocel_improvement_tasks import run_improvement_report_job

    oid, params_hash = str(uuid.uuid4()), "h"
    jobs.start_job(oid, params_hash, "improvement_report", lambda _jid: None, "ocel_improvement_job", "the report")
    status = run_improvement_report_job(oid, params_hash, "someone-else", lambda _o: {"summary": "x"})
    assert status == "skipped"
    assert cache_get(oid, "improvement_report", params_hash) is None
