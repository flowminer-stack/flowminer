"""Big-file check for the native OCEL code (app.services.pm.ocel).

Runs every OCEL function the app calls on one file, prints the wall time of
each step and the peak RSS, and with ``--pm4py`` compares the results with
pm4py 2.7.22.4 run in a child process (killed after ``--pm4py-timeout``
seconds; the steps it finished are still compared).

    python scripts/verify_ocel.py FILE [--pm4py] [--skip ocpn,features]

Run it under ``/usr/bin/time -v`` for the process-wide peak RSS. The files
are untrusted downloads: this only parses them.
"""

from __future__ import annotations

import argparse
import json
import os
import resource
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

STEPS = ["read", "summary", "ocdfg", "graphs", "type_activities", "flatten", "features", "ocpn", "write"]
GRAPHS = ["object_interaction", "object_descendants", "object_inheritance", "object_cobirth", "object_codeath"]


def _rss_mb() -> float:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024


def _ext_reader(path: str):
    """The pm4py reader ocel_store used to pick for this file."""
    import pm4py

    ext = os.path.splitext(path)[1].lower()
    if ext == ".sqlite":
        names = ["read_ocel2_sqlite", "read_ocel_sqlite"]
    elif ext in (".xml", ".xmlocel"):
        names = ["read_ocel2_xml", "read_ocel_xml"]
    else:
        names = ["read_ocel2_json", "read_ocel_json"]

    def read(p):
        last = None
        for n in names:
            try:
                o = getattr(pm4py, n)(p)
                if o is not None:
                    return o
            except Exception as e:  # wrong layout for this reader, try the next
                last = e
        raise ValueError(f"pm4py could not read {p}: {last}")

    return read


def digest(step: str, ocel, api, *, pm4py: bool) -> dict:
    """A comparable summary of one step's result."""
    if step == "read":
        return {
            "events": len(ocel.events), "objects": len(ocel.objects), "relations": len(ocel.relations),
            "o2o": len(ocel.o2o) if ocel.o2o is not None else 0,
            "changes": len(ocel.object_changes) if ocel.object_changes is not None else 0,
            "activities": {str(k): int(v) for k, v in ocel.events["ocel:activity"].value_counts().items()},
        }
    if step == "summary":
        s = api.ocel_objects_summary(ocel)
        return {"rows": len(s), "duration_sum": round(float(s["lifecycle_duration"].sum()), 3),
                "lifecycle_len_sum": int(s["activities_lifecycle"].map(len).sum()),
                "interacting_sum": int(s["interacting_objects"].map(len).sum())}
    if step == "ocdfg":
        d = api.discover_ocdfg(ocel)
        n = (lambda v: len(v)) if pm4py else (lambda v: v)
        return {view: {ot: sorted([f"{a}->{b}", n(v)] for (a, b), v in m.items()) for ot, m in d["edges"][view].items()}
                for view in ("total_objects", "unique_objects", "event_couples")}
    if step == "graphs":
        out = {}
        for g in GRAPHS:
            edges = api.discover_objects_graph(ocel, graph_type=g)
            out[g] = [len(edges), hash(frozenset(edges)) & 0xFFFFFFFF if not pm4py else None]
        return {g: v[0] for g, v in out.items()}
    if step == "type_activities":
        return {str(k): sorted(map(str, v)) for k, v in api.ocel_object_type_activities(ocel).items()}
    if step == "flatten":
        types = list(api.ocel_get_object_types(ocel))
        out = {}
        for t in types:
            f = api.ocel_flattening(ocel, t)
            out[str(t)] = [len(f), int(f["case:concept:name"].nunique()) if len(f) else 0]
        return out
    if step == "features":
        types = list(api.ocel_get_object_types(ocel))
        out = {}
        for t in types[:3]:
            # The app builds the first 100 rows only; the full table of a big
            # log is objects x paths floats and can need tens of GB.
            if pm4py:
                f = api.extract_ocel_features(ocel, obj_type=t).head(100)
            else:
                f = api.extract_ocel_features(ocel, t, limit=100)
            out[str(t)] = [list(f.shape), round(float(f.to_numpy(dtype=float).sum()), 2)]
        return out
    if step == "ocpn":
        r = api.discover_oc_petri_net(ocel)
        return {str(t): [len(n[0].places), len(n[0].transitions), len(n[0].arcs)] for t, n in r["petri_nets"].items()}
    raise ValueError(step)


