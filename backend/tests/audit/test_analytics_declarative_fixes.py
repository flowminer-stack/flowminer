"""Regression tests for the wave 2 declarative and discovery fixes.

A-113 to A-122 and A-103 to A-106 in docs/audits/2026-12-15/analytics-scorecard.md.
The proof tests in test_analytics_discovery*.py cover the reported cases;
these pin down the parts of each fix the proofs don't reach.
"""

from __future__ import annotations

import random
from datetime import timedelta

import pandas as pd
import pm4py
import pytest

from tests.audit.analytics_discovery_helpers import call, discovered_dfg, get_json, pm4py_frame
from tests.audit.analytics_support import running_example_df
from tests.audit.ground_truth import reference as ref
from tests.audit.ground_truth import synthetic as syn

PM4PY_KEYS = dict(case_id_key="case:concept:name", activity_key="concept:name",
                  timestamp_key="time:timestamp")


def _trace_log(traces: dict[str, str | list[str]]) -> pd.DataFrame:
    rows = []
    for i, (case, trace) in enumerate(traces.items()):
        for j, act in enumerate(trace):
            rows.append({"case": case, "activity": act, "resource": "r1",
                         "timestamp": (syn.T0 + timedelta(days=i, hours=j)).strftime("%Y-%m-%dT%H:%M:%SZ")})
    return pd.DataFrame(rows)


def _random_log(seed: int, n_cases: int = 150, alphabet: str = "ABCDE") -> pd.DataFrame:
    rng = random.Random(seed)
    return _trace_log({f"c{i}": [rng.choice(alphabet) for _ in range(rng.randint(1, 9))]
                       for i in range(n_cases)})


# ─── Log skeleton (A-114) ────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_log_skeleton_activity_frequencies_are_integers(audit):
    log_id = await audit.add_running_example()
    c = (await audit.get(f"/mining/log-skeleton/{log_id}"))["constraints"]
    assert c["activ_freq"]["register request"] == [1]
    assert all(isinstance(n, int) for counts in c["activ_freq"].values() for n in counts)
    for key in ("equivalence", "always_after", "always_before", "never_together", "directly_follows"):
        assert c[key] == sorted(c[key])
