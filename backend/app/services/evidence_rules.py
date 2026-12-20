"""
Rules that keep automated numbers honest. One place, used by the findings
(``mining.insights``), the bottleneck flags (``bottleneck``), Blueprint
(``blueprint``) and the Overview health band (``dashboard_metrics``).

Three rules live here.

1. How sure a finding is (``calibrate_severity``).

   A finding is only as strong as the cases behind it.

   * Critical needs at least ``CRITICAL_MIN_CASES`` (20) cases and at least
     ``CRITICAL_MIN_SHARE`` (2%) of the log's cases.
   * Warning (shown as High on some pages) needs at least
     ``WARNING_MIN_CASES`` (5) cases and at least ``WARNING_MIN_SHARE`` (0.5%)
     of the log's cases.
   * Anything below that is Info, and its text says what it rests on, for
     example "Based on 1 case of 1,050."

   A finding is never raised by this rule, only capped.

2. Time between visits (``detect_return_visits``).

   Some gaps between two events are not a queue. When a patient is released
   and comes back to the ER weeks later, the gap "Release A" to "Return ER"
   is time the patient spent at home. Shortening it means patients come
   back sooner, which is not a saving.

   A hand-off A to B is a return visit when the data says the case had
   ended before B:

   * A ends the case most of the time (A is the last event of its case in at
     least ``END_LIKE_SHARE`` of its occurrences), or
   * the typical gap A to B is more than ``LONG_GAP_FACTOR`` (10) times the
     median gap between consecutive events in the whole log,

   and either B's name says it is a return or a re-entry (return, readmit,
   re-open, resubmit, re-entry and similar, see ``RETURN_NAME``) or both
   data signals hold. A name alone is not enough: "Return goods" right after
   "Receive goods" is a normal step with a normal wait.

   Return visits are left out of bottleneck flags, waiting-time findings and
   Blueprint savings by default and listed on their own as "Time until cases
   come back, not a queue".

3. Routine repeats (``detect_routine_repeats``).

   Doing a step again is not always rework. In a sepsis pathway CRP and
   Leucocytes are measured again and again on purpose, to watch the patient.
   Counting them as rework made 71% of cases look broken and ranked "stop
   doing lab tests" first in Blueprint.

   An activity is a routine repeat when all three hold:

   * it is in at least ``ROUTINE_MIN_CASE_SHARE`` (50%) of the cases,
   * the cases that have it do it ``ROUTINE_MIN_MEDIAN_REPEATS`` (2) or more
     times at the median, and
   * the repeats are spread over the case: at least ``ROUTINE_MIN_SPREAD``
     (50%) of them have other steps in between, not back-to-back.

   A step taken together with a routine repeat is one too: when it is in at
   least half the cases and at least ``ROUTINE_MIN_SPREAD`` of its repeats
   have the same timestamp as a routine repeat in the same case (LacticAcid
   drawn with CRP and Leucocytes).

   Rework rates, findings, Blueprint and the rework page leave routine
   repeats out by default and list them on their own as "Repeated by
   design, like regular lab tests", with a way to count them. A loop such as
   "Reinitiate request" stays rework: it is in half the cases at most and
   the cases that have it rarely do it twice.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

CASE_COL = "case:concept:name"
ACTIVITY_COL = "concept:name"
TIMESTAMP_COL = "time:timestamp"

# ─── Rule 1: severity needs enough cases ────────────────────────────────────

CRITICAL_MIN_CASES = 20
CRITICAL_MIN_SHARE = 0.02
WARNING_MIN_CASES = 5
WARNING_MIN_SHARE = 0.005

SEVERITY_RULE = (
    f"Critical needs at least {CRITICAL_MIN_CASES} cases and {CRITICAL_MIN_SHARE:.0%} of the log's cases. "
    f"Warning needs at least {WARNING_MIN_CASES} cases and {WARNING_MIN_SHARE:.1%}. "
    "Findings on fewer cases are Info and say how many cases they rest on."
)

_RANK = {"info": 0, "low": 0, "warning": 1, "medium": 1, "high": 1, "critical": 2}


def max_severity(cases: int | None, total_cases: int | None) -> str:
    """The highest severity ``cases`` of ``total_cases`` can support:
    "critical", "warning" or "info"."""
    n = int(cases or 0)
    total = int(total_cases or 0)
    share = n / total if total > 0 else 0.0
    if n >= CRITICAL_MIN_CASES and share >= CRITICAL_MIN_SHARE:
        return "critical"
    if n >= WARNING_MIN_CASES and share >= WARNING_MIN_SHARE:
        return "warning"
    return "info"


def sample_label(cases: int | None, total_cases: int | None = None) -> str:
    """"Based on 1 case", "Based on 3 cases of 1,050"."""
    n = int(cases or 0)
    word = "case" if n == 1 else "cases"
    if total_cases:
        return f"Based on {n:,} {word} of {int(total_cases):,}."
    return f"Based on {n:,} {word}."


def calibrate_severity(severity: str, cases: int | None, total_cases: int | None) -> tuple[str, str | None]:
    """Cap ``severity`` ("critical", "warning" or "info") at what the sample
    supports. Returns ``(severity, label)``; ``label`` is a "Based on N
    cases" note when the finding was capped to Info, else None."""
    cap = max_severity(cases, total_cases)
    if _RANK.get(severity, 0) <= _RANK[cap]:
        return severity, None
    if cap == "info":
        return "info", sample_label(cases, total_cases)
    return cap, None


