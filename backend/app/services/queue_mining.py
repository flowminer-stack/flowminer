"""
Queue mining service: M/M/c queueing model per activity with wait-time decomposition.

Implements the approach from:
  Senderovich et al., "Queue Mining for Delay Prediction in Multi-Class Service Processes"
  Information Systems, 2015.

Timing. The gap between an event and the previous event of its case is the
time a case spent getting to that activity. Splitting it into waiting and
working needs a start timestamp:

  - With a start column (``start_timestamp`` or ``time:start``), an event's
    processing time is complete - start and its wait is start minus the
    previous event's completion.
  - Without one, the gap is wait and work together and can't be split. The
    whole gap is reported as ``actual_avg_wait_time_s``, ``processing_s`` is
    0 and ``processing_measured`` is False. The old code used the gap to the
    *next* event as processing time, which counted every gap twice (as one
    activity's processing and the next one's wait) and gave a made-up 60 s
    to end activities (A-203).

For each activity we fit an M/M/c queue:
  - lambda (arrival rate): occurrences / hour over the full log timespan
  - mu (service rate): 1 / mean processing time (start timestamps only)
  - c (servers): distinct org:resource values observed for this activity (default 1)
  - rho = lambda / (c * mu), clamped to 0.999

Without start timestamps the mean gap before the activity is an upper bound
on its service time (the work can't start before the previous step is done),
so lambda * gap / c is an upper bound on rho. A bound under 0.7 proves the
queue is healthy; a higher bound proves nothing, and health is "unknown".

Erlang-C formula (Pollaczek-Khinchine for M/M/c):
  P0 = [sum_{n=0}^{c-1} (c*rho)^n/n!  +  (c*rho)^c / (c! * (1-rho))]^-1
  Pq = (c*rho)^c * P0 / (c! * (1-rho))    # probability a job waits (Erlang C)
  Wq = Pq / (c*mu - lambda)               # expected waiting time

Wait decomposition (heuristic, start timestamps only):
  resource_contention_s = clamp(Wq_seconds, 0, actual_avg_wait)
  inter_batch_wait_s    = estimated from timestamp clustering (5-min window)
  external_dependency_s = max(0, actual_avg_wait - resource_contention - inter_batch)
  processing_s          = mean activity duration (complete - start)
"""

import logging
import math

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

CASE_COL = "case:concept:name"
ACTIVITY_COL = "concept:name"
TIMESTAMP_COL = "time:timestamp"
RESOURCE_COL = "org:resource"

# Columns that hold an event's start time, as discovery.discover_split_miner reads them.
START_COLS = ("start_timestamp", "time:start")

_BATCH_WINDOW_S = 300  # 5-minute clustering window for batch detection

# A utilization upper bound below this proves the queue is not strained.
_HEALTHY_RHO = 0.7


def _erlang_c(c: int, rho: float) -> float | None:
    """
    Compute Erlang-C probability (Pq) = P(job waits in M/M/c queue).

    Returns None if the system is unstable (rho >= 1) or computation fails.

    Formula (Pollaczek-Khinchine):
        sum_term = sum_{n=0}^{c-1} (c*rho)^n / n!
        last_term = (c*rho)^c / (c! * (1 - rho))
        P0 = 1 / (sum_term + last_term)
        Pq = (c*rho)^c * P0 / (c! * (1 - rho))
    """
    if rho >= 1.0:
        return None
    try:
        c_rho = c * rho
        c_fact = math.factorial(c)

        sum_term = sum(
            (c_rho ** n) / math.factorial(n)
            for n in range(c)
        )
        last_term = (c_rho ** c) / (c_fact * (1.0 - rho))

        p0 = 1.0 / (sum_term + last_term)
        pq = (c_rho ** c) * p0 / (c_fact * (1.0 - rho))
        return float(pq)
    except (OverflowError, ZeroDivisionError, ValueError):
        return None


