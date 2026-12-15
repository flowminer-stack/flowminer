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
