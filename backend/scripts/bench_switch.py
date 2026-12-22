"""Before/after benchmark for the pm4py removal.

Runs the same app tasks on the same logs against two checkouts of the
backend: "before" (pm4py in the stack) and "after" (the Rust core). Each
(task, log) runs in its own Python process so peak memory is clean, one at a
time. For each run it records wall time, CPU time (user + system, so CPU% over
100 means more than one core), peak RSS of the whole process and RSS right
after the log was loaded.

    python scripts/bench_switch.py --side before --tree /path/to/before/backend
    python scripts/bench_switch.py --side after  --tree /path/to/after/backend
    python scripts/bench_switch.py --report

Results append to docs/perf/pm4py-removal/bench.jsonl (one JSON object per
run, the raw log). --report renders docs/perf/pm4py-removal/report.md from the
latest before and after result of every (task, log) pair.

Use --only / --logs to rerun a subset, --resume to skip pairs already
measured. --timeout caps a single run (default 3 min); a run that hits it is
killed, recorded as given up, and not retried. One that crashes is recorded
as "error" with the exit status.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import textwrap
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
OUT_DIR = REPO / "docs" / "perf" / "pm4py-removal"
JSONL = OUT_DIR / "bench.jsonl"
REPORT = OUT_DIR / "report.md"
CACHE = Path(os.environ.get("BENCH_CACHE", "/tmp/flowminer-bench-cache"))
# Downloaded public logs (see CATALOG.md there). Untrusted input: only parsed,
# never executed.
TESTLOGS = Path(os.environ.get("FLOWMINER_TESTLOGS", REPO.parent / "flowminer-testlogs"))

# ── logs ─────────────────────────────────────────────────────────────
# Every log is materialised once as parquet in CACHE with the app's standard
# columns, so both sides read identical bytes. "bpic2019x4" is bpic2019 four
# times over with fresh case ids (about 6.4M events), the stress case.

# bpic2018 (about 2.5M events, 43k cases, long traces) comes from the
# downloaded set; it is skipped when that folder is missing.
LOGS = ["running-example", "farm", "bpic2019", "bpic2019x4", "bpic2018"]

PREPARE_LOG = r"""
import gzip, sys
import pandas as pd
from pathlib import Path
EX = Path(sys.argv[1]); name = sys.argv[2]; out = Path(sys.argv[3]); TL = Path(sys.argv[4])
SRC = {
    "running-example": ("running-example.csv", "case:concept:name", "concept:name", "time:timestamp"),
    "farm": ("farm_payments.csv", "case_id", "activity", "timestamp"),
    "bpic2019": ("bpic2019_p2p.csv.gz", "case_id", "activity", "timestamp"),
}
if name == "bpic2018":
    # XES: parsed with the Rust reader. Older builds have parse_xes; from the
    # pm4py removal on, only xes_read (app.services.pm.log) is left.
    import numpy as np
    import flowminer_accel as rs
    with gzip.open(TL / "bpic2018" / "BPI_Challenge_2018.xes.gz", "rb") as f:
        raw = f.read()
    if hasattr(rs, "parse_xes"):
        res = rs.parse_xes(raw)
        df = pd.DataFrame({"case:concept:name": res["case_ids"], "concept:name": res["activities"],
                           "time:timestamp": pd.to_datetime(res["timestamps"], utc=True, format="mixed")})
    else:
        cols = {c["name"]: c["data"] for c in rs.xes_read(raw)["columns"]}
        ts = pd.to_datetime(np.asarray(cols["time:timestamp"], dtype="int64"), utc=True)
        df = pd.DataFrame({"case:concept:name": cols["case:concept:name"],
                           "concept:name": cols["concept:name"], "time:timestamp": ts})
        df = df.dropna(subset=["case:concept:name", "concept:name", "time:timestamp"])
    df = df.sort_values(["case:concept:name", "time:timestamp"], kind="mergesort").reset_index(drop=True)
    df.to_parquet(out); sys.exit(0)
base = "bpic2019" if name == "bpic2019x4" else name
fname, case, act, ts = SRC[base]
p = EX / fname
df = pd.read_csv(gzip.open(p, "rt") if fname.endswith(".gz") else p)
df = df.rename(columns={case: "case:concept:name", act: "concept:name", ts: "time:timestamp",
                        "resource": "org:resource"})
df["case:concept:name"] = df["case:concept:name"].astype(str)
df["concept:name"] = df["concept:name"].astype(str)
df["time:timestamp"] = pd.to_datetime(df["time:timestamp"], utc=True, format="mixed")
if name == "bpic2019x4":
    parts = []
    for i in range(4):
        c = df.copy()
        c["case:concept:name"] = c["case:concept:name"] + f"#{i}"
        c["time:timestamp"] = c["time:timestamp"] + pd.Timedelta(days=400 * i)
        parts.append(c)
    df = pd.concat(parts, ignore_index=True)
