"""Time every analytics endpoint against a running FlowMiner stack.

Track 1 of the 2026-12 improvement program. Calls run one at a time. Before
each endpoint the script waits until the backend container is idle, so a
request that timed out on the client (and keeps running in the server's
thread pool) does not distort the next measurement.

For each endpoint:
  * cold: the first call for this log, endpoint and params (the result cache
    is empty because the log was freshly uploaded for this run);
  * warm: N further calls (default 5), reported as p50 and p95.

A client timeout (default 120 s) is recorded as status "timeout". The script
then waits for the server to finish the work before taking warm samples.

Usage (tokens file is a JSON object {"admin": "<jwt>"}, kept outside the repo):

    python time_endpoints.py --base http://localhost:3000 \
        --tokens /path/tokens.json --log-id <uuid> --label sepsis \
        --csv docs/examples/sepsis.csv --case-col case_id --act-col activity \
        --ts-col timestamp --out results-sepsis.jsonl
"""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

BACKEND = "flowminer-backend-1"
REDIS = "flowminer-redis-1"
_REDIS_PW: str | None = None


def cache_keys(log_id: str) -> set[str]:
    """Result-cache keys for one log, read with redis-cli (read-only SCAN)."""
    global _REDIS_PW
    if not REDIS:
        return set()
    try:
        if _REDIS_PW is None:
            url = subprocess.run(["docker", "exec", BACKEND, "printenv", "REDIS_URL"],
                                 capture_output=True, text=True, timeout=30).stdout.strip()
            _REDIS_PW = url.split("://", 1)[1].split("@", 1)[0].split(":", 1)[-1] if "@" in url else ""
        cmd = ["docker", "exec", REDIS, "redis-cli", "--no-auth-warning"]
        if _REDIS_PW:
            cmd += ["-a", _REDIS_PW]
        cmd += ["--scan", "--pattern", f"flowminer:cache:{log_id}:*"]
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout
        return {line.strip() for line in out.splitlines() if line.strip()}
    except Exception:
        return set()


def backend_stats() -> tuple[float, float]:
    """Return (cpu_percent, mem_mib) of the backend container."""
    try:
        out = subprocess.run(
            ["docker", "stats", "--no-stream", "--format", "{{.CPUPerc}} {{.MemUsage}}", BACKEND],
            capture_output=True, text=True, timeout=30,
        ).stdout.strip()
        cpu_s, mem_s = out.split(" ", 1)
        cpu = float(cpu_s.rstrip("%"))
        mem = mem_s.split("/")[0].strip()
        num = float("".join(c for c in mem if c.isdigit() or c == "."))
        mib = num * 1024 if "GiB" in mem else num / 1024 if "KiB" in mem else num
        return cpu, mib
    except Exception:
        return -1.0, -1.0


def wait_idle(max_wait: float = 60, threshold: float = 40.0) -> float:
    """Block until backend CPU is under ``threshold`` twice in a row."""
    start = time.time()
    calm = 0
    while time.time() - start < max_wait:
        cpu, _ = backend_stats()
        calm = calm + 1 if 0 <= cpu < threshold else 0
        if calm >= 2:
            break
        time.sleep(2)
    return time.time() - start


def container_crashed() -> tuple[bool, bool]:
    """(stopped, oom_killed) for the watched backend container."""
    out = subprocess.run(
        ["docker", "inspect", BACKEND, "--format", "{{.State.Running}} {{.State.OOMKilled}}"],
        capture_output=True, text=True, timeout=30,
    ).stdout.split()
    if len(out) != 2:
        return False, False
    return out[0] != "true", out[1] == "true"


def restart_backend(base: str) -> None:
    """Start the watched container again and wait until it answers."""
    subprocess.run(["docker", "start", BACKEND], capture_output=True, timeout=60)
    for _ in range(60):
        try:
            if httpx.get(base + "/system/version", timeout=5).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(2)


