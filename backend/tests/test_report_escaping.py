"""Reports escape log data (X-020).

Log and activity names come from uploads, connectors and streaming ingest, so
an attacker controls them. The HTML report must show them as text, and the PDF
report must not hand them to reportlab as paragraph markup.
"""

from __future__ import annotations

import pytest

from tests.audit.security_harness import fresh_client, get_world
from tests.audit.test_security_uploads import XSS, _log_with_activity


def _h(world):
    return world.actors["outsider"].headers


@pytest.mark.asyncio
async def test_html_report_shows_hostile_names_as_text():
    world = await get_world()
    async with fresh_client(world) as c:
        log_id = await _log_with_activity(world, c, XSS, "<script>alert(1)</script>.csv")
        r = await c.get(f"/api/v1/mining/report/{log_id}", headers=_h(world))
    assert r.status_code == 200, r.text[:200]
    html = r.json()["html"]
    assert "&lt;img src=x onerror=" in html, "the activity name should still appear, escaped"
    assert "<title>FlowMiner Report — &lt;script&gt;alert(1)&lt;/script&gt;.csv</title>" in html
    assert "<script" not in html.lower()
    assert "onerror=\"" not in html


@pytest.mark.asyncio
async def test_pdf_report_treats_the_log_name_as_text():
    pytest.importorskip("reportlab")
    world = await get_world()
    async with fresh_client(world) as c:
        # Unbalanced reportlab markup: before the fix the paragraph parser
        # raised on it, and <img src=...> made reportlab open the path.
        log_id = await _log_with_activity(world, c, "A", 'x <img src="/etc/passwd"/> <b>bold & "q".csv')
        r = await c.get(f"/api/v1/mining/conformance/{log_id}/pdf", headers=_h(world),
                        params={"method": "token_replay"})
    assert r.status_code == 200, r.text[:300]
    assert r.headers["content-type"] == "application/pdf"
    disposition = r.headers["content-disposition"]
    assert disposition == 'attachment; filename="conformance_x_img_src_etc_passwd_b_bold_q_.csv_token_replay.pdf"'
