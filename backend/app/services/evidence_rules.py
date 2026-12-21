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

4. Step roles (``resolve_step_roles``).

   Every activity has a role: "work" (the default), "routine" (rule 3),
   "return" (rule 2, the target of time between visits), "end" (rule 5, the
   step that closes the case after a long stay) or "transfer" (a move
   between units, set only by a person). A person can override the
   rules per log in the log's settings; the overrides travel with the frame
   in ``df.attrs[STEP_ROLES_ATTR]``, which the loader sets.

   * "routine" and "transfer" steps are not rework, and the wait before
     them is not ranked as a bottleneck. They are listed on their own as
     "Scheduled or routine steps" and "Moves between units, not delays".
   * "return" makes every hand-off into the step time between visits.
   * "end" (rule 5) makes every hand-off into the step time until the
     case ends.
   * "work" forces normal treatment even when a rule says otherwise.

5. Time until the case ends (``detect_case_endings``).

   In a hospital log the gap between the last lab test and "Release A" is
   the patient's stay. Part of it is treatment, and the rest is waiting for
   the patient to get better. Ranking it as "Cut the wait between CRP and
   Release A" put 11,000 of 13,000 Blueprint hours on the stay.

   A hand-off A to B is time until the case ends when

   * B closes the case: B is the last event of its case in at least
     ``END_LIKE_SHARE`` of its occurrences and ends at least
     ``ENDING_MIN_CASES`` cases, and
   * the typical gap A to B is more than ``ENDING_GAP_FACTOR`` (50) times the
     median gap between consecutive events in the whole log, and
   * most hand-offs into B pass that test, so the long gap is how cases reach
     B, not one slow path.

   The second test keeps ordinary closing steps as they are. Shipping to
   "Received" on an order log, or invoice receipt to "Clear Invoice" on a
   purchase log, is at most 15 times the usual step, and those waits stay
   ranked. A return visit (rule 2) is never also an ending.

   These waits are left out of bottleneck flags, waiting findings and the
   Blueprint headline by default and listed on their own as "Time until
   discharge" when the log looks clinical, else "Time until the case ends",
   with a way to include them. A person can set the role "end" on a step to
   apply the rule, or any other role to stop it.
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


def detect_return_visits(df: pd.DataFrame, overrides: dict[str, str] | None = None) -> ReturnVisits:
    """Find the return-visit hand-offs in a log (rule 2 above). Step roles
    set by a person (``overrides``, else the frame's ``STEP_ROLES_ATTR``)
    win over the rule: "return" flags every hand-off into the step, any
    other role clears it. Pass ``{}`` for the rule alone."""
    if df is None or df.empty or len(df) < 2:
        return ReturnVisits()
    ov = role_overrides(df, overrides)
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
    for (s, t) in list(reasons):
        if ov.get(t) in ("work", "routine", "transfer", "end"):
            del reasons[(s, t)]
    for (s, t) in edge_median:
        if ov.get(t) == "return" and (s, t) not in reasons:
            reasons[(s, t)] = PERSON_RETURN_REASON.format(activity=t)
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
    targets = {t for (_s, t) in flagged}
    activities |= {a for a, r in ov.items() if r == "return" and a in targets}
    return ReturnVisits(edges=flagged, activities=activities, reasons=reasons)


# ─── Rule 5: time until the case ends ───────────────────────────────────────

ENDING_GAP_FACTOR = 50.0
ENDING_MIN_CASES = 5

CLINICAL_NAME = re.compile(
    r"\b(triage|admission|discharge|patient|ward|icu|er|iv|antibiotics?|lab|crp|leucocytes|lacticacid|"
    r"surgery|nurse|physician|clinic|hospital)\b",
    re.I,
)
ENDING_LABEL_CLINICAL = "Time until discharge"
ENDING_LABEL_GENERIC = "Time until the case ends"
ENDING_NOTE = (
    "This is the time before the step that closes most cases, for example a patient's stay before release. "
    "Part of it is work, and part is the case staying open until it is done, so it is not a queue to cut. "
    "It is left out of the savings unless you include it."
)
PERSON_ENDING_REASON = 'Marked by a person as the step that ends the case: the time before "{activity}" is time until the case ends.'


