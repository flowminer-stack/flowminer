"""Bundled example logs for parity tests, in the app's standard columns."""

from __future__ import annotations

import gzip
from functools import lru_cache
from pathlib import Path

import pandas as pd

EX = Path(__file__).resolve().parents[3] / "docs" / "examples"

# (file, case col, activity col, timestamp col)
FLAT_LOGS = {
    "running-example": ("running-example.csv", "case:concept:name", "concept:name", "time:timestamp"),
    "hr1": ("HR_Onboarding.1.csv", "Employee_ID", "Activity", "Timestamp"),
    "hr2": ("HR_Onboarding.2.csv", "Employee_ID", "Activity", "Timestamp"),
    "tpch": ("tpch_order_to_cash.csv", "case_id", "activity", "timestamp"),
    "farm": ("farm_payments.csv", "case_id", "activity", "timestamp"),
    "bpic2019": ("bpic2019_p2p.csv.gz", "case_id", "activity", "timestamp"),
}

# Small enough for slow oracles (alignments, ILP) in the default test run.
SMALL = ["running-example", "hr1", "hr2", "tpch"]

OCEL_FILES = {
    "order-management": EX / "sample-order-management.jsonocel",
    "container-logistics": EX / "container_logistics.json",
}


@lru_cache(maxsize=None)
def _load(name: str) -> pd.DataFrame:
    fname, case, act, ts = FLAT_LOGS[name]
    path = EX / fname
    if fname.endswith(".gz"):
        with gzip.open(path, "rt") as f:
            df = pd.read_csv(f)
    else:
        df = pd.read_csv(path)
    df = df.rename(columns={case: "case:concept:name", act: "concept:name", ts: "time:timestamp"})
    df["case:concept:name"] = df["case:concept:name"].astype(str)
    df["concept:name"] = df["concept:name"].astype(str)
    df["time:timestamp"] = pd.to_datetime(df["time:timestamp"], utc=True, format="mixed")
    return df.sort_values(["case:concept:name", "time:timestamp"], kind="mergesort").reset_index(drop=True)


def load(name: str) -> pd.DataFrame:
    """A fresh copy, so a test (or pm4py) mutating it can't leak."""
    return _load(name).copy()
