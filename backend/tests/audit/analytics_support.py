"""Helpers for the analytics audit tests (Track 1, 2026-12).

``AuditApi`` writes a DataFrame to CSV, registers it as a ready event log in
the test database and calls the real REST endpoints through the ASGI test
client, so every assertion goes through the same code path a browser uses.

Frames handed to ``add_log`` use plain column names (``case``, ``activity``,
``timestamp``, ``resource``, ``cost`` plus any extras). The loader renames
them to the pm4py names (``case:concept:name`` and so on) at read time.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from tests.conftest import auth_header

API = "/api/v1"
REPO_ROOT = Path(__file__).resolve().parents[3]
EXAMPLES = REPO_ROOT / "docs" / "examples"
DAY = 86400.0
HOUR = 3600.0


@dataclass
class AuditApi:
    client: object
    token: str
    db_session: object
    tmp_path: Path
    project_id: str | None = None
    logs: dict = field(default_factory=dict)
    user: object | None = None

    @property
    def headers(self) -> dict:
        return auth_header(self.token)

    async def init_project(self, name: str = "Analytics audit") -> str:
        r = await self.client.post(f"{API}/projects", json={"name": name}, headers=self.headers)
        assert r.status_code == 201, r.text
        self.project_id = r.json()["id"]
        return self.project_id

    async def add_log(
        self,
        df: pd.DataFrame,
        *,
        name: str = "log.csv",
        case: str = "case",
        activity: str = "activity",
        timestamp: str = "timestamp",
        resource: str | None = "resource",
        cost: str | None = None,
        csv_path: Path | None = None,
    ) -> str:
        """Register ``df`` (or an existing CSV at ``csv_path``) as a ready log."""
        from app.models import EventLog
        from app.models.event_log import EventLogStatus

        if csv_path is None:
            csv_path = self.tmp_path / f"{uuid.uuid4().hex}-{name}"
            df.to_csv(csv_path, index=False)
            frame = df
        else:
            frame = pd.read_csv(csv_path)
        if resource and resource not in frame.columns:
            resource = None
        if cost and cost not in frame.columns:
            cost = None
        log_id = uuid.uuid4()
        self.db_session.add(EventLog(
            id=log_id,
            project_id=uuid.UUID(self.project_id),
            name=name,
            file_path=str(csv_path),
            case_id_column=case,
            activity_column=activity,
            timestamp_column=timestamp,
            resource_column=resource,
            cost_column=cost,
            total_cases=int(frame[case].nunique()),
            total_events=int(len(frame)),
            status=EventLogStatus.ready,
        ))
        await self.db_session.commit()
        self.logs[name] = str(log_id)
        return str(log_id)

    async def add_running_example(self) -> str:
        """The 6-case pm4py running example shipped in docs/examples."""
        return await self.add_log(
            None, name="running-example.csv", csv_path=EXAMPLES / "running-example.csv",
            case="case:concept:name", activity="Activity", timestamp="time:timestamp",
            resource="Resource", cost="Costs",
        )

    async def get(self, path: str, expect: int | None = 200, **params):
        r = await self.client.get(f"{API}{path}", params=params or None, headers=self.headers)
        if expect is not None:
            assert r.status_code == expect, f"GET {path} -> {r.status_code}: {r.text[:500]}"
        return r.json() if r.headers.get("content-type", "").startswith("application/json") else r

    async def post(self, path: str, body=None, expect: int | None = 200, **params):
        r = await self.client.post(f"{API}{path}", json=body, params=params or None, headers=self.headers)
        if expect is not None:
            assert r.status_code == expect, f"POST {path} -> {r.status_code}: {r.text[:500]}"
        return r.json() if r.headers.get("content-type", "").startswith("application/json") else r

    async def raw(self, method: str, path: str, body=None, **params):
        """Return the httpx response without asserting on the status."""
        return await self.client.request(
            method, f"{API}{path}", json=body, params=params or None, headers=self.headers,
        )


def running_example_df() -> pd.DataFrame:
    """The running example with plain column names and UTC timestamps."""
    raw = pd.read_csv(EXAMPLES / "running-example.csv")
    return pd.DataFrame({
        "case": raw["case:concept:name"].astype(str),
        "activity": raw["Activity"],
        "timestamp": pd.to_datetime(raw["time:timestamp"], utc=True),
        "resource": raw["Resource"],
        "cost": raw["Costs"],
    }).sort_values(["case", "timestamp"], kind="stable").reset_index(drop=True)
