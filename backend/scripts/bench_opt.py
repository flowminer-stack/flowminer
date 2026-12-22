"""Measurements for the Rust-core optimization work (docs/perf/rust-optimization).

Runs one task on one log in a fresh Python process, one at a time, against
a chosen checkout and build of the extension, and appends the result to
docs/perf/rust-optimization/runs.jsonl: wall time, CPU time (user + system
of the process during the task, so above wall means several cores), peak
RSS of the whole process and RSS right before the task.

    python scripts/bench_opt.py --label before --tree /path/to/old/backend --ext /dir/holding/old/flowminer_accel
    python scripts/bench_opt.py --label after
    python scripts/bench_opt.py --label after --only conformance xes --logs bpic2018

The flat tasks are the ones of bench_switch.py, on its cached logs plus
bpic2019x6 (9.6M events). On top of those: XES read and write of the BPIC
2017 and 2018 files and OCEL reads of the downloaded logs. A run over
--timeout seconds is killed and recorded as given up. Before every run the
script waits until 14 GB of memory are free.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bench_switch as bs  # noqa: E402

OUT = bs.REPO / "docs" / "perf" / "rust-optimization" / "runs.jsonl"
TL = bs.TESTLOGS

FLAT_LOGS = ["sepsis", "bpic2019", "bpic2018", "bpic2019x4", "bpic2019x6"]

XES_FILES = {
    "bpic2017": TL / "bpic2017" / "BPI_Challenge_2017.xes.gz",
    "bpic2018": TL / "bpic2018" / "BPI_Challenge_2018.xes.gz",
}
OCEL_FILES = {
    "order-management": bs.REPO / "docs" / "examples" / "sample-order-management.jsonocel",
    "container-logistics": bs.REPO / "docs" / "examples" / "container_logistics.json",
    "windows-events": TL / "ocel2-collection-json-7logs" / "7_windows_events.jsonocel" / "windows_events.jsonocel",
    "boston-food-inspections": TL / "ocel2-boston-food-inspections" / "boston-inspections-history.json",
    "aoe2": TL / "ocel2-aoe2" / "age_of_empires_ocel2.json",
}

# Request paths of app/services/mining that bench_switch.py does not have,
# on the flat logs: (setup, task). ``df`` is the loaded log.
_TOP2 = "a0, a1 = [str(a) for a in df['concept:name'].astype(str).value_counts().index[:2]]"
_ENGINE = "from app.services.mining_engine import MiningEngine\nengine = MiningEngine()"
MINING_TASKS = {
    "mining.insights": (
        "from app.services.mining_engine import MiningEngine\nfrom app.services.mining import insights\nengine = MiningEngine()",
        "insights.generate_insights(engine, df)",
    ),
    "mining.ltl": (
        "from app.services.mining import formal_methods\n" + _TOP2,
        "formal_methods.check_ltl(df, f'\"{a0}\" BEFORE \"{a1}\" OR NOT \"{a0}\"')",
    ),
    "mining.log_skeleton": ("from app.services.mining import formal_methods", "formal_methods.get_log_skeleton(df)"),
    "mining.declare": ("from app.services.mining import formal_methods", "formal_methods.get_declare(df)"),
    "mining.dcr": ("from app.services.mining import formal_methods", "formal_methods.discover_dcr_rules(df)"),
    "mining.rework": ("from app.services.mining import discovery_views", "discovery_views.get_rework(df)"),
    "mining.batches": ("from app.services.mining import performance", "performance.get_batches(df)"),
    "mining.temporal_profile": ("from app.services.mining import performance", "performance.get_temporal_profile(df)"),
    # Round 8: more engine methods behind routes of app/api/mining.py.
    "mining.bottlenecks": (_ENGINE, "engine.run_bottleneck_analysis(df)"),
    "mining.root_cause": (_ENGINE, "engine.run_root_cause_analysis(df)"),
    "mining.case_overlap": (_ENGINE, "engine.get_case_overlap(df)"),
    "mining.drift": (_ENGINE, "engine.detect_drifts(df)"),
    "mining.decision_rules": (_ENGINE, "engine.discover_decision_rules(df)"),
    "mining.dbscan": (_ENGINE, "engine.cluster_log_dbscan(df)"),
    "mining.des_parameters": (_ENGINE, "engine.mine_des_parameters(df)"),
    "mining.twin_parameters": (_ENGINE, "engine.digital_twin_parameters(df)"),
    # Round 9: routes outside MiningEngine's own pages.
    "mining.timed_declare": (
        _ENGINE + "\n" + _TOP2 + "\n"
        "cons = [{'type': 'response', 'activity_a': a0, 'activity_b': a1, 'bound_value': 2, 'bound_unit': 'days'},\n"
        "        {'type': 'precedence', 'activity_a': a0, 'activity_b': a1, 'bound_value': 12, 'bound_unit': 'hours', 'business_days': True},\n"
        "        {'type': 'existence', 'activity_a': a1, 'bound_value': 5, 'bound_unit': 'days', 'business_days': True},\n"
        "        {'type': 'absence', 'activity_a': a0, 'bound_value': 30, 'bound_unit': 'minutes'}]",
        "engine.check_timed_declare(df, cons)",
    ),
    # The predictive service trains its models on the first request for a log.
    "predict.outcome": ("from app.services.predictive import PredictiveService\nP = PredictiveService()", "P.predict_outcome(df)"),
    "predict.next_activity": ("from app.services.predictive import PredictiveService\nP = PredictiveService()", "P.predict_next_activity(df)"),
    "predict.open_cases": ("from app.services.predictive import PredictiveService\nP = PredictiveService()", "P.score_open_cases(df, 86400.0 * 30)"),
}

# (setup, task): setup runs before the clock starts.
FILE_TASKS = {
    "xes.read": ("from app.services.pm.log import read_xes", "df = read_xes(path)"),
    "xes.write": (
        "from app.services.pm.log import read_xes, write_xes, format_dataframe\n"
        "import tempfile, os\n"
        "df = format_dataframe(read_xes(path))\n"
        "out = os.path.join(tempfile.mkdtemp(dir=os.environ.get('BENCH_TMP')), 'out.xes')",
        "write_xes(df, out)\nos.remove(out)",
    ),
    "ocel.write": (
        "from app.services.pm.ocel import read_ocel, write_ocel2_json\n"
        "import tempfile, os\n"
        "ocel = read_ocel(path)\n"
        "out = os.path.join(tempfile.mkdtemp(dir=os.environ.get('BENCH_TMP')), 'out.json')",
        "write_ocel2_json(ocel, out)\nos.remove(out)",
    ),
    # What MiningEngine does for a log it has parsed before.
    "load.sidecar": (
        "import pandas as pd\n"
        "try:\n"
        "    from app.services.pm.parquet import read_parquet\n"
        "except ImportError:\n"
        "    read_parquet = pd.read_parquet",
        "df = read_parquet(path)",
    ),
    # ocel_store refuses very large files; the reader itself is what is measured.
    "ocel.read": ("from app.services.pm.ocel import read_ocel", "ocel = read_ocel(path)"),
}

CHILD = r"""
import json, os, resource, sys, time, warnings
warnings.filterwarnings("ignore")
sys.path.insert(0, os.getcwd())
import logging; logging.disable(logging.CRITICAL)
spec = json.loads(sys.argv[1])
def rss_now_mb():
    with open("/proc/self/status") as f:
        for line in f:
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024
    return 0.0
