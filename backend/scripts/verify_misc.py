"""Big-log checks for the misc track (``app.services.pm.log`` and
``app.services.pm.advanced``).

* ``stress``: wall time and peak RSS of every ported function on bpic2019
  (1.6M events), bpic2019 replicated with fresh case ids (``bpic2019x4``,
  ``bpic2019x6``) and BPIC2018 read from XES. Each step runs in its own
  process under ``/usr/bin/time -v``; "seconds" is the step alone, "peak
  RSS" the whole process (loading the log usually dominates).
  ``app_*`` steps go through the app's functions, which sample big logs
  to 20,000 cases; the others run on the whole log.
* ``xes``: read and write every big XES file in the test-log folder.
* ``parity``: pm4py against our code on bpic2019, one step at a time, each
  pm4py run in its own process, given up after ``--timeout`` seconds.

    python scripts/verify_misc.py stress [--logs bpic2019,...] [--steps ilp,...]
    python scripts/verify_misc.py xes [--files a.xes,b.xes.gz]
    python scripts/verify_misc.py parity [--steps roles,...] [--timeout 180]

Downloaded logs are data from outside the repo; the step processes run
with ``python -I``.
"""

from __future__ import annotations

import argparse
import pickle
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(HERE))

TESTLOGS = BACKEND.parents[1] / "flowminer-testlogs"
BPIC2018 = TESTLOGS / "bpic2018" / "BPI_Challenge_2018.xes.gz"
BIG_XES = [
    TESTLOGS / "bpic2019" / "BPI_Challenge_2019.xes",
    BPIC2018,
    TESTLOGS / "bpic2017" / "BPI_Challenge_2017.xes.gz",
    TESTLOGS / "bpic2015" / "BPIC15_3.xes",
]

STRESS_LOGS = ["bpic2019", "bpic2019x4", "bpic2019x6", "bpic2018"]
STEPS = [
    "format", "roles", "sna_handover", "sna_working_together", "sna_subcontracting", "case_overlap",
    "features", "cluster_sample", "correlation", "ilp", "app_features", "app_cluster", "app_ilp",
    "app_correlation",
]
PARITY_STEPS = ["roles", "sna_handover", "case_overlap", "features", "correlation", "cluster_sample", "ilp_sample"]
SAMPLE_CASES = 20_000

CASE, ACT, TS, RES = "case:concept:name", "concept:name", "time:timestamp", "org:resource"


def load(name: str):
    from app.services.pm import log as L

    if name == "bpic2018":
        df = L.read_xes(BPIC2018)
    else:
        from verify_discovery import load as _load

        df = _load(name)
    if RES not in df.columns and "resource" in df.columns:
        df = df.rename(columns={"resource": RES})
    return df


def sample(df, n: int = SAMPLE_CASES):
    keep = df[CASE].drop_duplicates().iloc[:n]
    return df[df[CASE].isin(keep)]


def _status(key: str) -> int:
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith(key + ":"):
            return int(line.split()[1])
    return 0


def run_step(log: str, step: str) -> None:
    """One step in this process; prints ``RESULT <seconds> <summary>``."""
    from sklearn.cluster import KMeans

    from app.services.mining import advanced_discovery as AD
    from app.services.pm import advanced as A
    from app.services.pm import log as L

    df = load(log)
    t0 = time.perf_counter()
    if step == "format":
        out = f"{len(L.format_dataframe(df))} rows"
    elif step == "roles":
        out = f"{len(L.discover_organizational_roles(df))} roles"
    elif step.startswith("sna_"):
        r = L.discover_sna(df, step[4:])
        out = f"{len(r['resources'])} resources"
    elif step == "case_overlap":
        o = L.get_case_overlap(df)
        out = f"{len(o)} cases, max {max(o)}"
    elif step == "features":
        out = f"{A.extract_features_dataframe(df).shape}"
    elif step == "cluster_sample":
        subs = A.cluster_log(sample(df), KMeans(n_clusters=3, random_state=42, n_init=10))
        out = f"clusters {[s[CASE].nunique() for s in subs]}"
    elif step == "correlation":
        dfg, _ = A.discover_correlation_dfg(df)
        out = f"{len(dfg)} edges"
    elif step == "ilp":
        net, _, _ = A.discover_petri_net_ilp(df)
        out = f"{len(net.places)} places, {len(net.transitions)} transitions"
    elif step == "app_features":
        out = f"{len(AD.get_features(df)['rows'])} rows"
    elif step == "app_cluster":
        out = f"{[c['case_count'] for c in AD.cluster_log(df)['clusters']]}"
    elif step == "app_ilp":
        out = f"{len(AD.run_discovery_ilp(df)['places'])} places"
    elif step == "app_correlation":
        out = f"{AD.run_correlation_mining(df)['total_edges']} edges"
    else:
        raise SystemExit(f"unknown step {step}")
    print(f"RESULT {time.perf_counter() - t0:.3f} {out}", flush=True)