df = df.sort_values(["case:concept:name", "time:timestamp"], kind="mergesort").reset_index(drop=True)
df.to_parquet(out)
"""

# ── tasks ────────────────────────────────────────────────────────────
# Each task is code run after ``df`` (the log) is loaded. Use app entry points
# that exist on both sides so the comparison is what a user waits for. Where
# the entry point differs between sides, give "before" and "after" separately.
# "max_events" skips logs that are too big for a task on every side (none of
# the app's own caps are bypassed: the code runs exactly as the app runs it).

TASKS: dict[str, dict] = {
    "discovery.dfg": {"code": "from app.services.discovery import DiscoveryService\nDiscoveryService().discover(df, 'dfg')"},
    "discovery.alpha": {"code": "from app.services.discovery import DiscoveryService\nDiscoveryService().discover(df, 'alpha')"},
    "discovery.heuristic": {"code": "from app.services.discovery import DiscoveryService\nDiscoveryService().discover(df, 'heuristic')"},
    "discovery.inductive": {"code": "from app.services.discovery import DiscoveryService\nDiscoveryService().discover(df, 'inductive')"},
    "discovery.inductive_imf": {"code": "from app.services.discovery import DiscoveryService\nDiscoveryService().discover(df, 'inductive', {'threshold': 0.2})"},
    "process_tree.imf": {"code": "from app.services.mining.process_tree import process_tree_result\nprocess_tree_result(df, 0.2)"},
    "process_tree.pnml": {"code": "from app.services.mining.process_tree import pnml_result\npnml_result(df, 0.2)"},
    "conformance.token_replay": {"code": "from app.services.conformance import ConformanceService\nConformanceService().check_conformance(df, method='token_replay')"},
    # The app aligns inline (5 s budget) on request and in a background job
    # (600 s budget); both modes are measured.
    "conformance.alignment_inline": {"code": "from app.services.conformance import ConformanceService, INLINE_ALIGNMENT_TIME_S\nConformanceService().check_conformance(df, method='alignment', align_time_s=INLINE_ALIGNMENT_TIME_S)"},
    "conformance.alignment": {"code": "from app.services.conformance import ConformanceService\nConformanceService().check_conformance(df, method='alignment', align_time_s=600)"},
    "conformance.footprints": {"code": "from app.services.conformance import ConformanceService\nConformanceService().check_conformance(df, method='footprints')"},
    "org.handover": {"code": "from app.services.mining.org_mining import get_sna\nget_sna(df, 'handover')", "needs": "org:resource"},
    "org.working_together": {"code": "from app.services.mining.org_mining import get_sna\nget_sna(df, 'working_together')", "needs": "org:resource"},
    "org.roles": {"code": "from app.services.mining.org_mining import get_org_roles\nget_org_roles(df)", "needs": "org:resource"},
    "advanced.cluster": {"code": "from app.services.mining.advanced_discovery import cluster_log\ncluster_log(df, 3)"},
    "advanced.ilp": {"code": "from app.services.mining.advanced_discovery import run_discovery_ilp\nrun_discovery_ilp(df)"},
    "advanced.correlation": {"code": "from app.services.mining.advanced_discovery import run_correlation_mining\nrun_correlation_mining(df)"},
    "advanced.features": {"code": "from app.services.mining.advanced_discovery import get_features\nget_features(df)"},
}

# OCEL tasks load their own file instead of ``df``.
OCEL_LOGS = {
    "order-management": "sample-order-management.jsonocel",
    "container-logistics": "container_logistics.json",
    # OCEL 2.0 JSON, 220k events, 236k objects, 617k event-object and 397k
    # object-object links (downloaded set).
    "boston-food-inspections": str(TESTLOGS / "ocel2-boston-food-inspections" / "boston-inspections-history.json"),
}
OCEL_TASKS: dict[str, dict] = {
    "ocel.read": {"code": "from app.services.ocel_store import _read_ocel\nocel = _read_ocel(path)"},
}

CHILD = r"""
import json, os, resource, sys, time, warnings
warnings.filterwarnings("ignore")
sys.path.insert(0, os.getcwd())
import logging; logging.disable(logging.CRITICAL)
spec = json.loads(sys.argv[1])
def rss_now_kb():
    with open("/proc/self/status") as f:
        for line in f:
            if line.startswith("VmRSS:"):
                return int(line.split()[1])
    return 0
if spec["kind"] == "flat":
    import pandas as pd
    df = pd.read_parquet(spec["path"])
    if spec.get("needs") and spec["needs"] not in df.columns:
        print(json.dumps({"status": "skipped", "reason": "log has no " + spec["needs"]})); sys.exit(0)
    n_events, n_cases = len(df), int(df["case:concept:name"].nunique())
