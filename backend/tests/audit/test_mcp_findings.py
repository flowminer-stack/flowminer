"""Audit track 4 (MCP): product bugs found while testing the MCP server.

Each xfail test shows a bug outside app/mcp. Whoever fixes it removes the
marker. The MCP server works around the first one itself (it normalises
date-only bounds), so that test calls the shared filter helper directly.
"""

from __future__ import annotations

import uuid

import pandas as pd
import pytest

from app.services.ingestion import ACTIVITY_COL, CASE_COL, TIMESTAMP_COL


def _frame(cases: dict[str, list[tuple[str, str]]]) -> pd.DataFrame:
    rows = [
        {CASE_COL: case, ACTIVITY_COL: act, TIMESTAMP_COL: pd.Timestamp(ts, tz="UTC")}
        for case, events in cases.items()
        for act, ts in events
    ]
    return pd.DataFrame(rows)


@pytest.mark.xfail(strict=True, reason="M-010: _apply_filters silently ignores a date-only time_start/time_end")
def test_time_filter_accepts_a_date_only_bound():
    from app.api._mining_deps import _apply_filters
    from app.schemas.discovery import ProcessFilter

    df = _frame({"1": [("a", "2019-01-01"), ("b", "2019-01-02")], "2": [("a", "2021-01-01"), ("b", "2021-01-02")]})
    # Event timestamps are tz-aware UTC; comparing them with a naive
    # Timestamp raises TypeError, which _apply_filters swallows.
    assert len(_apply_filters(df, ProcessFilter(time_start="2020-01-01"))) == 2


@pytest.mark.xfail(strict=True, reason="M-008: drift detection returns no windows for window='month' (pandas rejects 'ME' in to_period)")
def test_monthly_drift_windows_are_built():
    from app.services.mining_engine import mining_engine

    cases = {}
    for i in range(120):
        day = pd.Timestamp("2024-01-01") + pd.Timedelta(days=3 * i)
        second = "b" if i < 60 else "c"  # the process changes half way
        cases[str(i)] = [("a", str(day)), (second, str(day + pd.Timedelta(hours=5))), ("d", str(day + pd.Timedelta(days=1)))]
    result = mining_engine.detect_drifts(_frame(cases), "month", 0.15)
    assert result["summary"]["total_windows"] >= 10
    assert result["summary"]["total_drifts"] >= 1


@pytest.mark.xfail(strict=True, reason="M-009: the AI assistant's log context reports every top variant as '0 cases'")
@pytest.mark.asyncio
async def test_ai_context_reports_variant_case_counts(db_session, make_user, tmp_path):
    from app.api.ai import _build_log_context
    from app.models import Project
    from tests.dashboard_helpers import make_log

    owner, _ = await make_user()
    project_id = uuid.uuid4()
    db_session.add(Project(id=project_id, name="AI context", created_by=owner.id))
    await db_session.commit()
    log_id = await make_log(db_session, str(project_id), tmp_path)

    context = await _build_log_context(uuid.UUID(log_id), db_session, owner)
    assert "Top variants" in context
    assert "(0 cases)" not in context


def test_conformance_widget_precision_reason_reads_cleanly():
    """M-019. The widget asked for method "auto", which ran alignment on small
    logs, and its precision_reason read "This check used alignment alignment."
    The widget now runs token replay like the conformance page (U-001: no
    alignment inside a request), which computes precision, so the sentence and
    its cause are gone."""
    from app.services.dashboard_metrics import compute_widget_data

    df = _frame({
        "1": [("a", "2024-01-01"), ("b", "2024-01-02"), ("c", "2024-01-03")],
        "2": [("a", "2024-01-02"), ("c", "2024-01-04")],
    })
    data = compute_widget_data(df, "conformance", {})
    assert data["method"] == "token_replay"
    assert data["precision"] is not None
    assert "alignment alignment" not in (data["precision_reason"] or "")
