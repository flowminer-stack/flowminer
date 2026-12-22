"""
Predictive process monitoring: remaining time, outcome (SLA breach), next
activity and trace suffix, plus the cases-at-risk alarm and SHAP
explanations on top of them.

Models are sklearn tree ensembles trained on features of every prefix of
every case:
    [prefix_length, elapsed_seconds, unique_activities_so_far,
     hour_of_day, day_of_week, rework_count, last_activity (one-hot)]
The training rows include each case's full trace, so the models know what
a finished case looks like. Above ``MAX_TRAINING_CASES`` cases the models
train on a seeded random sample of cases.

Every case is scored at its current state, all events observed so far, and
with the model fitted on the case folds that left it out. That makes each
score out-of-sample, and the SHAP card explains that same model.

Trained models are persisted (``app.services.model_store``) per
``(event_log_id, kind)`` with a content hash of the log, so repeat requests
reuse them. ``event_log_id=None`` trains on every request.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd

from app.services import model_store
from app.services.ingestion import ACTIVITY_COL, CASE_COL, TIMESTAMP_COL
from app.services.rust_accel import compute_prefix_features as _rs_prefix_features

logger = logging.getLogger(__name__)


# ─── Feature engineering ─────────────────────────────────────────────────────


def _extract_prefix_features(df: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Build one row per (case_id, prefix_length) with engineered features.

    For completed cases, ``remaining_seconds`` is the target for the
    remaining-time regressor. For outcome classification, we label cases
    as "slow" if their total duration is above the median of completed
    cases — so the classifier can be trained on prefixes of completed
    cases alone.
    """
    # Rust fast path: one native pass instead of the Python triple loop +
    # ~1.3M-dict materialisation (all four predictive endpoints share this).
    if TIMESTAMP_COL in df.columns:
        try:
            rs = _rs_prefix_features(df)
        except Exception as e:  # noqa: BLE001 - never let accel break prediction
            logger.warning("Rust prefix features failed (%s); using pandas path", e)
            rs = None
        if rs is not None:
            return rs

    rows: list[dict[str, Any]] = []
    activity_tokens: set[str] = set()

    # Stable sort by [case, timestamp] so events tied on a timestamp keep their
    # ingestion order — deterministic and matching the Rust fast path. (A plain
    # timestamp sort with the default quicksort makes prefixes non-reproducible
    # on day-granularity logs.)
    grouped = df.sort_values(
        [CASE_COL, TIMESTAMP_COL], kind="mergesort"
    ).groupby(CASE_COL, sort=False)
    case_infos = []

    for case_id, group in grouped:
        activities = group[ACTIVITY_COL].tolist()
        timestamps = group[TIMESTAMP_COL].tolist()
        n_events = len(activities)
        if n_events < 2:
            continue

        try:
            total_duration = (timestamps[-1] - timestamps[0]).total_seconds()
        except Exception:
            continue

        activity_tokens.update(activities)
        case_infos.append((str(case_id), activities, timestamps, total_duration))

    if not case_infos:
        return pd.DataFrame(), []

    # Build feature rows at each prefix length
    for case_id, activities, timestamps, total_duration in case_infos:
        for pl in range(1, len(activities)):
            elapsed = (timestamps[pl - 1] - timestamps[0]).total_seconds()
            remaining = total_duration - elapsed
            prefix_activities = activities[:pl]
            unique_so_far = len(set(prefix_activities))
            rework_count = len(prefix_activities) - unique_so_far
            last_ts = timestamps[pl - 1]

            row: dict[str, Any] = {
                "case_id": case_id,
                "prefix_length": pl,
                "elapsed_seconds": float(elapsed),
                "remaining_seconds": float(remaining),
                "total_seconds": float(total_duration),
                "unique_activities_so_far": unique_so_far,
                "rework_count": rework_count,
                "hour_of_day": int(getattr(last_ts, "hour", 0) or 0),
                "day_of_week": int(getattr(last_ts, "dayofweek", getattr(last_ts, "weekday", lambda: 0)()) if hasattr(last_ts, "dayofweek") else 0),
                "last_activity": activities[pl - 1],
                "is_last_prefix": pl == len(activities) - 1,
            }
            rows.append(row)

    feats = pd.DataFrame(rows)
    return feats, sorted(activity_tokens)


def _onehot_activity(feats: pd.DataFrame, activities: list[str]) -> np.ndarray:
    """Convert the ``last_activity`` column into a one-hot matrix using a
    fixed column order (so the shape is stable across calls)."""
    if feats.empty or not activities:
        return np.zeros((len(feats), 0))
    index_by_act = {act: i for i, act in enumerate(activities)}
    out = np.zeros((len(feats), len(activities)))
    for r, act in enumerate(feats["last_activity"].tolist()):
        col = index_by_act.get(act)
        if col is not None:
            out[r, col] = 1
    return out


def _assemble_X(feats: pd.DataFrame, activities: list[str]) -> np.ndarray:
    numeric_cols = [
        "prefix_length",
        "elapsed_seconds",
        "unique_activities_so_far",
        "rework_count",
        "hour_of_day",
        "day_of_week",
    ]
    if feats.empty:
        return np.zeros((0, len(numeric_cols) + len(activities)))
    num = feats[numeric_cols].to_numpy(dtype=float)
    cat = _onehot_activity(feats, activities)
    return np.concatenate([num, cat], axis=1)


# ─── Current state, training rows and folds ──────────────────────────────────

# Next-activity target for "nothing follows: the case ends here".
END_LABEL = "(case ends)"

# Above this many cases, models train on a random sample of cases (A-017).
# Training on all 251k BPIC2019 cases took the backend past 5 GiB.
MAX_TRAINING_CASES = 20_000

_NUMERIC_COLS = [
    "prefix_length",
    "elapsed_seconds",
    "unique_activities_so_far",
    "rework_count",
    "hour_of_day",
    "day_of_week",
]


