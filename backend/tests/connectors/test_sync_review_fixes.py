"""Regression tests for the connector v2 review findings (sync runner,
scheduler, discovery, preview and the unsaved-config endpoints)."""

from __future__ import annotations

import os
import uuid

import pandas as pd
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import EventLog
from app.services.connectors import sync_runner
from tests.conftest import auth_header
from tests.connectors.test_connection_flow_api import DB_CONFIG, _add_rows, _create, source_db  # noqa: F401
from tests.dashboard_helpers import make_project

MAPPING = {"case_id_column": "order_id", "activity_column": "status", "timestamp_column": "changed_at"}


async def _log(test_engine, log_id) -> EventLog:
    async with AsyncSession(test_engine) as s:
        return await s.get(EventLog, uuid.UUID(log_id))


def _connector_files(path: str) -> set[str]:
    folder = os.path.dirname(path)
    return {f for f in os.listdir(folder) if f.endswith((".parquet", ".csv"))}


# ─── 1. A failed sync keeps the old log file and removes the new one ─────────


async def test_failed_sync_after_writing_keeps_the_old_file(client, make_user, source_db, test_engine, monkeypatch):
    _, token = await make_user()
    pid = await make_project(client, token)
    c = await _create(client, token, pid, column_mapping=MAPPING)
    first = (await client.post(f"/api/v1/connectors/{c['id']}/sync", headers=auth_header(token))).json()
    assert first["status"] == "succeeded"
    old_path = (await _log(test_engine, first["event_log_id"])).file_path
    assert os.path.exists(old_path)
    before = _connector_files(old_path)

    def boom(*_a, **_k):
        raise RuntimeError("late failure")

    # Fails after the new file is written and the log row points at it,
    # just before the final commit.
    monkeypatch.setattr(sync_runner, "next_sync_state", boom)
    _add_rows(source_db, [("SO-9", "created", "2026-03-01 10:00:00", "web", 1.0)])
    second = (await client.post(f"/api/v1/connectors/{c['id']}/sync", headers=auth_header(token))).json()
    assert second["status"] == "failed"

    log = await _log(test_engine, first["event_log_id"])
    assert log.file_path == old_path
    assert os.path.exists(old_path), "the log's file was deleted by a failed sync"
    assert _connector_files(old_path) == before, "the failed sync left its new file behind"