def calibrate_bottleneck_severity(severity: str, cases: int | None, total_cases: int | None) -> str:
    """The same rule in the bottleneck vocabulary: critical, high, medium,
    low. Critical needs the critical sample, high and medium the warning
    sample, otherwise low."""
    cap = max_severity(cases, total_cases)
    if severity == "critical" and cap != "critical":
        severity = "high"
    if severity in ("high", "medium") and cap == "info":
        severity = "low"
    return severity


# ─── Rule 2: time between visits ────────────────────────────────────────────

RETURN_NAME = re.compile(
    r"\b(re-?turn(s|ed|ing)?|re-?admi(t|ts|tted|ssion)|readmission|re-?open(s|ed|ing)?|"
    r"re-?submi(t|ts|tted|ssion)|re-?entry|re-?enter(s|ed)?|re-?visit(s|ed)?|come\s*back|came\s*back|"
    r"re-?attend(ance)?|follow-?up\s+visit)\b",
    re.I,
)
END_LIKE_SHARE = 0.5
LONG_GAP_FACTOR = 10.0

RETURN_VISIT_LABEL = "Time until cases come back, not a queue"
RETURN_VISIT_NOTE = (
    "This gap starts after the case had ended (for example a patient released and later coming back). "
    "It is time between visits, not a queue, so shortening it is not a saving."
)


def is_return_name(activity: str) -> bool:
    return bool(RETURN_NAME.search(str(activity)))


@dataclass
class ReturnVisits:
    """Hand-offs that are time between visits."""

    edges: set[tuple[str, str]] = field(default_factory=set)
    # Activities whose incoming gaps are mostly return visits.
    activities: set[str] = field(default_factory=set)
    # Per edge: why it was flagged, for the API and tests.
    reasons: dict[tuple[str, str], str] = field(default_factory=dict)

    def is_edge(self, source: str, target: str) -> bool:
        return (str(source), str(target)) in self.edges

    def __bool__(self) -> bool:
        return bool(self.edges)


def classify_edges(
    edge_median_gap: dict[tuple[str, str], float],
    end_share: dict[str, float],
    global_median_gap: float,
) -> dict[tuple[str, str], str]:
    """The rule on precomputed numbers. Returns ``{edge: reason}`` for the
    edges that are return visits."""
    out: dict[tuple[str, str], str] = {}
    base = global_median_gap if global_median_gap and global_median_gap > 0 else None
    for (src, tgt), med in edge_median_gap.items():
        ended = end_share.get(src, 0.0) >= END_LIKE_SHARE
        long_gap = base is not None and med is not None and med > LONG_GAP_FACTOR * base
        named = is_return_name(tgt)
        if named and (ended or long_gap):
            out[(src, tgt)] = (
                f'"{tgt}" is a return, and "{src}" usually ends the case'
                if ended
                else f'"{tgt}" is a return, and the gap is over {LONG_GAP_FACTOR:.0f} times the usual step'
            )
        elif ended and long_gap:
            out[(src, tgt)] = (
                f'"{src}" usually ends the case and the gap is over {LONG_GAP_FACTOR:.0f} times the usual step'
            )
    return out


def detect_return_visits(df: pd.DataFrame) -> ReturnVisits:
    """Find the return-visit hand-offs in a log (rule 2 above)."""
    if df is None or df.empty or len(df) < 2:
        return ReturnVisits()
    f = df[[CASE_COL, ACTIVITY_COL, TIMESTAMP_COL]].sort_values([CASE_COL, TIMESTAMP_COL], kind="stable")
    case = f[CASE_COL].to_numpy()
    act = f[ACTIVITY_COL].astype(str).to_numpy()
    ts = f[TIMESTAMP_COL]
    same_next = np.zeros(len(f), dtype=bool)
    same_next[:-1] = case[:-1] == case[1:]
    is_last = ~same_next

    occ = pd.Series(act).value_counts()
    last = pd.Series(act[is_last]).value_counts()
    end_share = {a: float(last.get(a, 0)) / float(n) for a, n in occ.items() if n}

    gap = (ts.shift(-1) - ts).dt.total_seconds().to_numpy()
    m = same_next & np.isfinite(gap)
    if not m.any():
        return ReturnVisits()
    src, tgt, g = act[m], np.roll(act, -1)[m], gap[m]
    global_median = float(np.median(g))
    edges = pd.DataFrame({"s": src, "t": tgt, "g": g}).groupby(["s", "t"], sort=False)
    edge_median = {k: float(v) for k, v in edges["g"].median().items()}
    edge_n = edges["g"].size()

    reasons = classify_edges(edge_median, end_share, global_median)
    flagged = set(reasons)

    # An activity is a return activity when most of its incoming gaps come
    # through flagged edges.
    activities: set[str] = set()
    if flagged:
        incoming = edge_n.groupby(level=1).sum()
        through = {}
        for (s, t), n in edge_n.items():
            if (s, t) in flagged:
                through[t] = through.get(t, 0) + int(n)
        for t, n in through.items():
            if n * 2 > int(incoming.get(t, 0)):
                activities.add(t)
    return ReturnVisits(edges=flagged, activities=activities, reasons=reasons)


