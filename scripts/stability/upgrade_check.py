"""Upgrade check: records an old install must carry over.

Two steps around an upgrade:

    # on the OLD version, after seed_stack.py
    python scripts/stability/upgrade_check.py seed /tmp/stack.json
    # upgrade (make upgrade), then
    python scripts/stability/upgrade_check.py verify /tmp/stack.json

`seed` adds v0.1.1-era records the upgrade has to migrate: a dashboard with
legacy widget types, shared; a Jira connector whose token v0.1.1 stores in
plain text; governance entries with and without a log; a capability; a log
version; an alert; and a team with an analyst teammate. It writes their ids
under "pre_upgrade" in the env file.

`verify` checks they survived and behave on the new version. It refreshes
env["token"] so client_check.py can run afterwards. v0.1.1 can't move a
project into a team through the API, so put the sepsis project in the team
(SQL or the new UI) before `verify` if you want the teammate checks to pass.
"""
from __future__ import annotations

import json
import secrets
import sys

import httpx

mode, path = sys.argv[1], sys.argv[2]
env = json.load(open(path))
API = env["base_url"] + "/api/v1"
c = httpx.Client(timeout=120)
SEPSIS, PROJ = env["logs"]["sepsis"], env["projects"]["sepsis"]


def login(email: str, pw: str) -> str | None:
    r = c.post(API + "/auth/login/json", json={"email": email, "password": pw})
    return r.json().get("access_token") if r.status_code == 200 else None


def seed() -> None:
    H = {"Authorization": f"Bearer {login(env['email'], env['password']) or env['token']}"}

    def ok(r, what):
        if r.status_code not in (200, 201):
            raise SystemExit(f"{what}: {r.status_code} {r.text[:300]}")
        print(what, r.status_code)
        return r.json()

    out: dict = {}
    d = ok(c.post(API + "/dashboards", headers=H, json={"project_id": PROJ, "name": "Legacy ops board"}), "dashboard")
    widgets = [
        {"id": "w1", "type": "kpi", "title": "Total cases", "config": {"eventLogId": SEPSIS, "metric": "total_cases"},
         "position": {"x": 0, "y": 0, "w": 3, "h": 2}},
        {"id": "w2", "type": "variant_list", "title": "Top variants", "config": {"eventLogId": SEPSIS},
         "position": {"x": 3, "y": 0, "w": 6, "h": 4}},
        {"id": "w3", "type": "bottleneck_table", "title": "Slowest", "config": {"eventLogId": SEPSIS},
         "position": {"x": 0, "y": 4, "w": 6, "h": 4}},
        {"id": "w4", "type": "bar_chart", "title": "Activities", "config": {"eventLogId": SEPSIS},
         "position": {"x": 6, "y": 4, "w": 6, "h": 4}},
    ]
    ok(c.put(f"{API}/dashboards/{d['id']}", headers=H, json={"widgets": widgets, "is_shared": True}), "widgets + share")
    d = c.get(f"{API}/dashboards/{d['id']}", headers=H).json()
    out.update(dashboard=d["id"], share_token=d.get("share_token"))
    conn = ok(c.post(API + "/connectors", headers=H, json={
        "project_id": PROJ, "name": "Legacy Jira", "connector_type": "jira",
        "config": {"url": "https://example.atlassian.net", "email": "ops@example.com",
                   "api_token": "legacy-plaintext-token-123", "project_key": "OPS"}}), "jira connector")
    out["connector"] = conn["id"]
    ok(c.post(API + "/governance/entries", headers=H, json={"name": "Sepsis model v1", "event_log_id": SEPSIS}), "entry with log")
    ok(c.post(API + "/governance/entries", headers=H, json={"name": "Loose entry, no log"}), "entry without log")
    ok(c.post(API + "/governance/capabilities", headers=H, json={"name": "Triage", "linked_event_log_ids": [SEPSIS]}), "capability")
    ok(c.post(API + "/governance/log-versions", headers=H, json={"event_log_id": SEPSIS, "name": "baseline"}), "log version")
    al = ok(c.post(API + "/alerts", headers=H, json={
        "project_id": PROJ, "event_log_id": SEPSIS, "name": "Slow cases", "metric": "avg_case_duration",
        "condition": "gt", "threshold": 1e9, "notification_channel": "email"}), "alert")
    out["alert"] = al["id"]
    pw = secrets.token_urlsafe(16) + "A1!"
    mate = f"mate-{secrets.token_hex(3)}@example.com"
    # From v0.2.0 registration closes after the first admin. Open it for the
    # teammate and put the setting back afterwards.
    was = c.get(API + "/auth/registration", headers=H)
    reopened = was.status_code == 200 and not was.json().get("registration_open")
    if reopened:
        ok(c.put(API + "/auth/registration", headers=H, json={"registration_open": True, "default_role": "analyst"}), "open registration")
    ok(c.post(API + "/auth/register", json={"email": mate, "password": pw, "full_name": "Mate"}), "teammate")
    if reopened:
        ok(c.put(API + "/auth/registration", headers=H, json={"registration_open": False}), "close registration")
    team = ok(c.post(API + "/teams", headers=H, json={"name": "Ops"}), "team")
    ok(c.post(f"{API}/teams/{team['id']}/members", headers=H, json={"email": mate}), "team member")
    out.update(team=team["id"], mate_email=mate, mate_password=pw)
    env["pre_upgrade"] = out
    json.dump(env, open(path, "w"), indent=1)


