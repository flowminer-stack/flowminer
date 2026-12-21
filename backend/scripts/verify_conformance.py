"""Big-log checks for the native conformance code.

Two jobs:

* ``stress``: wall time and memory of every conformance function on
  bpic2019 (1.6M events), bpic2019 replicated with fresh case ids (x4,
  6.4M events) and a synthetic high-variant log (400k cases, most of them
  unique). The model is the IMf (0.2) net of the log, so cases deviate.
  Each step runs in its own process under ``/usr/bin/time -v``. "seconds"
  is the step alone (model discovery not included), "peak RSS" the whole
  process (loading the log with pandas usually dominates) and "step MB"
  how far the step pushed RSS above what the loaded log and model held.
* ``parity``: pm4py against our code on bpic2019, one function at a time,
  each pm4py run in its own process. A pm4py run is given up after
  ``--timeout`` seconds (default 180) and reported as such.

    python scripts/verify_conformance.py stress [--logs bpic2019,...] [--steps tbr,...]
    python scripts/verify_conformance.py parity [--steps tbr,precision,...]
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

STRESS_LOGS = ["bpic2019", "bpic2019x4", "variants"]
STEPS = [
    "encode", "tbr", "precision", "generalization", "align_inline",
    "footprints", "playout", "app_token_replay", "app_alignment",
]
NOISE = 0.2
# Cases in the "align_sample" parity step: pm4py can't align all of
# bpic2019 in its time, so it also gets a slice it can finish.
SAMPLE_CASES = 5000


def sample(df):
    keep = set(sorted(df["case:concept:name"].unique())[:SAMPLE_CASES])
    return df[df["case:concept:name"].isin(keep)]


def load(name: str):
    from verify_discovery import load as _load

    return _load(name)


def model(df):
    from app.services.pm.discovery import discover_petri_net_inductive

    return discover_petri_net_inductive(df, NOISE)


def _status(key: str) -> int:
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith(key + ":"):
            return int(line.split()[1])
    return 0


def _aligned_summary(aligned) -> str:
    from app.services.pm import conformance as C

    done = [a for a in aligned if a is not None]
    f = C.fitness_from_alignments(aligned)
    return f"{len(done)}/{len(aligned)} cases aligned, avg fitness {f['average_trace_fitness']:.4f}"


def run_step(log: str, step: str) -> None:
    """One step in this process; prints ``RESULT <seconds> <step MB> <summary>``."""
    from app.services import conformance as svc
    from app.services.pm import conformance as C

    df = load(log)
    net, im, fm = model(df)
    rss_before = _status("VmRSS")
    try:  # reset the peak-RSS mark so VmHWM below is this step's peak
        Path("/proc/self/clear_refs").write_text("5")
    except OSError:
        pass
    t0 = time.perf_counter()
    if step == "encode":
        e = C.encode_log(df)
        out = f"{len(e.case_ids)} cases, {len(e.labels)} activities, net {len(net.places)}p/{len(net.transitions)}t"
    elif step == "tbr":
        diag = C.token_based_replay(df, net, im, fm)
        f = C.fitness_from_replay(diag)
        out = f"avg fitness {f['average_trace_fitness']:.4f}, log fitness {f['log_fitness']:.4f}"
    elif step == "precision":
        out = f"precision {C.precision_token_based_replay(df, net, im, fm):.4f}"
    elif step == "generalization":
        out = f"generalization {C.generalization_tbr(df, net, im, fm):.4f}"
    elif step == "align_inline":
        # The budget a request gets (conformance.INLINE_ALIGNMENT_TIME_S).
        t = svc.INLINE_ALIGNMENT_TIME_S
        out = _aligned_summary(C.conformance_diagnostics_alignments(df, net, im, fm, min(30, t), t))
    elif step == "align_job":
        # The background job's budget (conformance.ALIGNMENT_TIME_S).
        t = svc.ALIGNMENT_TIME_S
        out = _aligned_summary(C.conformance_diagnostics_alignments(df, net, im, fm, min(30, t), t))
    elif step == "footprints":
        per, fit = C.footprints_conformance(df, net, im, fm)
        out = f"log fitness {fit['log_fitness']:.4f}, {sum(r['is_footprints_fit'] for r in per)} fit cases"
    elif step == "playout":
        out = f"{len(set(C.playout(net, im, fm, no_traces=10_000, max_trace_length=200)))} distinct runs of 10000"
    elif step == "app_token_replay":
        r = svc.ConformanceService()._token_replay_conformance(df, net, im, fm)
        out = f"fitness {r['fitness']:.4f} precision {r['precision']:.4f} generalization {r['generalization']:.4f}"
    elif step == "app_alignment":
        r = svc.ConformanceService()._alignment_conformance(df, net, im, fm, svc.ALIGNMENT_TIME_S)
        out = f"fitness {r['fitness']:.4f}, unaligned {r.get('unaligned_cases', 0)} of {r['total_cases']}"
    else:
        raise SystemExit(f"unknown step {step}")
    secs = time.perf_counter() - t0
    extra = max(_status("VmHWM") - rss_before, 0) / 1024
    print(f"RESULT {secs:.3f} {extra:.0f} {out}", flush=True)


def stress(log_names: list[str], steps: list[str]) -> None:
    print(f"{'log':<12} {'step':<16} {'seconds':>9} {'peak RSS MB':>12} {'step MB':>8}  result")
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
            tail = [ln for ln in proc.stderr.strip().splitlines() if ln.strip() and not ln.startswith("\t")]
            res = m.group(3) if m else (tail[-1][:100] if tail else "no output")
            mb = f"{int(rss.group(1)) / 1024:.0f}" if rss else "?"
            print(f"{log:<12} {step:<16} {secs:>9} {mb:>12} {extra:>8}  {res}", flush=True)


# ── parity on bpic2019 ───────────────────────────────────────────────


def _pm_job(step: str, out_path: str) -> None:
    """Run pm4py's version of ``step`` on bpic2019 and pickle its numbers."""
    from tests.pm_parity.oracle import KEYS, net_to_pm4py, pm4py

    df = load("bpic2019")
    net, im, fm = net_to_pm4py(*model(df))
    t0 = time.perf_counter()
    if step == "tbr":
        diag = pm4py.conformance_diagnostics_token_based_replay(df, net, im, fm, **KEYS)
        res = [(d["trace_is_fit"], d["missing_tokens"], d["consumed_tokens"], d["remaining_tokens"],
                d["produced_tokens"]) for d in diag]
    elif step == "precision":
        res = pm4py.precision_token_based_replay(df, net, im, fm, **KEYS)
    elif step == "generalization":
        res = pm4py.generalization_tbr(df, net, im, fm, **KEYS)
    elif step in ("align", "align_sample"):
        if step == "align_sample":
            df = sample(df)
        log = pm4py.convert_to_event_log(df, case_id_key=KEYS["case_id_key"])
        aligned = pm4py.conformance_diagnostics_alignments(log, net, im, fm, max_align_time_trace=30, max_align_time=600)
        res = [None if a is None else a["cost"] for a in aligned]
    elif step == "footprints":
        from pm4py.algo.conformance.footprints import algorithm as fc
        from pm4py.algo.discovery.footprints import algorithm as fd

        log = pm4py.convert_to_event_log(df, case_id_key=KEYS["case_id_key"])
        ft = fd.apply(log, variant=fd.Variants.TRACE_BY_TRACE)
        fpm = fd.apply(net, im, fm, variant=fd.Variants.PETRI_REACH_GRAPH)
        res = [r["is_footprints_fit"] for r in fc.apply(ft, fpm, variant=fc.Variants.TRACE_EXTENSIVE)]
    else:
        raise SystemExit(step)
    with open(out_path, "wb") as f:
        pickle.dump((time.perf_counter() - t0, res), f)


