"""Helpers for the OCEL analytics audit tests (Track 1, area OCEL).

Uploads go through the real ``POST /api/v1/ocel/upload`` route, so the
in-memory OCEL store, the EventLog row and the result cache all behave as
they do for a browser.
"""

from __future__ import annotations

import warnings
from pathlib import Path

import pytest

from tests.audit.analytics_support import API, EXAMPLES

GROUND_TRUTH = Path(__file__).resolve().parent / "ground_truth" / "ocel"
PLANTED = GROUND_TRUTH / "planted_orders.json"
CONTAINER = EXAMPLES / "container_logistics.json"
ORDERS = EXAMPLES / "sample-order-management.jsonocel"


@pytest.fixture
def ocel_upload_dir(tmp_path, monkeypatch):
    """Point UPLOAD_DIR at a temp folder so uploads never touch /data."""
    from app.config import settings

    root = tmp_path / "uploads"
    root.mkdir()
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(root), raising=False)
    return root


async def upload_ocel(audit, path: Path, *, with_project: bool = True, expect: int = 201) -> dict:
    """Upload an OCEL file the way the OCPM page does: with the project id.
    ``with_project=False`` leaves it out, which the API refuses with a 400
    since the wave 2 fix for A-413/A-414 (the page used to send none)."""
    data = {"project_id": audit.project_id} if with_project else {}
    with open(path, "rb") as fh:
        r = await audit.client.post(
            f"{API}/ocel/upload",
            files={"file": (path.name, fh.read(), "application/json")},
            data=data,
            headers=audit.headers,
        )
    assert r.status_code == expect, r.text
    return r.json()


def read_pm4py(path: Path):
    """The same reader chain FlowMiner uses, called directly."""
    from app.services.ocel_store import _read_ocel

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return _read_ocel(str(path))


@pytest.fixture
def mirrored_sync_db(tmp_path, monkeypatch):
    """A file-backed SQLite engine for the OCEL code paths that use the sync
    engine (disk reload in ``_get_ocel_or_404``, the state-aware write-back
    and the sync access check). The test client's async database is
    in-memory and invisible to it, so rows are copied with ``mirror_rows``.
    """
    from sqlalchemy import create_engine

    import app.database as database
    import app.models  # noqa: F401  (populate metadata)
    from app.database import Base

    engine = create_engine(f"sqlite:///{tmp_path / 'sync.db'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(database, "sync_engine", engine)
    return engine


async def mirror_rows(audit, engine, *event_log_ids: str) -> None:
    """Copy the audit project and the given event logs into ``engine``."""
    import uuid

    from sqlalchemy.orm import Session

    from app.models import EventLog, Project

    def as_dict(obj):
        return {c.key: getattr(obj, c.key) for c in type(obj).__table__.columns}

    audit.db_session.expire_all()
    rows = [Project(**as_dict(await audit.db_session.get(Project, uuid.UUID(audit.project_id))))]
    for lid in event_log_ids:
        rows.append(EventLog(**as_dict(await audit.db_session.get(EventLog, uuid.UUID(lid)))))
    with Session(engine) as s:
        for row in rows:
            s.merge(row)
        s.commit()
