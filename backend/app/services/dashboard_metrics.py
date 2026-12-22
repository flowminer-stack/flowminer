"""
Metrics behind dashboard widgets, the overview page and dashboard emails.

Everything here is pandas/numpy on an event-log DataFrame that already uses the
canonical column names from ``app.services.ingestion`` and already has the
dashboard filters applied. Nothing touches the database, so the widget API,
``GET /overview/metrics`` and the scheduled-report worker share one
implementation.

Definitions:

- A case starts at its first event and ends at its last one. Its duration is
  end minus start, in seconds.
- Period comparison. ``end`` is the last timestamp in the data. The period
  length P is ``period_days`` or round(span_days / 4) clamped to 1..90 days.
  The current period is (end - P, end], the previous one (end - 2P, end - P].
  A case belongs to the period that holds its last event.
- Buckets are day, week (starting Monday) or month. ``auto`` picks day for a
  span of up to 45 days, week up to 18 months, month beyond. Bucketing is done
  in UTC, which is how ingestion stores timestamps.
- A case breaches the SLA when its duration exceeds ``sla_days``. On the
  overview the default target comes from the log itself (see "SLA target and
  health band" below). Time between visits is not counted in that duration.
  A case has rework when any activity occurs more than once in it, leaving
  out steps repeated by design (rule 3 in ``app.services.evidence_rules``).
- Cost needs a ``cost:total`` column with numeric data.

The code works on integer codes (``pd.factorize``) and ``np.bincount`` instead
of per-case Python loops so a 1.5M-event log stays in the low seconds.
"""

from __future__ import annotations

import math
from functools import cached_property

import numpy as np
import pandas as pd

from app.services.variant_analysis import variant_rank_key
from app.services.ingestion import (
    ACTIVITY_COL,
    CASE_COL,
    COST_COL,
    RESOURCE_COL,
    TIMESTAMP_COL,
)

DAY_NS = 86_400 * 10**9
VARIANT_SEPARATOR = " → "
SPARKLINE_POINTS = 24
HEALTH_FORMULA = (
    "100 x (0.5 x share of cases on time + 0.3 x share of cases without rework"
    " + 0.2 x throughput trend score). On time uses the log's SLA target and leaves out time between"
    " visits. Rework leaves out steps repeated by design and moves between units (the log's step roles)."
    " The trend is not scored, and counts as neutral (50%), when the period comparison is not a trend:"
    " fewer than 30 cases ended in a period, or the log ended more than one period ago"
)

# ─── SLA target and health band ─────────────────────────────────────────────
#
# A flat 7-day SLA made every demo log "Poor", including a clean six-case
# example, because the target said nothing about the log. The default target
# is now this log's own typical duration: the 80th percentile of case
# durations, rounded up to a whole day (or hour, or minute for fast logs).
# Time between visits (rule 2 in app.services.evidence_rules) is taken out
# of each case's duration first, for the target and for the breach check,
# and the label says so.
# The user can set a target per log, and the Overview's 7/14/30-day switch
# overrides every log at once. Every summary says which one it used.
#
# The band follows the score (Good 75+, Fair 50+), but a log is only Poor
# when the evidence holds: enough cases (the critical bar of
# app.services.evidence_rules) and a clear miss, meaning at least 25% of
# cases over the target or rework in half the cases. Otherwise it stays
# Fair and ``health_note`` says why.

# The parts of the health score, in the order pages show them. Every page
# that shows a health number (Overview, the project page, Process health)
# reads this one definition from ``compute_log_summary``.
HEALTH_WEIGHTS = (("sla", "On time", 0.5), ("rework", "Rework-free", 0.3), ("trend", "Throughput trend", 0.2))
NOT_SCORED_TEXT = "Not scored"


def health_parts(
    sla_rate: float | None, rework_rate: float | None, trend_score: float | None, trend_why: str | None = None,
) -> list[dict]:
    """The health score's parts: ``{key, label, weight, value, scored,
    note}``. ``value`` is 0 to 1, higher is healthier. A part that can't be
    measured has ``scored`` False and a note that says so, and counts as
    neutral (0.5)."""
    values = {
        "sla": None if sla_rate is None else 1.0 - sla_rate,
        "rework": None if rework_rate is None else 1.0 - rework_rate,
        "trend": trend_score,
    }
    out = []
    for key, label, weight in HEALTH_WEIGHTS:
        v = values[key]
        scored = v is not None
        note = None
        if not scored:
            why = trend_why if key == "trend" and trend_why else "It could not be measured."
            note = f"{NOT_SCORED_TEXT}, counted as neutral (50%). {why}"
        out.append({
            "key": key, "label": label, "weight": weight,
            "value": round(float(v if scored else 0.5), 4), "scored": scored, "note": note,
        })
    return out


def health_from_parts(parts: list[dict]) -> float:
    return 100.0 * sum(p["weight"] * p["value"] for p in parts)


SLA_TARGET_PERCENTILE = 80
POOR_MIN_BREACH_RATE = 0.25
POOR_MIN_REWORK_RATE = 0.5
SLA_SOURCES = ("derived", "custom", "override")


def derive_sla_seconds(durations) -> float | None:
    """The default SLA target for a log: the 80th percentile case duration,
    rounded up to a whole day when it is 2 days or more, else to an hour,
    else to a minute. None for an empty log."""
    d = np.asarray(durations, dtype=float)
    d = d[np.isfinite(d)]
    if d.size == 0:
        return None
    p = float(np.percentile(d, SLA_TARGET_PERCENTILE))
    if p >= 2 * 86400:
        return math.ceil(p / 86400) * 86400.0
    if p >= 3600:
        return math.ceil(p / 3600) * 3600.0
    return max(1, math.ceil(p / 60)) * 60.0


def _target_text(seconds: float) -> str:
    if seconds >= 2 * 86400 or (seconds >= 86400 and seconds % 86400 == 0):
        n = seconds / 86400
        return f"{n:g} day{'s' if n != 1 else ''}" if n == int(n) else f"{n:.1f} days"
    if seconds >= 3600:
        n = round(seconds / 3600, 1)
        return f"{n:g} hour{'s' if n != 1 else ''}"
    n = max(1, round(seconds / 60))
    return f"{n} minute{'s' if n != 1 else ''}"


def sla_label(
    seconds: float | None, source: str, without_return_gaps: bool = False, set_by: str | None = None,
) -> str | None:
    """"Target: 9 days (set from this log's typical duration)". With
    ``without_return_gaps`` the label says time between visits is left out
    of the durations the target is set from and checked against."""
    if seconds is None:
        return None
    if source == "derived" and without_return_gaps:
        why = "set from this log's typical duration without time between visits"
    else:
        why = {
            "derived": "set from this log's typical duration",
            "custom": f"set by {set_by}" if set_by else "set for this log",
            "override": "the Overview setting for every log",
        }.get(source, source)
        if without_return_gaps:
            why += ", not counting time between visits"
    return f"Target: {_target_text(seconds)} ({why})"


