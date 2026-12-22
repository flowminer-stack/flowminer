"""The two stochastic conformance methods give the same answer every time.

Both sample the model with a random playout. It had no seed, so the fitness
of one log against one model changed from call to call, and the listed
variants also moved with the hash seed of the process.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from app.services.conformance import ConformanceService

BACKEND = Path(__file__).resolve().parent.parent
CASE, ACT, TS = "case:concept:name", "concept:name", "time:timestamp"


def _log() -> pd.DataFrame:
    """Loops and choices, so the playout has many runs to choose from."""
    rng = np.random.default_rng(8)
    rows = []
    for c in range(300):
        t = c * 1000
        trace = ["start"]
        while rng.random() < 0.6 and len(trace) < 12:
            trace.append(str(rng.choice(["check", "fix", "ask", "wait"])))
        trace.append(str(rng.choice(["accept", "reject"])))
        for a in trace:
            t += 10
            rows.append((f"c{c:03d}", a, t))
    df = pd.DataFrame(rows, columns=[CASE, ACT, "t"])
    df[TS] = pd.to_datetime(df.pop("t") + 1_600_000_000, unit="s", utc=True)
    return df


def test_emd_is_the_same_on_every_call():
    df = _log()
    first = ConformanceService().compute_stochastic_conformance(df)
    assert first["model_traces_sampled"] > 0
    assert 0.0 < first["emd_distance"] < 1.0
    for _ in range(3):
        assert ConformanceService().compute_stochastic_conformance(df) == first


def test_jsd_is_the_same_on_every_call():
    df = _log()
    first = ConformanceService().check_conformance(df, method="jsd")
    assert first["method"] == "jsd"
    for _ in range(3):
        assert ConformanceService().check_conformance(df, method="jsd") == first


_SCRIPT = """
import json, sys
sys.path.insert(0, "tests")
from test_stochastic_conformance_repeatable import _log
from app.services.conformance import ConformanceService
df = _log()
out = [ConformanceService().compute_stochastic_conformance(df), ConformanceService().check_conformance(df, method="jsd")]
json.dump(out, sys.stdout, default=str)
"""


def test_same_answer_under_every_hash_seed():
    def run(seed: str):
        env = dict(os.environ, PYTHONHASHSEED=seed)
        proc = subprocess.run([sys.executable, "-c", _SCRIPT], cwd=BACKEND, env=env,
                              capture_output=True, text=True, check=True)
        return json.loads(proc.stdout[proc.stdout.index("["):])

    first = run("1")
    for seed in ("2", "3"):
        assert run(seed) == first
