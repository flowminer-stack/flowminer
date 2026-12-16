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


# ─── 2. Incremental merge only drops new rows that repeat old ones ───────────


def test_merge_rows_keeps_distinct_events_and_drops_only_repeats_of_old_rows():
    from app.services.connectors.sync_runner import merge_rows

    mapping = {"case_id_column": "c", "activity_column": "a", "timestamp_column": "t"}
    # Two approvals of the same case at the same second by different people
    # are two events. So are two identical rows already in the old log.
    old = pd.DataFrame({"c": ["1", "1", "1", "1"], "a": ["approve", "approve", "ship", "ship"],
                        "t": ["t1", "t1", "t2", "t2"], "who": ["ann", "bob", "sys", "sys"]})
    new = pd.DataFrame({"c": ["1", "2", "2", "1"], "a": ["ship", "pay", "pay", "approve"],
                        "t": ["t2", "t3", "t3", "t1"], "who": ["sys", "ann", "cat", "dan"]})
    merged = merge_rows(old, new, mapping)
    # Old rows all stay, the exact repeat of an old row is dropped, the two
    # "pay" rows and dan's approval are new events.
    assert len(merged) == 4 + 3
    assert merged["who"].tolist() == ["ann", "bob", "sys", "sys", "ann", "cat", "dan"]
    # Identical rows within one new batch are kept too.
    twice = pd.DataFrame({"c": ["3", "3"], "a": ["x", "x"], "t": ["t9", "t9"], "who": ["a", "a"]})
    assert len(merge_rows(old, twice, mapping)) == 6
