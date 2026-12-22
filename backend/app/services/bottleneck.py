"""
Bottleneck analysis service.

With one timestamp per event, the gap between two consecutive events of a
case is the time it took for the second activity to happen once the first
was done: the case waited for it and then someone did it. That gap belongs
to the second activity. So an activity's time here is "time from the
previous event in the same case to this activity", and the activity that
starts a case has none. Per-transition waiting times keep both ends.

The scorecard (docs/audits/2026-12-15/analytics-scorecard.md, A-202) showed
the old rule, which charged the gap to the activity *before* it, naming the
wrong bottleneck: B was "critical" while the 5-day wait sat in front of C.
"""

import logging

import numpy as np
import pandas as pd

from app.services.pm import encoding as _enc

from app.services.evidence_rules import (
    RETURN_VISIT_LABEL,
    RETURN_VISIT_NOTE,
    SEVERITY_RULE,
    ROUTINE_WAIT_LABEL,
    ROUTINE_WAIT_NOTE,
    TRANSFER_LABEL,
    TRANSFER_NOTE,
    ENDING_NOTE,
    calibrate_bottleneck_severity,
    step_role_sets,
)

logger = logging.getLogger(__name__)

CASE_COL = "case:concept:name"
ACTIVITY_COL = "concept:name"
TIMESTAMP_COL = "time:timestamp"

# An activity needs at least this many measured gaps (or 0.5% of all gaps,
# whichever is larger) before it can be rated. A single 112-day gap should
# not outrank an activity seen 278 times.
_MIN_EVENTS_TO_RATE = 5
_MIN_SHARE_TO_RATE = 0.005


def _gap_codes(df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[str], np.ndarray]:
    """Every consecutive pair of events in a case, as activity codes.

    Returns ``(source_codes, target_codes, seconds, labels, cases)``: one
    entry per pair, ``labels[code]`` is the activity name and ``cases``
    tells the pairs of one case from those of another (the case id, or its
    integer code). Events are ordered by case,
    then timestamp, then file order (ties keep the order of the file).
    Uses the shared Rust transition arrays when they are available.
    """
    from app.services.transition_cache import get_transitions

    t = get_transitions(df)
    if t is not None:
        labels = [str(a) for a in t.act_labels]
        cc = _enc.column_codes(df, CASE_COL)
        ac = _enc.column_codes(df, ACTIVITY_COL) if cc is not None else None
        keep = ~np.asarray(t.is_last)
        secs = np.asarray(t.duration_secs)[keep]
        if ac is not None:
            # ``cases`` is only ever counted, so the case codes do as ids.
            cur, cases = ac.sorted_codes, cc.codes[keep]
        else:
            cur = np.asarray(pd.Categorical(df[ACTIVITY_COL], categories=t.act_labels).codes)
            cases = df[CASE_COL].to_numpy()[keep]
        return cur[keep], np.asarray(t.next_act_code)[keep], secs, labels, cases

    acts = df[ACTIVITY_COL].astype("category")
    labels = [str(a) for a in acts.cat.categories]
    frame = pd.DataFrame({
        "case": df[CASE_COL].to_numpy(),
        "act": acts.cat.codes.to_numpy(),
        "ts": df[TIMESTAMP_COL].to_numpy(),
    })
    # Multi-column sort_values is a stable lexsort, so ties keep file order.
    frame = frame.sort_values(["case", "ts"], kind="stable")
    case = frame["case"].to_numpy()
    act = frame["act"].to_numpy()
    ts = frame["ts"]
    same_case = case[1:] == case[:-1]
    secs = (ts.shift(-1) - ts).dt.total_seconds().to_numpy()[:-1]
    return act[:-1][same_case], act[1:][same_case], secs[same_case], labels, case[1:][same_case]


