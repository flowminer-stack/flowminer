"""
Concept drift detection service for process mining.

Detects process behavioral drift by sliding a window over the event log and
computing Jensen-Shannon divergence (JSD) between transition-frequency
distributions of consecutive windows.

References:
- VDD (2021): Van Zelst et al., "Event Stream-based Process Discovery using Abstract Representations"
- "Explainable concept drift in process mining" (Information Systems 2023)
- CV4CDD (ICPM 2024): CV-based approach — out of scope for v1

The nightly `check_conformance_drift` Celery task in `app/workers/tasks.py`
calls `DriftDetector.detect_drifts` too.
"""

import logging
import re
from collections import defaultdict
from typing import Literal

import numpy as np
import pandas as pd
from scipy.spatial.distance import jensenshannon

import flowminer_accel as _rs

from app.services.pm import encoding as _enc

logger = logging.getLogger(__name__)

# Standard column names (match discovery.py / conformance.py)
CASE_COL = "case:concept:name"
ACTIVITY_COL = "concept:name"
TIMESTAMP_COL = "time:timestamp"

WindowSize = Literal["auto", "day", "week", "month", "quarter"] | str  # also "<N>cases"

# Pandas Period frequencies for the calendar windows. Periods take "M" for
# months: "ME" is the month-end *offset* alias and `to_period("ME")` raises on
# pandas 2.x, which used to leave every month window empty.
_PERIOD_FREQ = {"day": "D", "week": "W", "month": "M", "quarter": "Q"}

# Rough number of days per window, used only to pick the `auto` granularity.
_WINDOW_DAYS = {"day": 1.0, "week": 7.0, "month": 30.0, "quarter": 91.0}

# What joins the activity names of a path into the label of a variant.
_VARIANT_ARROW = " → "

# `auto` aims for this many windows.
_AUTO_MIN_WINDOWS = 8
_AUTO_MAX_WINDOWS = 30


class InvalidWindowError(ValueError):
    """The window spec is not 'auto', 'day', 'week', 'month', 'quarter' or '<N>cases'."""


def _empty_result(note: str | None = None, window_used: str | None = None) -> dict:
    """A fresh empty result (never shared, so callers can't mutate a global)."""
    return {
        "windows": [],
        "drifts": [],
        "jsd_series": [],
        "window_used": window_used,
        "note": note,
        "summary": {
            "total_windows": 0,
            "total_drifts": 0,
            "avg_jsd": 0.0,
            "max_jsd": 0.0,
        },
    }


