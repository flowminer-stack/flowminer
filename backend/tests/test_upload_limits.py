"""Upload size caps, safe staging names and decompressed-size caps (X-026, X-027)."""

from __future__ import annotations

import io
import os
import zipfile

import pandas as pd
import pytest

from app.config import settings
from tests.conftest import auth_header
from tests.dashboard_helpers import make_project


@pytest.fixture
def upload_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    return tmp_path


async def test_ocel_upload_stops_at_the_size_limit(client, make_user, upload_dir, monkeypatch):
    _, token = await make_user()
    project_id = await make_project(client, token)
    monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE", 64)
    r = await client.post("/api/v1/ocel/upload", headers=auth_header(token),
                          data={"project_id": project_id},
                          files={"file": ("big.jsonocel", b"{" + b" " * 200 + b"}", "application/json")})
    assert r.status_code == 413
    leftovers = [p for p in (upload_dir / project_id).iterdir()] if (upload_dir / project_id).exists() else []
    assert leftovers == [], "the partial upload stayed on disk"


async def test_upload_raw_returns_a_name_and_builds_from_it(client, make_user, upload_dir):
    _, token = await make_user()
    project_id = await make_project(client, token)
    h = auth_header(token)
    csv = b"order,created,shipped\n1,2024-01-01,2024-01-02\n2,2024-01-03,2024-01-05\n"
    up = await client.post("/api/v1/log-builder/upload-raw", headers=h,
                           files={"file": ("../My Orders (v2).csv", csv, "text/csv")})
    assert up.status_code == 200, up.text
    ref = up.json()["staging_path"]
    assert "/" not in ref and str(upload_dir) not in up.text
    assert ref.endswith("_My_Orders_v2_.csv") or ref.endswith("_My_Orders_v2.csv")
    assert (upload_dir / "_builder_staging" / ref).is_file()

    built = await client.post("/api/v1/log-builder/build", headers=h, json={
        "project_id": project_id, "name": "orders", "staging_path": ref,
        "case_id_column": "order",
        "events": [{"activity_name": "Created", "timestamp_column": "created"},
                   {"activity_name": "Shipped", "timestamp_column": "shipped"}]})
    assert built.status_code == 201, built.text
    assert not (upload_dir / "_builder_staging" / ref).exists(), "staging file not cleaned up"


@pytest.mark.parametrize("raw", ["../../etc/passwd", "/etc/passwd", "a\x00b"])
async def test_staging_references_stay_inside_the_staging_dir(client, make_user, upload_dir, raw):
    _, token = await make_user()
    project_id = await make_project(client, token)
    r = await client.post("/api/v1/log-builder/build", headers=auth_header(token), json={
        "project_id": project_id, "name": "x", "staging_path": raw, "case_id_column": "a",
        "events": [{"activity_name": "A", "timestamp_column": "t"}]})
    assert r.status_code == 400


def test_safe_filename():
    from app.services.infra.uploads import safe_filename

    assert safe_filename("../../../../escape.csv") == "escape.csv"
    assert safe_filename("..\\..\\win.csv") == "win.csv"
    assert safe_filename("rapport été.xlsx") == "rapport_t_.xlsx"
    assert safe_filename("...") == "upload"
    assert safe_filename(".env") == "env"
    assert len(safe_filename("a" * 500 + ".csv")) == 120


def _xlsx_bomb(path, declared_bytes: int) -> None:
    """An xlsx whose single sheet expands to ``declared_bytes`` of zeros."""
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as z:
        with z.open("xl/worksheets/sheet1.xml", "w", force_zip64=True) as f:
            block = b"0" * (1024 * 1024)
            for _ in range(declared_bytes // len(block)):
                f.write(block)


def test_xlsx_over_the_decompressed_cap_is_refused(tmp_path, monkeypatch):
    from app.services.infra.uploads import check_decompressed_size

    path = tmp_path / "bomb.xlsx"
    _xlsx_bomb(path, 4 * 1024 * 1024)
    assert path.stat().st_size < 64 * 1024
    monkeypatch.setenv("FLOWMINER_MAX_DECOMPRESSED_BYTES", str(1024 * 1024))
    with pytest.raises(ValueError, match="expands"):
        check_decompressed_size(str(path))


def test_parquet_over_the_decompressed_cap_is_refused(tmp_path, monkeypatch):
    from app.services.infra.uploads import check_decompressed_size

    path = tmp_path / "zeros.parquet"
    pd.DataFrame({"x": [0] * 200_000}).to_parquet(path, compression="zstd")
    monkeypatch.setenv("FLOWMINER_MAX_DECOMPRESSED_BYTES", str(64 * 1024))
    with pytest.raises(ValueError, match="expands"):
        check_decompressed_size(str(path))
    monkeypatch.delenv("FLOWMINER_MAX_DECOMPRESSED_BYTES")
    check_decompressed_size(str(path))


async def test_upload_raw_refuses_an_xlsx_bomb(client, make_user, upload_dir, monkeypatch):
    _, token = await make_user()
    path = upload_dir / "bomb.xlsx"
    _xlsx_bomb(path, 4 * 1024 * 1024)
    monkeypatch.setenv("FLOWMINER_MAX_DECOMPRESSED_BYTES", str(1024 * 1024))
    r = await client.post("/api/v1/log-builder/upload-raw", headers=auth_header(token),
                          files={"file": ("bomb.xlsx", io.BytesIO(path.read_bytes()), "application/octet-stream")})
    assert r.status_code == 400 and "expands" in r.text
    assert os.listdir(upload_dir / "_builder_staging") == []