def _utc(ts: Any) -> pd.Timestamp:
    """A timestamp in UTC; a naive one is read as UTC."""
    t = pd.Timestamp(ts)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def _current_state_features(df: pd.DataFrame) -> pd.DataFrame:
    """One row per case at its current state: every event observed so far.

    ``_extract_prefix_features`` builds prefixes 1..n-1 for training and
    never includes a case's latest event, so scoring "the latest prefix"
    from it scored an open [A, Slow] case as [A] and skipped cases with one
    event (A-318). These rows use all n events. ``elapsed_seconds`` is the
    time from the first to the last event, as in training; ``first_ts`` and
    ``last_ts`` let callers measure time at an as-of moment.
    """
    cols = ["case_id", *_NUMERIC_COLS, "remaining_seconds", "total_seconds",
            "last_activity", "is_last_prefix", "is_terminal", "first_ts", "last_ts"]
    if df.empty or TIMESTAMP_COL not in df.columns:
        return pd.DataFrame(columns=cols)
    d = df[[CASE_COL, ACTIVITY_COL, TIMESTAMP_COL]].sort_values(
        [CASE_COL, TIMESTAMP_COL], kind="mergesort"
    )
    g = d.groupby(CASE_COL, sort=True)
    first_ts = g[TIMESTAMP_COL].first()
    last_ts = g[TIMESTAMP_COL].last()
    n = g.size()
    uniq = g[ACTIVITY_COL].nunique()
    elapsed = (last_ts - first_ts).dt.total_seconds()
    out = pd.DataFrame({
        "case_id": first_ts.index.astype(str),
        "prefix_length": n.to_numpy(dtype=int),
        "elapsed_seconds": elapsed.to_numpy(dtype=float),
        "unique_activities_so_far": uniq.to_numpy(dtype=int),
        "rework_count": (n - uniq).to_numpy(dtype=int),
        "hour_of_day": last_ts.dt.hour.to_numpy(dtype=int),
        "day_of_week": last_ts.dt.dayofweek.to_numpy(dtype=int),
        "remaining_seconds": 0.0,
        "total_seconds": elapsed.to_numpy(dtype=float),
        "last_activity": g[ACTIVITY_COL].last().astype(str).to_numpy(),
        "is_last_prefix": False,
        "is_terminal": True,
        "first_ts": first_ts.to_numpy(),
        "last_ts": last_ts.to_numpy(),
    })
    return out[cols]


def _sample_training_cases(df: pd.DataFrame, seed: int = 42) -> tuple[pd.DataFrame, int, int]:
    """The events of at most MAX_TRAINING_CASES random cases.

    Returns ``(frame, cases_used, cases_in_log)``. The sample is seeded, so
    the same log trains the same model.
    """
    case_ids = df[CASE_COL].unique()
    n = int(len(case_ids))
    if n <= MAX_TRAINING_CASES:
        return df, n, n
    rng = np.random.default_rng(seed)
    keep = rng.choice(case_ids, size=MAX_TRAINING_CASES, replace=False)
    return df[df[CASE_COL].isin(keep)], MAX_TRAINING_CASES, n


# A case counts as finished when its last activity ends at least this share
# of the cases it appears in.
_END_SHARE = 0.5


def _finished_cases(df: pd.DataFrame) -> set[str]:
    """Cases whose last activity usually ends a case.

    A log can hold running cases, and their last event is not an end. Only
    cases that stop at an activity that ends most of the cases it appears
    in add a full-trace training row, so a running case doesn't teach the
    models that nothing follows its current step.
    """
    d = df[[CASE_COL, ACTIVITY_COL, TIMESTAMP_COL]].sort_values(
        [CASE_COL, TIMESTAMP_COL], kind="mergesort"
    )
    last = d.groupby(CASE_COL, sort=False)[ACTIVITY_COL].last()
    appears = d.drop_duplicates([CASE_COL, ACTIVITY_COL])[ACTIVITY_COL].value_counts()
    share = last.value_counts() / appears
    end_acts = set(share[share >= _END_SHARE].index)
    return set(last[last.isin(end_acts)].index.astype(str))


