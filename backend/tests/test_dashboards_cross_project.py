"""Dashboard templates, cross-project dashboards and dashboard email reports."""

import uuid

import pytest

from app.models import UserRole
from app.services.dashboard_metrics import widget_to_request
from tests.conftest import auth_header
from tests.dashboard_helpers import make_log, make_project
from tests.dashboard_helpers import kpi_period_arithmetic  # noqa: F401  (fixture)

NAMED_TEMPLATES = {"process-overview", "order-to-cash", "procure-to-pay", "itsm-incidents"}


# ─── templates ───────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_templates_route(client, make_user):
    _user, token = await make_user()
    r = await client.get("/api/v1/dashboards/templates", headers=auth_header(token))
    assert r.status_code == 200, r.text
    templates = r.json()
    assert NAMED_TEMPLATES <= {t["id"] for t in templates}
    for t in templates:
        assert t["name"] and t["description"] and t["category"]
        cells = set()
        for w in t["widgets"]:
            assert {"type", "title", "config", "position"} <= set(w)
            assert "eventLogId" not in w["config"]
            assert widget_to_request(w) is not None
            assert widget_to_request(w)[0] == w["config"]["kind"]
            pos = w["position"]
            assert 0 <= pos["x"] and pos["x"] + pos["w"] <= 12
            for x in range(pos["x"], pos["x"] + pos["w"]):
                for y in range(pos["y"], pos["y"] + pos["h"]):
                    assert (x, y) not in cells, f"{t['id']}: widgets overlap at {(x, y)}"
                    cells.add((x, y))


@pytest.mark.asyncio
async def test_templates_require_auth(client):
    r = await client.get("/api/v1/dashboards/templates")
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_from_template_binds_log(client, db_session, make_user, tmp_path):
    _user, token = await make_user()
    project_id = await make_project(client, token)
    log_id = await make_log(db_session, project_id, tmp_path)
    r = await client.post(
        "/api/v1/dashboards/from-template",
        json={"template_id": "order-to-cash", "project_id": project_id, "event_log_id": log_id},
        headers=auth_header(token),
    )
    assert r.status_code == 201, r.text
    dash = r.json()
    assert dash["name"] == "Order to cash: log.csv"  # names the log it reads (M-018)
    assert dash["project_id"] == project_id
    assert dash["layout"] == {"filters": None, "refresh_interval_s": 0}
    assert len(dash["widgets"]) >= 8
    assert all(w["config"]["eventLogId"] == log_id for w in dash["widgets"])
    assert len({w["id"] for w in dash["widgets"]}) == len(dash["widgets"])

    # Every widget of the new dashboard returns data.
    for w in dash["widgets"]:
        kind, params = widget_to_request(w)
        r = await client.post(
            "/api/v1/dashboard-data/widget",
            json={"event_log_id": log_id, "kind": kind, "params": params},
            headers=auth_header(token),
        )
        assert r.status_code == 200, (w["type"], r.text)


@pytest.mark.asyncio
async def test_from_template_checks(client, db_session, make_user, tmp_path):
    _user, token = await make_user()
    project_id = await make_project(client, token)
    other_project = await make_project(client, token, "Second")
    other_log = await make_log(db_session, other_project, tmp_path)

    r = await client.post(
        "/api/v1/dashboards/from-template",
        json={"template_id": "nope", "project_id": project_id, "event_log_id": other_log},
        headers=auth_header(token),
    )
    assert r.status_code == 404, r.text

    # A project dashboard must use that project's log.
    r = await client.post(
        "/api/v1/dashboards/from-template",
        json={"template_id": "process-overview", "project_id": project_id, "event_log_id": other_log},
        headers=auth_header(token),
    )
    assert r.status_code == 400, r.text

    # Cross-project dashboards may use any log the caller can read.
    r = await client.post(
        "/api/v1/dashboards/from-template",
        json={"template_id": "process-overview", "project_id": None, "event_log_id": other_log,
              "name": "Everything"},
        headers=auth_header(token),
    )
    assert r.status_code == 201, r.text
    assert r.json()["project_id"] is None
    assert r.json()["name"] == "Everything"

    _stranger, stranger_token = await make_user()
    r = await client.post(
        "/api/v1/dashboards/from-template",
        json={"template_id": "process-overview", "project_id": None, "event_log_id": other_log},
        headers=auth_header(stranger_token),
    )
    assert r.status_code == 404, r.text


