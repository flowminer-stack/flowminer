"""A SQLite OCEL is checked before pm4py opens it (X-024)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.services.ocel_store import _check_sqlite_ocel, _read_ocel

SAMPLE = Path(__file__).resolve().parents[2] / "docs" / "examples" / "sample-order-management.jsonocel"


def _db(path: Path, *statements: str) -> str:
    con = sqlite3.connect(path)
    for sql in statements:
        con.execute(sql)
    con.commit()
    con.close()
    return str(path)


@pytest.mark.parametrize("statements", [
    ("CREATE TABLE event (ocel_id TEXT)",
     "CREATE VIEW event_object AS WITH RECURSIVE r(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM r) SELECT x FROM r"),
    ("CREATE TABLE event (ocel_id TEXT)",
     "CREATE TRIGGER t AFTER INSERT ON event BEGIN SELECT 1; END"),
    ("CREATE TABLE event (ocel_id TEXT, big BLOB GENERATED ALWAYS AS (zeroblob(1000000000)) VIRTUAL)",
     "INSERT INTO event (ocel_id) VALUES ('e1')"),
])
def test_programmable_sqlite_files_are_refused(tmp_path, statements):
    path = _db(tmp_path / "bad.sqlite", *statements)
    with pytest.raises(ValueError):
        _check_sqlite_ocel(path)
    with pytest.raises(ValueError):
        _read_ocel(path)


def test_row_limit(tmp_path, monkeypatch):
    from app.services import ocel_store

    path = _db(tmp_path / "rows.sqlite", "CREATE TABLE event (ocel_id TEXT)",
               "INSERT INTO event VALUES ('a'), ('b'), ('c')")
    monkeypatch.setattr(ocel_store, "SQLITE_OCEL_MAX_ROWS", 2)
    with pytest.raises(ValueError, match="rows"):
        _check_sqlite_ocel(path)


def test_size_limit(tmp_path, monkeypatch):
    from app.config import settings

    path = _db(tmp_path / "size.sqlite", "CREATE TABLE event (ocel_id TEXT)")
    monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE", 100)
    with pytest.raises(ValueError, match="upload limit"):
        _check_sqlite_ocel(path)


def test_time_limit(tmp_path, monkeypatch):
    from app.services import ocel_store

    path = _db(tmp_path / "slow.sqlite", "CREATE TABLE event (ocel_id TEXT)",
               "INSERT INTO event VALUES ('a')")
    monkeypatch.setattr(ocel_store, "SQLITE_OCEL_TIME_LIMIT_SECONDS", -1.0)
    with pytest.raises(ValueError, match="longer than"):
        _check_sqlite_ocel(path)


def test_not_a_database(tmp_path):
    path = tmp_path / "junk.sqlite"
    path.write_bytes(b"SQLite format 3\x00" + b"\xff" * 200)
    with pytest.raises(ValueError):
        _check_sqlite_ocel(str(path))


def test_a_sqlite_ocel_written_by_pm4py_still_reads(tmp_path):
    pm4py = pytest.importorskip("pm4py")

    ocel = _read_ocel(str(SAMPLE))
    out = tmp_path / "sample.sqlite"
    pm4py.write_ocel2_sqlite(ocel, str(out))
    again = _read_ocel(str(out))
    assert len(again.events) == len(ocel.events)