def health_band(score: float | None, cases: int, breach_rate: float | None, rework_rate: float | None) -> tuple[str | None, str | None]:
    """``(band, note)``: band is Good, Fair or Poor (None without a score),
    note says why a low score is not called Poor."""
    from app.services.evidence_rules import CRITICAL_MIN_CASES

    if score is None:
        return None, None
    if score >= 75:
        return "Good", None
    if score >= 50:
        return "Fair", None
    if cases < CRITICAL_MIN_CASES:
        return "Fair", (
            f"The score is under 50, but {cases:,} case{'s are' if cases != 1 else ' is'} too few to call "
            f"the process poor (it takes {CRITICAL_MIN_CASES})."
        )
    clear_miss = (breach_rate or 0) >= POOR_MIN_BREACH_RATE or (rework_rate or 0) >= POOR_MIN_REWORK_RATE
    if not clear_miss:
        return "Fair", "The score is under 50, but cases don't miss the target by a clear margin."
    return "Poor", None


# A period-over-period change needs this many completed cases in each period.
# Below it, one case more or less swings the change by tens of percent (A-016).
MIN_PERIOD_CASES = 30


def _now() -> pd.Timestamp:
    return pd.Timestamp.now(tz="UTC")


def trend_note(previous_cases: int, current_cases: int, last_event_ns: int, period_days) -> str | None:
    """Why a period-over-period change on this log is not a trend, or None.

    Two cases make the change noise: a period with fewer than
    ``MIN_PERIOD_CASES`` completed cases, and a log whose last event is more
    than one period old. Then the "latest period" is the tail of a finished
    extract, which holds only the cases that happened to close before the
    cut-off (sepsis showed +1,816% cycle time from 23 cases, A-016).
    """
    days = _days_out(period_days)
    if min(previous_cases, current_cases) < MIN_PERIOD_CASES:
        return (
            f"{current_cases} cases ended in the latest {days} days and {previous_cases} in the "
            f"{days} days before. A change needs at least {MIN_PERIOD_CASES} in each period."
        )
    last = pd.Timestamp(int(last_event_ns), tz="UTC")
    if _now() - last > pd.Timedelta(days=float(period_days)):
        return (
            f"The log ends on {last:%Y-%m-%d}, more than {days} days ago, so the latest period is "
            "the end of a finished extract, not a current trend."
        )
    return None

KINDS: frozenset[str] = frozenset({
    "kpi",
    "trend",
    "activity_frequency",
    "resource_workload",
    "case_duration_histogram",
    "rework",
    "bottlenecks",
    "variants",
    "cases",
    "conformance",
    "process_map",
})

# metric -> (label, unit, lower_is_better)
KPI_METRICS: dict[str, tuple[str, str, bool]] = {
    "total_cases": ("Total cases", "count", False),
    "total_events": ("Total events", "count", False),
    "total_activities": ("Activities", "count", False),
    "avg_case_duration": ("Avg case duration", "seconds", True),
    "median_case_duration": ("Median case duration", "seconds", True),
    "avg_events_per_case": ("Avg events per case", "number", False),
    "throughput": ("Throughput", "count", False),
    "rework_rate": ("Rework rate", "ratio", True),
    "sla_breach_rate": ("SLA breach rate", "ratio", True),
    "total_cost": ("Total cost", "currency", True),
    "cost_per_case": ("Cost per case", "currency", True),
}

# metric -> (label, unit)
TREND_METRICS: dict[str, tuple[str, str]] = {
    "cases_started": ("Cases started", "count"),
    "cases_completed": ("Cases completed", "count"),
    "events": ("Events", "count"),
    "throughput": ("Throughput", "count"),
    "avg_cycle_time": ("Avg cycle time", "seconds"),
    "median_cycle_time": ("Median cycle time", "seconds"),
    "wip": ("Work in progress", "count"),
    "sla_breach_rate": ("SLA breach rate", "ratio"),
    "rework_rate": ("Rework rate", "ratio"),
}

_COST_METRICS = {"total_cost", "cost_per_case"}
_NO_COST_REASON = "This log has no numeric cost column mapped."


class WidgetParamError(ValueError):
    """Unknown widget kind or invalid params. The API returns it as a 400."""


# ─── Params ──────────────────────────────────────────────────────────────────


def _number(params: dict, key: str, default, lo: float, hi: float):
    value = params.get(key, default)
    if value is None:
        return default
    if isinstance(value, bool):
        raise WidgetParamError(f"params.{key} must be a number")
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            raise WidgetParamError(f"params.{key} must be a number") from None
    if not isinstance(value, (int, float)) or math.isnan(value):
        raise WidgetParamError(f"params.{key} must be a number")
    if value < lo or value > hi:
        raise WidgetParamError(f"params.{key} must be between {lo:g} and {hi:g}")
    return value


def _integer(params: dict, key: str, default: int, lo: int, hi: int) -> int:
    value = _number(params, key, default, lo, hi)
    if float(value) != int(value):
        raise WidgetParamError(f"params.{key} must be a whole number")
    return int(value)


def _choice(params: dict, key: str, default: str, choices) -> str:
    value = params.get(key)
    if value is None:
        return default
    if value not in choices:
        raise WidgetParamError(f"params.{key} must be one of: {', '.join(sorted(choices))}")
    return value


def normalize_params(kind: str, params: dict | None) -> dict:
    """Validate the params for ``kind`` and fill in defaults.

    Unknown keys are dropped. Raises ``WidgetParamError`` for an unknown kind,
    a missing required param or a value out of range.
    """
    if kind not in KINDS:
        raise WidgetParamError(f"Unknown widget kind '{kind}'")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        raise WidgetParamError("params must be an object")
    p = params

    if kind == "kpi":
        metric = p.get("metric")
        if metric not in KPI_METRICS:
            raise WidgetParamError(
                "kpi needs params.metric, one of: " + ", ".join(KPI_METRICS)
            )
        return {
            "metric": metric,
            "sla_days": _number(p, "sla_days", 7, 0.0001, 3650),
            "period_days": _number(p, "period_days", None, 0.0001, 3650),
        }
    if kind == "trend":
        metric = p.get("metric")
        if metric not in TREND_METRICS:
            raise WidgetParamError(
                "trend needs params.metric, one of: " + ", ".join(TREND_METRICS)
            )
        return {
            "metric": metric,
            "bucket": _choice(p, "bucket", "auto", {"auto", "day", "week", "month"}),
            "sla_days": _number(p, "sla_days", 7, 0.0001, 3650),
        }
    if kind == "activity_frequency":
        return {
            "limit": _integer(p, "limit", 10, 1, 100),
            "by": _choice(p, "by", "events", {"events", "cases"}),
        }
    if kind in ("resource_workload", "rework", "bottlenecks"):
        return {"limit": _integer(p, "limit", 10, 1, 100)}
    if kind == "case_duration_histogram":
        return {"bins": _integer(p, "bins", 12, 1, 100)}
    if kind == "variants":
        return {"limit": _integer(p, "limit", 5, 1, 100)}
    if kind == "cases":
        return {
            "limit": _integer(p, "limit", 10, 1, 100),
            "sort": _choice(p, "sort", "duration_desc", {"duration_desc", "recent", "events_desc"}),
        }
    if kind == "process_map":
        return {
            "max_nodes": _integer(p, "max_nodes", 12, 2, 50),
            "max_edges": _integer(p, "max_edges", 20, 1, 200),
        }
    return {}  # conformance takes no params