def _timed(args: list[str], timeout: float | None = None):
    try:
        proc = subprocess.run(
            ["/usr/bin/time", "-v", sys.executable, "-I", __file__, *args],
            capture_output=True, text=True, cwd=BACKEND, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return None, None, "TIMEOUT"
    m = re.search(r"RESULT (\S+) (.*)", proc.stdout)
    rss = re.search(r"Maximum resident set size \(kbytes\): (\d+)", proc.stderr)
    mb = f"{int(rss.group(1)) / 1024:.0f}" if rss else "?"
    if not m:
        tail = [ln for ln in proc.stderr.strip().splitlines() if ln.strip() and not ln.startswith("\t")]
        return None, mb, tail[-1][:100] if tail else "no output"
    return m.group(1), mb, m.group(2)


def stress(log_names: list[str], steps: list[str]) -> None:
    print(f"{'log':<12} {'step':<22} {'seconds':>9} {'peak RSS MB':>12}  result")
    for log in log_names:
        for step in steps:
            secs, mb, res = _timed(["step", log, step])
            print(f"{log:<12} {step:<22} {secs or 'FAIL':>9} {mb or '?':>12}  {res}", flush=True)


# ── XES files ────────────────────────────────────────────────────────


def run_xes(path: str, what: str) -> None:
    from app.services.pm import log as L

    t0 = time.perf_counter()
    df = L.read_xes(path)
    if what == "read":
        print(f"RESULT {time.perf_counter() - t0:.3f} {len(df)} events, {df[CASE].nunique()} cases, {df.shape[1]} columns")
        return
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out.xes"
        t0 = time.perf_counter()
        L.write_xes(L.format_dataframe(df), out)
        secs = time.perf_counter() - t0
        back = L.read_xes(out)
        print(f"RESULT {secs:.3f} {out.stat().st_size / 2**20:.0f} MB written, reads back {len(back)} events")


def xes(files: list[Path]) -> None:
    print(f"{'file':<34} {'step':<6} {'seconds':>9} {'peak RSS MB':>12}  result")
    for f in files:
        for what in ("read", "write"):
            secs, mb, res = _timed(["xesstep", str(f), what])
            print(f"{f.name:<34} {what:<6} {secs or 'FAIL':>9} {mb or '?':>12}  {res}", flush=True)


# ── parity on bpic2019 ───────────────────────────────────────────────


def _pm_job(step: str, out_path: str) -> None:
    from sklearn.cluster import KMeans

    from tests.pm_parity.oracle import KEYS, net_from_pm4py, net_signature, pm4py

    df = load("bpic2019")
    t0 = time.perf_counter()
    if step == "roles":
        roles = pm4py.discover_organizational_roles(df, resource_key=RES, **KEYS)
        res = sorted(tuple(sorted(map(str, r.activities))) for r in roles)
    elif step == "sna_handover":
        res = dict(pm4py.discover_handover_of_work_network(df, resource_key=RES, case_id_key=CASE, timestamp_key=TS).connections)
    elif step == "case_overlap":
        res = [int(x) for x in pm4py.get_case_overlap(df, **KEYS)]
    elif step == "features":
        f = pm4py.extract_features_dataframe(df, include_case_id=True, **KEYS)
        res = {c: f[c].to_numpy() for c in f.columns}
    elif step == "correlation":
        from pm4py.algo.discovery.correlation_mining import algorithm as cm

        res = cm.apply(df)[0]
    elif step == "cluster_sample":
        subs = pm4py.cluster_log(sample(df), sklearn_clusterer=KMeans(n_clusters=3, random_state=42, n_init=10), **KEYS)
        res = [sorted(str(t.attributes["concept:name"]) for t in s) for s in subs]
    elif step == "ilp_sample":
        res = net_signature(*net_from_pm4py(*pm4py.discover_petri_net_ilp(sample(df, 2000), **KEYS)))
    else:
        raise SystemExit(step)
    with open(out_path, "wb") as f:
        pickle.dump((time.perf_counter() - t0, res), f)


def _ours(step: str, df):
    import numpy as np
    from sklearn.cluster import KMeans

    from app.services.pm import advanced as A
    from app.services.pm import log as L
    from tests.pm_parity.oracle import net_signature

    if step == "roles":
        return sorted(tuple(r["activities"]) for r in L.discover_organizational_roles(df))
    if step == "sna_handover":
        r = L.discover_sna(df, "handover")
        idx = r["resources"]
        return {(idx[i], idx[j]): v for i, row in enumerate(r["matrix"]) for j, v in enumerate(row) if v}
    if step == "case_overlap":
        return L.get_case_overlap(df)
    if step == "features":
        f = A.extract_features_dataframe(df)
        return {c: f[c].to_numpy() for c in f.columns}
    if step == "correlation":
        return A.discover_correlation_dfg(df)[0]
    if step == "cluster_sample":
        return [sorted(s[CASE].unique()) for s in A.cluster_log(sample(df), KMeans(n_clusters=3, random_state=42, n_init=10))]
    if step == "ilp_sample":
        return net_signature(*A.discover_petri_net_ilp(sample(df, 2000)))
    raise SystemExit(step)


def _same(step: str, a, b) -> str:
    import numpy as np

    if step == "sna_handover":
        ok = set(a) == set(b) and all(abs(a[k] - b[k]) < 1e-9 for k in a)
    elif step == "features":
        ok = set(a) == set(b) and all(
            (a[c] == b[c]).all() if c == CASE else np.array_equal(a[c], b[c], equal_nan=True) for c in a
        )
    elif step == "correlation":
        if a == b:
            return "equal"
        diff = sum(1 for k in set(a) | set(b) if a.get(k) != b.get(k))
        return f"differs on {diff} edges (pm4py's LP is not optimal, see test_misc.py)"
    else:
        ok = a == b
    return "equal" if ok else "DIFFERENT"


def parity(steps: list[str], timeout: float) -> None:
    df = load("bpic2019")
    print(f"{'step':<16} {'pm4py s':>9} {'ours s':>9}  result")
    for step in steps:
        t0 = time.perf_counter()
        ours = _ours(step, df)
        ours_s = time.perf_counter() - t0
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "pm.pkl"
            try:
                subprocess.run([sys.executable, "-I", __file__, "pmjob", step, str(out)],
                               cwd=BACKEND, timeout=timeout, capture_output=True)
            except subprocess.TimeoutExpired:
                print(f"{step:<16} {'>' + str(int(timeout)):>9} {ours_s:>9.2f}  pm4py gave up after {timeout:.0f} s", flush=True)
                continue
            if not out.exists():
                print(f"{step:<16} {'FAIL':>9} {ours_s:>9.2f}  pm4py failed", flush=True)
                continue
            pm_s, ref = pickle.loads(out.read_bytes())
        print(f"{step:<16} {pm_s:>9.2f} {ours_s:>9.2f}  {_same(step, ours, ref)}", flush=True)


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "step":
        return run_step(sys.argv[2], sys.argv[3])
    if len(sys.argv) > 1 and sys.argv[1] == "xesstep":
        return run_xes(sys.argv[2], sys.argv[3])
    if len(sys.argv) > 1 and sys.argv[1] == "pmjob":
        return _pm_job(sys.argv[2], sys.argv[3])
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("mode", choices=["stress", "xes", "parity"])
    ap.add_argument("--logs", default=",".join(STRESS_LOGS))
    ap.add_argument("--steps")
    ap.add_argument("--files")
    ap.add_argument("--timeout", type=float, default=180)
    args = ap.parse_args()
    if args.mode == "stress":
        stress(args.logs.split(","), (args.steps or ",".join(STEPS)).split(","))
    elif args.mode == "xes":
        xes([Path(f) for f in args.files.split(",")] if args.files else BIG_XES)
    else:
        parity((args.steps or ",".join(PARITY_STEPS)).split(","), args.timeout)


if __name__ == "__main__":
    main()
