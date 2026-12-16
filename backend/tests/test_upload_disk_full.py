"""A full upload disk (S-022).

A write that stops half way used to leave a partial file behind, and the
space stayed used. Now the file is removed, and a full disk answers 507 with
a message the UI can show.
"""

from __future__ import annotations

import errno

import pytest

from tests.conftest import auth_header
from tests.dashboard_helpers import make_project


class _FullDisk:
    """A stand-in for aiofiles.open that writes one chunk, then fills the disk."""

    def __init__(self, path, mode):
        self._real = open(path, mode)
        self._writes = 0

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        self._real.close()
        return False

    async def write(self, data):
        self._writes += 1
        if self._writes > 1:
            raise OSError(errno.ENOSPC, "No space left on device")
        self._real.write(data)

    async def close(self):
        self._real.close()


async def test_a_full_disk_answers_507_and_leaves_no_partial_file(client, make_user, tmp_path, monkeypatch):
    from app.api import event_logs
    from app.config import settings

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(event_logs.aiofiles, "open", lambda path, mode="rb", *a, **k: _FullDisk(path, mode))
    _, token = await make_user()
    project_id = await make_project(client, token)

    body = b"case,activity,timestamp\n" + b"1,A,2024-01-01T00:00:00Z\n" * 5000
    r = await client.post(
        "/api/v1/event-logs/upload",
        headers=auth_header(token),
        data={"project_id": project_id},
        files={"file": ("big.csv", body, "text/csv")},
    )

    assert r.status_code == 507, r.text
    assert "out of disk space" in r.json()["detail"]
    left = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert left == [], f"partial files left behind: {left}"


async def test_other_write_errors_also_clean_up(client, make_user, tmp_path, monkeypatch):
    from app.api import event_logs
    from app.config import settings

    class _Broken(_FullDisk):
        async def write(self, data):
            self._writes += 1
            if self._writes > 1:
                raise OSError(errno.EIO, "Input/output error")
            self._real.write(data)

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(event_logs.aiofiles, "open", lambda path, mode="rb", *a, **k: _Broken(path, mode))
    _, token = await make_user()
    project_id = await make_project(client, token)
    body = b"case,activity,timestamp\n" + b"1,A,2024-01-01T00:00:00Z\n" * 5000
    with pytest.raises(OSError):
        await client.post(
            "/api/v1/event-logs/upload",
            headers=auth_header(token),
            data={"project_id": project_id},
            files={"file": ("big.csv", body, "text/csv")},
        )
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []


def test_disk_full_detection():
    from app.services.infra.upload_files import is_disk_full

    assert is_disk_full(OSError(errno.ENOSPC, "full"))
    assert is_disk_full(OSError(errno.EDQUOT, "quota"))
    assert not is_disk_full(OSError(errno.EIO, "io"))
    assert not is_disk_full(ValueError("no"))