# ─── Time helpers ────────────────────────────────────────────────────────────


def _bucket_floor(ns: np.ndarray, unit: str) -> np.ndarray:
    """Start of the bucket holding each UTC nanosecond timestamp."""
    ns = np.asarray(ns, dtype=np.int64)
    if unit == "day":
        return ns - np.mod(ns, DAY_NS)
    if unit == "week":
        # 1970-01-01 was a Thursday; shifting by 3 days aligns weeks on Monday.
        return ns - np.mod(ns + 3 * DAY_NS, 7 * DAY_NS)
    months = ns.astype("datetime64[ns]").astype("datetime64[M]")
    return months.astype("datetime64[ns]").view(np.int64)


def _next_bucket(start_ns: int, unit: str) -> int:
    if unit == "day":
        return start_ns + DAY_NS
    if unit == "week":
        return start_ns + 7 * DAY_NS
    month = np.datetime64(start_ns, "ns").astype("datetime64[M]") + 1
    return int(month.astype("datetime64[ns]").view(np.int64))


def _bucket_starts(lo_ns: int, hi_ns: int, unit: str) -> np.ndarray:
    first = int(_bucket_floor(np.array([lo_ns]), unit)[0])
    last = int(_bucket_floor(np.array([hi_ns]), unit)[0])
    if unit == "day":
        return np.arange(first, last + 1, DAY_NS, dtype=np.int64)
    if unit == "week":
        return np.arange(first, last + 1, 7 * DAY_NS, dtype=np.int64)
    m0 = np.datetime64(first, "ns").astype("datetime64[M]")
    m1 = np.datetime64(last, "ns").astype("datetime64[M]")
    return np.arange(m0, m1 + 1).astype("datetime64[ns]").view(np.int64)


def _auto_bucket(lo_ns: int, hi_ns: int) -> str:
    span_days = (hi_ns - lo_ns) / DAY_NS
    if span_days <= 45:
        return "day"
    if span_days <= 548:  # about 18 months
        return "week"
    return "month"


def _assign(values_ns: np.ndarray, starts: np.ndarray) -> np.ndarray:
    """Index of the bucket holding each value, -1 when before the first one."""
    return np.searchsorted(starts, values_ns, side="right") - 1


def change_pct(current, previous) -> float | None:
    if current is None or previous is None or previous == 0:
        return None
    return round((current - previous) / previous * 100.0, 1)


def _days_out(days: float):
    return int(days) if float(days).is_integer() else float(days)


# ─── Variant strings (shared with _apply_filters) ────────────────────────────


def _ordered_case_blocks(df: pd.DataFrame):
    """Events grouped per case, each case's events in timestamp order.

    Both steps are stable sorts, so events that share a timestamp keep the
    frame's order, which is the file order the loader keeps (A-004).

    Returns ``(case_ids, activities, block_starts)``: ``case_ids[i]`` owns
    ``activities[block_starts[i]:block_starts[i + 1]]``.
    """
    ordered = df.sort_values(TIMESTAMP_COL, kind="stable")
    codes, uniques = pd.factorize(ordered[CASE_COL], sort=True)
    order = np.argsort(codes, kind="stable")
    acts = ordered[ACTIVITY_COL].to_numpy(dtype=object)[order]
    sorted_codes = codes[order]
    block_starts = np.flatnonzero(np.r_[True, sorted_codes[1:] != sorted_codes[:-1]])
    return uniques[sorted_codes[block_starts]], acts, block_starts


def case_variant_strings(df: pd.DataFrame) -> pd.Series:
    """Activity sequence of every case joined with ``' → '``, indexed by case id."""
    if df.empty:
        return pd.Series([], dtype=object, index=pd.Index([], name=CASE_COL), name=ACTIVITY_COL)
    return _join_blocks(*_ordered_case_blocks(df))


def ranked_variants(df: pd.DataFrame) -> tuple[pd.Series, list[tuple[str, int, tuple[str, ...]]]]:
    """Every case's variant string, and the variants in rank order.

    The rank is the one ``GET /mining/variants`` uses (``variant_rank_key``):
    most cases first, ties broken by the activity sequence. ``_apply_filters``
    reads ``ProcessFilter.variants`` indices against this list and the
    ``variants`` widget numbers its items with it, so an index means the same
    path on every surface (A-006).

    Returns ``(case_variants, rows)`` where each row is
    ``(variant string, case count, activity tuple)``.
    """
    if df.empty:
        return case_variant_strings(df), []
    case_ids, acts, starts = _ordered_case_blocks(df)
    variants = _join_blocks(case_ids, acts, starts)
    counts = variants.value_counts()
    # First case of each distinct variant gives its activity list without
    # splitting the joined string (activity names may contain the separator).
    firsts = pd.Series(variants.to_numpy()).drop_duplicates()
    bounds = np.r_[starts, len(acts)]
    rows = [
        (v, int(counts[v]), tuple(str(a) for a in acts[bounds[i]:bounds[i + 1]]))
        for i, v in firsts.items()
    ]
    rows.sort(key=lambda r: variant_rank_key(r[2], r[1]))
    return variants, rows


def _join_blocks(case_ids, acts: np.ndarray, starts: np.ndarray) -> pd.Series:
    is_last = np.r_[starts[1:] - 1, len(acts) - 1]
    last_mask = np.zeros(len(acts), dtype=bool)
    last_mask[is_last] = True
    pieces = np.where(last_mask, acts, acts + VARIANT_SEPARATOR)
    joined = np.add.reduceat(pieces, starts)
    return pd.Series(joined, index=pd.Index(case_ids, name=CASE_COL), name=ACTIVITY_COL)


