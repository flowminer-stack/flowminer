"""Big-log checks for the native discovery, BPMN and PNML code.

Two jobs:

* ``stress``: wall time and memory of every step on bpic2019 (1.6M events),
  bpic2019 replicated with fresh case ids (x4 and x6) and a synthetic
  high-variant log. Each step runs in its own process under
  ``/usr/bin/time -v``. "peak RSS" is the whole process (loading the log
  with pandas usually dominates); "step MB" is how far the step itself
  pushed RSS above what the loaded log already held.
* ``parity``: pm4py against our code on bpic2019, one comparison at a time.
  pm4py needs minutes and several GB here; ``--skip`` leaves out steps.

    python scripts/verify_discovery.py stress [--logs bpic2019,bpic2019x4,...]
    python scripts/verify_discovery.py parity [--steps im_tree,imf_tree,...]
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
sys.path.insert(0, str(BACKEND))

STRESS_LOGS = ["bpic2019", "bpic2019x4", "bpic2019x6", "variants"]
STEPS = ["load", "im_tree", "imf_tree", "tree_to_net", "im_net", "alpha", "heuristics", "start_end", "bpmn_export", "pnml_export"]


def load(name: str):
    import numpy as np
    import pandas as pd

    from tests.pm_parity import logs

    if name == "bpic2019":
        return logs.load("bpic2019")
    if name.startswith("bpic2019x"):
        k = int(name[len("bpic2019x"):])
        base = logs.load("bpic2019")
        parts = []
        for i in range(k):
            part = base.copy()
            part["case:concept:name"] = part["case:concept:name"] + f"#{i}"
            parts.append(part)
        return pd.concat(parts, ignore_index=True)
    if name == "variants":
        # 400k cases over 120 activities; most traces are unique. Each case
        # walks a random path through a sparse random successor graph.
        rng = np.random.default_rng(1)
        n_cases, n_acts = 400_000, 120
        succ = np.stack([rng.choice(n_acts, size=6, replace=False) for _ in range(n_acts)])
        lengths = rng.integers(3, 25, size=n_cases)
        state = rng.integers(0, 10, size=n_cases)
        case_parts, act_parts, pos_parts = [], [], []
        for step in range(int(lengths.max())):
            alive = np.nonzero(lengths > step)[0]
            case_parts.append(alive)
            act_parts.append(state[alive])
            pos_parts.append(np.full(len(alive), step))
            state = succ[state, rng.integers(0, 6, size=n_cases)]
        cases = np.concatenate(case_parts)
        acts = np.concatenate(act_parts)
        pos = np.concatenate(pos_parts)
        labels = np.array([f"act{i:03d}" for i in range(n_acts)])
        df = pd.DataFrame({
            "case:concept:name": cases.astype(str),
            "concept:name": labels[acts],
            "time:timestamp": pd.Timestamp("2020-01-01", tz="UTC") + pd.to_timedelta(pos, unit="m"),
        })
        df = df.sort_values(["case:concept:name", "time:timestamp"], kind="mergesort").reset_index(drop=True)
        return df
    raise SystemExit(f"unknown log {name}")


def run_step(log: str, step: str) -> None:
    """One step in this process; prints ``RESULT <seconds> <summary>``."""
    from app.services.pm import bpmn as B
    from app.services.pm import discovery as D

    df = load(log)
    rss_before = _status("VmRSS")
    try:  # reset the peak-RSS mark so VmHWM below is this step's peak
        Path("/proc/self/clear_refs").write_text("5")
    except OSError:
        pass
    t0 = time.perf_counter()
    if step == "load":
        out = f"{len(df)} events, {df['case:concept:name'].nunique()} cases, {df['concept:name'].nunique()} activities"
    elif step == "im_tree":
        out = f"{len(str(D.discover_process_tree_inductive(df)))} chars"
    elif step == "imf_tree":
        out = f"{len(str(D.discover_process_tree_inductive(df, 0.2)))} chars"
    elif step == "tree_to_net":
        tree = D.discover_process_tree_inductive(df)
        t0 = time.perf_counter()
        net, _, _ = D.convert_tree_to_petri_net(tree)
        out = f"{len(net.places)} places, {len(net.transitions)} transitions"
    elif step == "im_net":
        net, _, _ = D.discover_petri_net_inductive(df)
        out = f"{len(net.places)} places, {len(net.transitions)} transitions"
    elif step == "alpha":
        net, _, _ = D.discover_petri_net_alpha(df)
        out = f"{len(net.places)} places"
    elif step == "heuristics":
        net, _, _ = D.discover_petri_net_heuristics(df)
        out = f"{len(net.places)} places, {len(net.transitions)} transitions"
    elif step == "start_end":
        out = f"{len(D.get_start_activities(df))} start, {len(D.get_end_activities(df))} end"
    elif step == "bpmn_export":
        xml = B.to_xml(B.layout(B.convert_to_bpmn(*D.discover_petri_net_inductive(df))))
        out = f"{len(xml)} bytes"
    elif step == "pnml_export":
        out = f"{len(B.to_pnml(*D.discover_petri_net_inductive(df)))} bytes"
    else:
        raise SystemExit(f"unknown step {step}")
    secs = time.perf_counter() - t0
    extra = max(_status("VmHWM") - rss_before, 0) / 1024
    print(f"RESULT {secs:.3f} {extra:.0f} {out}", flush=True)


def _status(key: str) -> int:
    """A kB value from /proc/self/status."""
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith(key + ":"):
            return int(line.split()[1])
    return 0


def stress(log_names: list[str], steps: list[str]) -> None:
    print(f"{'log':<12} {'step':<12} {'seconds':>9} {'peak RSS MB':>12} {'step MB':>8}  result")
    for log in log_names:
        for step in steps:
            proc = subprocess.run(
                ["/usr/bin/time", "-v", sys.executable, __file__, "step", log, step],
                capture_output=True, text=True, cwd=BACKEND,
            )
            m = re.search(r"RESULT (\S+) (\S+) (.*)", proc.stdout)
            rss = re.search(r"Maximum resident set size \(kbytes\): (\d+)", proc.stderr)
            secs = m.group(1) if m else "FAIL"
            extra = m.group(2) if m else "?"
            res = m.group(3) if m else proc.stderr.strip().splitlines()[-1][:80]
            mb = f"{int(rss.group(1)) / 1024:.0f}" if rss else "?"
            print(f"{log:<12} {step:<12} {secs:>9} {mb:>12} {extra:>8}  {res}", flush=True)


def parity(steps: list[str]) -> None:
    """pm4py against ours on bpic2019, one step at a time."""
    from tests.pm_parity.oracle import KEYS, net_from_pm4py, net_signature, pm4py, tree_from_pm4py

    from app.services.pm import discovery as D
    from app.services.pm.objects import to_string

    df = load("bpic2019")
    tree_str = lambda t: to_string(t)  # noqa: E731
    jobs = {
        "im_tree": (lambda: tree_from_pm4py(pm4py.discover_process_tree_inductive(df.copy(), **KEYS)),
                    lambda: D.discover_process_tree_inductive(df), tree_str),
        "imf_tree": (lambda: tree_from_pm4py(pm4py.discover_process_tree_inductive(df.copy(), noise_threshold=0.2, **KEYS)),
                     lambda: D.discover_process_tree_inductive(df, 0.2), tree_str),
        "im_net": (lambda: net_from_pm4py(*pm4py.discover_petri_net_inductive(df.copy(), **KEYS)),
                   lambda: D.discover_petri_net_inductive(df), lambda n: net_signature(*n)),
        "alpha": (lambda: net_from_pm4py(*pm4py.discover_petri_net_alpha(df.copy(), **KEYS)),
                  lambda: D.discover_petri_net_alpha(df), lambda n: net_signature(*n)),
        "heuristics": (lambda: net_from_pm4py(*pm4py.discover_petri_net_heuristics(df.copy(), **KEYS)),
                       lambda: D.discover_petri_net_heuristics(df), lambda n: net_signature(*n)),
        "start_end": (lambda: (list(pm4py.get_start_activities(df, **KEYS).items()), list(pm4py.get_end_activities(df, **KEYS).items())),
                      lambda: (list(D.get_start_activities(df).items()), list(D.get_end_activities(df).items())), lambda x: x),
    }
    for step in steps:
        theirs_fn, ours_fn, key = jobs[step]
        t0 = time.perf_counter()
        theirs = theirs_fn()
        t1 = time.perf_counter()
        ours = ours_fn()
        t2 = time.perf_counter()
        ok = key(ours) == key(theirs)
        print(f"bpic2019 {step:<12} {'SAME' if ok else 'DIFFERS'}  pm4py {t1 - t0:.2f}s  ours {t2 - t1:.2f}s", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("stress")
    s.add_argument("--logs", default=",".join(STRESS_LOGS))
    s.add_argument("--steps", default=",".join(STEPS))
    p = sub.add_parser("parity")
    p.add_argument("--steps", default="start_end,alpha,heuristics,imf_tree,im_tree,im_net")
    st = sub.add_parser("step")
    st.add_argument("log")
    st.add_argument("step")
    a = ap.parse_args()
    if a.cmd == "stress":
        stress(a.logs.split(","), a.steps.split(","))
    elif a.cmd == "parity":
        parity(a.steps.split(","))
    else:
        run_step(a.log, a.step)


if __name__ == "__main__":
    main()