def derive_placeholders(csv: str, case_col: str, act_col: str, ts_col: str, res_col: str | None) -> dict:
    usecols = [c for c in (case_col, act_col, ts_col, res_col) if c]
    df = pd.read_csv(csv, usecols=usecols, dtype={case_col: str, act_col: str})
    df[ts_col] = pd.to_datetime(df[ts_col], utc=True, format="mixed")
    df = df.sort_values([case_col, ts_col], kind="stable")
    acts = df[act_col].value_counts()
    nxt = df.groupby(case_col)[act_col].shift(-1)
    edges = pd.DataFrame({"s": df[act_col], "t": nxt}).dropna().value_counts()
    (src, tgt) = edges.index[0]
    sizes = df.groupby(case_col).size()
    case = sizes[sizes == sizes.median()].index[0] if (sizes == sizes.median()).any() else sizes.index[0]
    res = df[res_col].value_counts().index[:2].tolist() if res_col else ["a", "b"]
    return {
        "act1": str(acts.index[0]), "act2": str(acts.index[1]) if len(acts) > 1 else str(acts.index[0]),
        "src": str(src), "tgt": str(tgt), "case": str(case),
        "res_a": str(res[0]), "res_b": str(res[1] if len(res) > 1 else res[0]),
        "first_ts": df[ts_col].min().isoformat(), "last_ts": df[ts_col].max().isoformat(),
    }