# ─── Per-log arrays ──────────────────────────────────────────────────────────


class _Log:
    """Integer codes and per-case arrays derived once from an event-log frame.

    Cases are numbered 0..n_cases-1 in order of first appearance. Timestamps
    are UTC nanoseconds.
    """

    def __init__(self, df: pd.DataFrame):
        ts = df[TIMESTAMP_COL]
        if not pd.api.types.is_datetime64_any_dtype(ts):
            ts = pd.to_datetime(ts, utc=True, errors="coerce")
            df = df.assign(**{TIMESTAMP_COL: ts})
        if ts.isna().any():
            keep = ts.notna()
            df, ts = df[keep], ts[keep]
        self.df = df
        self.tz = ts.dt.tz
        naive = ts.dt.tz_convert("UTC").dt.tz_localize(None) if self.tz is not None else ts
        self.ts = naive.to_numpy(dtype="datetime64[ns]").view(np.int64)
        self.case_codes, self.case_ids = pd.factorize(df[CASE_COL])
        self.n_cases = len(self.case_ids)
        self.n_events = len(df)

    # ── codes and per-case arrays ──

    @cached_property
    def _acts(self):
        return pd.factorize(self.df[ACTIVITY_COL])

    @property
    def act_codes(self) -> np.ndarray:
        return self._acts[0]

    @property
    def act_labels(self):
        return self._acts[1]

    @property
    def n_acts(self) -> int:
        return len(self._acts[1])

    @cached_property
    def _bounds(self):
        grouped = pd.Series(self.ts).groupby(self.case_codes)
        return grouped.min().to_numpy(), grouped.max().to_numpy()

    @property
    def case_start(self) -> np.ndarray:
        return self._bounds[0]

    @property
    def case_end(self) -> np.ndarray:
        return self._bounds[1]

    @cached_property
    def case_duration(self) -> np.ndarray:
        return (self.case_end - self.case_start) / 1e9

    @cached_property
    def return_gap_seconds(self) -> np.ndarray:
        """Per case, the seconds spent between visits: gaps on hand-offs
        that start after the case had ended (rule 2 in
        ``app.services.evidence_rules``, a patient released and coming back)."""
        from app.services.evidence_rules import detect_return_visits

        out = np.zeros(self.n_cases, dtype=float)
        if self.n_events < 2:
            return out
        visits = detect_return_visits(self.df)
        if not visits:
            return out
        order = np.lexsort((self.ts, self.case_codes))
        cases = self.case_codes[order]
        acts = self.act_codes[order].astype(np.int64)
        ts = self.ts[order]
        index = {str(label): i for i, label in enumerate(self.act_labels)}
        wanted = [index[a] * self.n_acts + index[b] for a, b in visits.edges if a in index and b in index]
        same = cases[:-1] == cases[1:]
        hop = same & np.isin(acts[:-1] * self.n_acts + acts[1:], wanted)
        if hop.any():
            gaps = (ts[1:] - ts[:-1]) / 1e9
            out += np.bincount(cases[:-1][hop], weights=gaps[hop], minlength=self.n_cases)
        return out

    @property
    def has_return_gaps(self) -> bool:
        return bool(self.n_cases) and bool((self.return_gap_seconds > 0).any())

    @cached_property
    def sla_duration(self) -> np.ndarray:
        """Case duration for SLA checks: time between visits is not time the
        case took, so it is left out."""
        return np.maximum(self.case_duration - self.return_gap_seconds, 0.0)

    @cached_property
    def case_events(self) -> np.ndarray:
        return np.bincount(self.case_codes, minlength=self.n_cases)

    @cached_property
    def repeat_rows(self) -> np.ndarray:
        """True for every event whose activity already occurred earlier in its case."""
        if self.n_events == 0:
            return np.zeros(0, dtype=bool)
        key = self.case_codes.astype(np.int64) * self.n_acts + self.act_codes
        return pd.Series(key).duplicated().to_numpy()

    @cached_property
    def routine_repeats(self):
        """Steps repeated by design (rule 3 in ``app.services.evidence_rules``)."""
        from app.services.evidence_rules import detect_routine_repeats

        return detect_routine_repeats(self.df)

    @cached_property
    def rework_rows(self) -> np.ndarray:
        """``repeat_rows`` without steps repeated by design: a regular lab
        test taken again is monitoring, not rework."""
        rows = self.repeat_rows
        from app.services.evidence_rules import detect_transfers

        # Moves between units (step role "transfer") are not rework either.
        excluded = set(self.routine_repeats.activities) | detect_transfers(self.df)
        if not excluded or not rows.any():
            return rows
        codes = [i for i, label in enumerate(self.act_labels) if str(label) in excluded]
        return rows & ~np.isin(self.act_codes, codes)

    @cached_property
    def case_rework(self) -> np.ndarray:
        return np.bincount(self.case_codes[self.rework_rows], minlength=self.n_cases) > 0

    @cached_property
    def event_cost(self) -> np.ndarray | None:
        if COST_COL not in self.df.columns:
            return None
        values = pd.to_numeric(self.df[COST_COL], errors="coerce")
        if self.n_events and not values.notna().any():
            return None
        if not self.n_events and not pd.api.types.is_numeric_dtype(self.df[COST_COL]):
            return None
        return values.fillna(0.0).to_numpy(dtype=float)

    @property
    def has_cost(self) -> bool:
        return self.event_cost is not None

    @cached_property
    def case_cost(self) -> np.ndarray:
        return np.bincount(self.case_codes, weights=self.event_cost, minlength=self.n_cases)

    # ── time ──

    @property
    def lo(self) -> int:
        return int(self.ts.min())

    @property
    def hi(self) -> int:
        return int(self.ts.max())

    def iso(self, ns: int) -> str:
        stamp = pd.Timestamp(int(ns), tz="UTC")
        if self.tz is not None and str(self.tz) != "UTC":
            stamp = stamp.tz_convert(self.tz)
        return stamp.isoformat()

    def time_range(self) -> dict | None:
        if self.n_events == 0:
            return None
        return {"start": self.iso(self.lo), "end": self.iso(self.hi)}

    def period(self, period_days: float | None) -> dict:
        """Period split. ``groups`` maps each case to 0 (previous), 1 (current) or -1."""
        span_days = (self.hi - self.lo) / DAY_NS
        if period_days is None:
            period_days = min(90, max(1, math.floor(span_days / 4 + 0.5)))
        p_ns = int(round(period_days * DAY_NS))
        end = self.hi
        cur_start = end - p_ns
        prev_start = end - 2 * p_ns
        groups = np.full(self.n_cases, -1, dtype=np.int64)
        ends = self.case_end
        groups[(ends > prev_start) & (ends <= cur_start)] = 0
        groups[(ends > cur_start) & (ends <= end)] = 1
        return {
            "days": _days_out(period_days),
            "groups": groups,
            "current_start": self.iso(cur_start),
            "current_end": self.iso(end),
            "previous_start": self.iso(prev_start),
            "previous_end": self.iso(cur_start),
        }

    def end_buckets(self, unit: str | None = None):
        """(unit, bucket starts, bucket index of each case's end)."""
        unit = unit or _auto_bucket(self.lo, self.hi)
        starts = _bucket_starts(self.lo, self.hi, unit)
        return unit, starts, _assign(self.case_end, starts)

    def series(self, starts: np.ndarray, values: list) -> list[dict]:
        return [{"t": self.iso(t), "value": v} for t, v in zip(starts, values)]

    # ── metrics over groups of cases ──

    def metric_groups(self, metric: str, groups: np.ndarray, n_groups: int, sla_s: float) -> list:
        """``metric`` for each group of cases. ``groups[i]`` is case i's group, -1 to skip.

        Counts and sums are 0 for an empty group, averages and rates None.
        """
        sel = groups >= 0
        g = groups[sel]
        count = np.bincount(g, minlength=n_groups)

        def total(per_case: np.ndarray) -> np.ndarray:
            return np.bincount(g, weights=per_case[sel], minlength=n_groups)

        def ratio(num: np.ndarray) -> list:
            return [float(num[i] / count[i]) if count[i] else None for i in range(n_groups)]

        if metric in ("total_cases", "throughput", "cases_completed"):
            return [int(c) for c in count]
        if metric == "total_events":
            return [int(round(v)) for v in total(self.case_events.astype(float))]
        if metric == "total_activities":
            if self.n_events == 0:
                return [0] * n_groups
            row_groups = groups[self.case_codes]
            rsel = row_groups >= 0
            pairs = np.unique(row_groups[rsel] * self.n_acts + self.act_codes[rsel])
            return [int(c) for c in np.bincount(pairs // self.n_acts, minlength=n_groups)]
        if metric == "avg_case_duration":
            return ratio(total(self.case_duration))
        if metric == "median_case_duration":
            out: list = [None] * n_groups
            medians = pd.Series(self.case_duration[sel]).groupby(g).median()
            for k, v in medians.items():
                out[int(k)] = float(v)
            return out
        if metric == "avg_events_per_case":
            return ratio(total(self.case_events.astype(float)))
        if metric == "rework_rate":
            return ratio(total(self.case_rework.astype(float)))
        if metric == "sla_breach_rate":
            return ratio(total((self.sla_duration > sla_s).astype(float)))
        if metric == "total_cost":
            return [float(v) for v in total(self.case_cost)]
        if metric == "cost_per_case":
            return ratio(total(self.case_cost))
        raise WidgetParamError(f"Unknown metric '{metric}'")

    def metric_all(self, metric: str, sla_s: float):
        return self.metric_groups(metric, np.zeros(self.n_cases, dtype=np.int64), 1, sla_s)[0]


# ─── Kinds ───────────────────────────────────────────────────────────────────


def _kpi(log: _Log, p: dict) -> dict:
    metric = p["metric"]
    label, unit, lower_is_better = KPI_METRICS[metric]
    out = {
        "metric": metric,
        "label": label,
        "value": None,
        "unit": unit,
        "previous_value": None,
        "current_value": None,
        "change_pct": None,
        "lower_is_better": lower_is_better,
        "period": None,
        "sparkline": [],
        "available": True,
        "reason": None,
        "change_note": None,
    }
    if metric in _COST_METRICS and not log.has_cost:
        out["available"] = False
        out["reason"] = _NO_COST_REASON
        return out
    if log.n_cases == 0:
        if metric in ("total_cases", "total_events", "total_activities", "throughput"):
            out["value"] = 0
        elif metric == "total_cost":
            out["value"] = 0.0
        return out

    sla_s = p["sla_days"] * 86400
    period = log.period(p["period_days"])
    groups = period.pop("groups")
    previous, current = log.metric_groups(metric, groups, 2, sla_s)
    previous_cases, current_cases = log.metric_groups("total_cases", groups, 2, sla_s)
    value = current if metric == "throughput" else log.metric_all(metric, sla_s)
    note = trend_note(previous_cases, current_cases, log.hi, period["days"])
    period["previous_cases"] = previous_cases
    period["current_cases"] = current_cases

    _unit, starts, groups = log.end_buckets()
    spark = log.metric_groups(metric, groups, len(starts), sla_s)
    starts, spark = starts[-SPARKLINE_POINTS:], spark[-SPARKLINE_POINTS:]

    out.update(
        value=value,
        previous_value=previous,
        current_value=current,
        # Hidden when the periods don't make a trend (A-016); change_note says why.
        change_pct=None if note else change_pct(current, previous),
        change_note=note,
        period=period,
        sparkline=log.series(starts, spark),
    )
    return out


def _trend(log: _Log, p: dict) -> dict:
    metric = p["metric"]
    label, unit = TREND_METRICS[metric]
    bucket = p["bucket"]
    out = {"metric": metric, "label": label, "unit": unit, "bucket": bucket, "series": []}
    if log.n_cases == 0:
        out["bucket"] = "day" if bucket == "auto" else bucket
        return out

    bucket, starts, end_groups = log.end_buckets(None if bucket == "auto" else bucket)
    n = len(starts)
    sla_s = p["sla_days"] * 86400
    if metric == "cases_started":
        values = [int(c) for c in np.bincount(_assign(log.case_start, starts), minlength=n)]
    elif metric in ("cases_completed", "throughput"):
        values = log.metric_groups("total_cases", end_groups, n, sla_s)
    elif metric == "events":
        values = [int(c) for c in np.bincount(_assign(log.ts, starts), minlength=n)]
    elif metric == "avg_cycle_time":
        values = log.metric_groups("avg_case_duration", end_groups, n, sla_s)
    elif metric == "median_cycle_time":
        values = log.metric_groups("median_case_duration", end_groups, n, sla_s)
    elif metric == "wip":
        # Open at the end of a bucket: first event before the bucket's end and
        # last event at or after it. #(start < E) - #(end < E) counts exactly
        # those cases because a case's end is never before its start.
        ends = np.r_[starts[1:], _next_bucket(int(starts[-1]), bucket)]
        started = np.searchsorted(np.sort(log.case_start), ends, side="left")
        finished = np.searchsorted(np.sort(log.case_end), ends, side="left")
        values = [int(v) for v in started - finished]
    else:  # sla_breach_rate, rework_rate
        values = log.metric_groups(metric, end_groups, n, sla_s)

    out["bucket"] = bucket
    out["series"] = log.series(starts, values)
    return out


def _sorted_counts(labels, counts: np.ndarray) -> list[tuple[str, int]]:
    """(label, count) pairs, highest count first, ties by label."""
    pairs = [(str(labels[i]), int(counts[i])) for i in range(len(counts)) if counts[i] > 0]
    pairs.sort(key=lambda x: (-x[1], x[0]))
    return pairs


def _activity_frequency(log: _Log, p: dict) -> dict:
    out = {"items": [], "other": 0, "by": p["by"]}
    if log.n_events == 0:
        return out
    if p["by"] == "events":
        counts = np.bincount(log.act_codes, minlength=log.n_acts)
    else:
        pairs = np.unique(log.case_codes.astype(np.int64) * log.n_acts + log.act_codes)
        counts = np.bincount(pairs % log.n_acts, minlength=log.n_acts)
    ranked = _sorted_counts(log.act_labels, counts)
    limit = p["limit"]
    out["items"] = [{"label": label, "value": value} for label, value in ranked[:limit]]
    out["other"] = int(sum(value for _, value in ranked[limit:]))
    return out


def _resource_workload(log: _Log, p: dict) -> dict:
    out = {"available": True, "reason": None, "items": []}
    if RESOURCE_COL not in log.df.columns:
        out["available"] = False
        out["reason"] = "This log has no resource column mapped."
        return out
    if log.n_events == 0:
        return out
    resources = log.df[RESOURCE_COL]
    mask = resources.notna().to_numpy()
    if not mask.any():
        out["available"] = False
        out["reason"] = "No event in this log has a resource."
        return out
    codes, labels = pd.factorize(resources[mask])
    n_res = len(labels)
    events = np.bincount(codes, minlength=n_res)
    pairs = np.unique(log.case_codes[mask].astype(np.int64) * n_res + codes)
    cases = np.bincount(pairs % n_res, minlength=n_res)
    with_resource = int(mask.sum())
    ranked = _sorted_counts(labels, events)
    by_label = {str(labels[i]): i for i in range(n_res)}
    out["items"] = [
        {
            "label": label,
            "events": value,
            "cases": int(cases[by_label[label]]),
            "share": value / with_resource,
        }
        for label, value in ranked[: p["limit"]]
    ]
    return out


def _case_duration_histogram(log: _Log, p: dict) -> dict:
    out = {"bins": [], "median": None, "p90": None, "mean": None}
    if log.n_cases == 0:
        return out
    dur = log.case_duration
    lo, hi = float(dur.min()), float(dur.max())
    out["median"] = float(np.median(dur))
    out["p90"] = float(np.percentile(dur, 90))
    out["mean"] = float(dur.mean())
    if hi == lo:
        out["bins"] = [{"start": lo, "end": hi, "count": int(len(dur))}]
        return out
    # Cycle times are usually long-tailed. When the maximum is far above the
    # 99th percentile, the equal-width bins stop at p99 and the last bin also
    # holds everything above it (its end is the real maximum).
    edge_hi = hi
    p99 = float(np.percentile(dur, 99))
    if p99 > lo and hi > 3 * p99:
        edge_hi = p99
    edges = np.linspace(lo, edge_hi, p["bins"] + 1)
    counts, _ = np.histogram(np.minimum(dur, edge_hi), bins=edges)
    bins = [
        {"start": float(edges[i]), "end": float(edges[i + 1]), "count": int(counts[i])}
        for i in range(len(counts))
    ]
    bins[-1]["end"] = hi
    out["bins"] = bins
    return out


def _rework(log: _Log, p: dict) -> dict:
    n = log.n_cases
    rework_cases = int(log.case_rework.sum()) if n else 0
    out = {
        # A ratio from 0 to 1, like the KPI and the Overview; /mining/rework
        # reports a percent (A-020). "unit" says which.
        "rework_rate": rework_cases / n if n else 0.0,
        "unit": "ratio",
        "rework_cases": rework_cases,
        "total_cases": n,
        "items": [],
    }
    if not n:
        return out
    dup = log.rework_rows
    repeats = np.bincount(log.act_codes[dup], minlength=log.n_acts)
    pairs = np.unique(log.case_codes[dup].astype(np.int64) * log.n_acts + log.act_codes[dup])
    cases = np.bincount(pairs % log.n_acts, minlength=log.n_acts)
    rows = [
        (str(log.act_labels[i]), int(cases[i]), int(repeats[i]))
        for i in range(log.n_acts)
        if repeats[i] > 0
    ]
    rows.sort(key=lambda r: (-r[1], -r[2], r[0]))
    out["items"] = [
        {"activity": a, "cases": c, "repeats": r} for a, c, r in rows[: p["limit"]]
    ]
    return out


def _bottlenecks(log: _Log, p: dict) -> dict:
    if log.n_events == 0:
        return {"items": []}
    from app.services.mining_engine import mining_engine

    result = mining_engine.run_bottleneck_analysis(log.df)
    rows = result.get("bottlenecks") or []
    items = []
    for b in rows[: p["limit"]]:
        median = b.get("median_duration")
        items.append({
            "activity": str(b.get("activity")),
            "avg_duration": float(b.get("avg_duration") or 0.0),
            "median_duration": float(median) if median is not None else None,
            "frequency": int(b.get("frequency") or 0),
            "severity": str(b.get("severity") or "low"),
            "is_bottleneck": bool(b.get("is_bottleneck")),
            "too_few_events": bool(b.get("too_few_events")),
        })
    # The same count the Bottlenecks page shows ("N bottlenecks"), so the
    # widget can say how many of its rows are flagged.
    return {
        "items": items,
        "flagged": sum(1 for b in rows if b.get("is_bottleneck")),
        "total_activities": len(rows),
        "min_events_to_rate": result.get("min_events_to_rate"),
    }


def _variants(log: _Log, p: dict) -> dict:
    out = {"total_cases": log.n_cases, "total_variants": 0, "items": []}
    if log.n_cases == 0:
        return out
    _case_variants, rows = ranked_variants(log.df)
    out["total_variants"] = len(rows)
    out["items"] = [
        {
            "index": index,
            "activities": list(activities),
            "count": count,
            "share": count / log.n_cases,
        }
        for index, (_variant, count, activities) in enumerate(rows[: p["limit"]])
    ]
    return out


def _cases(log: _Log, p: dict) -> dict:
    out = {"total": log.n_cases, "items": []}
    if log.n_cases == 0:
        return out
    frame = pd.DataFrame({
        "duration": log.case_duration,
        "events": log.case_events,
        "end": log.case_end,
        "case": np.asarray(log.case_ids, dtype=object).astype(str),
    })
    sort = p["sort"]
    if sort == "recent":
        frame = frame.sort_values(["end", "case"], ascending=[False, True], kind="stable")
    elif sort == "events_desc":
        frame = frame.sort_values(
            ["events", "duration", "case"], ascending=[False, False, True], kind="stable"
        )
    else:
        frame = frame.sort_values(["duration", "case"], ascending=[False, True], kind="stable")
    top = frame.index[: p["limit"]].to_numpy()

    # Last activity: the latest event of each listed case, ties go to the
    # later row. Only the rows of the listed cases are scanned.
    rows = np.flatnonzero(np.isin(log.case_codes, top))
    sub_codes = log.case_codes[rows]
    sub_ts = log.ts[rows]
    acts = log.df[ACTIVITY_COL].to_numpy(dtype=object)
    items = []
    for code in top:
        own = rows[sub_codes == code]
        own_ts = sub_ts[sub_codes == code]
        last_row = own[np.flatnonzero(own_ts == own_ts.max())[-1]]
        items.append({
            "case_id": str(log.case_ids[code]),
            "start": log.iso(log.case_start[code]),
            "end": log.iso(log.case_end[code]),
            "duration": float(log.case_duration[code]),
            "events": int(log.case_events[code]),
            "last_activity": str(acts[last_row]),
        })
    out["items"] = items
    return out


def _conformance(log: _Log, p: dict, reference_model: dict | None) -> dict:
    # The same model description the conformance page, the PDF and MCP give
    # (app.services.reference_models.describe_model).
    from app.services.reference_models import describe_model

    described = describe_model(reference_model)
    model = described["model"]
    if reference_model is None:
        model = (
            "Inductive Miner model discovered from the same filtered cases, with no noise"
            " threshold, so fitness is 1.0 or close to it by construction. No reference"
            " model is stored with this log."
        )
    about = {
        "model": model,
        "model_source": described["model_source"],
        "model_name": described["model_name"],
    }
    if log.n_cases == 0:
        return {
            "fitness": None,
            "precision": None,
            "precision_reason": "No cases match the current filters.",
            "method": "none",
            **about,
        }
    from app.services.mining_engine import mining_engine

    # "auto", the default of GET /mining/conformance/{id}, so the widget and
    # the conformance page agree: alignment with a few-second budget on small
    # logs, token replay otherwise. Never an unbounded alignment, since widget
    # data is computed inside a request.
    result = mining_engine.run_conformance(
        log.df, reference_model=reference_model, method="auto"
    )
    method = str(result.get("method") or "token_replay")
    fitness = result.get("fitness")
    precision = result.get("precision")
    reason = None
    if precision is None:
        if method == "alignment":
            reason = (
                "Precision is only computed with token replay. This log is small"
                " enough to align, so the check used alignment."
            )
        else:
            reason = (
                "Token-replay precision could not be computed for this log: it is too"
                " large for the Python fallback without the Rust accelerator, or the"
                " precision step failed."
            )
    return {
        "fitness": float(fitness) if fitness is not None else None,
        "precision": float(precision) if precision is not None else None,
        "precision_reason": reason,
        "method": method,
        **about,
    }


def _process_map(log: _Log, p: dict) -> dict:
    out = {"nodes": [], "edges": [], "truncated": False}
    if log.n_events == 0:
        return out
    n_acts = log.n_acts
    order = np.lexsort((log.ts, log.case_codes))
    c = log.case_codes[order]
    a = log.act_codes[order]
    t = log.ts[order]
    same = c[1:] == c[:-1]
    first = np.r_[True, ~same]
    last = np.r_[~same, True]

    node_counts = np.bincount(a, minlength=n_acts)
    is_start = np.bincount(a[first], minlength=n_acts) > 0
    is_end = np.bincount(a[last], minlength=n_acts) > 0

    ranked = sorted(range(n_acts), key=lambda i: (-int(node_counts[i]), str(log.act_labels[i])))
    kept = ranked[: p["max_nodes"]]
    kept_mask = np.zeros(n_acts, dtype=bool)
    kept_mask[kept] = True

    src = a[:-1][same]
    tgt = a[1:][same]
    gaps = (t[1:] - t[:-1])[same] / 1e9
    inside = kept_mask[src] & kept_mask[tgt]
    keys, inverse, counts = np.unique(
        src[inside].astype(np.int64) * n_acts + tgt[inside],
        return_inverse=True,
        return_counts=True,
    )
    gap_sums = np.bincount(inverse, weights=gaps[inside], minlength=len(keys))
    edge_order = sorted(
        range(len(keys)),
        key=lambda i: (-int(counts[i]), str(log.act_labels[keys[i] // n_acts]),
                       str(log.act_labels[keys[i] % n_acts])),
    )
    label = log.act_labels
    out["nodes"] = [
        {
            "id": str(label[i]),
            "label": str(label[i]),
            "count": int(node_counts[i]),
            "is_start": bool(is_start[i]),
            "is_end": bool(is_end[i]),
        }
        for i in kept
    ]
    out["edges"] = [
        {
            "source": str(label[keys[i] // n_acts]),
            "target": str(label[keys[i] % n_acts]),
            "count": int(counts[i]),
            "avg_duration": float(gap_sums[i] / counts[i]) if counts[i] else None,
        }
        for i in edge_order[: p["max_edges"]]
    ]
    out["truncated"] = n_acts > len(kept) or len(keys) > p["max_edges"]
    return out


# ─── Public API ──────────────────────────────────────────────────────────────


def compute_widget_data(
    df: pd.DataFrame,
    kind: str,
    params: dict | None,
    *,
    reference_model: dict | None = None,
) -> dict:
    """Return the ``data`` payload of one widget kind for an already filtered frame.

    ``reference_model`` only matters for ``conformance``: pass the model
    attached to the log, if any, so the result matches the conformance page.
    Raises ``WidgetParamError`` for an unknown kind or bad params.
    """
    return _compute(_Log(df), kind, normalize_params(kind, params), reference_model)


def compute_widget(
    df: pd.DataFrame,
    kind: str,
    params: dict | None,
    *,
    reference_model: dict | None = None,
) -> dict:
    """``compute_widget_data`` plus the case count and time range of ``df``.

    Returns ``{"data", "filtered_cases", "time_range"}`` for the response
    envelope, building the per-case arrays once.
    """
    p = normalize_params(kind, params)
    log = _Log(df)
    return {
        "data": _compute(log, kind, p, reference_model),
        "filtered_cases": log.n_cases,
        "time_range": log.time_range(),
    }


def _compute(log: _Log, kind: str, p: dict, reference_model: dict | None) -> dict:
    if kind == "kpi":
        return _kpi(log, p)
    if kind == "trend":
        return _trend(log, p)
    if kind == "activity_frequency":
        return _activity_frequency(log, p)
    if kind == "resource_workload":
        return _resource_workload(log, p)
    if kind == "case_duration_histogram":
        return _case_duration_histogram(log, p)
    if kind == "rework":
        return _rework(log, p)
    if kind == "bottlenecks":
        return _bottlenecks(log, p)
    if kind == "variants":
        return _variants(log, p)
    if kind == "cases":
        return _cases(log, p)
    if kind == "conformance":
        return _conformance(log, p, reference_model)
    return _process_map(log, p)


def compute_log_summary(
    df: pd.DataFrame, *, sla_days: float | None = None, sla_source: str | None = None, sla_set_by: str | None = None,
) -> dict:
    """Per-log health numbers for ``GET /overview/metrics``.

    ``sla_days`` None uses this log's own target (``derive_sla_seconds``);
    otherwise ``sla_source`` says where the given target came from
    ("custom" for a per-log target, "override" for the Overview switch).
    The result carries ``sla_days``, ``sla_source``, ``sla_label``,
    ``health_band`` and ``health_note``.

    Throughput is the number of cases that ended in the current and previous
    period (period rule above, on this log's own timeline), and the current
    and previous median cycle times are taken over those same cases. The
    changes between the periods are None, with ``trend_note`` saying why,
    when they are not a trend (``trend_note()``); the health score then
    counts the trend as neutral. The sparkline counts completed cases per
    auto bucket over the whole log.
    """
    log = _Log(df)
    n = log.n_cases
    out = {
        "cases": n,
        "events": log.n_events,
        "median_cycle_time_s": None,
        "avg_cycle_time_s": None,
        "median_cycle_time_current_s": None,
        "median_cycle_time_previous_s": None,
        "cycle_time_change_pct": None,
        "throughput_current": 0,
        "throughput_previous": 0,
        "throughput_change_pct": None,
        "trend_note": None,
        "period_days": None,
        "sla_breach_rate": None,
        "rework_rate": None,
        "total_cost": None,
        "cost_per_case": None,
        "health_score": None,
        "health_band": None,
        "health_note": None,
        "health_parts": [],
        "sla_days": None,
        "sla_source": None,
        "sla_label": None,
        "sla_set_by": None,
        "sparkline": [],
    }
    if n == 0:
        return out

    if sla_days is None:
        # Time between visits (a patient at home before coming back) is not
        # time the case took, so the target is set without it.
        sla_s = derive_sla_seconds(log.sla_duration) or 86400.0
        source = "derived"
    else:
        sla_s = float(sla_days) * 86400
        source = sla_source if sla_source in SLA_SOURCES else "custom"
    period = log.period(None)
    previous, current = log.metric_groups("total_cases", period["groups"], 2, sla_s)
    note = trend_note(previous, current, log.hi, period["days"])
    change = None if note else change_pct(current, previous)
    median_previous, median_current = log.metric_groups(
        "median_case_duration", period["groups"], 2, sla_s
    )
    sla_rate = log.metric_all("sla_breach_rate", sla_s)
    rework_rate = log.metric_all("rework_rate", sla_s)
    trend_score = None if change is None else min(1.0, max(0.0, 0.5 + change / 200.0))
    parts = health_parts(sla_rate, rework_rate, trend_score, note or "there is no earlier period to compare with")
    health = health_from_parts(parts)

    _unit, starts, groups = log.end_buckets()
    out.update(
        median_cycle_time_s=float(np.median(log.case_duration)),
        avg_cycle_time_s=float(log.case_duration.mean()),
        median_cycle_time_current_s=median_current,
        median_cycle_time_previous_s=median_previous,
        cycle_time_change_pct=None if note else change_pct(median_current, median_previous),
        trend_note=note,
        throughput_current=current,
        throughput_previous=previous,
        throughput_change_pct=change,
        period_days=period["days"],
        sla_breach_rate=sla_rate,
        rework_rate=rework_rate,
        health_score=round(health, 1),
        health_parts=parts,
        sla_days=round(sla_s / 86400, 4),
        sla_source=source,
        sla_label=sla_label(sla_s, source, log.has_return_gaps, set_by=sla_set_by if source == "custom" else None),
        sla_set_by=sla_set_by if source == "custom" else None,
        sparkline=log.series(starts, log.metric_groups("total_cases", groups, len(starts), sla_s)),
    )
    out["health_band"], out["health_note"] = health_band(out["health_score"], n, sla_rate, rework_rate)
    if log.has_cost:
        total_cost = float(log.case_cost.sum())
        out["total_cost"] = total_cost
        out["cost_per_case"] = total_cost / n
    return out


# ─── Stored widgets ──────────────────────────────────────────────────────────

# widget type -> data kind (contract section 2)
WIDGET_TYPE_KINDS: dict[str, str] = {
    "kpi": "kpi",
    "trend": "trend",
    "line_chart": "trend",
    "area_chart": "trend",
    "bar_chart": "activity_frequency",
    "pie_chart": "activity_frequency",
    "resource_workload": "resource_workload",
    "duration_histogram": "case_duration_histogram",
    "rework": "rework",
    "bottleneck_table": "bottlenecks",
    "variant_list": "variants",
    "case_list": "cases",
    "conformance_gauge": "conformance",
    "process_map": "process_map",
}

# Old widgets have no config.kind or config.params; these are their defaults.
_LEGACY_PARAMS: dict[str, dict] = {
    "line_chart": {"metric": "events"},
    "area_chart": {"metric": "wip"},
}


def widget_to_request(widget: dict) -> tuple[str, dict] | None:
    """Map a stored dashboard widget to ``(kind, params)``.

    Returns None for widgets without data (``alerts_feed``, ``text_note``,
    unknown types). Widgets saved before ``config.kind`` existed get the
    legacy defaults: line charts plot events, area charts plot work in
    progress, KPIs read ``config.metric`` (default ``total_cases``).
    """
    if not isinstance(widget, dict):
        return None
    wtype = widget.get("type")
    config = widget.get("config") if isinstance(widget.get("config"), dict) else {}
    stored_kind = config.get("kind")
    kind = stored_kind if stored_kind in KINDS else WIDGET_TYPE_KINDS.get(wtype)
    if kind is None:
        return None
    params = dict(config["params"]) if isinstance(config.get("params"), dict) else {}
    if stored_kind not in KINDS:
        params = {**_LEGACY_PARAMS.get(wtype, {}), **params}
    if kind == "kpi" and "metric" not in params:
        params["metric"] = config.get("metric") or "total_cases"
    if kind == "trend" and "metric" not in params:
        params["metric"] = "cases_completed"
    return kind, params
