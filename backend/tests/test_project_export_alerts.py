"""Project export must work for projects that have alerts.

The exporter read ``Alert.description``, a column that doesn't exist, so
exporting any project with an alert returned a 500.
"""

import uuid

from app.models import Alert, EventLog, Project
from app.models.alert import AlertCondition
from tests.conftest import auth_header


async def test_export_project_with_alert(client, db_session, make_user):
    user, token = await make_user()
    project = Project(id=uuid.uuid4(), name="With alert", created_by=user.id)
    log = EventLog(id=uuid.uuid4(), project_id=project.id, name="log.csv")
    db_session.add_all([project, log])
    await db_session.flush()
    db_session.add(Alert(
        project_id=project.id, event_log_id=log.id, name="Slow cases",
        metric="avg_case_duration", condition=AlertCondition.gt, threshold=10.0,
        created_by=user.id,
    ))
    await db_session.commit()

    r = await client.get(f"/api/v1/projects/{project.id}/export", headers=auth_header(token))
    assert r.status_code == 200, r.text
    manifest = r.json()
    assert [a["name"] for a in manifest["alerts"]] == ["Slow cases"]
    assert manifest["alerts"][0]["metric"] == "avg_case_duration"