def verify() -> None:
    pre = env["pre_upgrade"]
    results: list[bool] = []

    def check(ok, name, detail=""):
        results.append(bool(ok))
        print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)

    tok = login(env["email"], env["password"])
    check(bool(tok), "admin can still log in after upgrade")
    env["token"] = tok
    env.setdefault("dashboard", pre["dashboard"])
    json.dump(env, open(path, "w"), indent=1)
    H = {"Authorization": f"Bearer {tok}"}

    items = c.get(API + "/projects", headers=H).json()
    items = items if isinstance(items, list) else items.get("items", [])
    check(len(items) >= 2, "projects survived", f"{len(items)}")
    for name, log in env["logs"].items():
        check(c.get(f"{API}/mining/variants/{log}", headers=H).status_code == 200, f"log {name} still analyses")
    r = c.get(f"{API}/connectors/{pre['connector']}", headers=H)
    check(r.status_code == 200 and "legacy-plaintext-token-123" not in r.text, "legacy connector token is masked")
    r = c.get(f"{API}/dashboards/{pre['dashboard']}", headers=H)
    check(r.status_code == 200 and len(r.json().get("widgets", [])) == 4, "legacy dashboard and its 4 widgets survived")
    tokn = pre.get("share_token")
    if tokn:
        r = c.get(f"{API}/dashboards/shared/{tokn}")
        check(r.status_code == 200, "legacy share link still opens", str(r.status_code))
        bad = [w.get("type") for w in (r.json().get("widgets", []) if r.status_code == 200 else [])
               if c.post(f"{API}/dashboard-data/shared/{tokn}/widgets/{w['id']}", json={}).status_code != 200]
        check(not bad, "legacy shared widgets load", str(bad))
    names = {e["name"] for e in c.get(API + "/governance/entries", headers=H).json()}
    check({"Sepsis model v1", "Loose entry, no log"} <= names, "admin sees both governance entries")
    check(any(x["name"] == "Triage" for x in c.get(API + "/governance/capabilities", headers=H).json()), "capability survived")
    r = c.get(API + "/governance/log-versions", headers=H, params={"event_log_id": SEPSIS})
    check(r.status_code == 200 and any(x["name"] == "baseline" for x in r.json()), "log version survived")
    mt = login(pre["mate_email"], pre["mate_password"])
    check(bool(mt), "teammate can log in")
    HM = {"Authorization": f"Bearer {mt}"}
    check(c.get(f"{API}/mining/variants/{SEPSIS}", headers=HM).status_code == 200, "teammate reads the team log")
    names = {e["name"] for e in c.get(API + "/governance/entries", headers=HM).json()}
    check("Sepsis model v1" in names and "Loose entry, no log" not in names, "teammate sees the team's entry only", str(sorted(names)))
    r = c.post(API + "/dashboards", headers=HM, json={"project_id": PROJ, "name": "mate board"})
    check(r.status_code == 201, "teammate (analyst) can create a dashboard", str(r.status_code))
    r = c.get(API + "/alerts", headers=H, params={"project_id": PROJ})
    check(r.status_code == 200 and any(a["id"] == pre["alert"] for a in r.json()), "alert survived")
    r = c.get(f"{API}/projects/{PROJ}/export", headers=H)
    check(r.status_code == 200, "project export with an alert", str(r.status_code))
    print(f"\n{sum(results)}/{len(results)} passed")
    sys.exit(0 if all(results) else 1)


{"seed": seed, "verify": verify}[mode]()
