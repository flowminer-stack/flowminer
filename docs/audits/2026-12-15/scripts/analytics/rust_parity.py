"""Compare the Rust accelerator with the pure-Python fallback, function by function.

Production images ship ``flowminer_accel`` (Rust). A source install without
it, the test suite, and any future arm64 image without a wheel use the
Python fallbacks. Both must return the same numbers.

Run inside the backend image, which has the Rust module, with the repo's
example and synthetic logs mounted:

    docker run --rm -v $PWD/docs/audits/2026-12-15/scripts/analytics:/audit:ro \
        -v $PWD/docs/examples:/examples:ro \
        -v $PWD/backend/tests/audit/ground_truth:/gt:ro \
        ghcr.io/flowminer-stack/flowminer-backend:dev-overhaul \
        python /audit/rust_parity.py > rust_parity.json

The script calls the mining engine with ``RUST_AVAILABLE`` on and then off
(the wrappers in ``app.services.rust_accel`` check the flag on every call)
and diffs the two results with a relative tolerance of 1e-6.
"""

from __future__ import annotations

import importlib.util
import json
import math
import sys
import time
import traceback

import pandas as pd

sys.path.insert(0, "/app")

from app.services import rust_accel  # noqa: E402
from app.services.ingestion import IngestionService  # noqa: E402
from app.services.mining_engine import mining_engine  # noqa: E402

assert rust_accel.RUST_AVAILABLE, "run this inside the backend image (needs flowminer_accel)"

spec = importlib.util.spec_from_file_location("synthetic", "/gt/synthetic.py")
syn = importlib.util.module_from_spec(spec)
spec.loader.exec_module(syn)


def load_csv(path, **cols) -> pd.DataFrame:
    return IngestionService().load_event_log(file_path=path, **cols)


def from_plain(df: pd.DataFrame, tmp: str) -> pd.DataFrame:
    df.to_csv(tmp, index=False)
    return load_csv(tmp, case_id_col="case", activity_col="activity", timestamp_col="timestamp",
                    resource_col="resource" if "resource" in df.columns else None,
                    cost_col="cost" if "cost" in df.columns else None)


LOGS = {
    "running_example": lambda: load_csv(
        "/examples/running-example.csv", case_id_col="case:concept:name", activity_col="Activity",
        timestamp_col="time:timestamp", resource_col="Resource", cost_col="Costs"),
    "sepsis": lambda: load_csv(
        "/examples/sepsis.csv", case_id_col="case_id", activity_col="activity",
        timestamp_col="timestamp", resource_col="resource"),
}
for name in ("bottleneck", "rework", "handover", "batching", "four_eyes", "duplicate_timestamps",
             "mixed_timezones", "dst", "non_ascii", "single_case", "sla", "drift"):
    gen = syn.ALL_GENERATORS[name]
    LOGS[name] = (lambda g=gen, n=name: from_plain(g()[0], f"/tmp/{n}.csv"))


def first_edge(df):
    d = df.sort_values(["case:concept:name", "time:timestamp"], kind="stable")
    nxt = d.groupby("case:concept:name")["concept:name"].shift(-1)
    pairs = pd.DataFrame({"s": d["concept:name"], "t": nxt}).dropna().value_counts()
    return pairs.index[0] if len(pairs) else ("x", "y")


FUNCS = {
    "discover dfg": lambda df: mining_engine.run_discovery(df, "dfg"),
    "discover heuristic": lambda df: mining_engine.run_discovery(df, "heuristic"),
    "discover inductive": lambda df: mining_engine.run_discovery(df, "inductive"),
    "variants": lambda df: mining_engine.run_variant_analysis(df),
    "statistics": lambda df: mining_engine.compute_statistics(df),
    "bottlenecks": lambda df: mining_engine.run_bottleneck_analysis(df),
    "performance dfg": lambda df: mining_engine.get_performance_dfg(df),
    "efg": lambda df: mining_engine.get_efg(df),
    "temporal profile": lambda df: mining_engine.get_temporal_profile(df),
    "rework": lambda df: mining_engine.get_rework(df),
    "edge stats": lambda df: mining_engine.get_edge_stats(df, *first_edge(df)),
    "case overlap": lambda df: mining_engine.get_case_overlap(df),
    "batches": lambda df: mining_engine.get_batches(df),
    "sna handover": lambda df: mining_engine.get_sna(df, network_type="handover"),
    "sna working_together": lambda df: mining_engine.get_sna(df, network_type="working_together"),
    "social network": lambda df: mining_engine.get_social_network(df),
    "conformance token replay": lambda df: mining_engine.run_conformance(df, method="token_replay"),
    "insights": lambda df: mining_engine.generate_insights(df),
}