else:
    path = spec["path"]; n_events = n_cases = None
# Imports run before the clock starts: import time (pm4py alone takes
# about 2s) is reported separately, not as task time.
lines = spec["code"].splitlines()
setup = "\n".join(l for l in lines if l.startswith(("import ", "from ")))
work = "\n".join(l for l in lines if not l.startswith(("import ", "from ")))
ti = time.perf_counter(); exec(setup); import_s = time.perf_counter() - ti
import gc; gc.collect()
rss_loaded = rss_now_kb()
r0 = resource.getrusage(resource.RUSAGE_SELF); t0 = time.perf_counter()
exec(work)
t1 = time.perf_counter(); r1 = resource.getrusage(resource.RUSAGE_SELF)
print(json.dumps({
    "status": "ok", "wall_s": t1 - t0,
    "cpu_s": (r1.ru_utime - r0.ru_utime) + (r1.ru_stime - r0.ru_stime),
    "peak_rss_mb": r1.ru_maxrss / 1024, "rss_after_load_mb": rss_loaded / 1024,
    "events": n_events, "cases": n_cases, "import_s": import_s,
}))
"""


def _python_for(tree: Path) -> str:
    venv = tree / "venv" / "bin" / "python"
    return str(venv) if venv.exists() else sys.executable


def _git_rev(tree: Path) -> str:
    try:
        return subprocess.check_output(["git", "-C", str(tree), "rev-parse", "--short", "HEAD"], text=True).strip()
    except Exception:
        return "?"


def prepare_logs(py: str, names: list[str]) -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    for name in names:
        out = CACHE / f"{name}.parquet"
        if out.exists():
            continue
        print(f"preparing {name} ...", flush=True)
        if name == "bpic2018" and not (TESTLOGS / "bpic2018").exists():
            print(f"skipping {name}: {TESTLOGS / 'bpic2018'} not found", flush=True)
            continue
        subprocess.run([py, "-c", PREPARE_LOG, str(REPO / "docs" / "examples"), name, str(out), str(TESTLOGS)],
                       check=True)


def run_one(py: str, tree: Path, spec: dict, timeout: int) -> dict:
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            [py, "-c", CHILD, json.dumps(spec)], cwd=tree, capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        # Gave up: the run is killed and recorded, not retried.
        return {"status": "timeout", "limit_s": timeout, "wall_s": time.perf_counter() - t0}
    lines = [l for l in proc.stdout.splitlines() if l.startswith("{")]
    if proc.returncode == 0 and lines:
        return json.loads(lines[-1])
    tail = (proc.stderr or proc.stdout).strip().splitlines()[-3:]
    return {"status": "error", "returncode": proc.returncode, "error": " | ".join(tail)[:500],
            "wall_s": time.perf_counter() - t0}


def _done(side: str) -> set:
    if not JSONL.exists():
        return set()
    out = set()
    for line in JSONL.read_text().splitlines():
        r = json.loads(line)
        if r["side"] == side:
            out.add((r["task"], r["log"]))
    return out


def bench(side: str, tree: Path, only: list[str] | None, logs: list[str], timeout: int,
          resume: bool = False) -> None:
    py = _python_for(tree)
    rev = _git_rev(tree)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    flat_logs = [l for l in logs if l in LOGS]
    prepare_logs(py, flat_logs)
    jobs = []
    flat_logs = [l for l in flat_logs if (CACHE / f"{l}.parquet").exists()]
    for task, t in TASKS.items():
        for log in flat_logs:
            jobs.append((task, log, {"kind": "flat", "path": str(CACHE / f"{log}.parquet"),
                                     "code": t.get(side, t["code"]), "needs": t.get("needs")}))
    for task, t in OCEL_TASKS.items():
        for log, fname in OCEL_LOGS.items():
            if log not in logs:
                continue
            path = Path(fname) if Path(fname).is_absolute() else REPO / "docs" / "examples" / fname
            if not path.exists():
                continue
            jobs.append((task, log, {"kind": "ocel", "path": str(path),
                                     "code": t.get(side, t["code"])}))
    if only:
        jobs = [j for j in jobs if any(j[0] == o or j[0].startswith(o + ".") for o in only)]
    if resume:
        done = _done(side)
        jobs = [j for j in jobs if (j[0], j[1]) not in done]
    for task, log, spec in jobs:
        print(f"[{side}] {task} on {log} ... ", end="", flush=True)
        res = run_one(py, tree, spec, timeout)
        rec = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "side": side, "rev": rev,
               "task": task, "log": log, **res}
        with JSONL.open("a") as f:
            f.write(json.dumps(rec) + "\n")
        if res["status"] == "ok":
            print(f"{res['wall_s']:.2f}s wall, {res['cpu_s']:.2f}s cpu, peak {res['peak_rss_mb']:.0f} MB", flush=True)
        else:
            print(res["status"], res.get("error", res.get("reason", "")), flush=True)


def _fmt(r: dict | None, key: str, unit: str) -> str:
    if r is None:
        return "not run"
    if r["status"] == "timeout":
        return f"gave up >{r.get('limit_s', '?')}s"
    if r["status"] != "ok":
        return r["status"]
    v = r[key]
    return f"{v:.0f} {unit}" if v >= 100 else f"{v:.2f} {unit}"


def _ratio(b: dict | None, a: dict | None, key: str) -> str:
    if not b or not a or b["status"] != "ok" or a["status"] != "ok" or not a[key]:
        return ""
    return f"{b[key] / a[key]:.1f}x"


def report() -> None:
    latest: dict = {}
    for line in JSONL.read_text().splitlines():
        r = json.loads(line)
        latest[(r["task"], r["log"], r["side"])] = r
    pairs = sorted({(t, l) for t, l, _ in latest})
    out = [
        "# pm4py removal: before/after benchmark",
        "",
        "Generated by `backend/scripts/bench_switch.py --report` from `bench.jsonl` (the raw run log).",
        "Before is the backend with pm4py, after is the Rust core. Each run is one task in a fresh process, one at a time.",
        "Wall and CPU cover only the task, not loading the log or importing modules. CPU% above 100 means more than one core.",
        "Peak RSS is the whole process including the loaded log; RSS after load is shown for scale.",
        "The ratio columns are before divided by after, so higher means the switch helped.",
        "",
        "| task | log | wall before | wall after | speedup | CPU before | CPU after | CPU% before | CPU% after | peak RSS before | peak RSS after | memory ratio | RSS after load |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for task, log in pairs:
        b, a = latest.get((task, log, "before")), latest.get((task, log, "after"))
        if (b and b["status"] == "skipped") or (a and a["status"] == "skipped"):
            continue

        def pct(r):
            return f"{100 * r['cpu_s'] / r['wall_s']:.0f}%" if r and r["status"] == "ok" and r["wall_s"] else ""

        load = (a or b or {}).get("rss_after_load_mb")
        out.append(
            f"| {task} | {log} | {_fmt(b, 'wall_s', 's')} | {_fmt(a, 'wall_s', 's')} | {_ratio(b, a, 'wall_s')} "
            f"| {_fmt(b, 'cpu_s', 's')} | {_fmt(a, 'cpu_s', 's')} | {pct(b)} | {pct(a)} "
            f"| {_fmt(b, 'peak_rss_mb', 'MB')} | {_fmt(a, 'peak_rss_mb', 'MB')} | {_ratio(b, a, 'peak_rss_mb')} "
            f"| {f'{load:.0f} MB' if load else ''} |"
        )
    gave_up = [r for r in latest.values() if r["status"] == "timeout"]
    if gave_up:
        out += ["", "## Runs given up", "",
                "Each run has a time limit (3 min by default). These hit it, were killed and are not retried.", ""]
        for r in sorted(gave_up, key=lambda r: (r["task"], r["log"], r["side"])):
            out.append(f"- {r['side']}: {r['task']} on {r['log']}, gave up after {r.get('limit_s', '?')}s")
    errors = [r for r in latest.values() if r["status"] == "error"]
    if errors:
        out += ["", "## Failed runs", ""]
        for r in errors:
            out.append(f"- {r['side']} {r['task']} on {r['log']} ({r['rev']}): exit {r.get('returncode')} {r.get('error', '')}")
    revs = sorted({(r["side"], r["rev"]) for r in latest.values()})
    out += ["", "Revisions: " + ", ".join(f"{s} {rev}" for s, rev in revs), ""]
    REPORT.write_text("\n".join(out))
    print(REPORT)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--side", choices=["before", "after"])
    ap.add_argument("--tree", type=Path, help="backend directory of the checkout to measure")
    ap.add_argument("--only", nargs="*", help="task names or prefixes, e.g. discovery conformance.alignment")
    ap.add_argument("--logs", nargs="*", default=LOGS + list(OCEL_LOGS))
    ap.add_argument("--timeout", type=int, default=180,
                    help="seconds before a run is given up and recorded as such (default 3 min)")
    ap.add_argument("--resume", action="store_true", help="skip (task, log) pairs this side already has a result for")
    ap.add_argument("--report", action="store_true")
    a = ap.parse_args()
    if a.report:
        report()
        return
    if not a.side or not a.tree:
        ap.error("--side and --tree are required unless --report")
    bench(a.side, a.tree.resolve(), a.only, a.logs, a.timeout, a.resume)


if __name__ == "__main__":
    main()