def run_pm4py(path: str, steps: list[str], out_path: str) -> None:
    """Child process: pm4py's results, one JSON line per finished step."""
    import pm4py

    with open(out_path, "w") as out:
        t = time.time()
        ocel = _ext_reader(path)(path)
        out.write(json.dumps({"step": "read", "s": time.time() - t, "d": digest("read", ocel, pm4py, pm4py=True)}) + "\n")
        out.flush()
        for step in steps:
            if step in ("read", "write"):
                continue
            t = time.time()
            try:
                d = digest(step, ocel, pm4py, pm4py=True)
            except Exception as e:  # report and go on
                d = {"error": repr(e)[:300]}
            out.write(json.dumps({"step": step, "s": time.time() - t, "d": d}) + "\n")
            out.flush()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--pm4py", action="store_true")
    ap.add_argument("--pm4py-timeout", type=float, default=180)
    ap.add_argument("--skip", default="")
    ap.add_argument("--pm4py-skip", default="features,ocpn",
                    help="steps not run with pm4py (its features and OC Petri net are slow)")
    ap.add_argument("--child", help=argparse.SUPPRESS)
    args = ap.parse_args()
    skip = {s for s in args.skip.split(",") if s}
    steps = [s for s in STEPS if s not in skip]

    if args.child:
        run_pm4py(args.file, steps, args.child)
        return

    from app.services import ocel_store
    from app.services.pm import ocel as api

    report = {"file": args.file, "bytes": os.path.getsize(args.file), "ours": {}}
    t = time.time()
    try:
        ocel = ocel_store._read_ocel(args.file)
    except ValueError as e:
        # ocel_store's bounds refuse it; say so and read it directly.
        report["refused_by_ocel_store"] = str(e)
        print(f"ocel_store refused the file: {e}", flush=True)
        t = time.time()
        ocel = api.read_ocel(args.file)
    report["ours"]["read"] = {"s": round(time.time() - t, 2), "rss_mb": round(_rss_mb()), "d": digest("read", ocel, api, pm4py=False)}
    print(f"read      {report['ours']['read']['s']:8.2f}s  rss {_rss_mb():7.0f} MB  "
          f"{len(ocel.events)} events, {len(ocel.objects)} objects, {len(ocel.relations)} relations", flush=True)
    for step in steps:
        if step == "read":
            continue
        t = time.time()
        if step == "write":
            out = "/tmp/verify_ocel_write.json"
            api.write_ocel2_json(ocel, out)
            back = api.read_ocel_json(out)
            d = {"events": len(back.events), "objects": len(back.objects), "relations": len(back.relations)}
            os.remove(out)
        else:
            d = digest(step, ocel, api, pm4py=False)
        s = time.time() - t
        report["ours"][step] = {"s": round(s, 2), "rss_mb": round(_rss_mb()), "d": d}
        print(f"{step:9} {s:8.2f}s  rss {_rss_mb():7.0f} MB", flush=True)

    if args.pm4py:
        import tempfile

        fd, child_out = tempfile.mkstemp(suffix=".jsonl")
        os.close(fd)
        cmd = [sys.executable, os.path.abspath(__file__), args.file, "--child", child_out,
               "--skip", ",".join(filter(None, [args.skip, args.pm4py_skip]))]
        t = time.time()
        try:
            subprocess.run(cmd, timeout=args.pm4py_timeout, check=False)
            note = "finished"
        except subprocess.TimeoutExpired:
            note = f"killed after {args.pm4py_timeout:.0f}s"
        report["pm4py_note"] = f"{note} ({time.time() - t:.1f}s)"
        with open(child_out) as f:
            theirs = [json.loads(line) for line in f if line.strip()]
        os.remove(child_out)
        report["pm4py"] = {}
        for r in theirs:
            ours = report["ours"].get(r["step"], {}).get("d")
            same = ours == r["d"]
            report["pm4py"][r["step"]] = {"s": round(r["s"], 2), "same": same}
            if not same:
                report["pm4py"][r["step"]]["theirs"] = str(r["d"])[:400]
                report["pm4py"][r["step"]]["ours"] = str(ours)[:400]
            print(f"pm4py {r['step']:9} {r['s']:8.2f}s  {'same' if same else 'DIFFERENT'}", flush=True)
        print("pm4py:", report["pm4py_note"])
    for step in report["ours"].values():
        step.pop("d", None)
    print("REPORT " + json.dumps(report))


if __name__ == "__main__":
    main()