def ending_label(activities) -> str:
    """"Time until discharge" when the log's step names look clinical,
    else "Time until the case ends"."""
    hits = sum(1 for a in activities if CLINICAL_NAME.search(str(a)))
    return ENDING_LABEL_CLINICAL if hits >= 2 else ENDING_LABEL_GENERIC


@dataclass
class CaseEndings:
    """Hand-offs into the step that closes the case, after a long gap."""

    edges: set[tuple[str, str]] = field(default_factory=set)
    activities: set[str] = field(default_factory=set)
    reasons: dict[tuple[str, str], str] = field(default_factory=dict)
    label: str = ENDING_LABEL_GENERIC

    def is_edge(self, source: str, target: str) -> bool:
        return (str(source), str(target)) in self.edges

    def __bool__(self) -> bool:
        return bool(self.edges)


def classify_endings(
    edge_median_gap: dict[tuple[str, str], float],
    end_share: dict[str, float],
    end_count: dict[str, int],
    global_median_gap: float,
    returns: set[tuple[str, str]] | None = None,
) -> dict[tuple[str, str], str]:
    """Rule 5 on precomputed numbers. Returns ``{edge: reason}``."""
    out: dict[tuple[str, str], str] = {}
    if not global_median_gap or global_median_gap <= 0:
        return out
    returns = returns or set()
    for (src, tgt), med in edge_median_gap.items():
        if (src, tgt) in returns or med is None:
            continue
        closes = end_share.get(tgt, 0.0) >= END_LIKE_SHARE and end_count.get(tgt, 0) >= ENDING_MIN_CASES
        if closes and med > ENDING_GAP_FACTOR * global_median_gap:
            out[(src, tgt)] = (
                f'"{tgt}" ends {end_share.get(tgt, 0.0):.0%} of the cases it is in, and the gap from "{src}" '
                f"is over {ENDING_GAP_FACTOR:.0f} times the usual step"
            )
    return out


def detect_case_endings(
    df: pd.DataFrame, overrides: dict[str, str] | None = None, visits: ReturnVisits | None = None,
) -> CaseEndings:
    """Find the hand-offs that are time until the case ends (rule 5).
    A person's step role wins: "end" flags every hand-off into the step,
    any other role clears it. Pass ``{}`` for the rule alone."""
    if df is None or df.empty or len(df) < 2:
        return CaseEndings()
    ov = role_overrides(df, overrides)
    if visits is None:
        visits = detect_return_visits(df, ov)
    f = df[[CASE_COL, ACTIVITY_COL, TIMESTAMP_COL]].sort_values([CASE_COL, TIMESTAMP_COL], kind="stable")
    case = f[CASE_COL].to_numpy()
    act = f[ACTIVITY_COL].astype(str).to_numpy()
    ts = f[TIMESTAMP_COL]
    same_next = np.zeros(len(f), dtype=bool)
    same_next[:-1] = case[:-1] == case[1:]
    occ = pd.Series(act).value_counts()
    last = pd.Series(act[~same_next]).value_counts()
    end_share = {a: float(last.get(a, 0)) / float(n) for a, n in occ.items() if n}
    end_count = {a: int(n) for a, n in last.items()}
    gap = (ts.shift(-1) - ts).dt.total_seconds().to_numpy()
    m = same_next & np.isfinite(gap)
    label = ending_label(occ.index)
    if not m.any():
        return CaseEndings(label=label)
    src, tgt, g = act[m], np.roll(act, -1)[m], gap[m]
    edges = pd.DataFrame({"s": src, "t": tgt, "g": g}).groupby(["s", "t"], sort=False)
    edge_median = {k: float(v) for k, v in edges["g"].median().items()}
    edge_n = edges["g"].size()

    reasons = classify_endings(edge_median, end_share, end_count, float(np.median(g)), visits.edges)
    for (s, t) in list(reasons):
        if t in ov and ov[t] != "end":
            del reasons[(s, t)]
    for (s, t) in edge_median:
        if ov.get(t) == "end" and (s, t) not in reasons and (s, t) not in visits.edges:
            reasons[(s, t)] = PERSON_ENDING_REASON.format(activity=t)
    flagged = set(reasons)
    activities: set[str] = set()
    if flagged:
        incoming = edge_n.groupby(level=1).sum()
        through: dict[str, int] = {}
        for (s, t), n in edge_n.items():
            if (s, t) in flagged:
                through[t] = through.get(t, 0) + int(n)
        activities = {t for t, n in through.items() if n * 2 > int(incoming.get(t, 0))}
    activities |= {a for a, r in ov.items() if r == "end" and a in {t for (_s, t) in flagged}}
    activities -= visits.activities
    # The rule is about the step, not one slow hand-off: a long gap into the
    # closing step on a few cases, when most cases reach it quickly, stays a
    # wait.
    reasons = {e: why for e, why in reasons.items() if e[1] in activities}
    return CaseEndings(edges=set(reasons), activities=activities, reasons=reasons, label=label)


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
    # Activities a person marked as routine in the log's settings.
    marked: set[str] = field(default_factory=set)

    def __contains__(self, activity: object) -> bool:
        return str(activity) in self.activities

    def __bool__(self) -> bool:
        return bool(self.activities)

    def reason(self, activity: str) -> str | None:
        st = self.stats.get(str(activity))
        if str(activity) in self.marked:
            return PERSON_ROUTINE_REASON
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