# ─── Rule 3: routine repeats ────────────────────────────────────────────────

ROUTINE_MIN_CASE_SHARE = 0.5
ROUTINE_MIN_MEDIAN_REPEATS = 2
ROUTINE_MIN_SPREAD = 0.5

ROUTINE_REPEAT_LABEL = "Repeated by design, like regular lab tests"
ROUTINE_REPEAT_NOTE = (
    "These steps happen several times in most cases, spread over the case, like a measurement taken "
    "at intervals. That looks planned, so they are not counted as rework unless you include them."
)


@dataclass
class RoutineRepeats:
    """Activities that repeat by design."""

    activities: set[str] = field(default_factory=set)
    # Per activity: case share, median count in the cases that have it,
    # share of repeats with other steps in between, and a plain reason.
    stats: dict[str, dict] = field(default_factory=dict)

    def __contains__(self, activity: object) -> bool:
        return str(activity) in self.activities

    def __bool__(self) -> bool:
        return bool(self.activities)

    def reason(self, activity: str) -> str | None:
        st = self.stats.get(str(activity))
        if not st or str(activity) not in self.activities:
            return None
        if st.get("with_routine_share", 0.0) >= ROUTINE_MIN_SPREAD:
            return (
                f'In {st["case_share"]:.0%} of cases, and {st["with_routine_share"]:.0%} of its repeats '
                "happen at the same moment as another routine step."
            )
        return (
            f'In {st["case_share"]:.0%} of cases, {st["median_count"]:g} times per case at the median, '
            f'and {st["spread_share"]:.0%} of the repeats have other steps in between.'
        )


def classify_routine(stats: dict[str, dict]) -> set[str]:
    """The rule on precomputed numbers: ``{activity: {case_share,
    median_count, spread_share}}`` to the set of routine repeats."""
    return {
        a
        for a, st in stats.items()
        if st.get("case_share", 0.0) >= ROUTINE_MIN_CASE_SHARE
        and st.get("median_count", 0.0) >= ROUTINE_MIN_MEDIAN_REPEATS
        and st.get("spread_share", 0.0) >= ROUTINE_MIN_SPREAD
    }


def detect_routine_repeats(df: pd.DataFrame) -> RoutineRepeats:
    """Find the activities that repeat by design (rule 3 above)."""
    if df is None or df.empty:
        return RoutineRepeats()
    f = df[[CASE_COL, ACTIVITY_COL, TIMESTAMP_COL]].sort_values([CASE_COL, TIMESTAMP_COL], kind="stable")
    case = f[CASE_COL].to_numpy()
    act = f[ACTIVITY_COL].astype(str).to_numpy()
    n_cases = int(pd.unique(case).size)
    if n_cases == 0:
        return RoutineRepeats()

    counts = pd.DataFrame({"c": case, "a": act}).groupby(["a", "c"], sort=False).size()
    by_act = counts.groupby(level=0)
    case_share = by_act.size() / n_cases
    median_count = by_act.median()
    repeats = (counts - 1).groupby(level=0).sum()

    # Back-to-back repeats: the next event in the same case is the same step.
    same = np.zeros(len(f), dtype=bool)
    same[:-1] = (case[:-1] == case[1:]) & (act[:-1] == act[1:])
    adjacent = pd.Series(act[same]).value_counts()

    stats: dict[str, dict] = {}
    for a, n_rep in repeats.items():
        if n_rep <= 0:
            continue
        spread = 1.0 - float(adjacent.get(a, 0)) / float(n_rep)
        stats[str(a)] = {
            "case_share": float(case_share.get(a, 0.0)),
            "median_count": float(median_count.get(a, 0.0)),
            "spread_share": max(0.0, spread),
            "repeats": int(n_rep),
        }
    routine = classify_routine(stats)

    # Steps taken at the same moment as a routine repeat (a lab panel).
    if routine:
        ts = f[TIMESTAMP_COL].to_numpy()
        occ = pd.DataFrame({"c": case, "a": act}).groupby(["c", "a"], sort=False).cumcount().to_numpy()
        is_routine = np.isin(act, list(routine))
        moments = set(zip(case[is_routine], ts[is_routine]))
        for a, st in stats.items():
            if a in routine or st["case_share"] < ROUTINE_MIN_CASE_SHARE:
                continue
            rows = np.flatnonzero((act == a) & (occ >= 1))
            if rows.size == 0:
                continue
            together = sum(1 for i in rows if (case[i], ts[i]) in moments) / rows.size
            st["with_routine_share"] = together
            if together >= ROUTINE_MIN_SPREAD:
                routine.add(a)
    return RoutineRepeats(activities=routine, stats=stats)