path = spec["path"]
n_events = None
if spec["kind"] == "flat":
    import pandas as pd
    # The way the app loads a log (MiningEngine reads its parquet sidecar):
    # pd.read_parquet before this work, the row-group reader after it.
    try:
        from app.services.pm.parquet import read_parquet as _load
    except ImportError:
        _load = pd.read_parquet
    df = _load(path)
    if spec.get("needs") and spec["needs"] not in df.columns:
        print(json.dumps({"status": "skipped", "reason": "log has no " + spec["needs"]})); sys.exit(0)
    n_events = len(df)
exec(spec["setup"])
import gc; gc.collect()
rss0 = rss_now_mb()
r0 = resource.getrusage(resource.RUSAGE_SELF); t0 = time.perf_counter()
exec(spec["code"])
t1 = time.perf_counter(); r1 = resource.getrusage(resource.RUSAGE_SELF)
print(json.dumps({
    "status": "ok", "wall_s": t1 - t0,
    "cpu_s": (r1.ru_utime - r0.ru_utime) + (r1.ru_stime - r0.ru_stime),
    "peak_rss_mb": r1.ru_maxrss / 1024, "rss_before_mb": rss0, "rss_after_mb": rss_now_mb(), "events": n_events,
}))
"""


def wait_for_memory(min_gb: float = 14.0) -> None:
    while True:
        with open("/proc/meminfo") as f:
            free = next(int(line.split()[1]) for line in f if line.startswith("MemAvailable")) / 1048576
        if free >= min_gb:
            return
        print(f"  {free:.1f} GB free, waiting for {min_gb:.0f} ...", flush=True)
        time.sleep(60)


def x6(py: str) -> Path:
    """bpic2019 six times over with fresh case ids, next to the other cached logs."""
    out = bs.CACHE / "bpic2019x6.parquet"
    if not out.exists():
        code = (
            "import pandas as pd, sys\n"
            "b = pd.read_parquet(sys.argv[1]); parts = []\n"
            "for i in range(6):\n"
            "    p = b.copy(); p['case:concept:name'] = p['case:concept:name'] + f'#{i}'; parts.append(p)\n"
            "pd.concat(parts, ignore_index=True).to_parquet(sys.argv[2])\n"
        )
        subprocess.run([py, "-c", code, str(bs.CACHE / "bpic2019.parquet"), str(out)], check=True)
    return out


def jobs(only: list[str] | None, logs: list[str] | None, py: str) -> list[tuple[str, str, dict]]:
    out = []
    for task, t in bs.TASKS.items():
        lines = t["code"].splitlines()
        setup = "\n".join(line for line in lines if line.startswith(("import ", "from ")))
        code = "\n".join(line for line in lines if not line.startswith(("import ", "from ")))
        for log in FLAT_LOGS:
            path = x6(py) if log == "bpic2019x6" else bs.CACHE / f"{log}.parquet"
            if path.exists():
                out.append((task, log, {"kind": "flat", "path": str(path), "setup": setup, "code": code,
                                        "needs": t.get("needs")}))
    for task, (setup, code) in MINING_TASKS.items():
        for log in FLAT_LOGS:
            path = x6(py) if log == "bpic2019x6" else bs.CACHE / f"{log}.parquet"
            if path.exists():
                out.append((task, log, {"kind": "flat", "path": str(path), "setup": setup, "code": code, "needs": None}))
    for task, (setup, code) in FILE_TASKS.items():
        files = OCEL_FILES if task.startswith("ocel") else XES_FILES
        if task.startswith("load"):
            files = {log: (x6(py) if log == "bpic2019x6" else bs.CACHE / f"{log}.parquet") for log in FLAT_LOGS}
        for log, path in files.items():
            if path.exists():
                out.append((task, log, {"kind": "file", "path": str(path), "setup": setup, "code": code}))
    if only:
        out = [j for j in out if any(j[0] == o or j[0].startswith(o + ".") or j[0].startswith(o) for o in only)]
    if logs:
        out = [j for j in out if j[1] in logs]
    return out


def _cell(r: dict | None, key: str, unit: str) -> str:
    if r is None:
        return "not run"
    if r["status"] == "timeout":
        return f"gave up >{r['limit_s']}s"
    if r["status"] != "ok":
        return r["status"]
    v = r[key]
    return f"{v:.0f} {unit}" if v >= 100 else f"{v:.2f} {unit}"


def table(a_label: str, b_label: str, only: list[str] | None, logs: list[str] | None) -> str:
    """Markdown table of the latest run of each (task, log) under two labels."""
    latest: dict = {}
    for line in OUT.read_text().splitlines():
        r = json.loads(line)
        latest[(r["task"], r["log"], r["label"])] = r
    pairs = sorted({(t, l) for t, l, _ in latest})
    rows = [
        f"| task | log | wall {a_label} | wall {b_label} | speedup | CPU {a_label} | CPU {b_label} "
        f"| peak RSS {a_label} | peak RSS {b_label} | RSS at start |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for task, log in pairs:
        if only and not any(task.startswith(o) for o in only):
            continue
        if logs and log not in logs:
            continue
        a, b = latest.get((task, log, a_label)), latest.get((task, log, b_label))
        if not a and not b or any(r and r["status"] == "skipped" for r in (a, b)):
            continue
        ok = a and b and a["status"] == "ok" and b["status"] == "ok"
        speed = f"{a['wall_s'] / b['wall_s']:.1f}x" if ok and b["wall_s"] >= 0.005 else ""
        start = (b or a).get("rss_before_mb")
        rows.append(
            f"| {task} | {log} | {_cell(a, 'wall_s', 's')} | {_cell(b, 'wall_s', 's')} | {speed} "
            f"| {_cell(a, 'cpu_s', 's')} | {_cell(b, 'cpu_s', 's')} "
            f"| {_cell(a, 'peak_rss_mb', 'MB')} | {_cell(b, 'peak_rss_mb', 'MB')} | {f'{start:.0f} MB' if start else ''} |"
        )
    return "\n".join(rows)


def render() -> None:
    """Write report.md from report.src.md: a line ``{{table A B only=x,y logs=p,q}}``
    becomes the table of those tasks and logs under labels A and B."""
    src = OUT.parent / "report.src.md"
    out = []
    for line in src.read_text().splitlines():
        if line.startswith("{{table ") and line.endswith("}}"):
            parts = line[8:-2].split()
            opts = dict(p.split("=", 1) for p in parts[2:])
            only = opts["only"].split(",") if "only" in opts else None
            logs = opts["logs"].split(",") if "logs" in opts else None
            out.append(table(parts[0], parts[1], only, logs))
        else:
            out.append(line)
    (OUT.parent / "report.md").write_text("\n".join(out) + "\n")
    print(OUT.parent / "report.md")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--render", action="store_true", help="write report.md from report.src.md and runs.jsonl")
    ap.add_argument("--table", nargs=2, metavar=("A", "B"), help="print a table comparing two labels and exit")
    ap.add_argument("--label", help="what is measured, e.g. before, after, or a commit")
    ap.add_argument("--tree", type=Path, default=HERE.parent, help="backend directory to run in")
    ap.add_argument("--ext", type=Path, help="directory holding the flowminer_accel build to import")
    ap.add_argument("--python", default=None, help="interpreter (default: the tree's venv, else this one)")
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--logs", nargs="*")
    ap.add_argument("--rev", help="commit recorded with the runs (default: the tree's HEAD)")
    ap.add_argument("--timeout", type=int, default=180)
    ap.add_argument("--repeat", type=int, default=1, help="runs per pair; every run is recorded")
    a = ap.parse_args()
    if a.render:
        render()
        return
    if a.table:
        print(table(a.table[0], a.table[1], a.only, a.logs))
        return
    if not a.label:
        ap.error("--label is required")
    tree = a.tree.resolve()
    py = a.python or bs._python_for(tree)
    env = dict(os.environ)
    if a.ext:
        env["PYTHONPATH"] = str(a.ext.resolve()) + os.pathsep + env.get("PYTHONPATH", "")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    for task, log, spec in jobs(a.only, a.logs, py):
        for _ in range(a.repeat):
            wait_for_memory()
            print(f"[{a.label}] {task} on {log} ... ", end="", flush=True)
            t0 = time.perf_counter()
            try:
                proc = subprocess.run([py, "-c", CHILD, json.dumps(spec)], cwd=tree, env=env,
                                      capture_output=True, text=True, timeout=a.timeout)
                lines = [line for line in proc.stdout.splitlines() if line.startswith("{")]
                if proc.returncode == 0 and lines:
                    res = json.loads(lines[-1])
                else:
                    tail = (proc.stderr or proc.stdout).strip().splitlines()[-2:]
                    res = {"status": "error", "returncode": proc.returncode, "error": " | ".join(tail)[:400]}
            except subprocess.TimeoutExpired:
                res = {"status": "timeout", "limit_s": a.timeout, "wall_s": time.perf_counter() - t0}
            rec = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "label": a.label,
                   "rev": a.rev or bs._git_rev(tree), "task": task, "log": log, **res}
            with OUT.open("a") as f:
                f.write(json.dumps(rec) + "\n")
            if res["status"] == "ok":
                print(f"{res['wall_s']:.2f}s wall, {res['cpu_s']:.2f}s cpu, peak {res['peak_rss_mb']:.0f} MB", flush=True)
            else:
                print(res["status"], res.get("error", res.get("reason", "")), flush=True)


if __name__ == "__main__":
    main()