# ─── cross-project dashboards ────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_cross_project_dashboard_access(client, make_user):
    owner, owner_token = await make_user()
    _other, other_token = await make_user()
    _admin, admin_token = await make_user(role=UserRole.admin)

    r = await client.post(
        "/api/v1/dashboards", json={"project_id": None, "name": "Portfolio"},
        headers=auth_header(owner_token),
    )
    assert r.status_code == 201, r.text
    dash = r.json()
    assert dash["project_id"] is None
    url = f"/api/v1/dashboards/{dash['id']}"

    assert (await client.get(url, headers=auth_header(owner_token))).status_code == 200
    assert (await client.get(url, headers=auth_header(admin_token))).status_code == 200
    assert (await client.get(url, headers=auth_header(other_token))).status_code == 404
    r = await client.put(url, json={"name": "Hijack"}, headers=auth_header(other_token))
    assert r.status_code == 404
    assert (await client.delete(url, headers=auth_header(other_token))).status_code == 404
    r = await client.put(url, json={"name": "Portfolio 2"}, headers=auth_header(owner_token))
    assert r.status_code == 200 and r.json()["name"] == "Portfolio 2"

    listed = lambda r: {d["id"] for d in r.json()}  # noqa: E731
    assert dash["id"] in listed(await client.get("/api/v1/dashboards", headers=auth_header(owner_token)))
    assert dash["id"] in listed(await client.get("/api/v1/dashboards", headers=auth_header(admin_token)))
    assert dash["id"] not in listed(await client.get("/api/v1/dashboards", headers=auth_header(other_token)))

    # Version history follows the same rule.
    r = await client.get(f"/api/v1/versions/dashboard/{dash['id']}", headers=auth_header(other_token))
    assert r.status_code == 404
    r = await client.get(f"/api/v1/versions/dashboard/{dash['id']}", headers=auth_header(owner_token))
    assert r.status_code == 200


@pytest.mark.asyncio
async def test_project_dashboards_keep_project_rule(client, make_user):
    _owner, owner_token = await make_user()
    _other, other_token = await make_user()
    project_id = await make_project(client, owner_token)
    r = await client.post(
        "/api/v1/dashboards", json={"project_id": project_id, "name": "Ops"},
        headers=auth_header(owner_token),
    )
    assert r.status_code == 201
    dash_id = r.json()["id"]
    assert (await client.get(f"/api/v1/dashboards/{dash_id}", headers=auth_header(other_token))).status_code == 404
    r = await client.post(
        "/api/v1/dashboards", json={"project_id": project_id, "name": "Sneaky"},
        headers=auth_header(other_token),
    )
    assert r.status_code == 404


# ─── scheduled dashboard reports ─────────────────────────────────────────────


@pytest.mark.asyncio
async def test_scheduled_report_for_cross_project_dashboard(client, make_user):
    _owner, owner_token = await make_user()
    _other, other_token = await make_user()
    r = await client.post(
        "/api/v1/dashboards", json={"project_id": None, "name": "Weekly"},
        headers=auth_header(owner_token),
    )
    dash_id = r.json()["id"]

    r = await client.post(
        "/api/v1/scheduled-reports",
        json={"dashboard_id": dash_id, "name": "Monday mail", "email_recipients": ["a@example.com"]},
        headers=auth_header(owner_token),
    )
    assert r.status_code == 201, r.text
    report = r.json()
    assert report["dashboard_id"] == dash_id
    assert report["project_id"] is None and report["event_log_id"] is None

    url = f"/api/v1/scheduled-reports/{report['id']}"
    assert (await client.get(url, headers=auth_header(owner_token))).status_code == 200
    assert (await client.get(url, headers=auth_header(other_token))).status_code == 404
    r = await client.get("/api/v1/scheduled-reports", headers=auth_header(owner_token))
    assert report["id"] in {x["id"] for x in r.json()}
    r = await client.get("/api/v1/scheduled-reports", headers=auth_header(other_token))
    assert report["id"] not in {x["id"] for x in r.json()}

    # The dashboard_id filter narrows the list but keeps the visibility rules.
    r = await client.get(
        f"/api/v1/scheduled-reports?dashboard_id={dash_id}", headers=auth_header(owner_token)
    )
    assert [x["id"] for x in r.json()] == [report["id"]]
    r = await client.get(
        f"/api/v1/scheduled-reports?dashboard_id={dash_id}", headers=auth_header(other_token)
    )
    assert r.json() == []

    # Someone else's dashboard cannot be mailed out.
    r = await client.post(
        "/api/v1/scheduled-reports",
        json={"dashboard_id": dash_id, "name": "Steal"},
        headers=auth_header(other_token),
    )
    assert r.status_code == 404, r.text


