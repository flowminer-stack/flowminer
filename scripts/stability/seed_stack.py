"""Seed a throwaway FlowMiner stack for stability testing.

Registers a first user (who becomes admin), creates one project per log,
uploads and maps the logs, waits until the worker has computed their stats,
and creates a dashboard from a template on the first log. Writes ids, the
generated password and a JWT to --out, which should live outside the repo.

    python scripts/stability/seed_stack.py --base-url http://localhost:3100 \\
        --out /tmp/stab-env.json --logs running,farm,bpic \\
        --bpic /path/to/bpic2019_p2p.csv

Only standard HTTP calls, the same ones the UI makes. Needs httpx.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import secrets
import sys
import time

import httpx

REPO = pathlib.Path(__file__).resolve().parents[2]
EXAMPLES = REPO / "docs" / "examples"

# name -> (file, column mapping)
LOGS = {
    "running": (
        EXAMPLES / "running-example.csv",
        {
            "case_id_column": "case:concept:name",
            "activity_column": "concept:name",
            "timestamp_column": "time:timestamp",
            "resource_column": "org:resource",
            "cost_column": "Costs",
        },
    ),
    "farm": (
        EXAMPLES / "farm_payments.csv",
        {
            "case_id_column": "case_id",
            "activity_column": "activity",
            "timestamp_column": "timestamp",
            "resource_column": "resource",
            "additional_columns": ["department", "amount_applied"],
        },
    ),
    "bpic": (
        None,  # path comes from --bpic
        {
            "case_id_column": "case_id",
            "activity_column": "activity",
            "timestamp_column": "timestamp",
            "resource_column": "resource",
            "additional_columns": ["purchasing_document"],
        },
    ),
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--logs", default="running,farm")
    ap.add_argument("--bpic", help="uncompressed bpic2019_p2p.csv")
    ap.add_argument("--email", default="stab-admin@example.com")
    ap.add_argument("--template", default=None, help="dashboard template id")
    args = ap.parse_args()

    api = args.base_url.rstrip("/") + "/api/v1"
    c = httpx.Client(timeout=900)
    password = "Stab-" + secrets.token_urlsafe(12)

    r = c.post(f"{api}/auth/register", json={"email": args.email, "password": password, "full_name": "Stability Admin"})
    if r.status_code not in (200, 201):
        print("register failed", r.status_code, r.text[:200], file=sys.stderr)
        return 1
    r = c.post(f"{api}/auth/login/json", json={"email": args.email, "password": password})
    r.raise_for_status()
    token = r.json()["access_token"]
    h = {"Authorization": f"Bearer {token}"}

    out: dict = {"base_url": args.base_url, "email": args.email, "password": password, "token": token,
                 "projects": {}, "logs": {}, "timings": {}}
    for name in [n.strip() for n in args.logs.split(",") if n.strip()]:
        path, mapping = LOGS[name]
        if name == "bpic":
            path = pathlib.Path(args.bpic)
        r = c.post(f"{api}/projects", json={"name": f"stab {name}"}, headers=h)
        r.raise_for_status()
        pid = r.json()["id"]
        out["projects"][name] = pid
        t0 = time.time()
        with open(path, "rb") as fh:
            r = c.post(f"{api}/event-logs/upload", data={"project_id": pid}, files={"file": (path.name, fh)}, headers=h)
        r.raise_for_status()
        lid = r.json()["id"]
        t_up = time.time() - t0
        r = c.post(f"{api}/event-logs/{lid}/column-mapping", json=mapping, headers=h)
        r.raise_for_status()
        # Stats are computed by the worker; poll until they land.
        deadline = time.time() + 900
        cases = None
        while time.time() < deadline:
            cases = c.get(f"{api}/event-logs/{lid}", headers=h).json().get("total_cases")
            if cases:
                break
            time.sleep(2)
        out["logs"][name] = lid
        out["timings"][name] = {"upload_s": round(t_up, 1), "ready_s": round(time.time() - t0, 1), "cases": cases}
        print(name, lid, out["timings"][name], flush=True)

    first = next(iter(out["logs"].values()), None)
    if first:
        templates = c.get(f"{api}/dashboards/templates", headers=h).json()
        items = templates if isinstance(templates, list) else templates.get("templates", [])
        tid = args.template or (items[0]["id"] if items else None)
        if tid:
            first_name = next(iter(out["logs"]))
            r = c.post(f"{api}/dashboards/from-template",
                       json={"template_id": tid, "event_log_id": first,
                             "project_id": out["projects"][first_name]}, headers=h)
            print("dashboard from template", tid, r.status_code)
            if r.status_code < 300:
                out["dashboard"] = r.json()["id"]
                out["dashboard_template"] = tid
    pathlib.Path(args.out).write_text(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