def endpoint_specs(p: dict, extra: dict) -> list[dict]:
    """(name, method, path, params, body). {log} is the event log id."""
    L = "{log}"
    S = [
        ("statistics", "GET", f"/mining/statistics/{L}", None, None),
        ("filter-options", "GET", f"/mining/filter-options/{L}", None, None),
        ("summary", "GET", f"/mining/summary/{L}", None, None),
        ("discover dfg", "POST", "/mining/discover", None, {"event_log_id": L, "algorithm": "dfg"}),
        ("discover heuristic", "POST", "/mining/discover", None, {"event_log_id": L, "algorithm": "heuristic"}),
        ("discover inductive", "POST", "/mining/discover", None, {"event_log_id": L, "algorithm": "inductive"}),
        ("discover alpha", "POST", "/mining/discover", None, {"event_log_id": L, "algorithm": "alpha"}),
        ("discover dfg + filter", "POST", "/mining/discover", None,
         {"event_log_id": L, "algorithm": "dfg", "filters": {"activities_include": [p["act1"]]}}),
        ("variants", "GET", f"/mining/variants/{L}", None, None),
        ("bottlenecks", "GET", f"/mining/bottlenecks/{L}", None, None),
        ("queue-mining", "GET", f"/mining/queue-mining/{L}", None, None),
        ("root-cause", "GET", f"/mining/root-cause/{L}", None, None),
        ("cases", "GET", f"/mining/cases/{L}", None, None),
        ("case detail", "GET", f"/mining/cases/{L}/{p['case']}", None, None),
        ("timeline", "GET", f"/mining/timeline/{L}", None, None),
        ("edges", "GET", f"/mining/edges/{L}", {"source": p["src"], "target": p["tgt"]}, None),
        ("dotted-chart", "GET", f"/mining/dotted-chart/{L}", None, None),
        ("social-network", "GET", f"/mining/social-network/{L}", None, None),
        ("rework", "GET", f"/mining/rework/{L}", None, None),
        ("activity-detail", "GET", f"/mining/activity-detail/{L}/{p['act1']}", None, None),
        ("quality", "GET", f"/mining/quality/{L}", None, None),
        ("performance-dfg", "GET", f"/mining/performance-dfg/{L}", None, None),
        ("efg", "GET", f"/mining/efg/{L}", None, None),
        ("temporal-profile", "GET", f"/mining/temporal-profile/{L}", None, None),
        ("batches", "GET", f"/mining/batches/{L}", None, None),
        ("case-overlap", "GET", f"/mining/case-overlap/{L}", None, None),
        ("org-roles", "GET", f"/mining/org-roles/{L}", None, None),
        ("sna handover", "GET", f"/mining/sna/{L}", {"network_type": "handover"}, None),
        ("sna working_together", "GET", f"/mining/sna/{L}", {"network_type": "working_together"}, None),
        ("four-eyes", "POST", f"/mining/four-eyes/{L}", None, {"activity1": p["src"], "activity2": p["tgt"]}),
        ("performance-spectrum", "GET", f"/mining/performance-spectrum/{L}", None, None),
        ("features", "GET", f"/mining/features/{L}", None, None),
        ("insights", "GET", f"/mining/insights/{L}", None, None),
        ("drift", "GET", f"/mining/drift/{L}", None, None),
        ("compare", "POST", "/mining/compare", None,
         {"event_log_id": L, "split_attribute": "org:resource", "split_value_a": p["res_a"], "split_value_b": p["res_b"]}),
        ("export csv variants", "GET", f"/mining/export/{L}/csv", {"analysis": "variants"}, None),
        ("export excel variants", "GET", f"/mining/export/{L}/excel", {"analysis": "variants"}, None),
        ("export-bpmn", "GET", f"/mining/export-bpmn/{L}", None, None),
        ("log-skeleton", "GET", f"/mining/log-skeleton/{L}", None, None),
        ("declare", "GET", f"/mining/declare/{L}", None, None),
        ("dcr-rules", "GET", f"/mining/dcr-rules/{L}", None, None),
        ("ltl-check", "POST", f"/mining/ltl-check/{L}", {"formula": f"{p['act1']} AT_LEAST_ONCE"}, None),
        ("timed-declare", "POST", f"/compliance/timed-declare/{L}", None,
         {"constraints": [{"type": "response", "activity_a": p["src"], "activity_b": p["tgt"], "bound_value": 24, "bound_unit": "hours"}]}),
        ("conformance token_replay", "GET", f"/mining/conformance/{L}", {"method": "token_replay"}, None),
        ("conformance auto", "GET", f"/mining/conformance/{L}", {"method": "auto"}, None),
        ("conformance footprints", "GET", f"/mining/conformance/{L}", {"method": "footprints"}, None),
        ("conformance stochastic", "GET", f"/mining/conformance/{L}/stochastic", None, None),
        ("conformance pdf", "GET", f"/mining/conformance/{L}/pdf", None, None),
        ("report", "GET", f"/mining/report/{L}", None, None),
        ("discover-ilp", "GET", f"/mining/discover-ilp/{L}", None, None),
        ("discover-correlation", "GET", f"/mining/discover-correlation/{L}", None, None),
        ("cluster kmeans", "POST", f"/mining/cluster/{L}", None, {"n_clusters": 3}),
        ("cluster-dbscan", "POST", f"/mining/cluster-dbscan/{L}", None, None),
        ("causal-dag", "GET", f"/mining/causal-dag/{L}", None, None),
        ("counterfactual", "GET", f"/mining/counterfactual/{L}", {"case_id": p["case"]}, None),
        ("simulate petri", "POST", "/mining/simulate", None, {"event_log_id": L, "num_traces": 500}),
        ("simulate monte-carlo", "POST", "/mining/simulate/monte-carlo", None, {"event_log_id": L, "num_traces": 200}),
        ("des-params", "GET", f"/mining/simulate/des-params/{L}", None, None),
        ("des run", "POST", f"/mining/simulate/des/{L}", None, {}),
        ("digital-twin", "GET", f"/mining/digital-twin/{L}", None, None),
        ("decision-rules", "GET", f"/mining/decision-rules/{L}", None, None),
        ("decision-rules dmn", "GET", f"/mining/decision-rules/{L}/dmn", None, None),
        ("staff-assignment", "GET", f"/mining/staff-assignment/{L}", None, None),
        ("predict remaining-time", "GET", f"/mining/predict/remaining-time/{L}", None, None),
        ("predict outcome", "GET", f"/mining/predict/outcome/{L}", None, None),
        ("predict next-activity", "GET", f"/mining/predict/next-activity/{L}", None, None),
        ("predict suffix", "GET", f"/mining/predict/suffix/{L}", None, None),
        ("predict cases-at-risk", "GET", f"/mining/predict/cases-at-risk/{L}", {"sla_hours": 24 * 30}, None),
        ("predict explain", "GET", f"/mining/predict/explain/{L}/{p['case']}", None, None),
        ("predict model-health", "GET", f"/mining/predict/model-health/{L}", None, None),
        # competitive (process_analytics)
        ("whatif-bottleneck", "POST", "/competitive/whatif-bottleneck", None,
         {"event_log_id": L, "activity": p["act1"], "speedup_pct": 50}),
        ("automation-candidates", "GET", f"/competitive/automation-candidates/{L}", None, None),
        ("variant-evolution", "GET", f"/competitive/variant-evolution/{L}", None, None),
        ("attribute-histogram", "GET", f"/competitive/attribute-histogram/{L}", {"attribute": extra.get("hist_attr", "org:resource")}, None),
        ("activity-treemap", "GET", f"/competitive/activity-treemap/{L}", {"activity": p["act1"]}, None),
        ("case-gantt", "GET", f"/competitive/case-gantt/{L}", None, None),
        ("cohort-significance", "POST", "/competitive/cohort-significance", None,
         {"event_log_id": L, "cohort_a_cases": extra["cohort_a"], "cohort_b_cases": extra["cohort_b"]}),
        ("compliance-matrix", "GET", f"/competitive/compliance-matrix/{L}", {"segment_by": "org:resource"}, None),
        ("inter-app-graph", "GET", f"/competitive/inter-app-graph/{L}", {"app_column": "org:resource"}, None),
        ("app-team-heatmap", "GET", f"/competitive/app-team-heatmap/{L}", {"app_column": "concept:name", "team_column": "org:resource"}, None),
        ("filter-expression", "POST", "/competitive/filter-expression", None,
         {"event_log_id": L, "expression": f"activity == '{p['act1']}'"}),
        ("bpmn-q", "POST", "/competitive/bpmn-q", None, {"event_log_id": L, "pattern": f"{p['src']} -> {p['tgt']}"}),
        ("hierarchy", "POST", "/competitive/hierarchy", None,
         {"event_log_id": L, "rules": [{"pattern": "^[A-M]", "bucket": "A-M"}, {"pattern": ".*", "bucket": "other"}]}),
        # analytics
        ("sustainability", "POST", "/analytics/sustainability", None, {"event_log_id": L}),
        ("agent-mining", "GET", f"/analytics/agent-mining/{L}", None, None),
        ("benchmark", "POST", "/analytics/benchmark", None, {"event_log_ids": [L]}),
        ("sql-sandbox", "POST", "/analytics/sql-sandbox", None,
         {"event_log_id": L, "query": 'SELECT "concept:name", COUNT(*) AS n FROM log GROUP BY 1 ORDER BY 2 DESC'}),
        ("calendar-heatmap", "GET", f"/analytics/calendar-heatmap/{L}", None, None),
    ]
    return [dict(name=n, method=m, path=pa, params=q, body=b) for n, m, pa, q, b in S]