def _ours(step: str, df, net, im, fm):
    from app.services.pm import conformance as C

    if step == "tbr":
        return [(d["trace_is_fit"], d["missing_tokens"], d["consumed_tokens"], d["remaining_tokens"],
                 d["produced_tokens"]) for d in C.token_based_replay(df, net, im, fm)]
    if step == "precision":
        return C.precision_token_based_replay(df, net, im, fm)
    if step == "generalization":
        return C.generalization_tbr(df, net, im, fm)
    if step in ("align", "align_sample"):
        if step == "align_sample":
            df = sample(df)
        return [None if a is None else a["cost"] for a in C.conformance_diagnostics_alignments(df, net, im, fm, 30, 600)]
    if step == "footprints":
        return [r["is_footprints_fit"] for r in C.footprints_conformance(df, net, im, fm)[0]]
    raise SystemExit(step)


def _compare(step: str, theirs, ours) -> str:
    if isinstance(theirs, float):
        return f"pm4py {theirs:.6f} ours {ours:.6f} diff {ours - theirs:+.6f}"
    if step.startswith("align"):
        both = [(a, b) for a, b in zip(theirs, ours) if a is not None and b is not None]
        same = sum(a == b for a, b in both)
        return (f"pm4py aligned {sum(a is not None for a in theirs)}, ours {sum(b is not None for b in ours)} "
                f"of {len(ours)}; equal cost on {same}/{len(both)} aligned by both")
    same = sum(a == b for a, b in zip(theirs, ours))
    return f"same on {same}/{len(ours)} cases"


