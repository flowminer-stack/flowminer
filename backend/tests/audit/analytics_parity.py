"""Run engine functions on the Rust accelerator and on the Python fallback.

The backend requires ``flowminer_accel`` (the Rust crate in
``backend/rust_accel``), but many callers keep a pure-pandas path, which is
the oracle here. Both must return the same answer. This module
holds the logs, the functions and the comparison that ``test_rust_parity.py``
uses, and it runs on its own as a script for a wider report (it adds farm payments,
which is too slow on the Python path for every CI run):

    cd backend && python -m tests.audit.analytics_parity [--farm] [--strict] [--json out.json]

Every wrapper in ``app.services.rust_accel`` checks ``RUST_AVAILABLE`` on each
call, and ``app.services.transition_cache`` checks ``_RUST_OK``. ``python_path``
turns both off for the duration of a block.
"""

from __future__ import annotations

import contextlib
import json
import math
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path

import pandas as pd

from tests.audit.analytics_support import EXAMPLES
from tests.audit.ground_truth import synthetic as syn

REL_TOL = 1e-9
ABS_TOL = 1e-9


# ─── Switching paths ─────────────────────────────────────────────────────────


@contextlib.contextmanager
def python_path() -> Iterator[None]:
    """Run the block on the pure-Python fallbacks, whatever is installed."""
    from app.services import rust_accel, transition_cache

    saved = (rust_accel.RUST_AVAILABLE, transition_cache._RUST_OK)
    rust_accel.RUST_AVAILABLE = False
    transition_cache._RUST_OK = False
    transition_cache.clear_cache()
    try:
        yield
    finally:
        rust_accel.RUST_AVAILABLE, transition_cache._RUST_OK = saved
        transition_cache.clear_cache()


def rust_installed() -> bool:
    from app.services import rust_accel

    return bool(rust_accel.RUST_AVAILABLE)


# ─── Logs ────────────────────────────────────────────────────────────────────


def _load(path: Path, **cols) -> pd.DataFrame:
    from app.services.ingestion import IngestionService

    return IngestionService().load_event_log(file_path=str(path), **cols)


def _from_plain(df: pd.DataFrame, tmp: Path, name: str) -> pd.DataFrame:
    path = tmp / f"{name}.csv"
    df.to_csv(path, index=False)
    return _load(
        path, case_id_col="case", activity_col="activity", timestamp_col="timestamp",
        resource_col="resource" if "resource" in df.columns else None,
        cost_col="cost" if "cost" in df.columns else None,
    )


def running_example(_tmp: Path) -> pd.DataFrame:
    return _load(
        EXAMPLES / "running-example.csv", case_id_col="case:concept:name",
        activity_col="Activity", timestamp_col="time:timestamp",
        resource_col="Resource", cost_col="Costs",
    )


def farm_payments(_tmp: Path) -> pd.DataFrame:
    return _load(
        EXAMPLES / "farm_payments.csv", case_id_col="case_id", activity_col="activity",
        timestamp_col="timestamp", resource_col="resource",
    )


def _synthetic(name: str) -> Callable[[Path], pd.DataFrame]:
    return lambda tmp: _from_plain(syn.ALL_GENERATORS[name]()[0], tmp, name)


# The running example and every planted log in ground_truth/synthetic.py.
LOGS: dict[str, Callable[[Path], pd.DataFrame]] = {"running_example": running_example}
LOGS.update({name: _synthetic(name) for name in syn.ALL_GENERATORS})


# ─── Functions ───────────────────────────────────────────────────────────────


def _engine():
    from app.services.mining_engine import mining_engine

    return mining_engine


def _most_frequent_edge(df: pd.DataFrame) -> tuple[str, str]:
    d = df.sort_values(["case:concept:name", "time:timestamp"], kind="stable")
    nxt = d.groupby("case:concept:name")["concept:name"].shift(-1)
    pairs = pd.DataFrame({"s": d["concept:name"], "t": nxt}).dropna().value_counts()
    return tuple(pairs.index[0]) if len(pairs) else ("x", "y")


def _most_frequent_activity(df: pd.DataFrame) -> str:
    return str(df["concept:name"].value_counts().index[0])


def _prefix_features(df: pd.DataFrame):
    from app.services.predictive import _extract_prefix_features

    feats, acts = _extract_prefix_features(df)
    cols = sorted(feats.columns)
    feats = feats[cols].sort_values(["case_id", "prefix_length"], kind="stable")
    return {"activities": acts, "rows": feats.to_dict("records")}


