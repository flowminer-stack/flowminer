"""GET /search must only return projects, logs and activities the caller can open.

It used to run unscoped queries, so any signed-in user could read the names of
every project, event log and activity on the instance by typing a few letters.
"""

import uuid

import pytest

from app.models import EventLog, Project, UserRole
from tests.conftest import auth_header


async def _seed(db_session, owner, *, project_name, log_name, activity):
    project_id = uuid.uuid4()
    db_session.add(Project(id=project_id, name=project_name, created_by=owner.id))
    db_session.add(
        EventLog(
            id=uuid.uuid4(),
            project_id=project_id,
            name=log_name,
            activities_list=[activity],
        )
    )
    await db_session.commit()
    return project_id


def _names(body):
    return {(r["type"], r["name"]) for r in body["results"]}


@pytest.mark.asyncio
async def test_search_hides_other_users_projects_logs_and_activities(db_session, make_user, client):
    owner, _ = await make_user()
    stranger, stranger_token = await make_user()
    tag = uuid.uuid4().hex[:8]
    await _seed(
        db_session,
        owner,
        project_name=f"secret-{tag}-project",
        log_name=f"secret-{tag}-log.csv",
        activity=f"secret-{tag}-activity",
    )

    r = await client.get(f"/api/v1/search?q=secret-{tag}", headers=auth_header(stranger_token))
    assert r.status_code == 200
    assert r.json()["results"] == []


@pytest.mark.asyncio
async def test_search_returns_own_and_team_projects(db_session, make_user, client):
    team_id = uuid.uuid4()
    owner, owner_token = await make_user(team_id=team_id)
    teammate, teammate_token = await make_user(team_id=team_id)
    tag = uuid.uuid4().hex[:8]
    project_id = uuid.uuid4()
    db_session.add(
        Project(id=project_id, name=f"team-{tag}-project", created_by=owner.id, team_id=team_id)
    )
    db_session.add(
        EventLog(
            id=uuid.uuid4(),
            project_id=project_id,
            name=f"team-{tag}-log.csv",
            activities_list=[f"team-{tag}-activity"],
        )
    )
    await db_session.commit()

    expected = {
        ("project", f"team-{tag}-project"),
        ("event_log", f"team-{tag}-log.csv"),
        ("activity", f"team-{tag}-activity"),
    }
    for token in (owner_token, teammate_token):
        r = await client.get(f"/api/v1/search?q=team-{tag}", headers=auth_header(token))
        assert r.status_code == 200
        assert _names(r.json()) == expected


@pytest.mark.asyncio
async def test_admin_search_sees_everything(db_session, make_user, client):
    owner, _ = await make_user()
    admin, admin_token = await make_user(role=UserRole.admin)
    tag = uuid.uuid4().hex[:8]
    await _seed(
        db_session,
        owner,
        project_name=f"adm-{tag}-project",
        log_name=f"adm-{tag}-log.csv",
        activity=f"adm-{tag}-activity",
    )

    r = await client.get(f"/api/v1/search?q=adm-{tag}", headers=auth_header(admin_token))
    assert r.status_code == 200
    assert len(r.json()["results"]) == 3
