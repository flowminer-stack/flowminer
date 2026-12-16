"""Client-path check against a running FlowMiner stack, through nginx.

Runs what a self-hosting client relies on after an install or an upgrade:
the SPA headers, the core analyses, every dashboard widget kind, sharing,
the security fixes from the 2026-12 audit, tenant isolation, the viewer
role, and the stability fixes. Prints one line per check and exits
non-zero if any check fails.

    python scripts/stability/seed_stack.py --base-url http://localhost:3300 \\
        --out /tmp/stack.json --logs running,sepsis
    python scripts/stability/client_check.py /tmp/stack.json

The env file comes from seed_stack.py (base_url, email, password, token,
projects, logs, dashboard). It holds credentials, so keep it outside the
repo.
"""
from __future__ import annotations

import json
import re
import secrets
import sys
import time

import httpx

env = json.load(open(sys.argv[1]))
BASE = env["base_url"]
API = BASE + "/api/v1"
results: list[tuple[bool, str]] = []


def check(ok: bool, name: str, detail: str = "") -> None:
    results.append((ok, name))
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


c = httpx.Client(timeout=180)
login = c.post(API + "/auth/login/json", json={"email": env["email"], "password": env["password"]})
H = {"Authorization": f"Bearer {login.json().get('access_token') or env['token']}"}
SEPSIS, RUNNING = env["logs"]["sepsis"], env["logs"]["running"]
PROJ_SEPSIS = env["projects"]["sepsis"]


def timed(method: str, path: str, **kw):
    t = time.time()
    r = c.request(method, API + path, headers=H, **kw)
    return r, time.time() - t


# ── A. headers on the SPA ────────────────────────────────────────────────────
r = c.get(BASE + "/")
csp = r.headers.get("content-security-policy", "")
check(r.status_code == 200 and "default-src" in csp, "SPA sends a CSP", csp[:60])
check(r.headers.get("x-frame-options", "").upper() in ("DENY", "SAMEORIGIN"), "SPA sends X-Frame-Options")
check(r.headers.get("x-content-type-options") == "nosniff", "SPA sends nosniff")
check(r.headers.get("cache-control", "").lower().startswith("no-cache"), "index.html is not cached")
m = re.search(r'/assets/[^"\']+\.js', r.text)
if m:
    a = c.get(BASE + m.group(0), headers={"Accept-Encoding": "gzip"})
    check(a.headers.get("content-encoding") == "gzip", "JS is gzipped", a.headers.get("content-encoding"))
    cc = a.headers.get("cache-control", "")
    check("immutable" in cc or "max-age" in cc, "hashed assets are cached", cc)

# ── B. identity and health ───────────────────────────────────────────────────
me = c.get(API + "/auth/me", headers=H).json()
check(me.get("role") == "admin", "first registered user is admin", me.get("role"))
v = c.get(BASE + "/health").json().get("version")
check(v not in (None, "dev"), "health reports a real version", v)
body = c.get(BASE + "/health/ready").json()
check(all(isinstance(body.get(k), bool) for k in ("database", "redis") if k in body), "/health/ready returns booleans only", str(body)[:80])

# ── C. analyses ──────────────────────────────────────────────────────────────
for name, log in (("sepsis", SEPSIS), ("running", RUNNING)):
    r, dt = timed("POST", "/mining/discover", json={"event_log_id": log})
    check(r.status_code == 200, f"{name}: discover", f"{r.status_code} {dt:.1f}s")
    for path in ("variants", "bottlenecks", "statistics", "summary", "rework", "insights",
                 "cases", "quality", "performance-dfg", "temporal-profile", "drift", "filter-options"):
        r, dt = timed("GET", f"/mining/{path}/{log}")
        check(r.status_code == 200, f"{name}: {path}", f"{r.status_code} {dt:.1f}s")
    r, dt = timed("GET", f"/mining/export/{log}/csv?analysis=variants")
    check(r.status_code == 200 and len(r.content) > 100, f"{name}: export csv", f"{r.status_code} {dt:.1f}s")

r, dt = timed("GET", f"/mining/conformance/{SEPSIS}")
check(r.status_code == 200 and dt < 15 and r.json().get("method"), "sepsis conformance is fast and names its method",
      f"{r.status_code} {dt:.1f}s")
