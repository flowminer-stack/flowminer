"""Shared setup for the dashboard API tests: projects and ready event logs on disk."""

from __future__ import annotations

import uuid

import pandas as pd
import pytest

from tests.conftest import auth_header

# Same five cases as tests/test_dashboard_metrics.py.
CASES = {
    "1": [("A", "01-01"), ("B", "01-02"), ("C", "01-03")],
    "2": [("A", "01-02"), ("B", "01-04"), ("B", "01-05"), ("C", "01-06")],
    "3": [("A", "01-05"), ("C", "01-15")],
    "4": [("A", "01-10"), ("B", "01-11"), ("A", "01-12"), ("B", "01-13"), ("C", "01-20")],
    "5": [("A", "01-18"), ("B", "01-19"), ("C", "01-21")],
}


def write_log_csv(directory, cases: dict | None = None, year: int = 2024) -> str:
    rows = []
    for case, events in (cases or CASES).items():
        for i, (act, day) in enumerate(events):
            rows.append({
                "case": case,
                "activity": act,
                "timestamp": f"{year}-{day}T00:00:00Z",
                "resource": "sara" if i % 2 == 0 else "mike",
                "cost": 10.0,
                "region": "north" if case in ("1", "2", "4") else "south",
            })
    path = directory / f"log-{uuid.uuid4().hex}.csv"
    pd.DataFrame(rows).to_csv(path, index=False)
    return str(path)


async def make_project(client, token, name: str = "Dashboard project") -> str:
    r = await client.post("/api/v1/projects", json={"name": name}, headers=auth_header(token))
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def make_log(
    db_session,
    project_id: str,
    directory,
    *,
    name: str = "log.csv",
    cases: dict | None = None,
    ready: bool = True,
    hidden: bool = False,
    log_type: str = "standard",
    file_path: str | None = None,
) -> str:
    from app.models import EventLog
    from app.models.event_log import EventLogStatus

    log_id = uuid.uuid4()
    db_session.add(EventLog(
        id=log_id,
        project_id=uuid.UUID(project_id),
        name=name,
        file_path=file_path if file_path is not None else write_log_csv(directory, cases),
        case_id_column="case",
        activity_column="activity",
        timestamp_column="timestamp",
        resource_column="resource",
        cost_column="cost",
        total_cases=len(cases or CASES),
        status=EventLogStatus.ready if ready else EventLogStatus.processing,
        hidden=hidden,
        log_type=log_type,
    ))
    await db_session.commit()
    return str(log_id)


def data_widget(widget_id: str, log_id: str, wtype: str = "kpi", kind: str = "kpi", params=None) -> dict:
    return {
        "id": widget_id,
        "type": wtype,
        "title": widget_id,
        "config": {
            "eventLogId": log_id,
            "kind": kind,
            "params": params if params is not None else {"metric": "total_cases"},
        },
        "position": {"x": 0, "y": 0, "w": 3, "h": 2},
    }


@pytest.fixture
def kpi_period_arithmetic(monkeypatch):
    """Show period changes on the tiny 2024 log CASES (it ends 2024-01-21).

    The product hides a change between periods with fewer than 30 cases each,
    or on a log that ended more than one period ago (A-016). Tests that check
    the change arithmetic or its rendering turn that gate off with this.
    """
    from app.services import dashboard_metrics

    monkeypatch.setattr(dashboard_metrics, "MIN_PERIOD_CASES", 0)
    monkeypatch.setattr(dashboard_metrics, "_now", lambda: pd.Timestamp("2024-01-21", tz="UTC"))
