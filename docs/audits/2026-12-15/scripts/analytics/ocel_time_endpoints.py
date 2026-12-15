"""Time every OCEL endpoint against a running FlowMiner stack.

Track 1 (analytics), OCEL area. Calls run one at a time and the script waits
for the backend to go quiet before each endpoint (helpers shared with
time_endpoints.py in this folder).

Cold means the first call on a freshly uploaded OCEL, so the result cache is
empty. Each OCEL sample is uploaded once per run (the upload itself is timed
too) into the project given by --project-id. Warm is N further calls.

The two LLM routes (improvement-report/narrate and /explain) are not timed.
GET /report calls narrate internally; run this only when no LLM is configured
(check GET /system-settings/llm) so it makes no external calls.

Usage:
    python ocel_time_endpoints.py --tokens /path/tokens.json \
        --project-id <uuid> --out ocel_timing.jsonl
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

import httpx
import numpy as np

sys.dont_write_bytecode = True  # keep __pycache__ out of the audit folder
sys.path.insert(0, str(Path(__file__).resolve().parent))
from time_endpoints import backend_stats, cache_keys, wait_idle  # noqa: E402

REPO = Path(__file__).resolve().parents[5]
SAMPLES = {
    "container_logistics": {
        "file": REPO / "docs/examples/container_logistics.json",
        "feature_type": "Container",
        "flatten_type": "Container",
        "state": {"state_column": "Status", "object_type": "Container", "persist": "false"},
    },
    "order_management": {
        "file": REPO / "docs/examples/sample-order-management.jsonocel",
        "feature_type": "order",
        "flatten_type": "order",
        "state": {"state_column": "status", "persist": "false"},
    },
}


def specs(sample: dict) -> list[dict]:
    L = "{ocel}"
    rows = [
        ("summary", "GET", f"/ocel/{L}/summary", None),
        ("discover (OC-DFG)", "GET", f"/ocel/{L}/discover", None),
        ("object-interactions", "GET", f"/ocel/{L}/object-interactions", None),
        ("object-lifecycle", "GET", f"/ocel/{L}/object-lifecycle", None),
        ("activity-object-types", "GET", f"/ocel/{L}/activity-object-types", None),
        ("oc-petri-net", "GET", f"/ocel/{L}/oc-petri-net", None),
        ("objects-graph interaction", "GET", f"/ocel/{L}/objects-graph", {"graph_type": "object_interaction"}),
        ("objects-graph descendants", "GET", f"/ocel/{L}/objects-graph", {"graph_type": "object_descendants"}),
        ("objects-graph inheritance", "GET", f"/ocel/{L}/objects-graph", {"graph_type": "object_inheritance"}),
        ("objects-graph cobirth", "GET", f"/ocel/{L}/objects-graph", {"graph_type": "object_cobirth"}),
        ("objects-graph codeath", "GET", f"/ocel/{L}/objects-graph", {"graph_type": "object_codeath"}),
        ("features", "GET", f"/ocel/{L}/features/{sample['feature_type']}", None),
        ("temporal-summary", "GET", f"/ocel/{L}/temporal-summary", None),
        ("connected-components", "GET", f"/ocel/{L}/connected-components", None),
        ("insights", "GET", f"/ocel/{L}/insights", None),
        ("improvement-report", "GET", f"/ocel/{L}/improvement-report", None),
        ("report (html)", "GET", f"/ocel/{L}/report", None),
        ("opera-performance", "GET", f"/ocel/{L}/opera-performance", None),
        ("state-aware (persist=false)", "POST", f"/ocel/{L}/state-aware", sample["state"]),
        ("flatten", "POST", f"/ocel/{L}/flatten/{sample['flatten_type']}", None),
    ]
    return [dict(name=n, method=m, path=p, params=q) for n, m, p, q in rows]


def call(client, base, method, path, params, timeout, **kw):
    t0 = time.perf_counter()
    try:
        r = client.request(method, base + path, params=params, timeout=timeout, **kw)
        dt = time.perf_counter() - t0
        detail = ""
        if r.status_code >= 400:
            try:
                detail = str(r.json().get("detail"))[:200]
            except Exception:
                detail = r.text[:200]
        body = None
        if r.headers.get("content-type", "").startswith("application/json"):
            body = r.json()
        return {"status": r.status_code, "seconds": dt, "bytes": len(r.content), "detail": detail}, body
    except httpx.TimeoutException:
        return {"status": "timeout", "seconds": time.perf_counter() - t0, "bytes": 0, "detail": f">{timeout}s"}, None


def summarise(warm: list[dict]) -> dict:
    secs = [w["seconds"] for w in warm if w["status"] == 200]
    return {
        "n": len(warm), "ok": len(secs), "statuses": sorted({str(w["status"]) for w in warm}),
        "p50": round(float(np.percentile(secs, 50)), 3) if secs else None,
        "p95": round(float(np.percentile(secs, 95)), 3) if secs else None,
        "mean": round(statistics.mean(secs), 3) if secs else None,
    }


def timed(client, base, label, name, method, path, params, a, out, cache_id=None, **kw):
    idle = wait_idle()
    cpu_before, _ = backend_stats()
    before = cache_keys(cache_id) if cache_id else set()
    cold, body = call(client, base, method, path, params, a.timeout, **kw)
    _, mem = backend_stats()
    after = cache_keys(cache_id) if cache_id else set()
    rec = {"label": label, "endpoint": name, "method": method, "path": path, "idle_wait_s": round(idle, 1),
           "cpu_before": cpu_before, "cold": cold, "mem_after_cold_mib": round(mem),
           "new_cache_keys": sorted(k.split(":")[3] for k in after - before)}
    warm = []
    if cold["status"] == "timeout":
        rec["server_finish_wait_s"] = round(wait_idle(max_wait=600), 1)
    if cold["status"] == "timeout" or (isinstance(cold["status"], int) and cold["status"] < 500):
        for _ in range(a.warm):
            warm.append(call(client, base, method, path, params, a.timeout, **kw)[0])
    rec["warm"] = summarise(warm)
    out.write(json.dumps(rec) + "\n")
    out.flush()
    print(f"{label:20} {name:30} cold={cold['status']} {cold['seconds']:7.2f}s warm p50={rec['warm']['p50']} "
          f"p95={rec['warm']['p95']} {cold['detail'][:90]}", file=sys.stderr, flush=True)
    return cold, body


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:3000")
    ap.add_argument("--tokens", required=True)
    ap.add_argument("--role", default="admin")
    ap.add_argument("--project-id", required=True)
    ap.add_argument("--warm", type=int, default=3)
    ap.add_argument("--timeout", type=float, default=120.0)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    token = json.loads(Path(a.tokens).read_text())[a.role]
    base = a.base.rstrip("/") + "/api/v1"
    client = httpx.Client(headers={"Authorization": f"Bearer {token}"})
    out = open(a.out, "a")
    for label, sample in SAMPLES.items():
        path: Path = sample["file"]
        wait_idle()
        t0 = time.perf_counter()
        with open(path, "rb") as fh:
            r = client.post(base + "/ocel/upload", files={"file": (path.name, fh.read(), "application/json")},
                            data={"project_id": a.project_id}, timeout=a.timeout)
        up_s = time.perf_counter() - t0
        up = r.json() if r.status_code == 201 else {}
        out.write(json.dumps({"label": label, "endpoint": "upload", "method": "POST", "path": "/ocel/upload",
                              "cold": {"status": r.status_code, "seconds": up_s, "bytes": len(r.content),
                                       "detail": "" if r.status_code == 201 else r.text[:200]},
                              "warm": summarise([]), "ocel_id": up.get("id")}) + "\n")
        print(f"{label:20} upload {r.status_code} {up_s:.2f}s id={up.get('id')}", file=sys.stderr, flush=True)
        if r.status_code != 201:
            continue
        oid = up["id"]
        flat_id = None
        for s in specs(sample):
            cold, body = timed(client, base, label, s["name"], s["method"], s["path"].replace("{ocel}", oid),
                               s["params"], a, out, cache_id=oid)
            if s["name"] == "flatten" and body:
                flat_id = body.get("event_log_id")
        # Flatten-then-analyse: standard endpoints on the flattened log.
        if flat_id:
            for name, method, path, kw in [
                ("flat: statistics", "GET", f"/mining/statistics/{flat_id}", {}),
                ("flat: variants", "GET", f"/mining/variants/{flat_id}", {}),
                ("flat: discover dfg", "POST", "/mining/discover", {"json": {"event_log_id": flat_id, "algorithm": "dfg"}}),
                ("flat: bottlenecks", "GET", f"/mining/bottlenecks/{flat_id}", {}),
            ]:
                timed(client, base, label, name, method, path, None, a, out, cache_id=flat_id, **kw)


if __name__ == "__main__":
    main()