@pytest.mark.asyncio
async def test_scheduled_report_validation(client, db_session, make_user, tmp_path):
    _owner, token = await make_user()
    project_id = await make_project(client, token)
    log_id = await make_log(db_session, project_id, tmp_path)

    r = await client.post("/api/v1/scheduled-reports", json={"name": "Nothing"}, headers=auth_header(token))
    assert r.status_code == 400, r.text

    r = await client.post(
        "/api/v1/scheduled-reports",
        json={"project_id": project_id, "event_log_id": log_id, "name": "Log report"},
        headers=auth_header(token),
    )
    assert r.status_code == 201, r.text
    assert r.json()["dashboard_id"] is None
    assert r.json()["event_log_id"] == log_id

    r = await client.post(
        "/api/v1/dashboards", json={"project_id": project_id, "name": "P dash"},
        headers=auth_header(token),
    )
    dash_id = r.json()["id"]
    r = await client.post(
        "/api/v1/scheduled-reports",
        json={"dashboard_id": dash_id, "name": "Dash report"},
        headers=auth_header(token),
    )
    assert r.status_code == 201, r.text
    assert r.json()["project_id"] == project_id

    other_project = await make_project(client, token, "Elsewhere")
    r = await client.post(
        "/api/v1/scheduled-reports",
        json={"dashboard_id": dash_id, "project_id": other_project, "name": "Mismatch"},
        headers=auth_header(token),
    )
    assert r.status_code == 400, r.text


def test_dashboard_report_renders(tmp_path, kpi_period_arithmetic):
    """The worker's renderer on a sync SQLite session: KPIs, tables, filters, link."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    import app.models  # noqa: F401
    from app.database import Base
    from app.models import Dashboard, EventLog, Project, User
    from app.models.event_log import EventLogStatus
    from app.services.dashboard_report import render_dashboard_report
    from tests.dashboard_helpers import data_widget, write_log_csv

    engine = create_engine(f"sqlite:///{tmp_path / 'report.db'}")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()

    owner = User(id=uuid.uuid4(), email="o@example.com", password_hash="x", full_name="O",
                 role=UserRole.analyst, is_active=True)
    stranger = User(id=uuid.uuid4(), email="s@example.com", password_hash="x", full_name="S",
                    role=UserRole.analyst, is_active=True)
    project = Project(id=uuid.uuid4(), name="Mine", created_by=owner.id)
    foreign = Project(id=uuid.uuid4(), name="Theirs", created_by=stranger.id)

    def log(project_id):
        return EventLog(
            id=uuid.uuid4(), project_id=project_id, name="log.csv",
            file_path=write_log_csv(tmp_path), case_id_column="case", activity_column="activity",
            timestamp_column="timestamp", resource_column="resource", cost_column="cost",
            status=EventLogStatus.ready, log_type="standard",
        )

    own_log, foreign_log = log(project.id), log(foreign.id)
    dashboard = Dashboard(
        id=uuid.uuid4(), project_id=None, name="Ops <weekly>", created_by=owner.id,
        layout={"filters": {"activities_exclude": ["Z"]}},
        widgets=[
            data_widget("k1", str(own_log.id), params={"metric": "avg_case_duration"}),
            data_widget("k2", str(own_log.id), params={"metric": "sla_breach_rate"}),
            data_widget("bn", str(own_log.id), "bottleneck_table", "bottlenecks", {"limit": 3}),
            data_widget("rw", str(own_log.id), "rework", "rework", {}),
            data_widget("vl", str(foreign_log.id), "variant_list", "variants", {}),
            {"id": "t", "type": "text_note", "title": "Note", "config": {"text": "x"},
             "position": {"x": 0, "y": 9, "w": 2, "h": 2}},
        ],
    )
    session.add_all([owner, stranger, project, foreign, own_log, foreign_log, dashboard])
    session.commit()

    result = render_dashboard_report(session, dashboard)
    html = result["html"]
    assert result["kpis"] == 2 and result["tables"] == 3
    assert "Ops &lt;weekly&gt;" in html  # escaped
    assert "Cases without: Z" in html
    assert "5.8 days" in html  # avg case duration
    assert "40.0%" in html  # SLA breach rate
    assert "vs previous 5 days" in html
    assert "not available to the dashboard" in html  # foreign log blocked
    assert f"/dashboards/{dashboard.id}" in html
    session.close()
    engine.dispose()


def test_dashboard_link_uses_public_url(monkeypatch):
    """Report emails link to the full address when FLOWMINER_PUBLIC_URL is set."""
    from app.config import settings
    from app.services.dashboard_report import dashboard_link

    dashboard_id = uuid.uuid4()
    monkeypatch.setattr(settings, "PUBLIC_URL", "")
    assert dashboard_link(dashboard_id) == f"/dashboards/{dashboard_id}"
    monkeypatch.setattr(settings, "PUBLIC_URL", "https://flowminer.example.com/")
    assert dashboard_link(dashboard_id) == f"https://flowminer.example.com/dashboards/{dashboard_id}"
