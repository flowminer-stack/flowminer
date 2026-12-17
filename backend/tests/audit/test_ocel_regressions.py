"""Regression tests for the wave 2 OCEL fixes that had no proof test.

They use the planted log from ``test_analytics_ocel.py`` (9 events, 6
objects, see that module's docstring) and the same upload helpers.
"""

from __future__ import annotations

import pytest

from tests.audit.analytics_ocel_support import (  # noqa: F401  (fixture imports)
    PLANTED,
    ocel_upload_dir,
    upload_ocel,
)


@pytest.fixture
async def planted(audit, ocel_upload_dir):
    up = await upload_ocel(audit, PLANTED)
    return audit, up["id"], up


# ─── S-029: OCEL preview ──────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_ocel_preview_is_a_clean_400(planted):
    """S-029: the tabular preview of an OCEL log used to crash with a
    NameError in its own error handler (500)."""
    audit, oid, _ = planted
    r = await audit.raw("GET", f"/event-logs/{oid}/preview")
    assert r.status_code == 400, r.text
    assert "no tabular preview" in r.json()["detail"]


# ─── A-403 / U-035: object interactions ───────────────────────────────────


@pytest.mark.asyncio
async def test_same_type_pairs_count_each_object_pair_once(planted):
    """i1 and i2 share e1 and e6: one unordered pair, twice. pm4py's ordered
    summary reported 4."""
    audit, oid, _ = planted
    body = await audit.get(f"/ocel/{oid}/object-interactions")
    counts = {(i["type_a"], i["type_b"]): i["interaction_count"] for i in body["interactions"]}
    assert counts == {("invoice", "order"): 1, ("item", "item"): 2, ("item", "order"): 5}
    assert all(i["type_a"] <= i["type_b"] for i in body["interactions"])
    assert body["total_interactions"] == 8
    assert "share an event" in body["unit"]


@pytest.mark.asyncio
async def test_strongest_interaction_insight_is_a_cross_type_pair(planted):
    audit, oid, _ = planted
    ins = await audit.get(f"/ocel/{oid}/insights")
    top = next(i for i in ins["insights"] if i["title"].startswith("Strongest interaction"))
    assert top["title"] == "Strongest interaction: item ↔ order"
    assert top["metric_value"] == 5


# ─── A-411: narrate and the HTML report without an LLM ────────────────────


@pytest.mark.asyncio
async def test_narrate_without_llm_does_not_echo_the_prompt(planted):
    audit, oid, _ = planted
    narr = await audit.post(f"/ocel/{oid}/improvement-report/narrate")
    assert narr["llm_configured"] is False and narr["available"] is False
    assert "context" not in narr["narrative"] and "{" not in narr["narrative"]


@pytest.mark.asyncio
async def test_narrate_does_not_cache_a_failed_provider_call(planted, monkeypatch):
    from app.services.ai import llm as llm_service

    audit, oid, _ = planted
    monkeypatch.setattr(llm_service, "is_llm_configured", lambda: True)
    # complete() falls back to the null provider when the provider raises.
    monkeypatch.setattr(llm_service, "complete", lambda s, u, **_k: llm_service._null_complete(s, u))
    first = await audit.post(f"/ocel/{oid}/improvement-report/narrate")
    assert first["available"] is False
    monkeypatch.setattr(llm_service, "complete", lambda *_a, **_k: "Real narrative.")
    second = await audit.post(f"/ocel/{oid}/improvement-report/narrate")
    assert second["narrative"] == "Real narrative."


@pytest.mark.asyncio
async def test_html_report_picks_up_the_summary_once_an_llm_is_configured(planted, monkeypatch):
    from app.services.ai import llm as llm_service

    audit, oid, _ = planted
    before = await audit.get(f"/ocel/{oid}/report")
    assert "AI executive summary" not in before["html"]
    monkeypatch.setattr(llm_service, "is_llm_configured", lambda: True)
    monkeypatch.setattr(llm_service, "complete", lambda *_a, **_k: "Real narrative.")
    after = await audit.get(f"/ocel/{oid}/report")
    assert "AI executive summary" in after["html"] and "Real narrative." in after["html"]