def diff(a, b, path="$", rel=1e-6, out=None, limit=5):
    out = [] if out is None else out
    if len(out) >= limit:
        return out
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b), key=str):
            if k not in a or k not in b:
                out.append(f"{path}.{k}: only in {'rust' if k in a else 'python'}")
            else:
                diff(a[k], b[k], f"{path}.{k}", rel, out, limit)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            out.append(f"{path}: length rust={len(a)} python={len(b)}")
        for i, (x, y) in enumerate(zip(a, b)):
            diff(x, y, f"{path}[{i}]", rel, out, limit)
    elif isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        if not (math.isclose(a, b, rel_tol=rel, abs_tol=1e-9) or (math.isnan(a) and math.isnan(b))):
            out.append(f"{path}: rust={a!r} python={b!r}")
    elif a != b:
        out.append(f"{path}: rust={str(a)[:80]!r} python={str(b)[:80]!r}")
    return out


def canonical(x, drop_extra: set | None = None):
    """Sort lists of dicts by their string fields, so tie order doesn't count."""
    if isinstance(x, dict):
        return {k: canonical(v, drop_extra) for k, v in x.items() if not (drop_extra and k in drop_extra)}
    if isinstance(x, list):
        items = [canonical(v, drop_extra) for v in x]
        if items and all(isinstance(v, dict) for v in items):
            def key(d):
                return tuple(sorted((k, str(v)) for k, v in d.items() if isinstance(v, str)))
            items = sorted(items, key=key)
        return items
    return x


def extra_keys(a, b, path="$", out=None):
    out = set() if out is None else out
    if isinstance(a, dict) and isinstance(b, dict):
        for k in set(a) ^ set(b):
            out.add(k)
        for k in set(a) & set(b):
            extra_keys(a[k], b[k], f"{path}.{k}", out)
    elif isinstance(a, list) and isinstance(b, list):
        for x, y in zip(a, b):
            extra_keys(x, y, path, out)
    return out


def classify(r, p):
    """equal / order-only / rounding-only / differ, plus the diffs that decide it."""
    if not diff(r, p):
        return "equal", []
    extra = extra_keys(r, p)
    cr, cp = canonical(r, extra), canonical(p, extra)
    if not diff(cr, cp):
        return ("order-only" if not extra else "order+schema"), sorted(extra)
    if not diff(cr, cp, rel=5e-3):
        return "rounding-only", [f"extra keys: {sorted(extra)}"] if extra else []
    return "differ", diff(cr, cp, rel=5e-3) + ([f"extra keys: {sorted(extra)}"] if extra else [])


def run(fn, df):
    t0 = time.perf_counter()
    try:
        res = json.loads(json.dumps(fn(df.copy()), default=str))
        return res, time.perf_counter() - t0, None
    except Exception as e:  # noqa: BLE001
        return None, time.perf_counter() - t0, f"{type(e).__name__}: {str(e)[:160]} @ {traceback.format_exc().splitlines()[-3].strip()[:120]}"


results = []
for log_name, loader in LOGS.items():
    df = loader()
    for fname, fn in FUNCS.items():
        rust_accel.RUST_AVAILABLE = True
        r, rt, rerr = run(fn, df)
        rust_accel.RUST_AVAILABLE = False
        p, pt, perr = run(fn, df)
        rust_accel.RUST_AVAILABLE = True
        if rerr or perr:
            status, diffs = "error", []
        else:
            status, diffs = classify(r, p)
        results.append({"log": log_name, "function": fname, "status": status,
                        "rust_s": round(rt, 4), "python_s": round(pt, 4),
                        "rust_error": rerr, "python_error": perr, "diffs": diffs})
        print(f"{log_name:20} {fname:26} {status:6} rust={rt:7.3f}s py={pt:7.3f}s "
              f"{(rerr or perr or '; '.join(diffs))[:200]}", file=sys.stderr, flush=True)

json.dump(results, sys.stdout, indent=1)
