"""Which edges a drift lists must not depend on the hash seed of the process.

The added, removed and changed edges are cut to five each. Ties used to fall
in the order Python iterates a set of string pairs, so two workers could
list different edges for the same drift. Ties now go by the edge's names.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

from app.services.drift import DriftDetector

BACKEND = Path(__file__).resolve().parent.parent

_SCRIPT = """
import json, sys
import numpy as np, pandas as pd
from app.services.drift import DriftDetector
rng = np.random.default_rng(3)
rows = []
for c in range(400):
    day = int(rng.integers(0, 360))
    t = day * 86400
    late = day >= 180
    for _ in range(int(rng.integers(2, 7))):
        t += 60
        rows.append((f"c{c:04d}", f"a{int(rng.integers(0, 7)) + (7 if late else 0)}", t))
df = pd.DataFrame(rows, columns=["case:concept:name", "concept:name", "t"])
df["time:timestamp"] = pd.to_datetime(df.pop("t") + 1_600_000_000, unit="s", utc=True)
out = DriftDetector().detect_drifts(df, "quarter", sensitivity=0.05)
assert out["drifts"], "the log is built to drift"
json.dump(out, sys.stdout, sort_keys=True, default=str)
"""


def _run(hash_seed: str) -> dict:
    env = dict(os.environ, PYTHONHASHSEED=hash_seed)
    proc = subprocess.run([sys.executable, "-c", _SCRIPT], cwd=BACKEND, env=env,
                          capture_output=True, text=True, check=True)
    return json.loads(proc.stdout)


def test_same_edges_under_every_hash_seed():
    first = _run("1")
    # More edges appear and vanish than the five that are listed, with ties.
    assert any(len(p["added_edges"]) == 5 for p in first["drifts"])
    for seed in ("2", "3", "4"):
        assert _run(seed) == first


def test_ties_go_by_name():
    before = {("a", "b"): 0.25, ("a", "c"): 0.25, ("x", "y"): 0.25, ("k", "l"): 0.25}
    after = {("a", "b"): 0.3, ("a", "c"): 0.2, ("z", "b"): 0.1, ("z", "a"): 0.1, ("m", "n"): 0.3}
    got = DriftDetector()._explain_changes(before, after)
    assert got["added"] == [["m", "n"], ["z", "a"], ["z", "b"]]
    assert got["removed"] == [["k", "l"], ["x", "y"]]
    assert [m["edge"] for m in got["magnitude"]] == [["a", "b"], ["a", "c"]]
