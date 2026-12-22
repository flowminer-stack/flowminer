"""Forests are trained on several threads and give the same predictions.

The trees of a forest are independent once their seeds are drawn, so the
thread count must not show in any number the service returns. Prediction
stays on one thread: there the order the threads finish in would.
"""

import numpy as np
import pandas as pd
import pytest

from app.services import predictive as P

CASE, ACT, TS = "case:concept:name", "concept:name", "time:timestamp"


def _log() -> pd.DataFrame:
    rng = np.random.default_rng(5)
    rows = []
    for c in range(260):
        t = int(rng.integers(0, 90 * 86400))
        slow = rng.random() < 0.4
        trace = ["register", "check"] + (["rework", "check"] if slow else []) + [str(rng.choice(["approve", "reject"]))]
        for a in trace:
            t += int(rng.integers(60, 7200)) * (6 if slow else 1)
            rows.append((f"c{c:03d}", a, t))
    df = pd.DataFrame(rows, columns=[CASE, ACT, "t"])
    df[TS] = pd.to_datetime(df.pop("t") + 1_600_000_000, unit="s", utc=True)
    return df


def _results() -> dict:
    df = _log()
    service = P.PredictiveService()
    return {
        "outcome": service.predict_outcome(df),
        "next": service.predict_next_activity(df),
        "suffix": service.predict_suffix(df),
        "open": service.score_open_cases(df, 86400.0),
    }


def test_same_predictions_on_one_thread_and_on_four(monkeypatch):
    monkeypatch.setenv(P.TRAIN_THREADS_ENV, "1")
    one = _results()
    monkeypatch.setenv(P.TRAIN_THREADS_ENV, "4")
    four = _results()
    assert one == four
    assert one["outcome"]["predictions"] and one["next"]["predictions"]


def test_a_fitted_forest_predicts_on_one_thread(monkeypatch):
    from sklearn.ensemble import RandomForestClassifier

    monkeypatch.setenv(P.TRAIN_THREADS_ENV, "3")
    seen = []
    real = RandomForestClassifier.fit

    def fit(self, X, y, **kw):
        seen.append(self.n_jobs)
        return real(self, X, y, **kw)

    monkeypatch.setattr(RandomForestClassifier, "fit", fit)
    rng = np.random.default_rng(0)
    X, y = rng.random((200, 4)), rng.integers(0, 2, 200)
    model = RandomForestClassifier(n_estimators=10, random_state=42, n_jobs=1)
    P._fit(model, X, y)
    assert seen == [3]
    assert model.n_jobs == 1


@pytest.mark.parametrize("raw,want", [("5", 5), ("0", None), ("-2", None), ("many", None), ("", None)])
def test_thread_setting(monkeypatch, raw, want):
    monkeypatch.setenv(P.TRAIN_THREADS_ENV, raw)
    got = P.train_threads()
    assert got == want if want else 1 <= got <= 8


@pytest.mark.parametrize("threads", ["1", "3", "8"])
def test_forest_votes_on_threads_are_the_same_floats(monkeypatch, threads):
    from sklearn.ensemble import RandomForestClassifier

    rng = np.random.default_rng(1)
    X, y = rng.random((6000, 6)), rng.integers(0, 5, 6000)
    model = RandomForestClassifier(n_estimators=37, max_depth=9, random_state=42, n_jobs=1).fit(X, y)
    monkeypatch.setenv(P.TRAIN_THREADS_ENV, threads)
    assert np.array_equal(P._proba(model, X), model.predict_proba(X))
    assert np.array_equal(P._proba(model, X[:50]), model.predict_proba(X[:50]))