class DriftDetector:
    """
    Transition-matrix–based concept drift detector.

    Slides a fixed-size window over the event log (by time or case count),
    computes a normalized transition-frequency distribution per window, and
    flags pairs of consecutive windows whose Jensen-Shannon divergence exceeds
    a configurable threshold.
    """

    # ------------------------------------------------------------------ #
    # Public API                                                           #
    # ------------------------------------------------------------------ #

    def detect_drifts(
        self,
        df: pd.DataFrame,
        window: WindowSize = "auto",
        sensitivity: float = 0.15,
    ) -> dict:
        """
        Detect concept drift by sliding a window over the log and computing
        Jensen-Shannon divergence between the transition-frequency distribution
        of consecutive windows.

        Args:
            df:          Event log DataFrame with the standard column names.
            window:      Window granularity.  Accepted values:
                           "auto"   — pick day/week/month/quarter so the log yields
                                      8-30 windows, or as close to that as
                                      possible.
                           "day"    — one window per calendar day.
                           "week"   — one window per ISO week.
                           "month"  — one window per calendar month.
                           "quarter" — one window per calendar quarter.
                           "<N>cases" — e.g. "50cases" — fixed case count.
            sensitivity: JSD threshold above which a window transition is
                         flagged as a drift point.  Default 0.15.

        Returns::

            {
              "windows": [
                {"start": ts, "end": ts, "case_count": n, "variant_count": n,
                 "top_variants": [...top-5 variants by frequency...]}
              ],
              "drifts": [
                {"window_index": int, "timestamp": ts, "jsd": float,
                 "added_edges":    [(act_a, act_b), ...],
                 "removed_edges":  [(act_a, act_b), ...],
                 "magnitude_changes": [
                   {"edge": [a, b], "before": float, "after": float, "delta": float},
                   ...
                 ]}
              ],
              "jsd_series": [float, ...],   # JSD of every consecutive pair
              "window_used": "month",       # what `auto` resolved to
              "note": str | None,           # why there is nothing to compare
              "summary": {
                "total_windows": n, "total_drifts": n,
                "avg_jsd": float, "max_jsd": float
              }
            }

        Raises:
            InvalidWindowError: the window spec is not one of the accepted values.
        """
        if df is None or df.empty:
            return _empty_result("The log has no events, so there is nothing to compare.")

        df = self._ensure_timestamp(df)
        if df.empty:
            return _empty_result("No event has a usable timestamp, so the log can't be split into time windows.")
        # One encoding of the case and activity columns for the steps below.
        with _enc.shared(df):
            return self._detect_drifts(df, window, sensitivity)

    def _detect_drifts(self, df: pd.DataFrame, window: WindowSize, sensitivity: float) -> dict:

        # Build windows. Errors propagate: an empty result here used to hide
        # a crash (the month window) behind "no drift".
        window_used = self._resolve_window(df, window)
        coded = self._windows_from_codes(df, window_used)
        if coded is not None:
            windows_meta, distributions, window_starts = coded
        else:
            windowed_frames = self._build_windows(df, window_used)
            windows_meta = [self._window_meta(w) for w in windowed_frames]
            distributions = window_starts = None
            if windows_meta and self._last_window_is_partial(windowed_frames[-1], window_used):
                windows_meta[-1]["partial"] = True

        if len(windows_meta) < 2:
            result = _empty_result(self._too_few_windows_note(window_used, len(windows_meta)), window_used)
            result["windows"] = windows_meta
            result["summary"]["total_windows"] = len(windows_meta)
            return result

        if distributions is None:
            # Compute per-window transition distributions
            distributions = [self._transition_distribution(w) for w in windowed_frames]
            window_starts = [w[TIMESTAMP_COL].min() for w in windowed_frames]

        # Compare consecutive pairs
        drifts = []
        jsd_values = []
        for i in range(1, len(distributions)):
            dist_prev = distributions[i - 1]
            dist_curr = distributions[i]
            jsd = self._compute_jsd(dist_prev, dist_curr)
            jsd_values.append(jsd)
            if jsd > sensitivity:
                changes = self._explain_changes(dist_prev, dist_curr)
                drift_ts = window_starts[i]
                drifts.append(
                    {
                        "window_index": i,
                        "timestamp": drift_ts.isoformat() if hasattr(drift_ts, "isoformat") else str(drift_ts),
                        "jsd": round(float(jsd), 6),
                        "added_edges": changes["added"],
                        "removed_edges": changes["removed"],
                        "magnitude_changes": changes["magnitude"],
                    }
                )

        # Sort drifts by descending JSD for the UI (most significant first)
        drifts.sort(key=lambda d: d["jsd"], reverse=True)

        avg_jsd = float(np.mean(jsd_values)) if jsd_values else 0.0
        max_jsd = float(np.max(jsd_values)) if jsd_values else 0.0

        return {
            "windows": windows_meta,
            "drifts": drifts,
            # JSD between window i-1 and window i, for i = 1..n-1, so a chart
            # can plot every comparison, not only the ones above the threshold.
            "jsd_series": [round(float(v), 6) for v in jsd_values],
            "window_used": window_used,
            "note": None,
            "summary": {
                "total_windows": len(windows_meta),
                "total_drifts": len(drifts),
                "avg_jsd": round(avg_jsd, 6),
                "max_jsd": round(max_jsd, 6),
            },
        }

    @staticmethod
    def _too_few_windows_note(window_used: str, n_windows: int) -> str:
        if n_windows == 0:
            return "No case could be placed in a window."
        if window_used.endswith("cases"):
            return (
                f"The log has no more than {window_used[:-5]} cases, so it fits in one window. "
                "Pick a smaller case count to compare parts of the log."
            )
        return (
            f"Every case starts in the same {window_used}, so there is only one window and "
            "nothing to compare it with. Pick a smaller window or case-count windows."
        )

    # ------------------------------------------------------------------ #
    # Window construction                                                  #
    # ------------------------------------------------------------------ #

    def _ensure_timestamp(self, df: pd.DataFrame) -> pd.DataFrame:
        """Coerce the timestamp column to datetime if needed."""
        if TIMESTAMP_COL not in df.columns:
            raise ValueError(f"Column '{TIMESTAMP_COL}' not found in dataframe")
        if not pd.api.types.is_datetime64_any_dtype(df[TIMESTAMP_COL]):
            df = df.copy()
            df[TIMESTAMP_COL] = pd.to_datetime(df[TIMESTAMP_COL], utc=True, errors="coerce")
        # Drop rows where timestamp couldn't be parsed (dropna returns a new frame)
        df = df.dropna(subset=[TIMESTAMP_COL])
        return df

    def _resolve_auto_window(self, df: pd.DataFrame) -> str:
        """
        Choose the calendar granularity whose window count is closest to the
        8-30 range. If more than one lands inside it, the finest one wins.
        """
        ts_min = df[TIMESTAMP_COL].min()
        ts_max = df[TIMESTAMP_COL].max()
        span_days = max((ts_max - ts_min).total_seconds() / 86400, 1)

        def distance(n_windows: float) -> float:
            # Ratio distance to the range, so 4 windows (half the minimum)
            # and 60 windows (twice the maximum) count as equally far off.
            if n_windows < _AUTO_MIN_WINDOWS:
                return _AUTO_MIN_WINDOWS / max(n_windows, 1e-9)
            if n_windows > _AUTO_MAX_WINDOWS:
                return n_windows / _AUTO_MAX_WINDOWS
            return 1.0

        best = min(
            ("day", "week", "month", "quarter"),
            key=lambda g: distance(span_days / _WINDOW_DAYS[g]),
        )
        logger.debug("DriftDetector: auto window resolved to '%s' (span %.1f days)", best, span_days)
        return best

    def _resolve_window(self, df: pd.DataFrame, window: str) -> str:
        """Validate the window spec and resolve `auto` to a calendar unit."""
        if isinstance(window, str) and window.endswith("cases"):
            try:
                n = int(window[:-5])
            except ValueError:
                raise InvalidWindowError(f"Invalid case-count window spec: '{window}'. Expected '<N>cases'.")
            if n < 1:
                raise InvalidWindowError(f"Invalid case-count window spec: '{window}'. N must be at least 1.")
            return window
        if window == "auto":
            return self._resolve_auto_window(df)
        if window not in _PERIOD_FREQ:
            raise InvalidWindowError(f"Unknown window: '{window}'. Use 'auto', 'day', 'week', 'month', 'quarter', or '<N>cases'.")
        return window

    def _windows_from_codes(self, df: pd.DataFrame, window: str):
        """Everything ``detect_drifts`` needs from the windows, without
        building them: ``(meta per window, transition distribution per
        window, first timestamp per window)``, equal to what
        ``_build_windows``, ``_window_meta`` and ``_transition_distribution``
        give. Those build a frame per window and then one per case, which
        was half a minute on a log of 250,000 cases; here the log is put in
        case and time order once, as integer codes, and each window is a
        few numpy calls on its slice.

        None when the case or activity column is not plain str, or an
        activity name contains the arrow the variant labels are joined
        with; the caller then takes the frame-by-frame route.
        """
        cc = _enc.column_codes(df, CASE_COL)
        ac = _enc.column_codes(df, ACTIVITY_COL) if cc is not None else None
        if ac is None or not pd.api.types.is_datetime64_any_dtype(df[TIMESTAMP_COL]):
            return None
        names = [str(a) for a in ac.uniques.tolist()]
        if any(_VARIANT_ARROW in a for a in names):
            return None  # two different paths could then share a label
        stamps = df[TIMESTAMP_COL]
        try:
            ts = stamps.to_numpy(dtype="datetime64[ns]").view("int64")
        except (ValueError, OverflowError):
            return None
        n_act = len(names)

        # Rows in case, time, row order: what sort_values([case, time]) gives.
        order = _rs.log_order(cc.sorted_codes.astype(np.int32, copy=False), np.ascontiguousarray(ts))
        case = cc.sorted_codes[order]
        act = ac.codes[order].astype(np.int32)
        offsets = np.concatenate(([0], np.flatnonzero(case[1:] != case[:-1]) + 1, [len(case)])).astype(np.int64)
        first_row, last_row = order[offsets[:-1]], order[offsets[1:] - 1]
        case_min, case_max = ts[first_row], ts[last_row]
        n_cases = len(first_row)

        # The window of each case, cases in sorted order.
        starts = stamps.iloc[first_row]
        if window.endswith("cases"):
            size = int(window[:-5])
            win = np.empty(n_cases, dtype=np.int64)
            win[starts.array.argsort()] = np.arange(n_cases) // size  # the order of sort_values()
        else:
            if starts.dt.tz is not None:
                # Periods carry no time zone; bucket by UTC calendar dates.
                starts = starts.dt.tz_convert("UTC").dt.tz_localize(None)
            ordinals = pd.PeriodIndex(starts.dt.to_period(_PERIOD_FREQ[window])).asi8
            win = np.unique(ordinals, return_inverse=True)[1]
        n_win = int(win.max()) + 1 if n_cases else 0

        variant = _rs.log_trace_variants(offsets, act)
        cases_by_win = np.argsort(win, kind="stable")
        case_cut = np.searchsorted(win[cases_by_win], np.arange(n_win + 1))
        # Each step from an event to the next one of its case, as one number.
        has_next = np.ones(len(case), dtype=bool)
        has_next[offsets[1:] - 1] = False
        at = np.flatnonzero(has_next)
        step = act[at].astype(np.int64) * n_act + act[at + 1]
        step_win = np.repeat(win, np.diff(offsets))[at]
        steps_by_win = np.argsort(step_win, kind="stable")
        step_cut = np.searchsorted(step_win[steps_by_win], np.arange(n_win + 1))

        def in_order_met(values):
            """Distinct values and their counts, in order of first appearance."""
            uniq, first, counts = np.unique(values, return_index=True, return_counts=True)
            met = np.argsort(first, kind="stable")
            return uniq[met], first[met], counts[met]

        metas, distributions, window_starts = [], [], []
        for w in range(n_win):
            members = cases_by_win[case_cut[w]:case_cut[w + 1]]  # ascending, as the per-case loop went
            _, first, counts = in_order_met(variant[members])
            top = np.argsort(-counts, kind="stable")[:5]
            top_variants = []
            for k in top.tolist():
                c = int(members[first[k]])
                path = [names[a] for a in act[offsets[c]:offsets[c + 1]].tolist()]
                top_variants.append({"variant": _VARIANT_ARROW.join(path), "count": int(counts[k])})
            start = stamps.iloc[int(first_row[members[np.argmin(case_min[members])]])]
            end = stamps.iloc[int(last_row[members[np.argmax(case_max[members])]])]
            metas.append({
                "start": start.isoformat() if hasattr(start, "isoformat") else str(start),
                "end": end.isoformat() if hasattr(end, "isoformat") else str(end),
                "case_count": int(len(members)),
                "variant_count": int(len(counts)),
                "top_variants": top_variants,
            })
            window_starts.append(start)

            edges, _, counts = in_order_met(step[steps_by_win[step_cut[w]:step_cut[w + 1]]])
            total = int(counts.sum())
            distributions.append({
                (names[e // n_act], names[e % n_act]): n / total
                for e, n in zip(edges.tolist(), counts.tolist())
            })
        if metas:
            members = cases_by_win[case_cut[n_win - 1]:case_cut[n_win]]
            if window.endswith("cases"):
                partial = len(members) * 2 < int(window[:-5])
            else:
                partial = self._starts_are_partial(stamps.iloc[first_row[members]], _PERIOD_FREQ[window])
            if partial:
                metas[-1]["partial"] = True
        return metas, distributions, window_starts

    def _build_windows(self, df: pd.DataFrame, window: str) -> list[pd.DataFrame]:
        """Split the dataframe into per-window sub-frames.

        `window` is a resolved spec from `_resolve_window`: "day", "week",
        "month" or "<N>cases". Each case goes to the window its first event
        falls in.
        """
        if window.endswith("cases"):
            return self._build_case_count_windows(df, int(window[:-5]))

        freq = _PERIOD_FREQ[window]
        case_starts = (
            df.groupby(CASE_COL)[TIMESTAMP_COL]
            .min()
            .rename("_case_start")
            .reset_index()
        )
        starts = case_starts["_case_start"]
        if starts.dt.tz is not None:
            # Periods carry no time zone; bucket by UTC calendar dates.
            starts = starts.dt.tz_convert("UTC").dt.tz_localize(None)
        case_starts["_period"] = starts.dt.to_period(freq)

        df_joined = df.merge(case_starts[[CASE_COL, "_period"]], on=CASE_COL, how="left")

        periods = sorted(df_joined["_period"].dropna().unique())
        frames = []
        for period in periods:
            chunk = df_joined[df_joined["_period"] == period].drop(columns=["_period"])
            if not chunk.empty:
                frames.append(chunk.reset_index(drop=True))

        return frames

    @staticmethod
    def _last_window_is_partial(frame: pd.DataFrame, window: str) -> bool:
        """True when the last window covers less than half its period: the
        log stops part way through it (a quarter with one month of cases),
        or a case-count window has fewer than half its cases."""
        if frame is None or frame.empty:
            return False
        if window.endswith("cases"):
            try:
                return int(frame[CASE_COL].nunique()) * 2 < int(window[:-5])
            except ValueError:
                return False
        freq = _PERIOD_FREQ.get(window)
        if freq is None:
            return False
        return DriftDetector._starts_are_partial(frame.groupby(CASE_COL)[TIMESTAMP_COL].min(), freq)

    @staticmethod
    def _starts_are_partial(starts: pd.Series, freq: str) -> bool:
        """True when the case starts of a window reach less than half its period."""
        if starts.dt.tz is not None:
            starts = starts.dt.tz_convert("UTC").dt.tz_localize(None)
        first, last = starts.min(), starts.max()
        if pd.isna(first) or pd.isna(last):
            return False
        period = first.to_period(freq)
        begin, end = period.start_time, period.end_time
        length = (end - begin).total_seconds()
        if length <= 0:
            return False
        return (last - begin).total_seconds() < 0.5 * length

    def _build_case_count_windows(self, df: pd.DataFrame, n: int) -> list[pd.DataFrame]:
        """Partition cases into groups of n, ordered by case start time."""
        case_order = (
            df.groupby(CASE_COL)[TIMESTAMP_COL]
            .min()
            .sort_values()
            .index.tolist()
        )
        frames = []
        for i in range(0, len(case_order), n):
            batch = case_order[i : i + n]
            chunk = df[df[CASE_COL].isin(batch)].reset_index(drop=True)
            if not chunk.empty:
                frames.append(chunk)
        return frames

    # ------------------------------------------------------------------ #
    # Window metadata                                                      #
    # ------------------------------------------------------------------ #

    def _window_meta(self, df: pd.DataFrame) -> dict:
        """Compute summary metadata for a single window sub-frame."""
        ts = df[TIMESTAMP_COL]
        case_count = int(df[CASE_COL].nunique())

        # Compute variant signatures and their frequencies
        variant_counts: dict[str, int] = defaultdict(int)
        for _case_id, group in df.sort_values([CASE_COL, TIMESTAMP_COL]).groupby(CASE_COL, sort=False):
            sig = _VARIANT_ARROW.join(group[ACTIVITY_COL].astype(str).tolist())
            variant_counts[sig] += 1

        top_variants = [
            {"variant": sig, "count": cnt}
            for sig, cnt in sorted(variant_counts.items(), key=lambda x: -x[1])[:5]
        ]

        start = ts.min()
        end = ts.max()

        return {
            "start": start.isoformat() if hasattr(start, "isoformat") else str(start),
            "end": end.isoformat() if hasattr(end, "isoformat") else str(end),
            "case_count": case_count,
            "variant_count": len(variant_counts),
            "top_variants": top_variants,
        }

    # ------------------------------------------------------------------ #
    # Transition distribution                                              #
    # ------------------------------------------------------------------ #

    def _transition_distribution(self, df: pd.DataFrame) -> dict[tuple[str, str], float]:
        """
        Build a normalized transition-frequency distribution over (act_a, act_b)
        pairs observed in directly-follows relations within the window.

        Returns a dict mapping (source, target) → probability in [0, 1].
        """
        counts: dict[tuple[str, str], int] = defaultdict(int)
        sorted_df = df.sort_values([CASE_COL, TIMESTAMP_COL])

        for _case_id, group in sorted_df.groupby(CASE_COL, sort=False):
            acts = group[ACTIVITY_COL].astype(str).tolist()
            for a, b in zip(acts, acts[1:]):
                counts[(a, b)] += 1

        total = sum(counts.values())
        if total == 0:
            return {}
        return {edge: cnt / total for edge, cnt in counts.items()}

    # ------------------------------------------------------------------ #
    # JSD computation                                                      #
    # ------------------------------------------------------------------ #

    def _compute_jsd(
        self,
        dist_a: dict[tuple[str, str], float],
        dist_b: dict[tuple[str, str], float],
    ) -> float:
        """
        Compute Jensen-Shannon divergence between two edge distributions.

        Uses the union of both distributions' edge keys; missing edges are
        zero-padded. Returns a value in [0, 1] (jensenshannon returns the
        *distance*, i.e., the square root of the divergence, in base 2).
        """
        if not dist_a and not dist_b:
            return 0.0
        if not dist_a or not dist_b:
            return 1.0  # completely disjoint (one window has no transitions)

        union_keys = sorted(set(dist_a) | set(dist_b))
        p = np.array([dist_a.get(k, 0.0) for k in union_keys], dtype=float)
        q = np.array([dist_b.get(k, 0.0) for k in union_keys], dtype=float)

        jsd = float(jensenshannon(p, q, base=2))
        return min(1.0, max(0.0, jsd))

    # ------------------------------------------------------------------ #
    # Change explanation                                                   #
    # ------------------------------------------------------------------ #

    def _explain_changes(
        self,
        dist_before: dict[tuple[str, str], float],
        dist_after: dict[tuple[str, str], float],
    ) -> dict:
        """
        Identify the top structural and magnitude changes between two distributions.

        Returns:
            {
              "added":    [(a, b), ...]   — edges new in 'after' (top 5 by after-freq)
              "removed":  [(a, b), ...]   — edges gone from 'after' (top 5 by before-freq)
              "magnitude": [
                  {"edge": [a, b], "before": float, "after": float, "delta": float},
                  ...
              ]  — top 5 edges with the largest absolute frequency change
            }
        """
        keys_before = set(dist_before)
        keys_after = set(dist_after)

        added_keys = keys_after - keys_before
        removed_keys = keys_before - keys_after
        common_keys = keys_before & keys_after

        # Top 5 added edges by post-drift frequency
        # Ties go by the edge's names. Without that the order of a Python set
        # decided which five survive, and it changes with the hash seed, so
        # two workers listed different edges for the same drift.
        def by_name(k):
            return (str(k[0]), str(k[1]))

        added = sorted(added_keys, key=lambda k: (-dist_after.get(k, 0), by_name(k)))[:5]
        added = [list(k) for k in added]

        # Top 5 removed edges by pre-drift frequency
        removed = sorted(removed_keys, key=lambda k: (-dist_before.get(k, 0), by_name(k)))[:5]
        removed = [list(k) for k in removed]

        # Top 5 magnitude changes among shared edges
        magnitude_changes = []
        for k in sorted(common_keys, key=by_name):
            before = dist_before[k]
            after = dist_after[k]
            delta = after - before
            magnitude_changes.append(
                {
                    "edge": list(k),
                    "before": round(float(before), 6),
                    "after": round(float(after), 6),
                    "delta": round(float(delta), 6),
                }
            )
        magnitude_changes.sort(key=lambda x: -abs(x["delta"]))
        magnitude_changes = magnitude_changes[:5]

        return {"added": added, "removed": removed, "magnitude": magnitude_changes}


# ------------------------------------------------------------------ #
# When a drift is worth an Inbox task                                  #
# ------------------------------------------------------------------ #
#
# The nightly job used to open a High priority task for any JSD above the
# detection sensitivity. A six-case log split into a few windows of one or
# two cases swings wildly from window to window, so every demo log got one.
# A task now needs enough data and a change that stands out.

# At least this many windows, each with enough cases, so there is a
# before, an after and some history to judge noise against.
DRIFT_TASK_MIN_WINDOWS = 4
# Fewer cases than this in a window and its mix of paths is mostly chance.
DRIFT_TASK_MIN_CASES_PER_WINDOW = 30
# The change score (JSD, 0 to 1) a drift needs before anyone is told.
DRIFT_TASK_MIN_JSD = 0.2
# The change must also be this many times the usual window-to-window
# change of the same log (the median of the other comparisons), so a log
# that is noisy all the time does not raise one.
DRIFT_TASK_NOISE_FACTOR = 2.0
# The two windows a drift compares need at least this many cases each, and
# the smaller needs at least DRIFT_TASK_MIN_WINDOW_RATIO of the larger. The
# demo had a High task comparing 56,599 cases with the 202 that started in
# the last, unfinished quarter.
DRIFT_TASK_MIN_CASES_COMPARED = 200
DRIFT_TASK_MIN_WINDOW_RATIO = 0.05
# A change score at or above this opens the task as High priority instead
# of Medium. 0.4 means well over a third of the path mix moved, which on a
# window of 30+ cases is a different process, not a busy week.
DRIFT_TASK_HIGH_PRIORITY_JSD = 0.4

JSD_PLAIN = "how much the mix of paths changed, on a scale of 0 to 1"


def drift_task_decision(result: dict) -> dict | None:
    """Decide whether a ``detect_drifts`` result is worth an Inbox task.

    Returns None when it is not. Otherwise returns ``{"priority", "jsd",
    "timestamp", "cases_before", "cases_after", "count", "drift"}`` for the
    strongest drift that passes the rule:

    - at least ``DRIFT_TASK_MIN_WINDOWS`` windows with at least
      ``DRIFT_TASK_MIN_CASES_PER_WINDOW`` cases each,
    - the drift compares two such windows, each with at least
      ``DRIFT_TASK_MIN_CASES_COMPARED`` cases, the smaller at least
      ``DRIFT_TASK_MIN_WINDOW_RATIO`` of the larger,
    - the later window is not the log's last, unfinished period (the
      detector marks it ``partial``),
    - its JSD is at least ``DRIFT_TASK_MIN_JSD`` and at least
      ``DRIFT_TASK_NOISE_FACTOR`` times the median of the log's other
      comparisons between such windows.
    """
    if not isinstance(result, dict):
        return None
    windows = result.get("windows") or []
    series = result.get("jsd_series") or []
    drifts = result.get("drifts") or []

    def cases(i: int) -> int:
        try:
            return int((windows[i] or {}).get("case_count") or 0)
        except (IndexError, TypeError, ValueError, AttributeError):
            return 0

    big = [i for i in range(len(windows)) if cases(i) >= DRIFT_TASK_MIN_CASES_PER_WINDOW]
    if len(big) < DRIFT_TASK_MIN_WINDOWS:
        return None

    # Comparisons between two consecutive windows that both have enough
    # cases. jsd_series[i - 1] compares window i - 1 with window i.
    usable = {
        i: float(series[i - 1])
        for i in range(1, len(windows))
        if i - 1 < len(series)
        and cases(i - 1) >= DRIFT_TASK_MIN_CASES_PER_WINDOW
        and cases(i) >= DRIFT_TASK_MIN_CASES_PER_WINDOW
    }

    last_partial = bool(windows) and bool((windows[-1] or {}).get("partial"))

    def comparable(i: int) -> bool:
        a, b = cases(i - 1), cases(i)
        if min(a, b) < DRIFT_TASK_MIN_CASES_COMPARED:
            return False
        if min(a, b) < DRIFT_TASK_MIN_WINDOW_RATIO * max(a, b):
            return False
        return not (last_partial and i == len(windows) - 1)

    passing = []
    for d in drifts:
        i = d.get("window_index")
        if i not in usable or not comparable(i):
            continue
        jsd = float(d.get("jsd") or 0.0)
        if jsd < DRIFT_TASK_MIN_JSD:
            continue
        others = [v for j, v in usable.items() if j != i]
        usual = float(np.median(others)) if others else 0.0
        if jsd < DRIFT_TASK_NOISE_FACTOR * usual:
            continue
        passing.append(d)
    if not passing:
        return None

    top = max(passing, key=lambda d: float(d.get("jsd") or 0.0))
    i = top["window_index"]
    jsd = float(top.get("jsd") or 0.0)
    return {
        "priority": "high" if jsd >= DRIFT_TASK_HIGH_PRIORITY_JSD else "medium",
        "jsd": round(jsd, 3),
        "timestamp": top.get("timestamp"),
        "cases_before": cases(i - 1),
        "cases_after": cases(i),
        "count": len(passing),
        "drift": top,
    }


def _plain_date(value) -> str | None:
    if not value:
        return None
    try:
        ts = pd.Timestamp(value)
    except (ValueError, TypeError):
        return None
    if pd.isna(ts):
        return None
    return f"{ts.day} {ts.strftime('%B %Y')}"


def drift_task_description(decision: dict) -> str:
    """Plain words for a drift task, from ``drift_task_decision``."""
    when = _plain_date(decision.get("timestamp"))
    parts = [
        f"The mix of paths through the process changed around {when}."
        if when
        else "The mix of paths through the process changed."
    ]
    parts.append(
        f"The change score is {decision['jsd']:.2f}, which is {JSD_PLAIN} (0 means no change)."
    )
    parts.append(
        f"It compares {decision['cases_before']:,} cases that started in one period "
        f"with {decision['cases_after']:,} that started in the next."
    )
    count = int(decision.get("count") or 1)
    if count > 1:
        parts.append(f"FlowMiner found {count} changes like this. This is the largest.")
    return " ".join(parts)


_OLD_DRIFT_TEXT = re.compile(r"max JSD\s+([0-9.]+)(?:\s+around\s+(\S+?))?\.?\s*$", re.I)


def plain_drift_text(description: str | None) -> str | None:
    """Today's wording for a drift task an older job wrote ("Drift detected:
    max JSD 0.513 around 2011-01-06T08:02:00+00:00."). Closed tasks keep
    their stored text, so lists show this instead. Other text is returned
    as it is."""
    if not description:
        return description
    m = _OLD_DRIFT_TEXT.search(description)
    if not m:
        return description
    try:
        jsd = float(m.group(1))
    except ValueError:
        return description
    when = _plain_date(m.group(2)) if m.group(2) else None
    lead = (
        f"The mix of paths through the process changed around {when}."
        if when
        else "The mix of paths through the process changed."
    )
    return f"{lead} The change score was {jsd:.2f}, which is {JSD_PLAIN} (0 means no change)."


# The nightly job marks its tasks with context.source.
DRIFT_TASK_SOURCE = "conformance_drift"


def is_job_drift_task(task) -> bool:
    """A drift task the nightly job made. A person (created_by) or an action
    rule (source_rule_id) never made one of these, so the job may refresh or
    close it."""
    return (
        (task.context or {}).get("source") == DRIFT_TASK_SOURCE
        and task.created_by is None
        and task.source_rule_id is None
    )


# Statuses the drift job may close. In-progress tasks are left to the person
# working on them.
DRIFT_TASK_CLOSABLE = ("open", "snoozed")
DRIFT_TASK_NO_CHANGE = "The latest drift check found no change big enough to report."


def refresh_drift_task(task, decision: dict | None, context: dict | None = None, now=None) -> str:
    """Bring one drift task the job made up to date with a fresh
    ``drift_task_decision``. Returns "closed", "updated" or "kept".

    No decision: an open or snoozed task is closed with a note. A decision:
    the description is rewritten in plain words (old tasks said "max JSD"
    and showed ISO timestamps), and the priority follows the decision unless
    someone changed it since the job set it. The caller checks that the job
    made the task; tasks a person or a rule made must never reach here.
    """
    from datetime import datetime, timezone

    now = now or datetime.now(timezone.utc)
    if decision is None:
        if task.status in DRIFT_TASK_CLOSABLE:
            task.status = "closed"
            task.resolved_at = now
            task.context = {**(task.context or {}), "closed_by_job": DRIFT_TASK_NO_CHANGE}
            return "closed"
        return "kept"
    last_auto = (task.context or {}).get("auto_priority", "high")
    if task.priority == last_auto:
        task.priority = decision["priority"]
    task.description = drift_task_description(decision)
    task.context = {
        **(task.context or {}),
        **(context or {}),
        "top_drift": decision["drift"],
        "auto_priority": decision["priority"],
    }
    return "updated"
