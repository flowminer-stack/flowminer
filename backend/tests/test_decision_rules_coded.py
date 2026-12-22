"""Decision rules from integer codes give what the frame-per-activity route
gives: same trees, same text, same accuracies, in the same order.

The coded route also fits each tree on the distinct rows with weights. The
logs here have few distinct rows per activity (weights are used) as well as
many (they are not), and group sizes around the smallest-leaf bound.
"""

import numpy as np
import pandas as pd
import pytest

from app.services.mining import advanced_discovery as AD

CASE, ACT, TS = "case:concept:name", "concept:name", "time:timestamp"


def _log(seed: int, few: bool = False) -> pd.DataFrame:
    """``few``: attributes with a handful of values each, so most rows of an
    activity repeat and the trees are fitted on weighted distinct rows."""
    rng = np.random.default_rng(seed)
    n_acts = int(rng.integers(3, 9))
    rows = []
    for c in range(int(rng.integers(40, 400))):
        t = int(rng.integers(0, 5000))
        kind = int(rng.integers(0, 4))
        amount = float(rng.integers(0, 6)) if seed % 2 else float(rng.normal(100, 30))
        for _ in range(int(rng.integers(1, 10))):
            t += int(rng.choice([0, 0, 30, 400]))
            # The path leans on the attributes, so the trees have something to find.
            a = (kind + int(rng.integers(0, 2)) + (1 if amount > 2 else 0)) % n_acts
            rows.append((
                f"c{c}" if seed % 3 else f"c{c:04d}", f"a{a}", t,
                f"r{int(rng.integers(0, 5))}", kind, amount,
                None if rng.random() < 0.1 else f"k{kind}", int(rng.integers(0, 3)) + 10**12,
            ))
    df = pd.DataFrame(rows, columns=[CASE, ACT, "t", "org:resource", "kind", "amount", "label", "big"])
    df[TS] = pd.to_datetime(df.pop("t") + 1_600_000_000, unit="s", utc=True)
    if seed % 4 == 0:
        df.loc[df.index[::7], "amount"] = np.nan
    if seed % 5 == 0:
        df["kind"] = df["kind"].astype("int32")
        df["amount"] = df["amount"].astype("float32")
    if seed % 2 == 0:
        df = df.sample(frac=1.0, random_state=seed).reset_index(drop=True)
    if few:
        df["amount"] = (df["amount"].fillna(1.0) // 40).where(df["amount"].notna())
        df = df.drop(columns=["big"] if seed % 2 else ["big", "org:resource"])
    return df


@pytest.mark.parametrize("few", [False, True])
@pytest.mark.parametrize("seed", range(40))
def test_coded_rules_match_frames(seed, few):
    df = _log(seed, few)
    coded = AD._decision_rules_coded(df)
    assert coded is not None
    assert coded == AD._decision_rules_frames(df)
    if seed < 5:
        assert coded, "the generated logs are meant to give rules"


def test_weights_are_used_and_not_used(monkeypatch):
    seen = []
    from sklearn.tree import DecisionTreeClassifier

    real = DecisionTreeClassifier.fit

    def fit(self, X, y, sample_weight=None, **kw):
        seen.append(sample_weight is not None)
        return real(self, X, y, sample_weight=sample_weight, **kw)

    monkeypatch.setattr(DecisionTreeClassifier, "fit", fit)
    AD._decision_rules_coded(_log(1))
    assert seen and True not in seen
    del seen[:]
    for seed in range(1, 6):
        AD._decision_rules_coded(_log(seed, few=True))
    assert seen.count(True) > 20


@pytest.mark.parametrize("seed", range(6))
def test_only_text_attributes(seed):
    df = _log(seed)[[CASE, ACT, TS, "org:resource", "label"]]
    coded = AD._decision_rules_coded(df)
    assert coded is not None and coded == AD._decision_rules_frames(df)


def test_public_function_sorts_and_cuts():
    df = _log(3)
    out = AD.discover_decision_rules(df)
    want = AD._decision_rules_frames(df)
    want.sort(key=lambda r: -r["training_accuracy"])
    assert out == {"rules": want[:50], "activity_count": len(want)}


def test_no_attributes():
    df = _log(1)[[CASE, ACT, TS]]
    assert AD.discover_decision_rules(df) == {"rules": [], "reason": "no usable case attributes"}
    assert AD._decision_rules_frames(df) == {"rules": [], "reason": "no usable case attributes"}


@pytest.mark.parametrize("change", ["missing_activity", "missing_time", "case_ends_name", "bool_attr", "int_case", "nullable_int"])
def test_logs_the_coded_route_declines(change):
    df = _log(1)
    if change == "missing_activity":
        df.loc[5, ACT] = None
    elif change == "missing_time":
        df.loc[5, TS] = pd.NaT
    elif change == "case_ends_name":
        df.loc[df[ACT] == "a1", ACT] = "(case ends)"
    elif change == "bool_attr":
        df["flag"] = df["kind"] > 1
    elif change == "int_case":
        df[CASE] = pd.factorize(df[CASE])[0]
    elif change == "nullable_int":
        df["kind"] = df["kind"].astype("Int64")
    assert AD._decision_rules_coded(df) is None
    assert isinstance(AD.discover_decision_rules(df)["rules"], list)


@pytest.mark.parametrize("seed", [311, 453])
def test_a_node_one_row_short_of_two_leaves(seed):
    """These two logs have a node of ``2 * min_leaf - 1`` rows. With the
    weight bound half a row under ``min_leaf`` the weighted tree searched
    that node for a split, found none, and had drawn random numbers the
    plain tree had not: a later tie between two features went the other way."""
    df = _log(seed, few=True)
    assert AD._decision_rules_coded(df) == AD._decision_rules_frames(df)