r, _ = timed("POST", f"/mining/conformance/{RUNNING}/alignment", json={})
check(r.status_code in (200, 201, 202), "alignment runs as a background job", f"{r.status_code}")
r, _ = timed("GET", f"/mining/conformance/{RUNNING}/alignment")
check(r.status_code == 200 and r.json().get("status"), "alignment job reports a status", f"{r.status_code}")
r, _ = timed("GET", f"/mining/drift/{SEPSIS}", params={"window": "month"})
n_win = len((r.json() if r.status_code == 200 else {}).get("windows") or [])
check(r.status_code == 200 and n_win > 0, "drift month window returns windows on sepsis", f"windows={n_win}")

cases = c.get(f"{API}/mining/cases/{SEPSIS}", headers=H, params={"limit": 10}).json()
ids = [x.get("case_id") or x.get("id") for x in (cases.get("cases") or cases.get("items") or [])][:10]
r = c.get(f"{API}/mining/statistics/{SEPSIS}", headers=H, params={"filters": json.dumps({"case_ids": ids})})
check(r.status_code == 200 and r.json().get("total_cases") == len(ids) == 10, "a filter narrows a GET analysis",
      f"{r.status_code} {r.json().get('total_cases') if r.status_code == 200 else ''}")
r = c.get(f"{API}/mining/statistics/{SEPSIS}", headers=H, params={"filters": json.dumps({"case_ids": ["no-such-case"]})})
check(r.status_code == 422 and "No cases match" in r.text, "a filter that matches nothing says so", f"{r.status_code}")

r = c.post(f"{API}/ai/chat", headers=H, json={"event_log_id": SEPSIS, "question": "What is the slowest step?", "stream": False})
check(r.status_code in (200, 503) and "You are" not in r.text, "AI chat never returns its raw prompt", f"{r.status_code} {r.text[:80]}")

# ── D. dashboard widget data, every kind ─────────────────────────────────────
PARAMS = {"kpi": {"metric": "median_case_duration"}, "trend": {"metric": "cases_started"}}
for kind in ("kpi", "trend", "activity_frequency", "resource_workload", "case_duration_histogram",
             "rework", "bottlenecks", "variants", "cases", "process_map"):
    r, dt = timed("POST", "/dashboard-data/widget", json={"event_log_id": SEPSIS, "kind": kind, "params": PARAMS.get(kind)})
    check(r.status_code == 200, f"widget {kind} (sepsis)", f"{r.status_code} {dt:.1f}s")
r, _ = timed("POST", "/dashboard-data/widget", json={"event_log_id": RUNNING, "kind": "conformance"})
check(r.status_code == 200, "widget conformance (running)", f"{r.status_code}")

# ── E. sharing ───────────────────────────────────────────────────────────────
DASH = env.get("dashboard")
if DASH:
    r = c.put(f"{API}/dashboards/{DASH}", headers=H, json={"is_shared": True})
    token = r.json().get("share_token") if r.status_code == 200 else None
    check(bool(token), "share dashboard", str(r.status_code))
    if token:
        r = c.get(f"{API}/dashboards/shared/{token}")
        widgets = r.json().get("widgets", []) if r.status_code == 200 else []
        check(r.status_code == 200 and widgets, "open shared dashboard without login", f"{len(widgets)} widgets")
        bad = [w.get("type") for w in widgets
               if c.post(f"{API}/dashboard-data/shared/{token}/widgets/{w['id']}", json={}).status_code != 200]
        check(not bad, "every shared widget loads", str(bad) if bad else f"{len(widgets)} ok")
        c.put(f"{API}/dashboards/{DASH}", headers=H, json={"is_shared": False})
        r = c.get(f"{API}/dashboards/shared/{token}")
        check(r.status_code in (403, 404), "unshared link stops working", str(r.status_code))


# ── F. security fixes, live ──────────────────────────────────────────────────
def create_connector(ctype: str, config: dict, name: str = "probe"):
    return c.post(API + "/connectors", headers=H, json={
        "project_id": PROJ_SEPSIS, "name": name, "connector_type": ctype, "config": config})


for path in ("/proc/self/environ", "../../../../etc/passwd"):
    r = create_connector("csv", {"file_path": path})
    check(r.status_code in (400, 403, 422), f"X-018 CSV connector refuses {path}", str(r.status_code))
for url in ("http://169.254.169.254/latest/meta-data/", "http://backend:8000/", "http://127.0.0.1:8000/"):
    r = create_connector("sap", {"mode": "odata", "base_url": url, "entity_set": "X"})
    check(r.status_code in (400, 403, 422), f"X-028/029 SAP connector refuses {url}", str(r.status_code))
r = c.post(API + "/etl", headers=H, json={"project_id": PROJ_SEPSIS, "name": "probe", "source_event_log_id": SEPSIS,
                                          "steps": [{"type": "join_table", "right_source": "/etc/passwd",
                                                     "left_on": "a", "right_on": "b"}]})
