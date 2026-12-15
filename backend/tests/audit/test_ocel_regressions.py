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