def _distinct_cases(group: np.ndarray, cases: np.ndarray, n_groups: int) -> tuple[np.ndarray, np.ndarray] | None:
    """Distinct cases per group, as ``(groups present in ascending order,
    count for each)``: ``pd.Series(cases).groupby(group).nunique()`` for
    cases given as non-negative integers, from one sort of (group, case)
    numbers. None when the cases are not such integers or the numbers
    would not fit; the caller then lets pandas count."""
    if not np.issubdtype(cases.dtype, np.integer) or not len(cases) or int(cases.min()) < 0:
        return None
    n_cases = int(cases.max()) + 1
    if n_groups * n_cases >= 2**62:
        return None
    pairs = np.unique(group.astype(np.int64) * n_cases + cases)
    return np.unique(pairs // n_cases, return_counts=True)


def gaps_before(df: pd.DataFrame, activity: str) -> pd.Series:
    """Seconds from the previous event in the case to each occurrence of
    ``activity`` that has one, indexed by case id.

    This is the per-occurrence time behind ``avg_duration`` in
    ``analyze_bottlenecks``; the what-if slider uses it so it speeds up the
    same time the Bottlenecks page shows. Occurrences that start a case
    have no previous event and are left out.
    """
    from app.services.transition_cache import get_transitions

    t = get_transitions(df)
    if t is not None:
        labels = list(t.act_labels)
        if activity not in labels:
            return pd.Series(dtype=float)
        code = labels.index(activity)
        mask = (np.asarray(t.next_act_code) == code) & ~np.asarray(t.is_last)
        return pd.Series(np.asarray(t.duration_secs)[mask], index=df[CASE_COL].to_numpy()[mask], dtype=float)

    frame = df[[CASE_COL, ACTIVITY_COL, TIMESTAMP_COL]].sort_values([CASE_COL, TIMESTAMP_COL], kind="stable")
    prev = frame.groupby(CASE_COL, sort=False)[TIMESTAMP_COL].shift(1)
    secs = (frame[TIMESTAMP_COL] - prev).dt.total_seconds()
    mask = (frame[ACTIVITY_COL] == activity) & secs.notna()
    return pd.Series(secs[mask].to_numpy(), index=frame.loc[mask, CASE_COL].to_numpy(), dtype=float)


def _activity_reason(activity: str, reasons: dict[tuple[str, str], str]) -> str | None:  # noqa: D401 - kept for callers
    """The reason of the first return-visit hand-off into ``activity``."""
    for (_src, tgt), why in reasons.items():
        if tgt == activity:
            return why
    return None


class BottleneckService:
    """Service for bottleneck detection and waiting time analysis."""

    def analyze_bottlenecks(
        self,
        df: pd.DataFrame,
        include_return_visits: bool = False,
        include_routine: bool = False,
        include_transfers: bool = False,
        include_endings: bool = False,
    ) -> dict:
        """
        Rank activities by the time cases spend reaching them.

        For each activity:
        - avg/median/p95/max_duration: seconds from the previous event in the
          same case to this activity (waiting plus work when the log has one
          timestamp per event). An activity that only ever starts a case has
          no previous event and is not listed.
        - frequency: the number of such gaps.
        - Activities whose average is above the 75th percentile of the
          averages are flagged. Severity: critical (>95th), high (>90th),
          medium (>75th), low (otherwise). Activities with too few gaps are
          never flagged and carry ``too_few_events``.

        For each pair of consecutive activities (source -> target):
        - avg/median/max_waiting: seconds between the two events.

        Activities reached after the case had ended (time between visits,
        ``app.services.evidence_rules`` rule 2) are never flagged. By
        default they are left out of "bottlenecks" and listed under
        "return_visit_activities" with a plain label, so no page ranks or
        prices them. ``include_return_visits`` keeps them in "bottlenecks"
        (still unflagged, with ``return_visit`` True).

        Steps with the role "routine" or "transfer" (rule 4 in
        ``app.services.evidence_rules``) get the same treatment: the time
        before a scheduled lab test or a move between units is not a queue.
        They are listed under "routine_activities" and
        "transfer_activities", and ``include_routine`` and
        ``include_transfers`` keep them in "bottlenecks", unflagged. Every
        row carries its ``step_role``.

        Long waits into the step that closes the case (rule 5, a hospital
        stay before release) have the role "end". They are listed under
        "ending_activities" with ``ending_label`` and kept in "bottlenecks",
        unflagged, only with ``include_endings``.

        Returns:
            dict with "bottlenecks", "waiting_times", "dbsm_scores",
            "min_events_to_rate", "return_visits" (hand-offs) and
            "return_visit_activities".
        """
        empty = {
            "bottlenecks": [], "waiting_times": [], "dbsm_scores": [], "min_events_to_rate": _MIN_EVENTS_TO_RATE,
            "return_visits": [], "return_visit_activities": [], "include_return_visits": include_return_visits,
            "routine_activities": [], "transfer_activities": [],
            "include_routine": include_routine, "include_transfers": include_transfers,
            "ending_activities": [], "include_endings": include_endings,
        }
        if df.empty:
            return empty

        # One encoding of the case and activity columns for every step below.
        with _enc.shared(df):
            src, tgt, secs, labels, cases = _gap_codes(df)
            finite = np.isfinite(secs)
            src, tgt, secs, cases = src[finite], tgt[finite], secs[finite], cases[finite]
            if secs.size == 0:
                return empty

            total_cases = _enc.nunique(df, CASE_COL)
            roles = step_role_sets(df)
            visits = roles.visits
            not_queues = roles.not_queues
            activity_stats = self._compute_activity_stats(tgt, secs, labels, cases)
            min_events = max(_MIN_EVENTS_TO_RATE, int(secs.size * _MIN_SHARE_TO_RATE))
            bottlenecks = self._classify_bottlenecks(
                activity_stats, min_events, total_cases=total_cases, return_activities=set(not_queues),
            )
            for b in bottlenecks:
                b["step_role"] = not_queues.get(b["activity"], "work")
                b["return_visit"] = b["step_role"] == "return"
            waiting_times = self._compute_waiting_times(src, tgt, secs, labels, cases)
            for w in waiting_times:
                w["return_visit"] = visits.is_edge(w["source"], w["target"])
                w["step_role"] = roles.edge_role(w["source"], w["target"])
            dbsm_scores = self.compute_dbsm_scores(
                None,
                [s for s in activity_stats if s["activity"] not in not_queues],
                [w for w in waiting_times if w["step_role"] == "work"],
            )

            def _listed(role: str, label: str) -> list[dict]:
                return [
                    {**b, "label": label, "reason": roles.reason(b["activity"])}
                    for b in bottlenecks
                    if b["step_role"] == role
                ]

            return_activities = _listed("return", RETURN_VISIT_LABEL)
            routine_activities = _listed("routine", ROUTINE_WAIT_LABEL)
            transfer_activities = _listed("transfer", TRANSFER_LABEL)
            ending_activities = _listed("end", roles.endings.label)
            keep = {"work"}
            if include_endings:
                keep.add("end")
            if include_return_visits:
                keep.add("return")
            if include_routine:
                keep.add("routine")
            if include_transfers:
                keep.add("transfer")
            bottlenecks = [b for b in bottlenecks if b["step_role"] in keep]

            return {
                "bottlenecks": bottlenecks,
                "return_visit_activities": return_activities,
                "include_return_visits": include_return_visits,
                "routine_activities": routine_activities,
                "routine_note": ROUTINE_WAIT_NOTE if routine_activities else None,
                "include_routine": include_routine,
                "transfer_activities": transfer_activities,
                "transfer_note": TRANSFER_NOTE if transfer_activities else None,
                "include_transfers": include_transfers,
                "ending_activities": ending_activities,
                "ending_label": roles.endings.label if ending_activities else None,
                "ending_note": ENDING_NOTE if ending_activities else None,
                "include_endings": include_endings,
                "waiting_times": waiting_times,
                "dbsm_scores": dbsm_scores,
                "min_events_to_rate": min_events,
                "total_cases": total_cases,
                "return_visits": [
                    {**w, "label": RETURN_VISIT_LABEL, "reason": visits.reasons.get((w["source"], w["target"]))}
                    for w in waiting_times
                    if w["return_visit"]
                ],
                "return_visit_note": RETURN_VISIT_NOTE if visits else None,
                "severity_rule": SEVERITY_RULE,
            }

    def compute_dbsm_scores(
        self,
        df: pd.DataFrame,
        activity_stats: list,
        waiting_times: list,
    ) -> list:
        """
        Compute DBSM (Dynamic Bottleneck Scoring Method) scores per activity.

        Blends three components into a single 0-100 score:
        - Delay (40%): avg time before the activity vs the median of those averages
        - Resource pressure (30%): slowest incoming wait vs the average wait
          (or the activity's p95-to-median ratio)
        - Cycle-time impact (30%): share of all case time spent reaching it

        Returns:
            list of dicts sorted by dbsm_score descending with ranks assigned.
        """
        if not activity_stats:
            return []

        # --- Pre-compute globals ---
        all_avg_durations = [s["avg_duration"] for s in activity_stats]
        overall_median = float(np.median(all_avg_durations)) if all_avg_durations else 1.0
        if overall_median == 0:
            overall_median = 1.0

        # Total log duration = sum of (avg_duration * frequency) across all activities
        total_log_duration = sum(
            s["avg_duration"] * s["frequency"] for s in activity_stats
        )
        if total_log_duration == 0:
            total_log_duration = 1.0

        # Build a lookup from activity -> activity_stats dict (for p95/median)
        stats_by_activity: dict = {s["activity"]: s for s in activity_stats}

        # p95 per activity, carried on each stat dict.
        p95_by_activity: dict = {
            str(s["activity"]): float(s["p95_duration"])
            for s in activity_stats if "p95_duration" in s
        }

        # Build waiting-time lookup: activity -> its slowest incoming
        # transition (the wait in front of it, which is what queues show).
        # Use (activity_avg_wait / overall_avg_wait) * 50, capped at 100
        avg_wait_by_activity: dict = {}
        overall_avg_wait = 0.0
        if waiting_times:
            all_waits = [wt["avg_waiting"] for wt in waiting_times]
            overall_avg_wait = float(np.mean(all_waits)) if all_waits else 0.0
            for wt in waiting_times:
                tgt = wt["target"]
                if tgt not in avg_wait_by_activity:
                    avg_wait_by_activity[tgt] = wt["avg_waiting"]
                else:
                    avg_wait_by_activity[tgt] = max(avg_wait_by_activity[tgt], wt["avg_waiting"])

        results = []
        for stat in activity_stats:
            activity = stat["activity"]
            avg_dur = stat["avg_duration"]
            median_dur = stat["median_duration"] if stat["median_duration"] > 0 else 1.0
            freq = stat["frequency"]
            activity_total = avg_dur * freq

            # --- Delay component (40%) ---
            delay = min(100.0, (avg_dur / overall_median) * 50.0)

            # --- Resource pressure component (30%) ---
            p95 = p95_by_activity.get(activity, avg_dur)
            if overall_avg_wait > 0 and activity in avg_wait_by_activity:
                pressure = min(100.0, (avg_wait_by_activity[activity] / overall_avg_wait) * 50.0)
            else:
                pressure = min(100.0, (p95 / median_dur) * 25.0)

            # --- Cycle-time impact component (30%) ---
            impact = min(100.0, (activity_total / total_log_duration) * 200.0)

            dbsm = round(0.4 * delay + 0.3 * pressure + 0.3 * impact, 1)

            results.append(
                {
                    "activity": activity,
                    "dbsm_score": dbsm,
                    "delay_component": round(delay, 1),
                    "pressure_component": round(pressure, 1),
                    "impact_component": round(impact, 1),
                    "rank": 0,  # filled in below
                }
            )

        # Sort descending by score, assign ranks 1..N
        results.sort(key=lambda r: r["dbsm_score"], reverse=True)
        for i, r in enumerate(results):
            r["rank"] = i + 1

        return results

    def _compute_activity_stats(
        self, tgt: np.ndarray, secs: np.ndarray, labels: list[str], cases: np.ndarray | None = None,
    ) -> list:
        """Per-activity statistics of the gaps that end at that activity.
        ``cases`` (the case of each gap) adds the number of distinct cases."""
        grouped = pd.Series(secs).groupby(tgt)
        table = pd.DataFrame({
            "avg": grouped.mean(),
            "med": grouped.median(),
            "p95": grouped.quantile(0.95),
            "top": grouped.max(),
            "n": grouped.size(),
        })
        if cases is not None and len(cases) == len(tgt):
            per_group = _distinct_cases(tgt, cases, len(labels))
            if per_group is not None:
                table["cases"] = per_group[1][np.searchsorted(per_group[0], table.index.to_numpy())]
            else:
                table["cases"] = pd.Series(cases).groupby(tgt).nunique()
        else:
            table["cases"] = table["n"]
        return [
            {
                "activity": labels[int(row.Index)],
                "avg_duration": float(row.avg),
                "median_duration": float(row.med),
                "p95_duration": float(row.p95),
                "max_duration": float(row.top),
                "frequency": int(row.n),
                "cases": int(row.cases),
            }
            for row in table.itertuples()
        ]

    def _classify_bottlenecks(
        self,
        activity_stats: list,
        min_events: int = _MIN_EVENTS_TO_RATE,
        *,
        total_cases: int | None = None,
        return_activities: set[str] | None = None,
    ) -> list:
        """
        Classify activities as bottlenecks based on duration percentiles.

        Severity thresholds applied to the avg_duration across all activities
        with at least ``min_events`` gaps:
        - critical: > 95th percentile
        - high: > 90th percentile
        - medium: > 75th percentile
        - low: <= 75th percentile

        Activities with fewer gaps are listed with severity "low",
        ``is_bottleneck`` False and ``too_few_events`` True: one long gap is
        not evidence of a bottleneck, and the UI says so instead of "low".

        With ``total_cases``, severity is capped by the case rule in
        ``app.services.evidence_rules`` (critical needs 20 cases and 2% of
        the log). Activities in ``return_activities`` are reached after the
        case had ended (time between visits): they are never flagged, carry
        ``return_visit`` True and stay out of the percentile basis.

        Returns:
            list of Bottleneck-compatible dicts.
        """
        if not activity_stats:
            return []

        returns = return_activities or set()
        representative = [
            s for s in activity_stats if s["frequency"] >= min_events and s["activity"] not in returns
        ]
        basis = representative or [s for s in activity_stats if s["activity"] not in returns] or activity_stats
        avg_durations = [s["avg_duration"] for s in basis]
        p75 = float(np.percentile(avg_durations, 75))
        p90 = float(np.percentile(avg_durations, 90))
        p95 = float(np.percentile(avg_durations, 95))

        bottlenecks = []
        for stat in activity_stats:
            avg = stat["avg_duration"]
            too_few = stat["frequency"] < min_events
            is_return = stat["activity"] in returns

            if too_few or is_return:
                severity = "low"
                is_bottleneck = False
            elif avg > p95:
                severity = "critical"
                is_bottleneck = True
            elif avg > p90:
                severity = "high"
                is_bottleneck = True
            elif avg > p75:
                severity = "medium"
                is_bottleneck = True
            else:
                severity = "low"
                is_bottleneck = False

            if is_bottleneck and total_cases:
                severity = calibrate_bottleneck_severity(
                    severity, stat.get("cases", stat["frequency"]), total_cases,
                )
                is_bottleneck = severity != "low"

            bottlenecks.append(
                {
                    "activity": stat["activity"],
                    "avg_duration": stat["avg_duration"],
                    "median_duration": stat["median_duration"],
                    "p95_duration": stat.get("p95_duration"),
                    "max_duration": stat.get("max_duration"),
                    "frequency": stat["frequency"],
                    "is_bottleneck": is_bottleneck,
                    "severity": severity,
                    "too_few_events": too_few,
                    "cases": stat.get("cases", stat["frequency"]),
                    "return_visit": is_return,
                }
            )

        # Flagged bottlenecks first (by duration desc), then the rest (by
        # duration desc). A rare activity with one long gap stays visible
        # without taking position #1.
        bottlenecks.sort(
            key=lambda b: (b["is_bottleneck"], b["avg_duration"]),
            reverse=True,
        )

        return bottlenecks

    def _compute_waiting_times(
        self, src: np.ndarray, tgt: np.ndarray, secs: np.ndarray, labels: list[str],
        cases: np.ndarray | None = None,
    ) -> list:
        """Seconds between each pair of consecutive activities (source -> target)."""
        grouped = pd.Series(secs).groupby([src, tgt])
        table = pd.DataFrame({
            "avg": grouped.mean(),
            "med": grouped.median(),
            "top": grouped.max(),
            "n": grouped.size(),
        })
        if cases is not None and len(cases) == len(src):
            n_act = len(labels)
            per_group = _distinct_cases(src.astype(np.int64) * n_act + tgt, cases, n_act * n_act)
            if per_group is not None:
                wanted = (
                    table.index.get_level_values(0).to_numpy().astype(np.int64) * n_act
                    + table.index.get_level_values(1).to_numpy()
                )
                table["cases"] = per_group[1][np.searchsorted(per_group[0], wanted)]
            else:
                table["cases"] = pd.Series(cases).groupby([src, tgt]).nunique()
        else:
            table["cases"] = table["n"]
        waiting_times = [
            {
                "source": labels[int(row.Index[0])],
                "target": labels[int(row.Index[1])],
                "avg_waiting": float(row.avg),
                "median_waiting": float(row.med),
                "max_waiting": float(row.top),
                "frequency": int(row.n),
                "cases": int(row.cases),
            }
            for row in table.itertuples()
        ]
        waiting_times.sort(key=lambda w: w["avg_waiting"], reverse=True)
        return waiting_times