# ─── A-412: OPerA without ocpa ─────────────────────────────────────────────


@pytest.mark.asyncio
async def test_opera_501_comes_before_loading_the_log(planted, monkeypatch):
    """Without ocpa the route answers 501 at once instead of parsing the
    OCEL first, and never suggests installing ocpa."""
    import app.api.ocel as ocel_api

    audit, oid, _ = planted

    def _boom(_ocel_id):
        raise AssertionError("the OCEL was loaded for a request that can only fail")

    monkeypatch.setattr(ocel_api, "_get_ocel_or_404", _boom)
    r = await audit.raw("GET", f"/ocel/{oid}/opera-performance")
    assert r.status_code == 501
    detail = r.json()["detail"]
    assert "not available in this build" in detail and "pip" not in detail


# ─── A-408: saving a state-aware log is a write ───────────────────────────


@pytest.mark.asyncio
async def test_viewer_cannot_save_a_state_aware_log(planted, make_user):
    """state-aware stays on the viewer allowlist for the read-only summary,
    so the handler itself refuses persist=true to a viewer."""
    from app.models import UserRole
    from tests.conftest import auth_header

    audit, oid, _ = planted
    _viewer, token = await make_user(role=UserRole.viewer)
    r = await audit.client.post(
        f"/api/v1/ocel/{oid}/state-aware",
        params={"state_column": "status", "persist": "true"},
        headers=auth_header(token),
    )
    assert r.status_code == 403, r.text


@pytest.mark.asyncio
async def test_state_aware_without_changes_saves_nothing(planted):
    """No attribute -> 400; an attribute without values on the chosen type
    -> a note and no derived log."""
    audit, oid, _ = planted
    r = await audit.raw("POST", f"/ocel/{oid}/state-aware", state_column="nope")
    assert r.status_code == 400
    body = await audit.post(f"/ocel/{oid}/state-aware", state_column="status", object_type="invoice", persist="true")
    assert body["derived_ocel_id"] is None and "no enriched log" in body["note"]


# ─── A-416: the OCEL routes run pm4py off the event loop ──────────────────


@pytest.mark.asyncio
async def test_heavy_ocel_routes_do_not_block_the_event_loop(audit, ocel_upload_dir):
    """The OC-DFG has its own proof test in test_analytics_ocel_samples.py.
    This covers the other routes that parse or compute on the 35k-event
    container log. Every call is cold (nothing cached yet)."""
    from tests.audit.analytics_ocel_support import CONTAINER
    from tests.audit.test_analytics_ocel_samples import _max_loop_stall

    up = await upload_ocel(audit, CONTAINER)
    oid = up["id"]
    calls = [
        ("GET", f"/ocel/{oid}/summary"),
        ("GET", f"/ocel/{oid}/object-interactions"),
        ("GET", f"/ocel/{oid}/object-lifecycle"),
        ("GET", f"/ocel/{oid}/activity-object-types"),
        ("GET", f"/ocel/{oid}/temporal-summary"),
        ("GET", f"/ocel/{oid}/insights"),
        ("POST", f"/ocel/{oid}/flatten/Truck"),
    ]
    for method, path in calls:
        stall, r = await _max_loop_stall(audit.raw(method, path))
        assert r.status_code == 200, (path, r.text[:300])
        # The routes run their work in a thread, but pandas and pm4py hold
        # the GIL in long stretches. Locally the worst route stalls the loop
        # for about 0.13 s; GitHub runners are about 4x slower and landed at
        # 0.51 to 0.52 s, right on a 0.5 s limit. Work run on the loop itself
        # stalls it for seconds, so 1 s still catches what this test is for.
        assert stall < 1.0, f"{path}: event loop stalled for {stall:.2f}s"