def _training_features(df: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Training rows: prefixes 1..n-1 of every case, plus the full trace of
    each finished case (see ``_finished_cases``).

    The full trace (``is_terminal``) teaches the models what a finished
    case looks like: nothing remains and nothing comes next. Without it a
    finished case scored at its current state would be extrapolated.
    """
    feats, activities = _extract_prefix_features(df)
    terminal = _current_state_features(df).drop(columns=["first_ts", "last_ts"])
    terminal = terminal[terminal["case_id"].isin(_finished_cases(df))]
    if feats.empty:
        feats = terminal.iloc[0:0]
    else:
        feats = feats.assign(is_terminal=False)
    rows = pd.concat([feats, terminal], ignore_index=True)
    vocab = sorted(set(activities) | set(terminal["last_activity"].astype(str)))
    return rows, vocab


def _case_folds(case_ids: list[str], n_splits: int, seed: int = 42) -> dict[str, int]:
    """Assign whole cases to folds, so no case is split across train and
    validation (row-level folds leaked a case's other prefixes)."""
    unique = sorted(set(case_ids))
    order = np.random.default_rng(seed).permutation(len(unique))
    return {unique[j]: int(pos % n_splits) for pos, j in enumerate(order)}


TRAIN_THREADS_ENV = "FLOWMINER_TRAIN_THREADS"


def train_threads() -> int:
    """Threads a forest is trained on: the positive whole number in
    ``FLOWMINER_TRAIN_THREADS``, else one per core up to 8."""
    raw = os.environ.get(TRAIN_THREADS_ENV, "").strip()
    if raw.isdigit() and int(raw) > 0:
        return int(raw)
    return max(1, min(8, os.cpu_count() or 1))


def _fit(model, X: np.ndarray, y: np.ndarray):
    """``model.fit(X, y)``, a random forest on several threads.

    The trees of a forest get their seeds before the first one is built and
    do not see each other, so the fitted forest is the same on any number
    of threads. Predicting is another matter: the votes of the trees are
    added up in the order the threads finish, which changes the last bits
    of a probability from call to call. So the forest goes back to one
    thread once it is fitted.
    """
    if getattr(model, "n_jobs", None) == 1 and hasattr(model, "n_estimators"):
        model.n_jobs = train_threads()
        try:
            return model.fit(X, y)
        finally:
            model.n_jobs = 1
    return model.fit(X, y)


def _fit_with_case_folds(make_model, X: np.ndarray, y: np.ndarray, case_ids: list[str],
                         n_splits: int) -> dict:
    """Fit one model on all rows and one per case fold.

    Every case is later scored, and explained, with the fold model that
    never saw it, so the numbers are out-of-sample and the SHAP card
    explains exactly the number the list shows (A-319).
    """
    model = make_model()
    _fit(model, X, y)
    out: dict[str, Any] = {"model": model, "fold_models": [], "case_fold": {}, "oof_rows": None}
    if n_splits < 2:
        return out
    case_fold = _case_folds(case_ids, n_splits)
    row_fold = np.array([case_fold[c] for c in case_ids])
    fold_models = []
    for k in range(n_splits):
        train = row_fold != k
        if train.all() or not train.any():
            return out
        m = make_model()
        try:
            _fit(m, X[train], y[train])
        except Exception as e:  # noqa: BLE001 - degrade to the full model
            logger.warning("fold %s fit failed: %s", k, e)
            return out
        fold_models.append(m)
    out["fold_models"] = fold_models
    out["case_fold"] = case_fold
    out["oof_rows"] = row_fold
    return out


def _model_for_case(payload: dict, case_id: str):
    """The fold model that held this case out, or the full model for a case
    the models never trained on."""
    folds = payload.get("fold_models") or []
    k = (payload.get("case_fold") or {}).get(str(case_id))
    if k is not None and k < len(folds):
        return folds[k]
    return payload["model"]


def _proba(model, X: np.ndarray) -> np.ndarray:
    """``model.predict_proba(X)``. For a forest with more than a few rows
    the trees vote on several threads and the votes are added in the order
    of the trees, which is the sum one thread makes, so the same floats."""
    trees = getattr(model, "estimators_", None)
    threads = train_threads()
    if (
        threads < 2 or not trees or len(X) < 2000 or type(model).__name__ != "RandomForestClassifier"
        or getattr(model, "n_outputs_", 0) != 1 or not hasattr(model, "_validate_X_predict")
    ):
        return model.predict_proba(X)
    from concurrent.futures import ThreadPoolExecutor

    X = model._validate_X_predict(X)
    out = np.zeros((X.shape[0], model.n_classes_), dtype=np.float64)
    with ThreadPoolExecutor(threads) as pool:
        for k in range(0, len(trees), threads):
            for votes in pool.map(lambda tree: tree.predict_proba(X, check_input=False), trees[k:k + threads]):
                out += votes
    out /= len(trees)
    return out


def _positive_proba(model, X: np.ndarray) -> np.ndarray:
    classes = list(getattr(model, "classes_", []))
    proba = _proba(model, X)
    if 1 in classes:
        return proba[:, classes.index(1)]
    return np.zeros(len(X))


def _class_proba(model, X: np.ndarray, classes: list[str]) -> np.ndarray:
    """predict_proba with columns in ``classes`` order (a fold model may
    have seen fewer classes than the full model)."""
    out = np.zeros((len(X), len(classes)))
    index = {c: i for i, c in enumerate(classes)}
    proba = _proba(model, X)
    for j, c in enumerate(model.classes_):
        if c in index:
            out[:, index[c]] = proba[:, j]
    return out


def _score_rows(payload: dict, X: np.ndarray, case_ids: list[str], how: str) -> np.ndarray:
    """Score each row with its case's model (see ``_model_for_case``).

    ``how`` is "predict" (regression), "positive" (binary probability) or
    "classes" (per-class probabilities in ``payload['classes']`` order).
    """
    n = len(case_ids)
    if how == "classes":
        out = np.zeros((n, len(payload["classes"])))
    else:
        out = np.zeros(n)
    if n == 0:
        return out
    groups: dict[int, list[int]] = {}
    models: dict[int, Any] = {}
    for i, cid in enumerate(case_ids):
        m = _model_for_case(payload, cid)
        groups.setdefault(id(m), []).append(i)
        models[id(m)] = m
    for key, rows in groups.items():
        m = models[key]
        sub = X[rows]
        if how == "predict":
            out[rows] = m.predict(sub)
        elif how == "positive":
            out[rows] = _positive_proba(m, sub)
        else:
            out[rows] = _class_proba(m, sub, payload["classes"])
    return out


def _n_splits(n_rows: int, smallest_group: int) -> int:
    k = min(5, smallest_group)
    if n_rows > 10_000:
        k = min(k, 3)
    return k


def _training_info(cases_used: int, cases_in_log: int) -> dict:
    return {
        "training_cases": int(cases_used),
        "log_cases": int(cases_in_log),
        "training_sampled": bool(cases_used < cases_in_log),
    }


def _model_kind_suffix(sla_threshold: float | None) -> str:
    return "median" if sla_threshold is None else f"sla{sla_threshold:g}"


# ─── Predictive service ──────────────────────────────────────────────────────


class PredictiveService:
    # ── Model training (cached) ──────────────────────────────────────────────
    #
    # Each ``_train_*`` returns a payload dict bundling the fitted estimators
    # (the full model plus one per case fold) with everything needed to score
    # new prefixes later (the activity vocabulary, any threshold, the class
    # list), plus a ``model_info`` block and a ``metrics`` block. The public
    # methods call ``_get_or_train_*``, which persists the payload through
    # model_store.
    #
    # Every case is scored at its current state, all events observed so far
    # (A-318), with the fold model that never saw it (A-319).

    def _train_remaining_time(self, df: pd.DataFrame) -> dict | None:
        sample, used, total = _sample_training_cases(df)
        feats, activities = _training_features(sample)
        if feats.empty or len(feats) < 10:
            return None

        X = _assemble_X(feats, activities)
        y = feats["remaining_seconds"].to_numpy(dtype=float)
        case_ids = feats["case_id"].astype(str).tolist()

        try:
            from sklearn.ensemble import HistGradientBoostingRegressor
            from sklearn.metrics import mean_absolute_error
        except ImportError:
            return None

        # Histogram boosting: the same model family as GradientBoosting at
        # about 50 times the speed, which pays for the per-fold models.
        def _new_model() -> HistGradientBoostingRegressor:
            return HistGradientBoostingRegressor(
                max_iter=150, max_depth=4, learning_rate=0.05, early_stopping=False, random_state=42,
            )

        n_cases = len(set(case_ids))
        n_splits = _n_splits(len(y), n_cases)
        try:
            fitted = _fit_with_case_folds(_new_model, X, y, case_ids, n_splits)
        except Exception as e:  # noqa: BLE001
            logger.warning("GBR fit failed: %s", e)
            return None

        payload = {**fitted, "activities": activities}
        oof = bool(payload["fold_models"])
        pred = np.maximum(_score_rows(payload, X, case_ids, "predict"), 0.0)
        # MAE over the in-progress rows only: a finished trace has nothing
        # left and would make the error look smaller than it is.
        live = ~feats["is_terminal"].to_numpy(dtype=bool)
        if not live.any():
            live = np.ones(len(y), dtype=bool)
        mae_val = float(mean_absolute_error(y[live], pred[live]))
        resid_std = float(np.std(y[live] - pred[live]))
        payload.pop("oof_rows", None)

        metrics = {
            "validation_mae_seconds": round(mae_val, 1),
            "mae": round(mae_val, 1),
            "oof": oof,
        }
        return {
            **payload,
            "resid_std": resid_std,
            "feature_count": int(X.shape[1]),
            "metrics": metrics,
            "model_info": {
                "method": "hist_gradient_boosting_regressor",
                "n_estimators": 150,
                "max_depth": 4,
                "training_samples": int(len(X)),
                "cv_splits": int(n_splits) if oof else 0,
                "oof": oof,
                "validation_mae_seconds": round(mae_val, 1),
                "feature_count": int(X.shape[1]),
                **_training_info(used, total),
            },
        }

    def _get_or_train(self, df: pd.DataFrame, event_log_id: Any | None, kind: str,
                      train, content_suffix: str = "") -> dict | None:
        """Return a payload, reusing the on-disk model while the log is
        unchanged. ``event_log_id=None`` always trains fresh."""
        if event_log_id is None:
            return train()
        chash = model_store.content_hash(df) + content_suffix
        cached = model_store.load_model(event_log_id, kind, content_hash=chash)
        if cached is not None:
            return cached
        payload = train()
        if payload is not None:
            model_store.save_model(
                event_log_id, kind, payload,
                content_hash=chash,
                n_cases=int(df[CASE_COL].nunique()) if CASE_COL in df.columns else None,
                metrics=payload.get("metrics"),
            )
        return payload

    def _get_or_train_remaining_time(
        self, df: pd.DataFrame, event_log_id: Any | None
    ) -> dict | None:
        return self._get_or_train(
            df, event_log_id, "remaining_time", lambda: self._train_remaining_time(df)
        )

    def predict_remaining_time(
        self, df: pd.DataFrame, event_log_id: Any | None = None
    ) -> dict:
        """Predict the time left for every case from its current state (all
        events observed so far). A finished case gets about 0.

        Each case is scored with the fold model that never saw it, so the
        numbers are out-of-sample and match the reported MAE.

        Returns the top 200 predictions ordered by predicted remaining time.
        """
        current = _current_state_features(df)
        if current.empty:
            return {"predictions": [], "model_info": {"method": "gbr", "reason": "insufficient data", "samples": 0}}

        payload = self._get_or_train_remaining_time(df, event_log_id)
        if payload is None:
            return {
                "predictions": [],
                "model_info": {"method": "gbr", "reason": "model unavailable (insufficient data or sklearn missing)"},
            }

        std = payload.get("resid_std", 0.0)
        X = _assemble_X(current, payload["activities"])
        preds = _score_rows(payload, X, current["case_id"].tolist(), "predict")

        predictions = []
        for i, row in enumerate(current.itertuples(index=False)):
            rem = float(max(0.0, preds[i]))
            predictions.append({
                "case_id": row.case_id,
                "prefix_length": int(row.prefix_length),
                "elapsed_seconds": float(row.elapsed_seconds),
                "predicted_remaining_seconds": round(rem, 1),
                "confidence_low": round(max(0.0, rem - std), 1),
                "confidence_high": round(rem + std, 1),
                "last_activity": row.last_activity,
            })
        predictions.sort(key=lambda p: p["predicted_remaining_seconds"], reverse=True)

        return {"predictions": predictions[:200], "model_info": payload["model_info"]}

    def _train_outcome(self, df: pd.DataFrame, sla_threshold: float | None) -> dict | None:
        sample, used, total = _sample_training_cases(df)
        feats, activities = _training_features(sample)
        if feats.empty or len(feats) < 20:
            return None

        # Threshold: the SLA, or the median duration of the multi-event cases.
        case_rows = _current_state_features(sample)
        multi = case_rows[case_rows["prefix_length"] >= 2]["total_seconds"]
        if sla_threshold:
            threshold = float(sla_threshold)
        else:
            threshold = float(multi.median()) if len(multi) else float(case_rows["total_seconds"].median())
        y = (feats["total_seconds"] > threshold).astype(int).to_numpy()
        X = _assemble_X(feats, activities)
        case_ids = feats["case_id"].astype(str).tolist()
        case_rows = case_rows[case_rows["case_id"].isin(set(case_ids))]
        slow_rate = round(float((case_rows["total_seconds"] > threshold).mean() * 100), 1)

        try:
            from sklearn.ensemble import RandomForestClassifier
            from sklearn.metrics import roc_auc_score
        except ImportError:
            return None

        if y.sum() == 0 or y.sum() == len(y):
            return {
                "model": None,
                "activities": activities,
                "threshold": float(threshold),
                "degenerate": True,
                "metrics": {},
                "model_info": {"method": "rf", "reason": "degenerate label (all one class)"},
            }

        def _new_model() -> RandomForestClassifier:
            return RandomForestClassifier(
                n_estimators=200, max_depth=8, random_state=42, n_jobs=1, class_weight="balanced",
            )

        # Folds are capped by the smaller class of cases, so every fold can
        # hold out both kinds.
        case_slow = (case_rows["total_seconds"] > threshold).astype(int)
        smallest_class = int(min(case_slow.sum(), len(case_slow) - case_slow.sum()))
        n_splits = _n_splits(len(y), smallest_class)
        try:
            fitted = _fit_with_case_folds(_new_model, X, y, case_ids, n_splits)
        except Exception as e:  # noqa: BLE001
            logger.warning("RF fit failed: %s", e)
            return None

        payload = {**fitted, "activities": activities}
        oof = bool(payload["fold_models"])
        proba = _score_rows(payload, X, case_ids, "positive")
        # AUC over the in-progress rows only: a finished trace's duration
        # gives its label away.
        live = ~feats["is_terminal"].to_numpy(dtype=bool)
        try:
            auc = float(roc_auc_score(y[live], proba[live]))
        except Exception:  # noqa: BLE001 - one class among the live rows
            auc = 0.0
        payload.pop("oof_rows", None)

        return {
            **payload,
            "threshold": float(threshold),
            "overall_slow_rate": slow_rate,
            "feature_count": int(X.shape[1]),
            "metrics": {"validation_auc": round(auc, 3), "auc": round(auc, 3), "oof": oof},
            "model_info": {
                "method": "random_forest_classifier",
                "n_estimators": 200,
                "max_depth": 8,
                "training_samples": int(len(X)),
                "cv_splits": int(n_splits) if oof else 0,
                "oof": oof,
                "validation_auc": round(auc, 3),
                "feature_count": int(X.shape[1]),
                **_training_info(used, total),
            },
        }

    def _get_or_train_outcome(
        self, df: pd.DataFrame, sla_threshold: float | None, event_log_id: Any | None
    ) -> dict | None:
        """The threshold is folded into both the cache ``kind`` and the
        content hash so a different SLA retrains."""
        thr_key = _model_kind_suffix(sla_threshold)
        return self._get_or_train(
            df, event_log_id, f"outcome__{thr_key}",
            lambda: self._train_outcome(df, sla_threshold), content_suffix=":" + thr_key,
        )

    def predict_outcome(
        self,
        df: pd.DataFrame,
        sla_threshold: float | None = None,
        event_log_id: Any | None = None,
    ) -> dict:
        """Predict, for every case at its current state, the chance that it
        ends slower than the SLA (or the median case duration).

        ``duration_seconds`` is the case's duration so far and ``is_slow``
        says whether that is already over the threshold. Each case is scored
        with the fold model that never saw it.
        """
        current = _current_state_features(df)
        if current.empty:
            return {"predictions": [], "threshold_seconds": 0,
                    "model_info": {"method": "rf", "reason": "insufficient data"}}

        payload = self._get_or_train_outcome(df, sla_threshold, event_log_id)
        if payload is None:
            return {"predictions": [], "model_info": {"method": "none", "reason": "insufficient data or sklearn unavailable"}}
        if payload.get("degenerate") or payload.get("model") is None:
            return {
                "predictions": [],
                "threshold_seconds": payload.get("threshold", 0),
                "model_info": payload.get("model_info", {"method": "rf", "reason": "degenerate label (all one class)"}),
            }

        threshold = payload["threshold"]
        X = _assemble_X(current, payload["activities"])
        risk = _score_rows(payload, X, current["case_id"].tolist(), "positive")

        predictions = []
        for i, row in enumerate(current.itertuples(index=False)):
            r = float(risk[i])
            predictions.append({
                "case_id": row.case_id,
                "duration_seconds": float(row.elapsed_seconds),
                "is_slow": bool(row.elapsed_seconds > threshold),
                "risk_score": round(r, 3),
                "risk_label": "high" if r > 0.7 else "medium" if r > 0.4 else "low",
                "last_activity": row.last_activity,
                "prefix_length": int(row.prefix_length),
            })
        predictions.sort(key=lambda p: p["risk_score"], reverse=True)

        return {
            "predictions": predictions[:200],
            "threshold_seconds": float(threshold),
            "overall_slow_rate": payload.get("overall_slow_rate"),
            "model_info": payload["model_info"],
        }

    @staticmethod
    def _next_activity_targets(df: pd.DataFrame, feats: pd.DataFrame) -> np.ndarray:
        """The activity after each training row's prefix, or END_LABEL for a
        full trace."""
        d = df[[CASE_COL, ACTIVITY_COL, TIMESTAMP_COL]].sort_values(
            [CASE_COL, TIMESTAMP_COL], kind="mergesort"
        )
        seqs = {str(c): list(map(str, acts)) for c, acts in d.groupby(CASE_COL, sort=False)[ACTIVITY_COL]}
        out = []
        for cid, pl, terminal in zip(feats["case_id"], feats["prefix_length"], feats["is_terminal"]):
            seq = seqs.get(str(cid), [])
            pl = int(pl)
            out.append(END_LABEL if terminal or pl >= len(seq) else seq[pl])
        return np.asarray(out, dtype=object)

    def _train_next_activity(self, df: pd.DataFrame) -> dict | None:
        sample, used, total = _sample_training_cases(df)
        feats, activities = _training_features(sample)
        if feats.empty or len(feats) < 20 or len(activities) < 2:
            return None
        y = self._next_activity_targets(sample, feats)
        X = _assemble_X(feats, activities)
        case_ids = feats["case_id"].astype(str).tolist()

        try:
            from sklearn.ensemble import RandomForestClassifier
            from sklearn.metrics import accuracy_score
        except ImportError:
            return None

        classes = sorted(set(y.tolist()))
        if len(classes) < 2:
            return {
                "model": None,
                "activities": activities,
                "classes": classes,
                "degenerate": True,
                "metrics": {},
                "model_info": {"reason": "only one possible next activity"},
            }

        def _new_model() -> RandomForestClassifier:
            return RandomForestClassifier(n_estimators=200, max_depth=10, random_state=42, n_jobs=1)

        n_splits = _n_splits(len(y), len(set(case_ids)))
        try:
            fitted = _fit_with_case_folds(_new_model, X, y, case_ids, n_splits)
        except Exception as e:  # noqa: BLE001
            logger.warning("next-activity RF fit failed: %s", e)
            return None

        payload = {**fitted, "activities": activities, "classes": classes}
        oof = bool(payload["fold_models"])
        proba = _score_rows(payload, X, case_ids, "classes")
        pred = np.asarray(classes, dtype=object)[proba.argmax(axis=1)]
        val_acc = float(accuracy_score(y, pred))
        payload.pop("oof_rows", None)

        return {
            **payload,
            "metrics": {"validation_accuracy": round(val_acc, 3), "accuracy": round(val_acc, 3), "oof": oof},
            "model_info": {
                "method": "random_forest_classifier",
                "n_estimators": 200,
                "max_depth": 10,
                "training_samples": int(len(X)),
                "validation_samples": int(len(X)) if oof else 0,
                "cv_splits": int(n_splits) if oof else 0,
                "oof": oof,
                "validation_accuracy": round(val_acc, 3),
                "num_classes": len(classes),
                "end_label": END_LABEL,
                **_training_info(used, total),
            },
        }

    def _get_or_train_next_activity(
        self, df: pd.DataFrame, event_log_id: Any | None
    ) -> dict | None:
        return self._get_or_train(
            df, event_log_id, "next_activity", lambda: self._train_next_activity(df)
        )

    @staticmethod
    def _top_k(proba_row: np.ndarray, classes: list[str], k: int = 3) -> list[dict]:
        top = sorted(enumerate(proba_row), key=lambda p: -p[1])[:k]
        return [{"activity": classes[i], "probability": round(float(p), 3)} for i, p in top]

    def predict_next_activity(
        self, df: pd.DataFrame, event_log_id: Any | None = None
    ) -> dict:
        """Predict what happens next for every case at its current state:
        the top 3 next activities, where ``(case ends)`` means nothing
        follows. Each case is scored with the fold model that never saw it.
        """
        current = _current_state_features(df)
        if current.empty:
            return {"predictions": [], "model_info": {"method": "rf", "reason": "insufficient data"}}

        payload = self._get_or_train_next_activity(df, event_log_id)
        if payload is None:
            return {"predictions": [], "model_info": {"reason": "insufficient data or sklearn unavailable"}}
        if payload.get("degenerate") or payload.get("model") is None:
            return {
                "predictions": [],
                "model_info": payload.get("model_info", {"reason": "only one possible next activity"}),
            }

        classes = payload["classes"]
        # Only the first 200 cases are returned, and a case's score does not
        # depend on the other rows, so only those are scored.
        current = current.head(200)
        X = _assemble_X(current, payload["activities"])
        probas = _score_rows(payload, X, current["case_id"].tolist(), "classes")

        predictions = [
            {
                "case_id": row.case_id,
                "prefix_length": int(row.prefix_length),
                "current_activity": row.last_activity,
                "top_predictions": self._top_k(probas[i], classes),
            }
            for i, row in enumerate(current.itertuples(index=False))
        ]
        return {"predictions": predictions[:200], "model_info": payload["model_info"]}

    def predict_suffix(
        self,
        df: pd.DataFrame,
        max_suffix_length: int = 20,
        max_cases: int = 200,
    ) -> dict:
        """Predict the rest of the trace for the most recently active cases.

        A lightweight adaptation of SuTraN (Wuyts, Vanden Broucke, De Weerdt,
        ICPM 2024): instead of an encoder-decoder transformer, the next-activity
        classifier and remaining-time regressor are chained.

        The loop starts from each case's current state (all events so far)
        and, for all cases at once:
          1. predicts the top-1 next activity;
          2. stops a case when that is ``(case ends)`` or the cap is hit;
          3. appends it, moves elapsed time on by the average step, and
             updates the distinct-activity and rework counts from the
             prefix's real activity set (A-324).
        """
        current = _current_state_features(df)
        sample, used, total = _sample_training_cases(df)
        feats, activities = _training_features(sample)
        if current.empty or feats.empty or len(feats) < 20 or len(activities) < 2:
            return {"predictions": [], "model_info": {"method": "iterative_suffix", "reason": "insufficient data"}}

        # Informational: activities that end at least 30% of the cases they appear in.
        d = df[[CASE_COL, ACTIVITY_COL, TIMESTAMP_COL]].sort_values([CASE_COL, TIMESTAMP_COL], kind="mergesort")
        per_case = d.groupby(CASE_COL, sort=False)[ACTIVITY_COL]
        last = per_case.last().astype(str).value_counts()
        appears = d.drop_duplicates([CASE_COL, ACTIVITY_COL])[ACTIVITY_COL].astype(str).value_counts()
        sink_activities = sorted(a for a, ec in last.items() if appears.get(a, 0) and ec / appears[a] >= 0.3)

        y_next = self._next_activity_targets(sample, feats)
        if len(set(y_next.tolist())) < 2:
            return {"predictions": [], "model_info": {"method": "iterative_suffix", "reason": "only one next activity observed"}}

        try:
            from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestClassifier
        except ImportError:
            return {"predictions": [], "model_info": {"reason": "sklearn unavailable"}}

        X_train = _assemble_X(feats, activities)
        next_model = RandomForestClassifier(n_estimators=150, max_depth=12, random_state=42, n_jobs=1)
        try:
            _fit(next_model, X_train, y_next)
        except Exception as e:  # noqa: BLE001
            logger.warning("suffix next-activity RF fit failed: %s", e)
            return {"predictions": [], "model_info": {"reason": f"fit error: {e}"}}
        classes = list(next_model.classes_)

        time_model = None
        try:
            time_model = HistGradientBoostingRegressor(
                max_iter=120, max_depth=5, early_stopping=False, random_state=42,
            )
            time_model.fit(X_train, feats["remaining_seconds"].to_numpy(dtype=float))
        except Exception as e:  # noqa: BLE001
            logger.warning("suffix remaining-time GBR fit failed: %s", e)
            time_model = None

        live = feats[~feats["is_terminal"].astype(bool)]
        per_step = live["elapsed_seconds"] / live["prefix_length"].clip(lower=1)
        avg_step_seconds = float(per_step.mean()) if len(per_step) else 0.0

        # The most recently active cases, all unrolled together.
        state = current.sort_values("last_ts", ascending=False).head(max_cases).reset_index(drop=True)
        seen = {str(c): set(map(str, a)) for c, a in per_case}
        act_sets = [set(seen.get(cid, set())) for cid in state["case_id"]]
        suffixes: list[list[dict]] = [[] for _ in range(len(state))]
        ended = np.zeros(len(state), dtype=bool)
        work = state.copy()
        for step in range(max_suffix_length):
            active = np.flatnonzero(~ended)
            if len(active) == 0:
                break
            X_step = _assemble_X(work.iloc[active], activities)
            probs = _proba(next_model, X_step)
            remaining = time_model.predict(X_step) if time_model is not None else None
            for j, i in enumerate(active):
                top = int(np.argmax(probs[j]))
                predicted = classes[top]
                if predicted == END_LABEL:
                    ended[i] = True
                    continue
                suffixes[i].append({
                    "step": step + 1,
                    "activity": predicted,
                    "probability": round(float(probs[j][top]), 3),
                    "remaining_seconds_estimate": (
                        round(float(max(0.0, remaining[j])), 1) if remaining is not None else None
                    ),
                })
                repeat = predicted in act_sets[i]
                act_sets[i].add(predicted)
                work.at[i, "last_activity"] = predicted
                work.at[i, "prefix_length"] = int(work.at[i, "prefix_length"]) + 1
                work.at[i, "elapsed_seconds"] = float(work.at[i, "elapsed_seconds"]) + avg_step_seconds
                work.at[i, "unique_activities_so_far"] = len(act_sets[i])
                work.at[i, "rework_count"] = int(work.at[i, "rework_count"]) + (1 if repeat else 0)

        predictions = [
            {
                "case_id": row.case_id,
                "prefix_length": int(row.prefix_length),
                "current_activity": row.last_activity,
                "predicted_suffix": suffixes[i],
                "suffix_length": len(suffixes[i]),
                "reached_sink": bool(ended[i]),
            }
            for i, row in enumerate(state.itertuples(index=False))
        ]
        return {
            "predictions": predictions,
            "model_info": {
                "method": "iterative_rf_gbr_suffix",
                "inspired_by": "SuTraN (Wuyts, Vanden Broucke, De Weerdt, ICPM 2024)",
                "next_activity_model": "RandomForestClassifier",
                "remaining_time_model": "HistGradientBoostingRegressor" if time_model else None,
                "max_suffix_length": max_suffix_length,
                "training_samples": int(len(X_train)),
                "num_activities": len(classes),
                "sink_activities": sink_activities,
                "end_label": END_LABEL,
                **_training_info(used, total),
            },
        }

    # ── Alarm scoring ────────────────────────────────────────────────────────

    @staticmethod
    def _default_as_of(df: pd.DataFrame) -> datetime | None:
        """Pick an as-of cutoff for a log with no supplied "now".

        Takes the ~0.6 quantile of per-case END timestamps, so about the
        latest 40% of cases are still running at the cutoff. On a historical
        log this is a moment in the log's past; ``score_open_cases`` returns
        it so the page can say so (A-322, U-034).

        Returns ``None`` if timestamps can't be resolved.
        """
        if TIMESTAMP_COL not in df.columns or df.empty:
            return None
        try:
            case_ends = df.groupby(CASE_COL)[TIMESTAMP_COL].max()
            if case_ends.empty:
                return None
            cutoff = case_ends.quantile(0.6)
            return pd.Timestamp(cutoff).to_pydatetime()
        except Exception as e:  # noqa: BLE001
            logger.warning("alarm scoring: could not derive default as_of: %s", e)
            return None

    def _open_case_prefixes(self, df: pd.DataFrame, as_of: datetime) -> pd.DataFrame:
        """The events, up to ``as_of``, of the cases OPEN at ``as_of``: their
        first event is at or before it and their last event after it."""
        if TIMESTAMP_COL not in df.columns:
            return df.iloc[0:0]
        as_of_ts = _utc(as_of)
        bounds = df.groupby(CASE_COL)[TIMESTAMP_COL].agg(["min", "max"])
        open_cases = bounds.index[(bounds["min"] <= as_of_ts) & (bounds["max"] > as_of_ts)]
        if len(open_cases) == 0:
            return df.iloc[0:0]
        return df[df[CASE_COL].isin(open_cases) & (df[TIMESTAMP_COL] <= as_of_ts)]

    def score_open_cases(
        self,
        df: pd.DataFrame,
        sla_threshold: float,
        risk_threshold: float = 0.5,
        event_log_id: Any | None = None,
        as_of: datetime | None = None,
    ) -> dict:
        """Score the cases OPEN at ``as_of`` for SLA-breach risk.

        A case is open when it had started but not finished by ``as_of``.
        It is scored on every event it had by then (A-318), with the outcome
        model's fold that never saw the case, so the score is out-of-sample
        and the SHAP card can explain the same number (A-319). Models train
        on the whole log (a sample of cases above MAX_TRAINING_CASES).

        Returns::

            {"as_of", "as_of_source" ("request" | "default"), "log_start",
             "log_end", "open_cases", "cases", "reason"}

        where each case carries:
          * ``breach_probability``: P(case ends over the SLA);
          * ``elapsed_seconds``: time from the case's start to ``as_of``;
          * ``waiting_since_last_event_seconds``;
          * ``predicted_remaining_seconds``: time left after ``as_of``;
          * ``predicted_finish_over_sla``;
          * ``top_next_activities``.
        Only cases with ``breach_probability >= risk_threshold`` are listed.
        Never raises for a lack of data; ``reason`` says why nothing came back.
        """
        source = "request" if as_of is not None else "default"
        if as_of is None:
            as_of = self._default_as_of(df)
        result: dict[str, Any] = {
            "as_of": None, "as_of_source": source, "log_start": None, "log_end": None,
            "open_cases": 0, "cases": [], "reason": None,
        }
        if TIMESTAMP_COL in df.columns and not df.empty:
            result["log_start"] = _utc(df[TIMESTAMP_COL].min()).isoformat()
            result["log_end"] = _utc(df[TIMESTAMP_COL].max()).isoformat()
        if as_of is None:
            result["reason"] = "the log has no usable timestamps"
            return result
        as_of_ts = _utc(as_of)
        result["as_of"] = as_of_ts.isoformat()

        outcome_payload = self._get_or_train_outcome(df, sla_threshold, event_log_id)
        if outcome_payload is None or outcome_payload.get("degenerate") or outcome_payload.get("model") is None:
            result["reason"] = (
                "every case is on the same side of the SLA, so there is nothing to learn"
                if outcome_payload and outcome_payload.get("degenerate")
                else "not enough cases to train a model"
            )
            return result

        open_df = self._open_case_prefixes(df, as_of_ts)
        current = _current_state_features(open_df)
        result["open_cases"] = int(len(current))
        if current.empty:
            result["reason"] = "no case is open at the cutoff"
            return result
        case_ids = current["case_id"].tolist()

        X_out = _assemble_X(current, outcome_payload["activities"])
        breach = _score_rows(outcome_payload, X_out, case_ids, "positive")

        first_ts = pd.to_datetime(current["first_ts"], utc=True)
        last_ts = pd.to_datetime(current["last_ts"], utc=True)
        elapsed_at = (as_of_ts - first_ts).dt.total_seconds().to_numpy()
        waiting = (as_of_ts - last_ts).dt.total_seconds().to_numpy()

        remaining = None
        rt_payload = self._get_or_train_remaining_time(df, event_log_id)
        if rt_payload is not None and rt_payload.get("model") is not None:
            try:
                X_rt = _assemble_X(current, rt_payload["activities"])
                from_last = _score_rows(rt_payload, X_rt, case_ids, "predict")
                # The model predicts from the last event; the case has been
                # waiting since, so take that off.
                remaining = np.maximum(from_last - waiting, 0.0)
            except Exception as e:  # noqa: BLE001
                logger.warning("alarm scoring: remaining-time predict failed: %s", e)

        next_acts: list[list[dict]] = [[] for _ in case_ids]
        na_payload = self._get_or_train_next_activity(df, event_log_id)
        if na_payload is not None and not na_payload.get("degenerate") and na_payload.get("model") is not None:
            try:
                X_na = _assemble_X(current, na_payload["activities"])
                probas = _score_rows(na_payload, X_na, case_ids, "classes")
                next_acts = [self._top_k(p, na_payload["classes"]) for p in probas]
            except Exception as e:  # noqa: BLE001
                logger.warning("alarm scoring: next-activity predict failed: %s", e)

        at_risk: list[dict] = []
        for i, row in enumerate(current.itertuples(index=False)):
            prob = float(breach[i])
            if prob < risk_threshold:
                continue
            elapsed = float(elapsed_at[i])
            rem = float(remaining[i]) if remaining is not None else None
            total = elapsed + rem if rem is not None else None
            at_risk.append({
                "case_id": row.case_id,
                "prefix_length": int(row.prefix_length),
                "last_activity": row.last_activity,
                "elapsed_seconds": round(elapsed, 1),
                "waiting_since_last_event_seconds": round(float(waiting[i]), 1),
                "breach_probability": round(prob, 3),
                "risk_label": "high" if prob > 0.7 else "medium",
                "predicted_remaining_seconds": round(rem, 1) if rem is not None else None,
                "predicted_total_seconds": round(total, 1) if total is not None else None,
                "predicted_finish_over_sla": bool(total > sla_threshold) if total is not None else None,
                "top_next_activities": next_acts[i],
            })

        at_risk.sort(key=lambda c: c["breach_probability"], reverse=True)
        result["cases"] = at_risk
        return result

    def score_cases_for_alarm(
        self,
        df: pd.DataFrame,
        sla_threshold: float,
        risk_threshold: float = 0.5,
        event_log_id: Any | None = None,
        as_of: datetime | None = None,
    ) -> list[dict]:
        """The at-risk cases from ``score_open_cases`` as a plain list, the
        interface the automation / alarm layer calls."""
        return self.score_open_cases(df, sla_threshold, risk_threshold, event_log_id, as_of)["cases"]

    # ── Explainability (SHAP) ────────────────────────────────────────────────

    def explain_case(
        self,
        df: pd.DataFrame,
        case_id: str,
        kind: str = "outcome",
        top_n: int = 8,
        sla_threshold: float | None = None,
        event_log_id: Any | None = None,
        as_of: datetime | None = None,
    ) -> dict:
        """Explain one case's prediction with SHAP feature attributions.

        The case is taken as cases-at-risk sees it: its events up to
        ``as_of`` (the same default cutoff), or all its events when it had
        none by then. It is explained on the same fold model that scored
        it, so ``base_value`` plus the contributions equals the probability
        in the list (A-319).

        SHAP is imported lazily; without it (or sklearn), or when the model
        or case can't be resolved, ``{"available": False, "reason": ...}``
        comes back instead of an error.
        """
        if kind == "remaining_time":
            payload = self._get_or_train_remaining_time(df, event_log_id)
        elif kind == "next_activity":
            payload = self._get_or_train_next_activity(df, event_log_id)
        else:
            kind = "outcome"
            payload = self._get_or_train_outcome(df, sla_threshold, event_log_id)

        if payload is None or payload.get("model") is None:
            return {"available": False, "reason": f"no trained {kind} model (insufficient data?)"}

        events = df[df[CASE_COL].astype(str) == str(case_id)]
        if events.empty:
            return {"available": False, "reason": f"case '{case_id}' not found"}
        if as_of is None:
            as_of = self._default_as_of(df)
        as_of_ts = _utc(as_of) if as_of is not None else None
        if as_of_ts is not None:
            upto = events[events[TIMESTAMP_COL] <= as_of_ts]
            if not upto.empty:
                events = upto
        row = _current_state_features(events)
        activities = payload["activities"]
        X_case = _assemble_X(row, activities)
        model = _model_for_case(payload, str(case_id))
        if kind == "outcome" and len(getattr(model, "classes_", [])) < 2:
            model = payload["model"]

        try:
            import shap  # noqa: PLC0415 - lazy, optional heavy dependency
        except Exception as e:  # noqa: BLE001
            return {
                "available": False,
                "reason": f"shap not installed ({e}); install shap>=0.46 to enable explanations",
            }

        feature_names = _NUMERIC_COLS + [f"last_activity={a}" for a in activities]
        try:
            explainer = shap.TreeExplainer(model)
            shap_values = explainer.shap_values(X_case)
        except Exception as e:  # noqa: BLE001
            return {"available": False, "reason": f"shap explanation failed: {e}"}

        class_idx = None
        if kind == "next_activity":
            class_idx = int(np.argmax(model.predict_proba(X_case)[0]))
        elif kind == "outcome":
            classes = list(getattr(model, "classes_", []))
            class_idx = classes.index(1) if 1 in classes else len(classes) - 1
        try:
            contributions = self._shap_row_for_kind(shap_values, kind, class_idx)
        except Exception as e:  # noqa: BLE001
            return {"available": False, "reason": f"could not interpret shap values: {e}"}

        if contributions is None or len(contributions) != len(feature_names):
            return {"available": False, "reason": "shap value shape did not match feature space"}

        row_vals = X_case[0]
        scored = [
            {
                "feature": feature_names[j],
                "value": round(float(row_vals[j]), 4),
                "contribution": round(float(contributions[j]), 6),
            }
            for j in range(len(feature_names))
        ]
        scored.sort(key=lambda c: abs(c["contribution"]), reverse=True)

        # Base value + this case's prediction, so the client can draw a true
        # waterfall: base + sum(contributions) = prediction.
        base_value: float | None = None
        predicted_value: float | None = None
        try:
            ev = explainer.expected_value
            if kind == "remaining_time":
                base_value = float(ev[0] if hasattr(ev, "__len__") else ev)
                predicted_value = float(model.predict(X_case)[0])
            elif kind == "outcome":
                if hasattr(ev, "__len__") and class_idx is not None and len(ev) > class_idx:
                    base_value = float(ev[class_idx])
                elif not hasattr(ev, "__len__"):
                    base_value = float(ev)
                predicted_value = float(_positive_proba(model, X_case)[0])
        except Exception:  # noqa: BLE001 - waterfall extras are best-effort
            base_value, predicted_value = None, None

        in_folds = str(case_id) in (payload.get("case_fold") or {}) and bool(payload.get("fold_models"))
        return {
            "available": True,
            "case_id": str(case_id),
            "kind": kind,
            "as_of": as_of_ts.isoformat() if as_of_ts is not None else None,
            "prefix_length": int(row.iloc[0]["prefix_length"]),
            "current_activity": str(row.iloc[0]["last_activity"]),
            "base_value": round(base_value, 6) if base_value is not None else None,
            "predicted_value": round(predicted_value, 6) if predicted_value is not None else None,
            "top_contributions": scored[:top_n],
            "model_info": {
                **payload.get("model_info", {}),
                "explained_model": "fold model that held this case out" if in_folds else "model trained on all cases",
            },
        }

    @staticmethod
    def _shap_row_for_kind(shap_values: Any, kind: str, class_idx: int | None):
        """Collapse a TreeExplainer output to this row's contributions for the
        class we report (the positive class for outcome, the predicted class
        for next activity, the scalar for remaining time)."""
        if isinstance(shap_values, list):
            idx = class_idx if class_idx is not None and class_idx < len(shap_values) else len(shap_values) - 1
            return np.asarray(shap_values[idx])[0]
        arr = np.asarray(shap_values)
        if arr.ndim == 1:
            return arr
        if arr.ndim == 2:
            return arr[0]
        if arr.ndim == 3:
            idx = class_idx if class_idx is not None and class_idx < arr.shape[2] else arr.shape[2] - 1
            return arr[0, :, idx]
        return None


predictive_service = PredictiveService()