def detect_routine_repeats(df: pd.DataFrame, overrides: dict[str, str] | None = None) -> RoutineRepeats:
    """Find the activities that repeat by design (rule 3 above). Step roles
    set by a person win: "routine" adds the step, any other role removes
    it. Pass ``{}`` for the rule alone."""
    if df is None or df.empty:
        return RoutineRepeats()
    ov = role_overrides(df, overrides)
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
    routine = classify_routine(stats) - {a for a, r in ov.items() if r != "routine"}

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
            if together >= ROUTINE_MIN_SPREAD and a not in ov:
                routine.add(a)
    present = set(pd.unique(act))
    marked = {a for a, r in ov.items() if r == "routine" and a in present}
    return RoutineRepeats(activities=routine | marked, stats=stats, marked=marked)


# ─── Rule 4: step roles ─────────────────────────────────────────────────────

STEP_ROLES = ("work", "routine", "transfer", "return", "end")
STEP_ROLES_ATTR = "flowminer_step_roles"

PERSON_RETURN_REASON = 'Marked as a return by a person: the gap before "{activity}" is time between visits.'
PERSON_ROUTINE_REASON = "Marked as routine by a person in this log's step roles."
PERSON_TRANSFER_REASON = "Marked as a move between units by a person in this log's step roles."
PERSON_WORK_REASON = "Marked as a normal step by a person in this log's step roles, so no rule applies to it."
PERSON_END_REASON = "Marked by a person as the step that ends the case, so the long wait before it is not a queue."

ROUTINE_WAIT_LABEL = "Scheduled or routine steps"
ROUTINE_WAIT_NOTE = (
    "These steps happen on a schedule, like a lab test taken at intervals. The time before them is the "
    "schedule, not a queue, so it is not ranked as a bottleneck unless you include it."
)
TRANSFER_LABEL = "Moves between units, not delays"
TRANSFER_REWORK_LABEL = "Moves between units, not rework"
TRANSFER_NOTE = (
    "Someone marked these steps as a move between units. Moving a case again is not rework, and the time "
    "before a move is not ranked as a bottleneck unless you include it."
)


def role_overrides(df: pd.DataFrame | None, overrides: dict[str, str] | None = None) -> dict[str, str]:
    """The step roles a person set: ``overrides`` when given, else the
    frame's ``STEP_ROLES_ATTR`` (set by the loader from the log's settings)."""
    if overrides is None:
        overrides = (getattr(df, "attrs", None) or {}).get(STEP_ROLES_ATTR) or {}
    return {str(a): str(r) for a, r in overrides.items() if r in STEP_ROLES}