FUNCS: dict[str, Callable[[pd.DataFrame], object]] = {
    "discover dfg": lambda df: _engine().run_discovery(df, "dfg"),
    "discover heuristic": lambda df: _engine().run_discovery(df, "heuristic"),
    "discover inductive": lambda df: _engine().run_discovery(df, "inductive"),
    "variants": lambda df: _engine().run_variant_analysis(df),
    "statistics": lambda df: _engine().compute_statistics(df),
    "bottlenecks": lambda df: _engine().run_bottleneck_analysis(df),
    "performance dfg": lambda df: _engine().get_performance_dfg(df),
    "efg": lambda df: _engine().get_efg(df),
    "temporal profile": lambda df: _engine().get_temporal_profile(df),
    "rework": lambda df: _engine().get_rework(df),
    "edge stats": lambda df: _engine().get_edge_stats(df, *_most_frequent_edge(df)),
    "case overlap": lambda df: _engine().get_case_overlap(df),
    "batches": lambda df: _engine().get_batches(df),
    "sna handover": lambda df: _engine().get_sna(df, network_type="handover"),
    "sna working_together": lambda df: _engine().get_sna(df, network_type="working_together"),
    "sna subcontracting": lambda df: _engine().get_sna(df, network_type="subcontracting"),
    "social network": lambda df: _engine().get_social_network(df),
    "conformance token replay": lambda df: _engine().run_conformance(df, method="token_replay"),
    "activity detail": lambda df: _engine().get_activity_detail(df, _most_frequent_activity(df)),
    "digital twin": lambda df: _engine().digital_twin_parameters(df),
    "prefix features": _prefix_features,
    "insights": lambda df: _engine().generate_insights(df),
}


# ─── Comparison ──────────────────────────────────────────────────────────────


def to_json(value) -> object:
    """Round-trip through JSON, the way the API serialises results."""
    return json.loads(json.dumps(value, default=str))


def diff(a, b, path: str = "$", out: list | None = None, limit: int = 8) -> list[str]:
    """Differences between two JSON values, floats within REL_TOL."""
    out = [] if out is None else out
    if len(out) >= limit:
        return out
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b), key=str):
            if k not in a or k not in b:
                out.append(f"{path}.{k}: only on {'rust' if k in a else 'python'}")
            else:
                diff(a[k], b[k], f"{path}.{k}", out, limit)
    elif isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            out.append(f"{path}: length rust={len(a)} python={len(b)}")
        for i, (x, y) in enumerate(zip(a, b)):
            diff(x, y, f"{path}[{i}]", out, limit)
    elif (isinstance(a, (int, float)) and isinstance(b, (int, float))
          and not isinstance(a, bool) and not isinstance(b, bool)):
        if not (math.isclose(a, b, rel_tol=REL_TOL, abs_tol=ABS_TOL)
                or (math.isnan(a) and math.isnan(b))):
            out.append(f"{path}: rust={a!r} python={b!r}")
    elif a != b:
        out.append(f"{path}: rust={str(a)[:80]!r} python={str(b)[:80]!r}")
    return out


def _record_key(record: dict) -> str:
    """Sort key for a record: its text fields and its numbers to 6 digits."""
    def norm(v):
        if isinstance(v, float):
            return f"{v:.6g}"
        if isinstance(v, (dict, list)):
            return json.dumps(v, sort_keys=True, default=str)[:200]
        return str(v)
    return json.dumps({k: norm(v) for k, v in sorted(record.items())}, sort_keys=True)


def canonical(value) -> object:
    """Put lists of records in a fixed order, so tied items compare equal.

    Lists of plain values keep their order: an activity sequence is data.
    Fields that carry a rank (a variant's ``id``) still differ when two paths
    break a tie differently, which is the point for those.
    """
    if isinstance(value, dict):
        return {k: canonical(v) for k, v in value.items()}
    if isinstance(value, list):
        items = [canonical(v) for v in value]
        if items and all(isinstance(v, dict) for v in items):
            items.sort(key=_record_key)
        return items
    return value


def run_both(fn: Callable[[pd.DataFrame], object], df: pd.DataFrame) -> tuple[object, object]:
    """``fn`` on the Rust path, then on the Python path, each on its own copy."""
    from app.services import transition_cache

    transition_cache.clear_cache()
    rust = to_json(fn(df.copy()))
    with python_path():
        python = to_json(fn(df.copy()))
    return rust, python


# ─── Script mode ─────────────────────────────────────────────────────────────


def main() -> int:  # pragma: no cover - manual report
    import argparse
    import sys
    import time

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--farm", action="store_true", help="add the 1,500-case farm payments log (slow)")
    ap.add_argument("--json", help="write every result to this file")
    ap.add_argument("--only", action="append", default=[], help="function name to run (repeatable)")
    ap.add_argument("--strict", action="store_true", help="compare list order too")
    args = ap.parse_args()
    if not rust_installed():
        print("flowminer_accel is not installed; nothing to compare", file=sys.stderr)
        return 2
    logs = dict(LOGS)
    if args.farm:
        logs["farm_payments"] = farm_payments
    funcs = {k: v for k, v in FUNCS.items() if not args.only or k in args.only}
    results, failures = [], 0
    with tempfile.TemporaryDirectory() as tmp:
        for log_name, loader in logs.items():
            df = loader(Path(tmp))
            for fname, fn in funcs.items():
                t0 = time.perf_counter()
                try:
                    rust, python = run_both(fn, df)
                    diffs = (diff(rust, python) if args.strict
                             else diff(canonical(rust), canonical(python)))
                except Exception as e:  # noqa: BLE001
                    diffs = [f"error: {type(e).__name__}: {e}"]
                failures += bool(diffs)
                results.append({"log": log_name, "function": fname, "diffs": diffs})
                print(f"{log_name:22} {fname:26} {'DIFF' if diffs else 'ok  '} "
                      f"{time.perf_counter() - t0:6.2f}s {'; '.join(diffs)[:240]}", flush=True)
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=1))
    print(f"{failures} of {len(results)} pairs differ")
    return 1 if failures else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