def parity(steps: list[str], timeout: float) -> None:
    df = load("bpic2019")
    net, im, fm = model(df)
    print(f"bpic2019: {len(df)} events, IMf {NOISE} net {len(net.places)} places, {len(net.transitions)} transitions")
    for step in steps:
        t0 = time.perf_counter()
        ours = _ours(step, df, net, im, fm)
        t_ours = time.perf_counter() - t0
        with tempfile.NamedTemporaryFile(suffix=".pkl") as tmp:
            try:
                subprocess.run(
                    [sys.executable, __file__, "pmjob", step, tmp.name],
                    cwd=BACKEND, timeout=timeout, capture_output=True, check=True,
                )
                with open(tmp.name, "rb") as f:
                    t_pm, theirs = pickle.load(f)
                verdict = _compare(step, theirs, ours)
                print(f"{step:<15} pm4py {t_pm:8.1f}s  ours {t_ours:7.2f}s  {verdict}", flush=True)
            except subprocess.TimeoutExpired:
                print(f"{step:<15} pm4py gave up after {timeout:.0f}s  ours {t_ours:7.2f}s", flush=True)
            except subprocess.CalledProcessError as e:
                err = (e.stderr or b"").decode(errors="replace").strip().splitlines()
                print(f"{step:<15} pm4py failed ({err[-1][:80] if err else e.returncode})  ours {t_ours:7.2f}s", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("stress")
    s.add_argument("--logs", default=",".join(STRESS_LOGS))
    s.add_argument("--steps", default=",".join(STEPS))
    p = sub.add_parser("parity")
    p.add_argument("--steps", default="tbr,precision,generalization,footprints,align_sample,align")
    p.add_argument("--timeout", type=float, default=180.0)
    st = sub.add_parser("step")
    st.add_argument("log")
    st.add_argument("step")
    pj = sub.add_parser("pmjob")
    pj.add_argument("step")
    pj.add_argument("out")
    a = ap.parse_args()
    if a.cmd == "stress":
        stress(a.logs.split(","), a.steps.split(","))
    elif a.cmd == "parity":
        parity(a.steps.split(","), a.timeout)
    elif a.cmd == "pmjob":
        _pm_job(a.step, a.out)
    else:
        run_step(a.log, a.step)


if __name__ == "__main__":
    main()