def _expected_wait_s(
    lam: float, mu: float, c: int, rho: float
) -> float | None:
    """
    Compute E[Wq] in seconds for an M/M/c queue.

    Wq = Pq / (c * mu - lambda)   [in hours]
    Returns None if unstable or computation fails.
    """
    pq = _erlang_c(c, rho)
    if pq is None:
        return None
    denom = c * mu - lam  # in events/hour
    if denom <= 0:
        return None
    wq_hours = pq / denom
    return wq_hours * 3600.0  # convert to seconds


def _estimate_batch_wait_s(timestamps: pd.Series) -> float:
    """
    Estimate inter-batch waiting time using timestamp clustering.

    Jobs that arrive within _BATCH_WINDOW_S seconds of each other
    are considered the same batch. The mean gap between batch starts
    is returned as a proxy for inter-batch wait.

    Returns 0.0 if there are fewer than 2 events.
    """
    if len(timestamps) < 2:
        return 0.0
    sorted_ts = timestamps.sort_values().reset_index(drop=True)
    gaps = sorted_ts.diff().dt.total_seconds().dropna()
    # Find batch boundaries: gaps > window
    batch_gaps = gaps[gaps > _BATCH_WINDOW_S]
    if len(batch_gaps) == 0:
        return 0.0
    # Mean inter-batch gap → spread evenly as wait for jobs within each batch
    mean_batch_gap = float(batch_gaps.mean())
    # Fraction of cases that are in a batch (not the first arrival)
    batch_arrivals = (gaps <= _BATCH_WINDOW_S).sum()
    total = len(gaps)
    fraction_batched = batch_arrivals / max(total, 1)
    return mean_batch_gap * fraction_batched


