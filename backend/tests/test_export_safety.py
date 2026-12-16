"""Exports are safe to open in a spreadsheet and follow the privacy settings.

X-021: cells that start with = + - @, tab or carriage return get an
apostrophe in every CSV export; numbers such as -5 stay numbers.
X-025: download and XES export pseudonymise what the privacy settings hide.
Changing the privacy settings clears the cached results of the project's logs.
"""

from __future__ import annotations

import io

import pandas as pd

from app.models import UserRole
from tests.conftest import auth_header
from tests.dashboard_helpers import make_log, make_project

HOSTILE = '=HYPERLINK("https://evil.example","open")'


def test_neutralise_cell_keeps_numbers():
    from app.services.infra.spreadsheet import neutralise_cell

    assert neutralise_cell("-5") == "-5"
    assert neutralise_cell("+3.25e4") == "+3.25e4"
    assert neutralise_cell(-5) == -5
    assert neutralise_cell("2024-01-01") == "2024-01-01"
    for hostile in ("=1+1", "+cmd", "-2+3", "@SUM(A1)", "\tx", "\rx"):
        assert neutralise_cell(hostile) == "'" + hostile


def _write_csv(directory, activity: str) -> str:
    path = directory / "hostile.csv"
    pd.DataFrame({
        "case": ["1", "1", "2"],
        "activity": ["A", activity, "A"],
        "timestamp": ["2024-01-01T00:00:00Z", "2024-01-02T00:00:00Z", "2024-01-03T00:00:00Z"],
        "resource": ["sara", "mike", "sara"],
        "amount": ["-5", "10", "-2.5"],
    }).to_csv(path, index=False)
    return str(path)


async def test_csv_download_neutralises_formulas(client, db_session, make_user, tmp_path):
    _, token = await make_user()
    project_id = await make_project(client, token)
    log_id = await make_log(db_session, project_id, tmp_path, name="hostile.csv",
                            file_path=_write_csv(tmp_path, HOSTILE))
    r = await client.get(f"/api/v1/event-logs/{log_id}/download", headers=auth_header(token))
    assert r.status_code == 200
    assert "attachment" in r.headers["content-disposition"]
    df = pd.read_csv(io.StringIO(r.text), dtype=str)
    assert df.loc[1, "activity"] == "'" + HOSTILE
    assert list(df["amount"]) == ["-5", "10", "-2.5"]
    assert list(df["resource"]) == ["sara", "mike", "sara"]


async def test_non_csv_download_is_byte_for_byte(client, db_session, make_user, tmp_path):
    _, token = await make_user()
    project_id = await make_project(client, token)
    path = tmp_path / "log.parquet"
    pd.DataFrame({"case": ["1"], "activity": [HOSTILE], "timestamp": ["2024-01-01"]}).to_parquet(path)
    log_id = await make_log(db_session, project_id, tmp_path, name="log.parquet", file_path=str(path))
    r = await client.get(f"/api/v1/event-logs/{log_id}/download", headers=auth_header(token))
    assert r.status_code == 200 and r.content == path.read_bytes()


async def _restricted_project(client, make_user, db_session, tmp_path, **privacy):
    admin, admin_token = await make_user(role=UserRole.admin)
    team_id = None
    from app.models import Team

    team = Team(name=f"privacy-{tmp_path.name}")
    db_session.add(team)
    await db_session.commit()
    team_id = team.id
    _, viewer_token = await make_user(role=UserRole.viewer, team_id=team_id)
    r = await client.post("/api/v1/projects", headers=auth_header(admin_token),
                          json={"name": "Private", "team_id": str(team_id)})
    assert r.status_code == 201, r.text
    project_id = r.json()["id"]
    log_id = await make_log(db_session, project_id, tmp_path, name="hostile.csv",
                            file_path=_write_csv(tmp_path, HOSTILE))
    r = await client.put(f"/api/v1/privacy/{project_id}", headers=auth_header(admin_token), json=privacy)
    assert r.status_code == 200, r.text
    return project_id, log_id, admin_token, viewer_token


async def test_redacted_download_matches_the_mining_pseudonyms(client, db_session, make_user, tmp_path):
    project_id, log_id, _, viewer = await _restricted_project(
        client, make_user, db_session, tmp_path, anonymize_resources=True)
    h = auth_header(viewer)
    dl = await client.get(f"/api/v1/event-logs/{log_id}/download", headers=h)
    xes = await client.get(f"/api/v1/event-logs/{log_id}/export/xes", headers=h)
    social = await client.get(f"/api/v1/mining/social-network/{log_id}", headers=h)
    assert dl.status_code == 200 and xes.status_code == 200 and social.status_code == 200
    assert "sara" not in dl.text and "mike" not in dl.text
    assert "sara" not in xes.text and "mike" not in xes.text
    df = pd.read_csv(io.StringIO(dl.text), dtype=str)
    assert df.loc[1, "activity"] == "'" + HOSTILE
    pseudonyms = set(df["resource"])
    assert all(p.startswith("anon_") for p in pseudonyms)
    assert all(p in social.text for p in pseudonyms), "download and mining use different pseudonyms"


async def test_ocel_download_is_refused_when_raw_data_is_hidden(client, db_session, make_user, tmp_path):
    from sqlalchemy import update

    from app.models import EventLog

    _, log_id, admin, viewer = await _restricted_project(
        client, make_user, db_session, tmp_path, viewer_sees_raw=False)
    import uuid

    await db_session.execute(update(EventLog).where(EventLog.id == uuid.UUID(log_id)).values(log_type="ocel"))
    await db_session.commit()
    refused = await client.get(f"/api/v1/event-logs/{log_id}/download", headers=auth_header(viewer))
    allowed = await client.get(f"/api/v1/event-logs/{log_id}/download", headers=auth_header(admin))
    assert refused.status_code == 403
    assert allowed.status_code == 200


async def test_privacy_change_clears_cached_results(client, db_session, make_user, tmp_path):
    project_id, log_id, admin, viewer = await _restricted_project(
        client, make_user, db_session, tmp_path, anonymize_resources=False)
    h = auth_header(viewer)
    before = await client.get(f"/api/v1/mining/social-network/{log_id}", headers=h)
    assert before.status_code == 200 and "sara" in before.text  # cached for the viewer role

    r = await client.put(f"/api/v1/privacy/{project_id}", headers=auth_header(admin),
                         json={"anonymize_resources": True})
    assert r.status_code == 200
    after = await client.get(f"/api/v1/mining/social-network/{log_id}", headers=h)
    assert after.status_code == 200
    assert "sara" not in after.text, "the cached raw result outlived the privacy change"
