"""What an initiative measures, and how to measure it again from its log.

Each metric is computed the same way as the page that offers "Track as
initiative" for it, so the baseline stored from that page and the value
"Measure again" reads are the same number on an unchanged log.

Metrics that are about one step or one group of cases read their subject
from the initiative's ``scope``:

- ``activity_wait``: ``scope.activity``. Average time from the previous
  event in the case to that activity, as on the Bottlenecks page
  (``bottleneck.gaps_before``).
- ``activity_rework_rate``: ``scope.activity``. Share of cases that repeat
  that activity, in percent, as on the Rework page.
- ``segment_case_duration``: ``scope.attribute`` and ``scope.value``.
  Average case duration of the cases with that value, as on the Root cause
  page.
- ``fitness``: ``scope.conformance_model`` ("reference" or "discovered")
  and ``scope.conformance_method``, so it is checked against the model the
  Conformance page used.
"""

from __future__ import annotations

import pandas as pd

from app.services.ingestion import ACTIVITY_COL, CASE_COL, RESOURCE_COL, TIMESTAMP_COL

# Metric key -> what the value is. "duration" values are seconds.
METRIC_KINDS: dict[str, str] = {
    "avg_case_duration": "duration",
    "activity_wait": "duration",
    "segment_case_duration": "duration",
    "rework_rate": "percent",
    "activity_rework_rate": "percent",
    "throughput": "count",
    "fitness": "ratio",
    "cost_per_case": "money",
}

# Older initiatives were saved under these names.
ALIASES = {"avg_duration": "avg_case_duration"}

SCOPE_KEYS: dict[str, tuple[str, ...]] = {
    "activity_wait": ("activity",),
    "activity_rework_rate": ("activity",),
    "segment_case_duration": ("attribute", "value"),
}


class MetricError(ValueError):
    """The metric can't be measured on this log. The message is for the user."""


def canonical(metric: str) -> str:
    return ALIASES.get(metric, metric)


def check_scope(metric: str, scope: dict | None) -> None:
    """Raise MetricError when a metric is unknown or misses its subject."""
    m = canonical(metric)
    if m not in METRIC_KINDS:
        raise MetricError(f"Unknown metric: {metric}")
    missing = [k for k in SCOPE_KEYS.get(m, ()) if not str((scope or {}).get(k) or "").strip()]
    if missing:
        raise MetricError(f"This metric needs {' and '.join(missing)} in its scope.")


def _case_durations(df: pd.DataFrame) -> pd.Series:
    mm = df.groupby(CASE_COL)[TIMESTAMP_COL].agg(["min", "max"])
    return (mm["max"] - mm["min"]).dt.total_seconds()


def measure(df: pd.DataFrame, metric: str, scope: dict | None, *, cost_column: str | None = None,
            stored_model_path: str | None = None) -> float:
    """The metric's current value on ``df`` (a loaded event log).

    ``stored_model_path`` is the log's file path, used to find its stored
    reference model for ``fitness``.
    """
    from app.services.mining_engine import mining_engine

    m = canonical(metric)
    check_scope(m, scope)
    scope = scope or {}

    if m == "avg_case_duration":
        d = _case_durations(df)
        return float(d.mean()) if len(d) else 0.0

    if m == "activity_wait":
        from app.services.bottleneck import gaps_before

        activity = str(scope["activity"])
        if activity not in set(df[ACTIVITY_COL].astype(str).unique()):
            raise MetricError(f'The step "{activity}" is not in this log any more.')
        gaps = gaps_before(df, activity)
        gaps = gaps[gaps.notna()]
        if gaps.empty:
            raise MetricError(f'No case reaches "{activity}" from an earlier step, so there is no wait to measure.')
        return float(gaps.mean())

    if m == "rework_rate":
        return float(mining_engine.get_rework(df).get("overall_rework_rate", 0.0))

    if m == "activity_rework_rate":
        activity = str(scope["activity"])
        for row in mining_engine.get_rework(df).get("activities", []):
            if str(row.get("activity")) == activity:
                return float(row.get("rework_rate", 0.0))
        raise MetricError(f'The step "{activity}" is not in this log any more.')

    if m == "segment_case_duration":
        column, value = str(scope["attribute"]), str(scope["value"])
        durations = _case_durations(df)
        if column == RESOURCE_COL:
            if RESOURCE_COL not in df.columns:
                raise MetricError("This log has no resource column.")
            cases = df.loc[df[RESOURCE_COL].astype(str) == value, CASE_COL].unique()
        else:
            if column not in df.columns:
                raise MetricError(f'The column "{column}" is not in this log any more.')
            first = df.groupby(CASE_COL)[column].first()
            cases = first[first.astype(str) == value].index
        picked = durations[durations.index.isin(cases)]
        if picked.empty:
            raise MetricError(f'No case has {column} "{value}" any more.')
        return float(picked.mean())

    if m == "throughput":
        return float(df[CASE_COL].nunique())

    if m == "fitness":
        from app.services import reference_models

        model_choice = str(scope.get("conformance_model") or "auto")
        if model_choice not in ("auto", "reference", "discovered"):
            model_choice = "auto"
        method = str(scope.get("conformance_method") or "token_replay")
        if method not in ("token_replay", "alignment", "footprints"):
            method = "token_replay"
        model = None
        if stored_model_path:
            try:
                model, _stored = reference_models.resolve_model(stored_model_path, model_choice, None)
            except reference_models.NoStoredModel as e:
                raise MetricError("The reference model this initiative was checked against has been removed.") from e
        if method == "alignment":
            from app.services.conformance import fits_inline_alignment

            if not fits_inline_alignment(df):
                method = "token_replay"
        c = mining_engine.run_conformance(df, reference_model=model, method=method)
        return float(c.get("fitness", 0.0))

    if m == "cost_per_case":
        if not cost_column or cost_column not in df.columns:
            raise MetricError("No cost column mapped")
        cases = df[CASE_COL].nunique()
        return float(df[cost_column].fillna(0).sum()) / cases if cases else 0.0

    raise MetricError(f"Unsupported metric: {metric}")