def detect_transfers(df: pd.DataFrame, overrides: dict[str, str] | None = None) -> set[str]:
    """Activities a person marked as a move between units. No rule sets this
    role: whether a step is a transfer depends on how the organisation works."""
    ov = role_overrides(df, overrides)
    wanted = {a for a, r in ov.items() if r == "transfer"}
    if not wanted or df is None or df.empty:
        return set()
    return wanted & set(df[ACTIVITY_COL].astype(str).unique())


@dataclass
class StepRoleSets:
    """The roles in effect for one frame, rules and overrides together."""

    visits: ReturnVisits
    routine: RoutineRepeats
    transfers: set[str]
    endings: CaseEndings = field(default_factory=CaseEndings)

    def role(self, activity: str) -> str:
        a = str(activity)
        if a in self.visits.activities:
            return "return"
        if a in self.transfers:
            return "transfer"
        if a in self.routine.activities:
            return "routine"
        if a in self.endings.activities:
            return "end"
        return "work"

    def edge_role(self, source: str, target: str) -> str:
        """The role of one hand-off: "return" or "end" when the edge itself
        is flagged, else the role of its target."""
        if self.visits.is_edge(source, target):
            return "return"
        role = self.role(target)
        if role == "end" and not self.endings.is_edge(source, target):
            return "work"
        return role

    def reason(self, activity: str) -> str | None:
        role = self.role(activity)
        if role == "transfer":
            return PERSON_TRANSFER_REASON
        if role == "routine":
            return self.routine.reason(activity)
        if role == "return":
            for (_s, t), why in self.visits.reasons.items():
                if t == str(activity):
                    return why
        if role == "end":
            for (_s, t), why in self.endings.reasons.items():
                if t == str(activity):
                    return why
        return None

    @property
    def not_queues(self) -> dict[str, str]:
        """Activities whose incoming wait is not ranked: activity to role."""
        out = {a: "routine" for a in self.routine.activities}
        out.update({a: "end" for a in self.endings.activities})
        out.update({a: "transfer" for a in self.transfers})
        out.update({a: "return" for a in self.visits.activities})
        return out


def step_role_sets(df: pd.DataFrame, overrides: dict[str, str] | None = None) -> StepRoleSets:
    visits = detect_return_visits(df, overrides)
    return StepRoleSets(
        visits=visits,
        routine=detect_routine_repeats(df, overrides),
        transfers=detect_transfers(df, overrides),
        endings=detect_case_endings(df, overrides, visits),
    )


def resolve_step_roles(df: pd.DataFrame, overrides: dict[str, str] | None = None) -> list[dict]:
    """One row per activity for the Step roles panel: the role in effect,
    where it comes from ("person", "rule" or "default"), the role and reason
    the rules alone give, and how often the step occurs."""
    if df is None or df.empty:
        return []
    ov = role_overrides(df, overrides)
    rule = step_role_sets(df, {})
    counts = df[ACTIVITY_COL].astype(str).value_counts()
    person_reason = {
        "work": PERSON_WORK_REASON,
        "routine": PERSON_ROUTINE_REASON,
        "transfer": PERSON_TRANSFER_REASON,
        "end": PERSON_END_REASON,
    }
    rows = []
    for activity, n in counts.items():
        rule_role = rule.role(activity)
        role = ov.get(activity, rule_role)
        rule_reason = rule.reason(activity)
        if activity in ov:
            reason = (
                PERSON_RETURN_REASON.format(activity=activity) if role == "return" else person_reason.get(role)
            )
        else:
            reason = rule_reason
        rows.append({
            "activity": activity,
            "role": role,
            "source": "person" if activity in ov else ("rule" if rule_role != "work" else "default"),
            "rule_role": rule_role,
            "rule_reason": rule_reason,
            "reason": reason,
            "events": int(n),
        })
    return rows