if r.status_code in (200, 201):
    pid = r.json()["id"]
    r2 = c.post(f"{API}/etl/{pid}/preview", headers=H, json={})
    check(r2.status_code in (400, 403, 422), "X-019 ETL join refuses a file path", str(r2.status_code))
    c.delete(f"{API}/etl/{pid}", headers=H)
else:
    check(r.status_code in (400, 403, 422), "X-019 ETL join refuses a file path", str(r.status_code))
r = create_connector("jira", {"url": "https://example.atlassian.net", "email": "ops@example.com",
                              "api_token": "tok-should-not-come-back", "project_key": "OPS"}, name="jira-probe")
if r.status_code in (200, 201):
    cid = r.json()["id"]
    check("tok-should-not-come-back" not in c.get(f"{API}/connectors/{cid}", headers=H).text, "X-005 connector secret is not returned")
    c.delete(f"{API}/connectors/{cid}", headers=H)
else:
    check(False, "X-005 create jira connector for the masking check", f"{r.status_code} {r.text[:100]}")

# Registration is closed after the first admin unless the admin opens it (X-015).
pw = secrets.token_urlsafe(16) + "A1!"
u2 = f"tenant2-{secrets.token_hex(4)}@example.com"
reg = c.get(API + "/auth/registration").json()
r = c.post(API + "/auth/register", json={"email": u2, "password": pw, "full_name": "Tenant Two"})
if not reg.get("locked_by_env"):
    check(r.status_code in (403, 409) or reg.get("registration_open"), "X-015 registration is closed by default",
          f"{r.status_code} open={reg.get('registration_open')}")
    if r.status_code not in (200, 201):
        c.put(API + "/auth/registration", headers=H, json={"registration_open": True})
        r = c.post(API + "/auth/register", json={"email": u2, "password": pw, "full_name": "Tenant Two"})
        c.put(API + "/auth/registration", headers=H, json={"registration_open": False})
check(r.status_code in (200, 201), "second user can register once an admin opens registration", str(r.status_code))
t2 = c.post(API + "/auth/login/json", json={"email": u2, "password": pw}).json().get("access_token")
H2 = {"Authorization": f"Bearer {t2}"}
projects = c.get(API + "/projects", headers=H2).json()
pids = {p["id"] for p in (projects if isinstance(projects, list) else projects.get("items", []))}
check(PROJ_SEPSIS not in pids, "tenant 2 can't list tenant 1's project")
for path in (f"/mining/variants/{SEPSIS}", f"/event-logs/{SEPSIS}"):
    r = c.get(API + path, headers=H2)
    check(r.status_code in (403, 404), f"tenant 2 can't read {path.split('/')[1]}", str(r.status_code))
r = c.post(API + "/dashboard-data/widget", headers=H2, json={"event_log_id": SEPSIS, "kind": "kpi", "params": {"metric": "total_cases"}})
check(r.status_code in (403, 404), "tenant 2 can't read widget data", str(r.status_code))
r = c.post(f"{API}/ocel/convert/{SEPSIS}", headers=H2, json={"object_type_columns": ["org:group"]})
check(r.status_code in (403, 404), "X-001 tenant 2 can't convert tenant 1's log", str(r.status_code))

uid2 = c.get(API + "/auth/me", headers=H2).json()["id"]
r = c.put(f"{API}/users/{uid2}/role", headers=H, json={"role": "viewer"})
check(r.status_code == 200, "admin can make a user a viewer", str(r.status_code))
t2 = c.post(API + "/auth/login/json", json={"email": u2, "password": pw}).json().get("access_token")
H2 = {"Authorization": f"Bearer {t2}"}
r = c.post(API + "/projects", headers=H2, json={"name": "viewer project"})
check(r.status_code == 403, "X-004 viewer can't create a project", str(r.status_code))
r = c.post(API + "/dashboards", headers=H2, json={"project_id": PROJ_SEPSIS, "name": "x"})
check(r.status_code in (403, 404), "X-004 viewer can't create a dashboard", str(r.status_code))
check(c.get(API + "/auth/me", headers=H2).status_code == 200, "viewer can still read")

# A deactivated user is signed out at once (X-043 and session checks).
r = c.put(f"{API}/users/{uid2}/status", headers=H, json={"is_active": False})
if r.status_code == 200:
    check(c.get(API + "/auth/me", headers=H2).status_code in (401, 403), "a deactivated user's session ends", "")

failed = [n for ok, n in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} passed")
sys.exit(1 if failed else 0)