class QueueMiningService:
    """
    Per-activity M/M/c queueing analysis with wait-time decomposition.

    Reference: Senderovich et al., Information Systems 2015.
    """

    def analyze(self, df: pd.DataFrame) -> dict:
        """
        Run M/M/c queue mining on a normalized event-log DataFrame.

        Returns a dict with:
          per_activity: list of per-activity queue stats
          summary: system-level summary, including ``timing_basis``
            ("start_and_complete" or "complete_only") and a ``note``
        """
        if df.empty:
            return {"per_activity": [], "summary": self._empty_summary()}

        # Ensure timestamps are datetime; only copy if we need to mutate the column
        if not pd.api.types.is_datetime64_any_dtype(df[TIMESTAMP_COL]):
            df = df.copy()
            df[TIMESTAMP_COL] = pd.to_datetime(df[TIMESTAMP_COL], utc=True, errors="coerce")

        df = df.dropna(subset=[TIMESTAMP_COL])
        if df.empty:
            return {"per_activity": [], "summary": self._empty_summary()}

        log_start = df[TIMESTAMP_COL].min()
        log_end = df[TIMESTAMP_COL].max()
        log_span_h = max((log_end - log_start).total_seconds() / 3600.0, 1e-6)

        events = self._event_timing(df)
        has_start = bool(events["_proc_s"].notna().any())
        has_resource = RESOURCE_COL in df.columns

        per_activity = []
        for activity, group in events.groupby(ACTIVITY_COL, sort=True):
            try:
                per_activity.append(
                    self._analyze_activity(
                        activity=str(activity),
                        group=group,
                        log_span_h=log_span_h,
                        has_resource=has_resource,
                        has_start=has_start,
                    )
                )
            except Exception as exc:
                logger.warning("Queue mining skipped activity %r: %s", activity, exc)

        if has_start:
            per_activity.sort(key=lambda x: x["utilization"] or 0.0, reverse=True)
        else:
            # Without start times the utilization is only a bound; rank by the
            # time cases spend getting to the activity instead.
            per_activity.sort(key=lambda x: x["actual_avg_wait_time_s"], reverse=True)

        summary = self._build_summary(per_activity, log_span_h, df, has_start)
        return {"per_activity": per_activity, "summary": summary}

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _start_column(df: pd.DataFrame) -> str | None:
        return next((c for c in START_COLS if c in df.columns), None)

    def _event_timing(self, df: pd.DataFrame) -> pd.DataFrame:
        """Per event: ``_gap_s`` from the previous event's completion in the
        case to this event's completion, and, with a start column,
        ``_proc_s`` (complete - start) and ``_wait_s`` (start - previous
        completion). Columns are NaN where they can't be measured."""
        cols = [CASE_COL, ACTIVITY_COL, TIMESTAMP_COL]
        if RESOURCE_COL in df.columns:
            cols.append(RESOURCE_COL)
        start_col = self._start_column(df)
        events = df[cols].copy()
        if start_col is not None:
            events["_start"] = pd.to_datetime(df[start_col], utc=True, errors="coerce")
            ts = events[TIMESTAMP_COL]
            if ts.dt.tz is None:
                events[TIMESTAMP_COL] = ts.dt.tz_localize("UTC")
        events = events.sort_values([CASE_COL, TIMESTAMP_COL], kind="stable")
        prev_ts = events.groupby(CASE_COL, sort=False)[TIMESTAMP_COL].shift(1)
        events["_gap_s"] = (events[TIMESTAMP_COL] - prev_ts).dt.total_seconds()
        if start_col is not None:
            start = events["_start"]
            valid = start.notna() & (start <= events[TIMESTAMP_COL])
            events["_proc_s"] = (events[TIMESTAMP_COL] - start).dt.total_seconds().where(valid)
            # Parallel branches can start before the previous event completes;
            # that is no wait at all.
            events["_wait_s"] = (start - prev_ts).dt.total_seconds().clip(lower=0).where(valid & prev_ts.notna())
        else:
            events["_proc_s"] = np.nan
            events["_wait_s"] = np.nan
        return events

    def _analyze_activity(
        self,
        activity: str,
        group: pd.DataFrame,
        log_span_h: float,
        has_resource: bool,
        has_start: bool,
    ) -> dict:
        n = len(group)

        # --- Arrival rate (lambda) ---
        lam = n / log_span_h  # arrivals per hour

        # --- Server count (c) ---
        if has_resource and RESOURCE_COL in group.columns:
            c = max(1, int(group[RESOURCE_COL].dropna().nunique()))
        else:
            c = 1

        gaps = group["_gap_s"].dropna()
        mean_gap_s = float(gaps.mean()) if len(gaps) else 0.0

        if has_start:
            proc = group["_proc_s"].dropna()
            waits = group["_wait_s"].dropna()
            mean_proc_s = float(proc.mean()) if len(proc) else None
            actual_avg_wait_s = float(waits.mean()) if len(waits) else 0.0
            if mean_proc_s is None:
                mu = None
                rho_raw = None
            elif mean_proc_s <= 0:
                mu = None  # instantaneous work: no queue can form
                rho_raw = 0.0
            else:
                mu = 3600.0 / mean_proc_s  # service completions per hour
                rho_raw = lam / max(c * mu, 1e-12)
            upper_bound = False
        else:
            mean_proc_s = None
            actual_avg_wait_s = mean_gap_s
            mu = None
            # The work can't take longer than the whole gap before it.
            rho_raw = lam * (mean_gap_s / 3600.0) / c if len(gaps) else None
            upper_bound = True

        rho = min(rho_raw, 0.999) if rho_raw is not None else None

        # --- Erlang-C expected wait (needs a measured service rate) ---
        expected_wait_s = None
        if mu is not None and rho is not None:
            expected_wait_s = _expected_wait_s(lam, mu, c, rho)
        elif has_start and rho_raw == 0.0:
            expected_wait_s = 0.0

        decomp = self._decompose_wait(
            group=group,
            actual_avg_wait_s=actual_avg_wait_s,
            expected_wait_s=expected_wait_s,
            mean_proc_s=mean_proc_s,
        )

        if rho_raw is None:
            health, stable = "unknown", None
        elif upper_bound:
            # A bound only proves the good case.
            health = "healthy" if rho_raw < _HEALTHY_RHO else "unknown"
            stable = True if rho_raw < 1.0 else None
        else:
            health, stable = self._queue_health(rho_raw), rho_raw < 1.0

        return {
            "activity": activity,
            "arrival_rate_per_hour": round(lam, 4),
            "service_rate_per_hour": round(mu, 4) if mu is not None else None,
            "estimated_servers": c,
            "utilization": round(rho, 4) if rho is not None else None,
            "utilization_is_upper_bound": upper_bound,
            "expected_wait_time_s": round(expected_wait_s, 2) if expected_wait_s is not None else None,
            "actual_avg_wait_time_s": round(actual_avg_wait_s, 2),
            "wait_decomposition": decomp,
            "queue_health": health,
            "stability": stable,
        }

    def _decompose_wait(
        self,
        group: pd.DataFrame,
        actual_avg_wait_s: float,
        expected_wait_s: float | None,
        mean_proc_s: float | None,
    ) -> dict:
        """Decompose actual_avg_wait into three components.

        Without a measured processing time the wait includes the work and
        nothing can be split: every component is 0 and ``processing_measured``
        is False.
        """
        if mean_proc_s is None:
            return {
                "resource_contention_s": 0.0,
                "inter_batch_wait_s": 0.0,
                "external_dependency_s": 0.0,
                "processing_s": 0.0,
                "processing_measured": False,
            }

        # Resource contention: clamp M/M/c expected wait to observed wait
        if expected_wait_s is not None:
            resource_contention_s = float(np.clip(expected_wait_s, 0.0, actual_avg_wait_s))
        else:
            resource_contention_s = 0.0

        # Inter-batch wait: heuristic clustering
        raw_batch = _estimate_batch_wait_s(group[TIMESTAMP_COL]) if TIMESTAMP_COL in group.columns else 0.0
        remaining = max(0.0, actual_avg_wait_s - resource_contention_s)
        inter_batch_wait_s = float(np.clip(raw_batch, 0.0, remaining))

        # External dependency: residual
        external_dependency_s = float(
            max(0.0, actual_avg_wait_s - resource_contention_s - inter_batch_wait_s)
        )

        return {
            "resource_contention_s": round(resource_contention_s, 2),
            "inter_batch_wait_s": round(inter_batch_wait_s, 2),
            "external_dependency_s": round(external_dependency_s, 2),
            "processing_s": round(mean_proc_s, 2),
            "processing_measured": True,
        }

    @staticmethod
    def _queue_health(rho: float) -> str:
        if rho < 0.7:
            return "healthy"
        if rho < 0.9:
            return "strained"
        return "saturated"

    @staticmethod
    def _empty_summary() -> dict:
        return {
            "max_utilization_activity": None,
            "system_throughput_cases_per_hour": 0.0,
            "timing_basis": "complete_only",
            "note": None,
        }

    def _build_summary(
        self, per_activity: list, log_span_h: float, df: pd.DataFrame, has_start: bool
    ) -> dict:
        rated = [a for a in per_activity if a["utilization"] is not None and not a["utilization_is_upper_bound"]]
        max_act = max(rated, key=lambda a: a["utilization"])["activity"] if rated else None
        total_cases = df[CASE_COL].nunique() if CASE_COL in df.columns else 0
        throughput = total_cases / max(log_span_h, 1e-6)
        note = None
        if not has_start:
            note = (
                "The log has one timestamp per event, so the time before each activity is the wait and the "
                "work together and can't be split. Utilization is an upper bound: below 70% the queue is "
                "healthy, above it FlowMiner can't tell. Map a start timestamp column (start_timestamp or "
                "time:start) to measure processing time."
            )
        return {
            "max_utilization_activity": max_act,
            "system_throughput_cases_per_hour": round(throughput, 4),
            "timing_basis": "start_and_complete" if has_start else "complete_only",
            "note": note,
        }