def fill(obj, log_id):
    if isinstance(obj, str):
        return obj.replace("{log}", log_id)
    if isinstance(obj, dict):
        return {k: fill(v, log_id) for k, v in obj.items()}
    if isinstance(obj, list):
        return [fill(v, log_id) for v in obj]
    return obj


def call(client: httpx.Client, base: str, spec: dict, log_id: str, timeout: float) -> dict:
    path = fill(spec["path"], log_id)
    body = fill(spec["body"], log_id)
    t0 = time.perf_counter()
    try:
        r = client.request(spec["method"], base + path, params=spec["params"], json=body, timeout=timeout)
        dt = time.perf_counter() - t0
        detail = ""
        if r.status_code >= 400:
            try:
                detail = str(r.json().get("detail"))[:200]
            except Exception:
                detail = r.text[:200]
        return {"status": r.status_code, "seconds": dt, "bytes": len(r.content), "detail": detail}
    except httpx.TimeoutException:
        return {"status": "timeout", "seconds": time.perf_counter() - t0, "bytes": 0, "detail": f">{timeout}s"}
    except httpx.HTTPError as e:
        return {"status": "error", "seconds": time.perf_counter() - t0, "bytes": 0, "detail": str(e)[:200]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:3000")
    ap.add_argument("--tokens", required=True)
    ap.add_argument("--role", default="admin")
    ap.add_argument("--log-id", required=True)
    ap.add_argument("--label", required=True)
    ap.add_argument("--csv", required=True)
    ap.add_argument("--case-col", default="case_id")
    ap.add_argument("--act-col", default="activity")
    ap.add_argument("--ts-col", default="timestamp")
    ap.add_argument("--res-col", default="resource")
    ap.add_argument("--hist-attr", default="org:resource")
    ap.add_argument("--warm", type=int, default=5)
    ap.add_argument("--timeout", type=float, default=120.0)
    ap.add_argument("--only", default="", help="comma-separated endpoint names")
    ap.add_argument("--skip", default="", help="comma-separated endpoint names")
    ap.add_argument("--out", required=True)
    ap.add_argument("--backend-container", default=BACKEND,
                    help="container to watch for CPU and memory")
    ap.add_argument("--restart-on-crash", action="store_true",
                    help="for a private backend: record an OOM kill and start the container again")
    ap.add_argument("--redis-container", default=REDIS,
                    help="container holding the result cache; empty string if the backend has none")
    a = ap.parse_args()
    globals()["BACKEND"] = a.backend_container
    globals()["REDIS"] = a.redis_container

    token = json.loads(Path(a.tokens).read_text())[a.role]
    p = derive_placeholders(a.csv, a.case_col, a.act_col, a.ts_col, a.res_col or None)
    cases = pd.read_csv(a.csv, usecols=[a.case_col], dtype=str)[a.case_col].dropna().drop_duplicates().tolist()
    extra = {"hist_attr": a.hist_attr, "cohort_a": cases[: len(cases) // 2][:500], "cohort_b": cases[len(cases) // 2:][:500]}
    specs = endpoint_specs(p, extra)
    only = {s.strip() for s in a.only.split(",") if s.strip()}
    skip = {s.strip() for s in a.skip.split(",") if s.strip()}
    # Optional skip-<label>.txt in the working directory (comma-separated names), for endpoints
    # already known to time out on a smaller log.
    skip_file = Path(f"skip-{a.label}.txt")
    if skip_file.exists():
        skip |= {s.strip() for s in skip_file.read_text().split(",") if s.strip()}
    base = a.base.rstrip("/") + "/api/v1"
    client = httpx.Client(headers={"Authorization": f"Bearer {token}"})
    out = open(a.out, "a")
    print(json.dumps({"label": a.label, "placeholders": p}), file=sys.stderr)
    for spec in specs:
        if (only and spec["name"] not in only) or spec["name"] in skip:
            continue
        idle_wait = wait_idle()
        cpu_before, mem_before = backend_stats()
        keys_before = cache_keys(a.log_id)
        cold = call(client, base, spec, a.log_id, a.timeout)
        cpu, mem = backend_stats()
        if a.restart_on_crash and cold["status"] == "error":
            stopped, oom = container_crashed()
            if stopped:
                cold["status"] = "oom-killed" if oom else "crashed"
                cold["detail"] = f"backend container {'OOM-killed' if oom else 'exited'} during the call; " + cold["detail"]
                restart_backend(base)
        keys_after = cache_keys(a.log_id)
        new_keys = sorted(k.split(":")[3] for k in keys_after - keys_before)
        rec = {"label": a.label, "endpoint": spec["name"], "method": spec["method"], "path": spec["path"],
               "idle_wait_s": round(idle_wait, 1), "cpu_before": cpu_before, "mem_before_mib": round(mem_before),
               "cold": cold, "mem_after_cold_mib": round(mem), "new_cache_keys": new_keys,
               "keys_before": len(keys_before)}
        warm = []
        if cold["status"] in ("timeout",) or (isinstance(cold["status"], int) and cold["status"] < 500):
            n_warm = a.warm
            if cold["status"] == "timeout":
                # The server keeps computing after the client gives up. Wait for it,
                # then take one sample: a second timeout means the result never
                # reached the cache and every visit pays the full cost again.
                rec["server_finish_wait_s"] = round(wait_idle(max_wait=180), 1)
                n_warm = 1
            for _ in range(n_warm):
                warm.append(call(client, base, spec, a.log_id, a.timeout))
        secs = [w["seconds"] for w in warm if w["status"] == 200]
        rec["warm"] = {
            "n": len(warm), "ok": len(secs),
            "statuses": sorted({str(w["status"]) for w in warm}),
            "p50": round(float(np.percentile(secs, 50)), 3) if secs else None,
            "p95": round(float(np.percentile(secs, 95)), 3) if secs else None,
            "mean": round(statistics.mean(secs), 3) if secs else None,
        }
        out.write(json.dumps(rec) + "\n")
        out.flush()
        print(f"{a.label:9} {spec['name']:28} cold={cold['status']} {cold['seconds']:7.2f}s "
              f"warm p50={rec['warm']['p50']} p95={rec['warm']['p95']} mem={mem:.0f}MiB {cold['detail'][:80]}",
              file=sys.stderr, flush=True)


if __name__ == "__main__":
    main()
