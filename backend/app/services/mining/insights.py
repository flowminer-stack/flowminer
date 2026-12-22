"""Narrative insight generation across the full process log."""

import logging
from typing import Optional

import numpy as np
import pandas as pd

from app.services.ingestion import (
    CASE_COL,
    ACTIVITY_COL,
    TIMESTAMP_COL,
    RESOURCE_COL,
    COST_COL,
)

from app.services.evidence_rules import _by_case_and_time
from app.services.pm import encoding as _enc
from app.services.evidence_rules import (
    WARNING_MIN_CASES,
    WARNING_MIN_SHARE,
    max_severity,
    RETURN_VISIT_LABEL,
    RETURN_VISIT_NOTE,
    ROUTINE_REPEAT_LABEL,
    calibrate_severity,
)

logger = logging.getLogger(__name__)


def _vcount(v: dict) -> int:
    """Cases in a variant. The variant service calls it "frequency"; older
    callers used "case_count", which read as 0 and broke the coverage maths."""
    return int(v.get('frequency') or v.get('case_count') or 0)


def _rework_case_ids(df: pd.DataFrame, rework_result: dict | None) -> set:
    """Cases that repeat a step, leaving out steps repeated by design."""
    routine = {
        str(a['activity'])
        for key in ('routine_repeats', 'transfers')
        for a in (rework_result or {}).get(key) or []
    }
    cc = _enc.column_codes(df, CASE_COL)
    ac = _enc.column_codes(df, ACTIVITY_COL) if cc is not None else None
    if ac is not None:
        # Plain str columns: count (case, activity) pairs as numbers
        # instead of grouping two string columns.
        pairs, n = np.unique(cc.codes.astype(np.int64) * len(ac) + ac.codes, return_counts=True)
        repeated = n > 1
        if routine:
            repeated &= ~np.isin(ac.uniques[pairs % len(ac)], list(routine))
        return set(cc.uniques[np.unique(pairs[repeated] // len(ac))].tolist())
    counts = df.groupby([CASE_COL, ACTIVITY_COL]).size().reset_index(name='cnt')
    counts = counts[(counts['cnt'] > 1) & ~counts[ACTIVITY_COL].astype(str).isin(routine)]
    return set(counts[CASE_COL].unique())


def _rework_by_primary_resource(df: pd.DataFrame, rework_cases: set) -> list[tuple]:
    """``(resource, cases, cases with rework)`` per resource, resources in
    sorted order, counting each case for its primary resource: the one
    with the most events in the case, the alphabetically first on a tie.
    """
    cc = _enc.column_codes(df, CASE_COL)
    rc = _enc.column_codes(df, RESOURCE_COL) if cc is not None else None
    if rc is not None:
        # Plain str columns: (case, resource) pairs as numbers. np.unique
        # returns them by case, then resource, both in sorted order.
        n_res = len(rc)
        pairs, events = np.unique(cc.sorted_codes.astype(np.int64) * n_res + rc.sorted_codes, return_counts=True)
        case = pairs // n_res
        # Most events first within a case; the sort is stable, so ties stay
        # in resource order.
        order = np.lexsort((-events, case))
        case, pairs = case[order], pairs[order]
        lead = np.ones(len(case), dtype=bool)
        lead[1:] = case[1:] != case[:-1]
        case, primary = case[lead], pairs[lead] % n_res
        ids = cc.sorted_uniques[case].tolist()
        reworked = np.fromiter((cid in rework_cases for cid in ids), dtype=bool, count=len(ids))
        total = np.bincount(primary, minlength=n_res)
        hit = np.bincount(primary[reworked], minlength=n_res)
        names = rc.sorted_uniques
        return [(names[i], int(total[i]), int(hit[i])) for i in np.flatnonzero(total).tolist()]
    # Count (case, resource) pairs, sort by count desc then resource asc
    # (the alphabetic tie-break mirrors pandas mode().iloc[0]).
    _res_counts = (
        df.groupby([CASE_COL, RESOURCE_COL], sort=False)
        .size()
        .rename('_cnt')
        .reset_index()
        .sort_values([CASE_COL, '_cnt', RESOURCE_COL], ascending=[True, False, True])
    )
    case_resource = (
        _res_counts
        .drop_duplicates(subset=CASE_COL, keep='first')
        .set_index(CASE_COL)[RESOURCE_COL]
    )
    resource_cases = case_resource.groupby(case_resource).apply(lambda g: g.index.tolist())
    return [
        (resource, len(case_ids), sum(1 for cid in case_ids if cid in rework_cases))
        for resource, case_ids in resource_cases.items()
    ]



def _start_end_counts(df: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """How many cases start, and how many end, with each activity, most
    common first. Events are taken in the order of
    ``df.sort_values(time)``, which is not a stable sort: which of two
    events with the same time comes first is whatever that sort says.
    """
    cc = _enc.column_codes(df, CASE_COL)
    ac = _enc.column_codes(df, ACTIVITY_COL) if cc is not None else None
    if ac is not None:
        # The same permutation sort_values(time) applies, then the first
        # and last row of every case in it, on codes.
        order = df[TIMESTAMP_COL].array.argsort()
        case = cc.codes[order]
        at = np.arange(len(case))
        first = np.empty(len(cc), dtype=np.int64)
        last = np.empty(len(cc), dtype=np.int64)
        first[case[::-1]] = at[::-1]  # on a repeated index the last write wins
        last[case] = at
        # Cases in the order the sorted frame meets them, as groupby(sort=False) lists them.
        seen = np.argsort(first, kind="stable")
        names = ac.uniques

        def counts(rows):
            return pd.Series(names[ac.codes[order[rows[seen]]]], name=ACTIVITY_COL).value_counts()

        return counts(first), counts(last)
    # Sort only the three columns used here, not the whole frame.
    per_case = (
        df[[CASE_COL, ACTIVITY_COL, TIMESTAMP_COL]]
        .sort_values(TIMESTAMP_COL)
        .groupby(CASE_COL, sort=False)
    )
    return per_case[ACTIVITY_COL].first().value_counts(), per_case[ACTIVITY_COL].last().value_counts()



def _ties_and_inversions(df: pd.DataFrame, ts: pd.Series) -> tuple[int, int]:
    """Events at the same time as the previous event of their case once
    the case is in time order, and events earlier than the previous event
    of their case in the frame's own row order."""
    coded = _by_case_and_time(df)
    if coded is not None:
        nat = np.iinfo(np.int64).min
        case, _, t, _, _ = coded
        ties = int(((case[1:] == case[:-1]) & (t[1:] == t[:-1]) & (t[1:] != nat)).sum())
        # Row order within each case: a stable sort by case, skipped when
        # the frame already has its cases together.
        case = _enc.column_codes(df, CASE_COL).codes
        t = df[TIMESTAMP_COL].to_numpy(dtype="datetime64[ns]").view("int64")
        if not bool((case[1:] >= case[:-1]).all()):
            order = np.argsort(case, kind="stable")
            case, t = case[order], t[order]
        inversions = int(((case[1:] == case[:-1]) & (t[1:] < t[:-1]) & (t[1:] != nat) & (t[:-1] != nat)).sum())
        return ties, inversions
    # Build a minimal frame with only the two columns we need (avoids
    # copying the full wide DataFrame twice via df.assign).
    _slim = df[[CASE_COL, TIMESTAMP_COL]].copy()
    _slim['_ts'] = ts
    # Sort once, then use vectorised groupby().diff() — no per-group lambda.
    _sorted = _slim.sort_values([CASE_COL, '_ts'])
    ties = int((_sorted.groupby(CASE_COL)['_ts'].diff() == pd.Timedelta(0)).sum())
    inversions = int((_slim.groupby(CASE_COL)['_ts'].diff() < pd.Timedelta(0)).sum())
    return ties, inversions


# ── Automation dollar-ROI defaults ───────────────────────────────────────────
# Default fully-loaded FTE hourly rate used to convert hours_saved → dollar_roi
# in the automation insight.  Callers can override this by passing
# fte_hourly_rate to generate_insights().  $45/hr matches the US BLS median
# for administrative/clerical workers — a conservative anchor that under-sells
# rather than over-sells automation value.
DEFAULT_FTE_HOURLY_RATE: float = 45.0

# When there are at least this many variants per case, nearly every case is
# its own path and the "variants needed to cover 80%" count says nothing.
UNIQUE_PATH_SHARE: float = 0.5


def _fmt_dur(seconds):
    if seconds < 60:
        return f"{seconds:.0f}s"
    if seconds < 3600:
        return f"{seconds/60:.1f}m"
    if seconds < 86400:
        return f"{seconds/3600:.1f}h"
    return f"{seconds/86400:.1f}d"


def _cases_with_edge(df: pd.DataFrame, source: str, target: str) -> list:
    """Ids of the cases where ``target`` directly follows ``source``."""
    coded = _by_case_and_time(df) if len(df) else None
    if coded is not None:
        case, act, _, labels, _ = coded
        if source not in labels or target not in labels:
            return []
        hit = (act[:-1] == labels.index(source)) & (act[1:] == labels.index(target)) & (case[:-1] == case[1:])
        # Cases ascend in this order, so their codes come out as the old
        # walk met them.
        return _enc.column_codes(df, CASE_COL).sorted_uniques[np.unique(case[:-1][hit])].tolist()
    ordered = df[[CASE_COL, ACTIVITY_COL, TIMESTAMP_COL]].sort_values(
        [CASE_COL, TIMESTAMP_COL], kind="stable"
    )
    nxt = ordered.groupby(CASE_COL, sort=False)[ACTIVITY_COL].shift(-1)
    hit = (ordered[ACTIVITY_COL] == source) & (nxt == target)
    return ordered.loc[hit, CASE_COL].unique().tolist()


def generate_insights(engine, df: pd.DataFrame, fte_hourly_rate: float | None = None) -> dict:
    """Findings for a log; see ``_generate_insights`` for what they are.

    The dozen analyses behind them all start by turning the case and
    activity columns into codes. Inside ``shared(df)`` that happens once.
    """
    with _enc.shared(df):
        return _generate_insights(engine, df, fte_hourly_rate)


def _generate_insights(engine, df: pd.DataFrame, fte_hourly_rate: float | None = None) -> dict:
    """
    Run multiple analyses on the DataFrame and generate plain-language insights.

    Calls existing analysis methods and synthesises the results into actionable
    Insight dicts, sorted by severity (critical → warning → info).

    Args:
        engine: The mining engine instance.
        df: The event log DataFrame.
        fte_hourly_rate: Fully-loaded FTE cost per hour used to convert hours
            saved → dollar ROI in the automation insight.  If ``None``, falls
            back to ``DEFAULT_FTE_HOURLY_RATE`` ($45/hr).

    Returns:
        dict with keys: insights (list of insight dicts), summary (str)
    """
    _fte_rate = fte_hourly_rate if fte_hourly_rate is not None else DEFAULT_FTE_HOURLY_RATE
    insights: list[dict] = []

    # ── 1. Basic stats (used by many blocks below) ───────────────────────
    total_cases = _enc.nunique(df, CASE_COL)
    total_events = len(df)
    total_activities = _enc.nunique(df, ACTIVITY_COL)

    # An empty log has nothing to say. Running the blocks anyway produced a
    # critical "Low process conformance (0%)" alarm (A-207).
    if total_cases == 0:
        return {
            'insights': [],
            'summary': 'The log has no cases, so there is nothing to analyse.',
            'counts': {'findings': 0, 'needs_attention': 0, 'critical': 0, 'warning': 0, 'info': 0, 'performance': 0},
        }

    # Case durations — computed early so downstream blocks can reference it
    try:
        _span = _enc.case_span(df, CASE_COL, TIMESTAMP_COL)
        case_durations = (_span["max"] - _span["min"]).rename(TIMESTAMP_COL).dt.total_seconds()
        avg_case_duration = float(case_durations.mean()) if len(case_durations) > 0 else 0.0
    except Exception:
        case_durations = pd.Series(dtype=float)
        avg_case_duration = 0.0

    # Track results from early analyses so later blocks can cross-reference
    bottleneck_result: dict | None = None
    rework_result: dict | None = None
    overall_rework_rate = 0.0

    # ── 2. Bottleneck insights ───────────────────────────────────────────
    try:
        bottleneck_result = engine.run_bottleneck_analysis(df)
        bottlenecks = bottleneck_result.get('bottlenecks', [])
        # Return visits (a step reached after the case had ended) are never
        # flagged by the bottleneck service, so they can't lead here.
        critical = [b for b in bottlenecks if b.get('is_bottleneck')]
        if critical:
            worst = max(critical, key=lambda b: b.get('avg_duration', 0))
            avg_dur = worst['avg_duration']
            dur_str = _fmt_dur(avg_dur)
            median_all = sorted([
                b['avg_duration'] for b in bottlenecks
                if not b.get('return_visit') and b.get('step_role', 'work') == 'work'
            ])
            median_val = median_all[len(median_all) // 2] if median_all else avg_dur
            half_saved = avg_dur * 0.5

            # avg_duration is the gap from the previous event to this
            # activity: the wait for it plus the work on it.
            insights.append({
                'category': 'bottleneck',
                'severity': 'critical',
                'title': f'"{worst["activity"]}" is your biggest bottleneck',
                # Two durations side by side read better than a ratio like
                # "38365% longer" (U-004).
                'description': f'Cases take {dur_str} on average to get from the previous step to "{worst["activity"]}" (waiting plus work), against a median of {_fmt_dur(median_val)} across all activities.',
                'metric_value': avg_dur,
                'recommendation': f'Focus optimization efforts on "{worst["activity"]}". Find out how much of that time cases sit in a queue before it and how much is the work itself, then add capacity, automate or redesign the step.',
                'related_activities': [worst['activity']],
                'impact_estimate': f'Halving the time before "{worst["activity"]}" would save ~{_fmt_dur(half_saved)} per occurrence.',
                'support_cases': worst.get('cases', worst.get('frequency')),
            })

        if len(critical) > 1:
            insights.append({
                'category': 'bottleneck',
                'severity': 'warning',
                'title': f'{len(critical)} activities flagged as bottlenecks',
                'description': f'Cases take much longer than usual to reach {", ".join(b["activity"] for b in critical[:3])}.',
                'metric_value': len(critical),
                'recommendation': 'Prioritize the slowest bottleneck first, then work through the list.',
                'related_activities': [b['activity'] for b in critical[:5]],
                'support_cases': min(b.get('cases', b.get('frequency', 0)) for b in critical),
            })
    except Exception:
        pass

    # ── 3. Waiting time / handoff bottleneck ─────────────────────────────
    try:
        if bottleneck_result and avg_case_duration > 0:
            all_waits = bottleneck_result.get('waiting_times', [])
            # Time between visits is not a queue: leave it out here and
            # report it on its own below.
            # Waits before scheduled steps and moves between units (the
            # log's step roles) are not queues either.
            waiting_times = [
                w for w in all_waits
                if not w.get('return_visit') and w.get('step_role', 'work') == 'work'
            ]
            returns = [w for w in all_waits if w.get('return_visit')]
            if returns:
                top_return = max(returns, key=lambda w: w['avg_waiting'] * int(w.get('frequency') or 1))
                n_ret = int(top_return.get('cases') or top_return.get('frequency') or 0)
                insights.append({
                    'category': 'return_visit',
                    'severity': 'info',
                    'title': f'{RETURN_VISIT_LABEL}: "{top_return["source"]}" to "{top_return["target"]}"',
                    'description': (
                        f'{n_ret:,} of {total_cases:,} cases come back after "{top_return["source"]}", '
                        f'on average {_fmt_dur(top_return["avg_waiting"])} later. {RETURN_VISIT_NOTE}'
                    ),
                    'metric_value': top_return['avg_waiting'],
                    'recommendation': (
                        f'Treat "{top_return["target"]}" as a new visit. If fewer returns is the goal, look at '
                        f'what happens before "{top_return["source"]}", not at this gap.'
                    ),
                    'related_activities': [top_return['source'], top_return['target']],
                    'support_cases': n_ret,
                })
            if waiting_times:
                top_wait = waiting_times[0]  # already sorted desc by avg_waiting
                avg_wait = top_wait['avg_waiting']
                # Compare the wait with the duration of the cases that contain
                # this handoff, not the mean of all cases: an edge that only
                # slow cases take used to read "396% of total case duration"
                # (U-004, A-022). Waits between consecutive events don't
                # overlap, so this share can't pass 100%.
                affected = _cases_with_edge(df, top_wait['source'], top_wait['target'])
                n_affected = len(affected)
                total_wait = avg_wait * int(top_wait.get('frequency') or 1)
                affected_duration = float(case_durations.reindex(affected).sum()) if n_affected else 0.0
                wait_pct = min(100.0, total_wait / affected_duration * 100) if affected_duration > 0 else 0
                if wait_pct > 25 and n_affected:
                    sev = 'critical' if wait_pct > 50 else 'warning'
                    cases_word = 'case' if n_affected == 1 else 'cases'
                    insights.append({
                        'category': 'waiting_time',
                        'severity': sev,
                        'title': f'Cases wait longest between "{top_wait["source"]}" and "{top_wait["target"]}"',
                        'description': (
                            f'The handoff between these steps averages {_fmt_dur(avg_wait)}, '
                            f'{wait_pct:.0f}% of total case duration in the {n_affected:,} {cases_word} '
                            f'of {total_cases:,} that go through it. The worst case waited {_fmt_dur(top_wait["max_waiting"])}.'
                        ),
                        'metric_value': avg_wait,
                        'recommendation': f'This idle time is waiting, not processing. Check whether it comes from a queue building up, handoffs by email, or too little capacity at "{top_wait["target"]}".',
                        'related_activities': [top_wait['source'], top_wait['target']],
                        'impact_estimate': (
                            f'Cutting this wait in half would shorten '
                            f'{"that case" if n_affected == 1 else "each of those cases"} by about '
                            f'{_fmt_dur(total_wait / 2 / n_affected)}, and the average case by about '
                            f'{_fmt_dur(total_wait / 2 / max(total_cases, 1))}.'
                        ),
                        'support_cases': n_affected,
                    })
    except Exception:
        pass

    # ── 4. Variant insights ──────────────────────────────────────────────
    variant_result: dict | None = None
    try:
        variant_result = engine.run_variant_analysis(df)
        variants = variant_result.get('variants', [])
        total_variants = variant_result.get('total_variants', len(variants))
        if variants:
            top_coverage = variants[0].get('percentage', 0)
            # Nearly unique paths get their own plainer finding below.
            nearly_unique = total_cases > 0 and total_variants >= UNIQUE_PATH_SHARE * total_cases
            if top_coverage < 50 and not nearly_unique:
                insights.append({
                    'category': 'variant',
                    'severity': 'warning',
                    'title': 'Highly variable process',
                    'description': f'The most common execution path covers only {top_coverage:.1f}% of cases. There are {total_variants} unique variants.',
                    'metric_value': top_coverage,
                    'recommendation': 'High variability may indicate ad-hoc workarounds or lack of standardization. Review less common variants to see if they can be eliminated or standardized.',
                })
            elif total_variants == 1:
                insights.append({
                    'category': 'variant',
                    'severity': 'info',
                    'title': 'Perfectly standardized process',
                    'description': 'All cases follow the exact same execution path.',
                    'metric_value': 100.0,
                    'recommendation': 'Great consistency! Monitor for future deviations.',
                })

            if len(variants) >= 2:
                # Compare the slowest variant with the median variant, not
                # the fastest: the fastest is often a one-case path of a few
                # minutes, which made "a 103075.7x difference". The ratio is
                # only spelled out while it reads as a plain number.
                timed = [float(v.get('avg_duration') or 0) for v in variants if (v.get('avg_duration') or 0) > 0]
                slow = max(timed, default=0.0)
                typical = float(np.median(timed)) if timed else 0.0
                if typical > 0 and slow / typical > 3:
                    ratio = slow / typical
                    if ratio < 10:
                        times = f'{ratio:.1f} times as long'
                    elif ratio < 100:
                        times = f'{ratio:.0f} times as long'
                    else:
                        times = 'over 100 times as long'
                    insights.append({
                        'category': 'duration',
                        'severity': 'warning',
                        'title': 'Large duration spread between variants',
                        'description': (
                            f'The slowest variant takes {_fmt_dur(slow)} on average, against '
                            f'{_fmt_dur(typical)} for the median variant, {times}.'
                        ),
                        'metric_value': min(ratio, 100.0),
                        'recommendation': 'Investigate what causes slower variants. They may involve additional approval steps, rework, or waiting times.',
                    })
    except Exception:
        pass

    # ── 5. Happy path narrative ──────────────────────────────────────────
    try:
        if variant_result:
            variants = variant_result.get('variants', [])
            if len(variants) >= 3:
                happy = variants[0]
                happy_dur = happy.get('avg_duration') or 0
                happy_pct = happy.get('percentage', 0)
                happy_acts = happy.get('activities', [])
                if happy_dur > 0 and happy_pct >= 20:
                    # Weighted avg duration of non-happy variants
                    other_total_cases = 0
                    other_weighted_dur = 0.0
                    for v in variants[1:]:
                        vc = _vcount(v)
                        vd = v.get('avg_duration') or 0
                        other_total_cases += vc
                        other_weighted_dur += vc * vd
                    other_avg_dur = (other_weighted_dur / other_total_cases) if other_total_cases > 0 else 0
                    extra_time = other_avg_dur - happy_dur
                    if extra_time > 0 and other_total_cases > 0:
                        deviating_pct = 100 - happy_pct
                        # If 50% of deviating cases followed the happy path
                        saved_per_case = (extra_time * 0.5 * (deviating_pct / 100))
                        path_str = ' → '.join(happy_acts[:6])
                        if len(happy_acts) > 6:
                            path_str += ' → …'
                        insights.append({
                            'category': 'variant',
                            'severity': 'info',
                            'title': f'Happy path completes in {_fmt_dur(happy_dur)}; detours add {_fmt_dur(extra_time)} on average',
                            'description': f'The most common path ({path_str}) covers {happy_pct:.0f}% of cases and completes in {_fmt_dur(happy_dur)}. The remaining {deviating_pct:.0f}% follow {len(variants) - 1} other variants averaging {_fmt_dur(other_avg_dur)}.',
                            'metric_value': extra_time,
                            'recommendation': f'Investigate what causes cases to deviate from the happy path. Standardizing more cases to the main path could significantly reduce cycle time.',
                            'related_activities': happy_acts[:5],
                            'impact_estimate': f'If 50% of deviating cases followed the happy path, avg case duration would drop by ~{_fmt_dur(saved_per_case)}.',
                        })
    except Exception:
        pass

    # ── 6. Rework insights ───────────────────────────────────────────────
    try:
        rework_result = engine.get_rework(df)
        overall_rework_rate = rework_result.get('overall_rework_rate', 0)
        if overall_rework_rate > 20:
            rework_acts = sorted(
                rework_result.get('activities', []), key=lambda a: -(a.get('cases_with_rework') or 0),
            )
            worst_rework = max(rework_acts, key=lambda a: a.get('rework_rate', 0)) if rework_acts else None
            insights.append({
                'category': 'rework',
                'severity': 'critical' if overall_rework_rate > 40 else 'warning',
                'title': f'{overall_rework_rate:.0f}% of cases involve rework',
                'description': (
                    f'{rework_result.get("cases_with_rework", 0)} out of {total_cases} cases have at least one repeated activity.'
                    + (f' The most reworked activity is "{worst_rework["activity"]}" ({worst_rework["rework_rate"]:.0f}% rework rate).' if worst_rework else '')
                ),
                'metric_value': overall_rework_rate,
                'recommendation': 'Rework often indicates errors, incomplete work, or unclear requirements. Investigate the root cause of repeated activities and consider adding quality checks earlier in the process.',
                'related_activities': [a['activity'] for a in rework_acts[:3]] if rework_acts else None,
                'support_cases': int(rework_result.get('cases_with_rework', 0) or 0),
            })

        # Steps repeated by design are not rework (evidence_rules rule 3).
        routine = rework_result.get('routine_repeats') or []
        if routine:
            names = [str(a['activity']) for a in routine]
            shown = ', '.join(f'"{n}"' for n in names[:4])
            n_rout = max(int(a.get('cases_with_rework') or 0) for a in routine)
            insights.append({
                'category': 'routine_repeat',
                'severity': 'info',
                'title': f'{ROUTINE_REPEAT_LABEL}: {", ".join(names[:3])}',
                'description': (
                    f'{shown} {"is" if len(names) == 1 else "are"} done several times in most cases, spread over '
                    'the case, so they are not counted as rework. With them, '
                    f'{rework_result.get("overall_rework_rate_with_routine", overall_rework_rate):.0f}% of cases '
                    f'would count as rework instead of {overall_rework_rate:.0f}%.'
                ),
                'metric_value': len(names),
                'recommendation': 'If these repeats are not planned in your process, count them on the rework page.',
                'related_activities': names[:5],
                'support_cases': n_rout,
            })

        self_loops = rework_result.get('self_loops', [])
        if self_loops:
            insights.append({
                'category': 'rework',
                'severity': 'info',
                'title': f'{len(self_loops)} self-loop{"s" if len(self_loops) != 1 else ""} detected',
                'description': f'Activities that immediately repeat: {", ".join(s["activity"] for s in self_loops[:3])}.',
                'metric_value': len(self_loops),
                'recommendation': 'Self-loops may indicate retry behavior, data entry corrections, or system issues.',
                'related_activities': [s['activity'] for s in self_loops[:5]],
            })
    except Exception:
        pass

    # ── 7. Conformance insights ──────────────────────────────────────────
    # Conformance discovers a model + replays the whole log (seconds on a large
    # log). Insights is a fast at-a-glance overview, so skip this one on very
    # large logs — the dedicated Conformance page still computes it on demand.
    try:
        if len(df) > 150_000:
            raise RuntimeError("large log — skip conformance in quick insights")
        conf_result = engine.run_conformance(df)
        fitness = conf_result.get('fitness', 1.0)
        if fitness < 0.8 and conf_result.get('total_cases', total_cases):
            conformant = conf_result.get('conformant_cases', 0)
            total = conf_result.get('total_cases', total_cases)
            dev_pct = ((total - conformant) / total * 100) if total > 0 else 0
            insights.append({
                'category': 'conformance',
                'severity': 'critical' if fitness < 0.6 else 'warning',
                'title': f'Low process conformance ({fitness*100:.0f}%)',
                'description': f'{dev_pct:.0f}% of cases deviate from the expected process model. {len(conf_result.get("deviations", []))} individual deviations detected.',
                'metric_value': fitness,
                'recommendation': 'Review the most common deviations. They may indicate training gaps, system workarounds, or legitimate process exceptions that should be modeled.',
            })
    except Exception:
        pass

    # ── 8. Resource concentration ────────────────────────────────────────
    try:
        if RESOURCE_COL in df.columns:
            _grp, _plain = _enc.groupby(df, [ACTIVITY_COL, RESOURCE_COL])
            resource_activity = _plain(_grp.size()).reset_index(name='count')
            _grp, _plain = _enc.groupby(df, ACTIVITY_COL)
            activity_totals = _plain(_grp.size()).reset_index(name='total')
            merged = resource_activity.merge(activity_totals, on=ACTIVITY_COL)
            merged['pct'] = merged['count'] / merged['total'] * 100
            concentrated = merged[merged['pct'] > 60].sort_values('pct', ascending=False)
            if len(concentrated) > 0:
                top = concentrated.iloc[0]
                insights.append({
                    'category': 'resource',
                    'severity': 'warning',
                    'title': f'Resource concentration on "{top[ACTIVITY_COL]}"',
                    'description': f'Resource "{top[RESOURCE_COL]}" handles {top["pct"]:.0f}% of all "{top[ACTIVITY_COL]}" events. This creates a single point of failure.',
                    'metric_value': top['pct'],
                    'recommendation': f'Cross-train additional resources on "{top[ACTIVITY_COL]}" to reduce dependency and improve resilience.',
                    'related_activities': [top[ACTIVITY_COL]],
                })
    except Exception:
        pass

    # ── 9. Automation opportunity ────────────────────────────────────────
    try:
        if bottleneck_result:
            bottlenecks = bottleneck_result.get('bottlenecks', [])
            critical_names = {b['activity'] for b in bottlenecks if b.get('is_bottleneck')}
            avg_freq = total_events / max(total_activities, 1)
            candidates = [
                b for b in bottlenecks
                if b.get('avg_duration', 999) < 300
                and b.get('frequency', 0) > avg_freq
                and b['activity'] not in critical_names
            ]
            if candidates:
                best = max(candidates, key=lambda b: b.get('frequency', 0))
                freq = best['frequency']
                dur = best['avg_duration']
                hours_saved = (freq * dur) / 3600
                dollar_roi = hours_saved * _fte_rate
                insights.append({
                    'category': 'automation',
                    'severity': 'info',
                    'title': f'"{best["activity"]}" is a strong automation candidate',
                    'description': f'This activity occurs {freq:,} times with an average duration of {_fmt_dur(dur)}. It runs often, is simple, and takes a lot of staff time.',
                    'metric_value': hours_saved,
                    'dollar_roi': round(dollar_roi, 2),
                    'fte_hourly_rate_used': _fte_rate,
                    'recommendation': f'Activities like this are well-suited for RPA or workflow automation. Automating "{best["activity"]}" at current frequency would free up substantial capacity.',
                    'related_activities': [best['activity']],
                    'impact_estimate': (
                        f'Estimated {hours_saved:.1f} hours saved per period ({freq:,} occurrences × {_fmt_dur(dur)}) '
                        f'≈ ${dollar_roi:,.0f} at ${_fte_rate:.0f}/hr FTE rate.'
                    ),
                })
    except Exception:
        pass

    # ── 10. Batch processing insight ─────────────────────────────────────
    try:
        # The batches come sorted, most cases first, so the first one is
        # the one max() by cases would pick.
        batch_result = engine.get_batches(df, top=1)
        batches = batch_result.get('batches', [])
        if batches:
            biggest = max(batches, key=lambda b: b.get('num_cases', 0))
            sev = 'warning' if biggest.get('num_cases', 0) > 20 else 'info'
            insights.append({
                'category': 'batch',
                'severity': sev,
                'title': f'Batch processing detected on "{biggest["activity"]}"',
                'description': f'Resource "{biggest.get("resource", "unknown")}" processes "{biggest["activity"]}" in {biggest.get("batch_type", "simultaneous")} batches, with up to {biggest["num_cases"]} cases at once.',
                'metric_value': biggest['num_cases'],
                'recommendation': 'Batching can hide individual case delays. Consider whether batch sizes are intentional or caused by queue buildup.',
                'related_activities': [biggest['activity']],
            })
    except Exception:
        pass

    # ── 11. Concurrent case load ─────────────────────────────────────────
    # max_overlap / avg_overlap are cases open at the same time (peak and
    # time-weighted average), not pm4py's per-case overlap counts (A-208).
    try:
        overlap_result = engine.get_case_overlap(df)
        max_overlap = overlap_result.get('max_overlap', 0)
        avg_overlap = overlap_result.get('avg_overlap', 0)
        if avg_overlap > 0 and max_overlap > 5 * avg_overlap:
            ratio = max_overlap / avg_overlap
            insights.append({
                'category': 'workload',
                'severity': 'warning',
                'title': f'Peak concurrent load reaches {ratio:.1f}x the average',
                'description': f'On average {avg_overlap:.1f} cases are open at the same time, but at the peak {max_overlap} are. This workload spike likely contributes to bottlenecks and waiting times.',
                'metric_value': max_overlap,
                'recommendation': 'Investigate whether these spikes are predictable (e.g., month-end). If so, pre-emptive resource allocation or case prioritization could smooth throughput.',
            })
    except Exception:
        pass

    # ── 12. Root cause attribute correlation ─────────────────────────────
    try:
        extra_cols = [c for c in df.columns if c not in {CASE_COL, ACTIVITY_COL, TIMESTAMP_COL, RESOURCE_COL}]
        if extra_cols:
            rc_result = engine.run_root_cause_analysis(df)
            factors = rc_result.get('factors', [])
            for factor in factors[:1]:  # top factor only
                dur_affected = factor.get('avg_duration_affected', 0)
                dur_normal = factor.get('avg_duration_normal', 0)
                case_count = factor.get('case_count', 0)
                if dur_normal > 0 and case_count >= 10:
                    ratio = dur_affected / dur_normal
                    if ratio > 1.5:
                        diff = dur_affected - dur_normal
                        insights.append({
                            'category': 'root_cause',
                            'severity': 'critical' if ratio > 2 else 'warning',
                            'title': f'Cases with "{factor["attribute"]} = {factor["value"]}" take {ratio:.1f}x longer',
                            'description': f'The {case_count} cases where {factor["attribute"]} is "{factor["value"]}" average {_fmt_dur(dur_affected)}, versus {_fmt_dur(dur_normal)} for all other cases, {_fmt_dur(diff)} longer.',
                            'metric_value': ratio,
                            'recommendation': f'This attribute strongly predicts slow cases. Look at what is different about "{factor["value"]}", such as staffing, data quality or the way the work is done.',
                            'impact_estimate': f'~{_fmt_dur(diff)} extra per case, affecting {case_count} cases.',
                            'support_cases': int(case_count),
                        })
    except Exception:
        pass

    # ── 13. Temporal deviation ───────────────────────────────────────────
    try:
        tp_result = engine.get_temporal_profile(df)
        profiles = tp_result.get('profiles', [])
        deviations = tp_result.get('deviations', [])

        # Find highest coefficient of variation
        if profiles:
            best_cv = None
            for p in profiles:
                mean = p.get('mean', 0)
                stdev = p.get('stdev', 0)
                if mean > 0:
                    cv = stdev / mean
                    if best_cv is None or cv > best_cv[0]:
                        best_cv = (cv, p)
            if best_cv and best_cv[0] > 1.0:
                cv_val, p = best_cv
                insights.append({
                    'category': 'timing_anomaly',
                    'severity': 'warning',
                    'title': f'Transition from "{p["source"]}" to "{p["target"]}" is highly unpredictable',
                    'description': f'This step averages {_fmt_dur(p["mean"])} but has a standard deviation of {_fmt_dur(p["stdev"])} (CV = {cv_val:.1f}). Some cases fly through in minutes; others take days.',
                    'metric_value': cv_val,
                    'recommendation': f'High variance suggests no consistent process for handling this step. Investigate whether routing rules, resource availability, or case complexity drive the spread.',
                    'related_activities': [p['source'], p['target']],
                })

        # Deviation count
        if deviations:
            dev_count = len(deviations)
            insights.append({
                'category': 'timing_anomaly',
                'severity': 'info' if dev_count < 50 else 'warning',
                'title': f'{dev_count} case{"s have" if dev_count != 1 else " has"} timing anomalies',
                'description': f'{dev_count} case{"s show" if dev_count != 1 else " shows"} at least one activity transition that took more than 2 standard deviations from the expected time, so it was unusually fast or unusually slow.',
                'metric_value': dev_count,
                'recommendation': 'Review these cases for missed steps, data entry delays, or exceptional handling that inflated timestamps.',
            })
    except Exception:
        pass

    # ── 14. Resource cross-perspective: rework by resource ────────────────
    try:
        if RESOURCE_COL in df.columns and rework_result and overall_rework_rate > 0:
            cases_with_rework_set = set()
            for act in rework_result.get('activities', []):
                for cid in act.get('case_ids', []):
                    cases_with_rework_set.add(cid)
            if not cases_with_rework_set:
                # Derive from df: cases where any activity appears >1 time
                cases_with_rework_set = _rework_case_ids(df, rework_result)

            if cases_with_rework_set:
                worst_resource = None
                worst_ratio = 0
                for resource, n_cases_of, rework_count in _rework_by_primary_resource(df, cases_with_rework_set):
                    if n_cases_of < 10:
                        continue
                    rate = (rework_count / n_cases_of) * 100
                    ratio = rate / overall_rework_rate if overall_rework_rate > 0 else 0
                    if ratio > worst_ratio:
                        worst_ratio = ratio
                        worst_resource = (resource, n_cases_of, rate, rework_count)

                if worst_resource and worst_ratio > 2:
                    res_name, res_cases, res_rate, res_rework = worst_resource
                    excess = res_rework - int(res_cases * overall_rework_rate / 100)
                    insights.append({
                        'category': 'resource',
                        'severity': 'warning',
                        'title': f'"{res_name}" has {worst_ratio:.1f}x the average rework rate',
                        'description': f'"{res_name}" handles {res_cases} cases with a {res_rate:.0f}% rework rate, compared to the process average of {overall_rework_rate:.0f}%. This may indicate a training issue or systematically harder case assignment.',
                        'metric_value': res_rate,
                        'recommendation': f'Investigate whether "{res_name}" handles a specific type of complex case, or whether targeted training would reduce rework.',
                        'impact_estimate': f'If this resource matched the average rate, ~{excess} rework incidents per period would be eliminated.',
                    })
    except Exception:
        pass

    # ── 15. Cost insights (conditional on COST_COL) ──────────────────────
    try:
        if COST_COL in df.columns:
            total_cost = df[COST_COL].sum()
            if total_cost > 0 and rework_result:
                # Rework cost: derive cases with rework
                rework_case_ids = _rework_case_ids(df, rework_result)
                _grp, _plain = _enc.groupby(df, CASE_COL)
                case_costs = _plain(_grp[COST_COL].sum())
                rework_cost = float(case_costs[case_costs.index.isin(rework_case_ids)].sum())
                rework_pct = (rework_cost / total_cost * 100) if total_cost > 0 else 0
                if rework_pct > 10:
                    avg_cost_rework = float(case_costs[case_costs.index.isin(rework_case_ids)].mean())
                    avg_cost_normal = float(case_costs[~case_costs.index.isin(rework_case_ids)].mean())
                    insights.append({
                        'category': 'cost',
                        'severity': 'warning',
                        'title': f'Rework accounts for {rework_pct:.0f}% of total cost',
                        'description': f'Cases with rework have an average cost of {avg_cost_rework:,.0f}, versus {avg_cost_normal:,.0f} for cases without rework, a {((avg_cost_rework / max(avg_cost_normal, 1)) - 1) * 100:.0f}% premium.',
                        'metric_value': rework_pct,
                        'recommendation': 'Reducing rework would directly lower costs. Target the activities with the highest rework rates for quality improvements.',
                        'impact_estimate': f'Eliminating rework could save up to {rework_cost:,.0f} in cost.',
                    })
    except Exception:
        pass

    # ── 16. Case duration insight (informational) ────────────────────────
    try:
        if avg_case_duration > 0 and len(case_durations) > 0:
            insights.append({
                'category': 'performance',
                'severity': 'info',
                'title': f'Average case takes {_fmt_dur(avg_case_duration)}',
                'description': f'Cases range from {_fmt_dur(case_durations.min())} to {_fmt_dur(case_durations.max())}. Median is {_fmt_dur(case_durations.median())}.',
                'metric_value': avg_case_duration,
                'recommendation': None,
            })
    except Exception:
        pass

    # ── 17. Long tail of slow cases (P90/P50 ratio) ──────────────────────
    # A few extreme outlier cases can distort every downstream metric.
    # Surface them separately so users can investigate stuck / abandoned
    # cases instead of writing off the whole process as "slow".
    try:
        if len(case_durations) >= 20:
            p50 = float(case_durations.quantile(0.5))
            p90 = float(case_durations.quantile(0.9))
            p99 = float(case_durations.quantile(0.99))
            if p50 > 0 and (p90 / p50) > 4:
                pct_over_p90 = int((case_durations > p90).sum())
                insights.append({
                    'category': 'duration',
                    'severity': 'warning' if p90 / p50 > 8 else 'info',
                    'title': f'Long tail: slowest 10% of cases take {p90/p50:.1f}x the median',
                    'description': (
                        f'Median case finishes in {_fmt_dur(p50)}; the 90th percentile is {_fmt_dur(p90)} '
                        f'and the 99th percentile reaches {_fmt_dur(p99)}. {pct_over_p90} cases exceed the P90 threshold.'
                    ),
                    'metric_value': p90 / p50,
                    'recommendation': 'Look at the slowest cases one by one. They are often stuck on a single step, waiting for an outside approval, or abandoned. Eliminating the tail is usually cheaper than speeding up the median.',
                })
    except Exception:
        pass

    # ── 18. Off-hours / weekend work ─────────────────────────────────────
    # Operational work happening outside normal business hours usually
    # means on-call, emergency escalation, or batch scripts running at
    # night. Either way, it's worth knowing how much of the process
    # actually runs off-hours.
    try:
        if str(df[TIMESTAMP_COL].dtype) in ('datetime64[ns]', 'datetime64[ns, UTC]'):
            # Hour and weekday in UTC straight from the nanoseconds.
            ns = df[TIMESTAMP_COL].to_numpy(dtype='datetime64[ns]').view('int64')
            ts = ns[ns != np.iinfo(np.int64).min]
            hour = (ts // 3_600_000_000_000) % 24
            dow = (ts // 86_400_000_000_000 + 3) % 7  # 0 = Mon; day 0 was a Thursday
        else:
            ts = pd.to_datetime(df[TIMESTAMP_COL], errors='coerce').dropna()
            if len(ts) > 50:
                if getattr(ts.dt, 'tz', None) is not None:
                    ts = ts.dt.tz_convert('UTC').dt.tz_localize(None)
                hour = ts.dt.hour
                dow = ts.dt.dayofweek  # 0 = Mon
        if len(ts) > 50:
            off_hours = ((hour < 7) | (hour >= 19)).sum()
            weekend = (dow >= 5).sum()
            total = len(ts)
            off_pct = (off_hours / total) * 100
            wk_pct = (weekend / total) * 100
            if off_pct >= 20:
                insights.append({
                    'category': 'workload',
                    'severity': 'warning' if off_pct >= 40 else 'info',
                    'title': f'{off_pct:.0f}% of events happen outside business hours',
                    'description': (
                        f'{int(off_hours):,} of {total:,} events land between 7pm and 7am. '
                        f'{wk_pct:.0f}% land on a weekend.'
                    ),
                    'metric_value': off_pct,
                    'recommendation': 'Off-hours activity usually means on-call work, batch jobs, or SLA escalations. Decide whether this is an automation pattern to keep or an overtime pattern to eliminate.',
                })
    except Exception:
        pass

    # ── 19. Unusual start / end activities ───────────────────────────────
    # Healthy processes almost always start with one of a small set of
    # entry activities. A case that starts mid-process often means
    # missing upstream events or an incomplete extraction.
    try:
        starts, ends = _start_end_counts(df)
        if total_cases >= 20 and len(starts) > 0:
            top_start = starts.iloc[0]
            top_start_pct = (top_start / total_cases) * 100
            distinct_starts = int((starts > 0).sum())
            if distinct_starts > 3 and top_start_pct < 60:
                insights.append({
                    'category': 'structure',
                    'severity': 'warning',
                    'title': f'{distinct_starts} different activities kick off cases',
                    'description': (
                        f'Only {top_start_pct:.0f}% of cases start with the most common entry point '
                        f'("{starts.idxmax()}"). The remaining cases begin with {distinct_starts - 1} other activities.'
                    ),
                    'metric_value': float(distinct_starts),
                    'recommendation': 'Multiple start points usually mean (a) the log is incomplete (missing initial events) or (b) the process has several legitimate triggers. If the first, fix extraction; if the second, document each entry path.',
                })
        if total_cases >= 20 and len(ends) > 0:
            top_end_pct = (ends.iloc[0] / total_cases) * 100
            if top_end_pct < 50 and int((ends > 0).sum()) > 5:
                insights.append({
                    'category': 'structure',
                    'severity': 'warning',
                    'title': f'Cases end in {int((ends > 0).sum())} different activities',
                    'description': (
                        f'The most common end state ("{ends.idxmax()}") covers only {top_end_pct:.0f}% of cases. '
                        'Many cases may be abandoning, escalating, or terminating early.'
                    ),
                    'metric_value': float(int((ends > 0).sum())),
                    'recommendation': 'Look at the less common end activities. They often flag abandonments, returns, or unhappy-path exits that deserve their own follow-up.',
                })
    except Exception:
        pass

    # ── 20. Variant Pareto concentration ─────────────────────────────────
    # Standardised processes usually obey a ~Pareto distribution: a
    # handful of variants cover most cases. We've already covered the
    # top-1 coverage case above; this block looks at the broader shape.
    try:
        if variant_result:
            variants = variant_result.get('variants', [])
            tv = variant_result.get('total_variants', len(variants))
            if tv >= 5 and total_cases > 0 and tv >= UNIQUE_PATH_SHARE * total_cases:
                # Nearly every case is its own variant: a coverage count
                # would only restate that, so say it plainly.
                insights.append({
                    'category': 'variant',
                    'severity': 'warning',
                    'title': f'Almost every case takes its own path, {tv:,} variants for {total_cases:,} cases',
                    'description': (
                        f'{tv:,} different paths for {total_cases:,} cases. The most common one covers '
                        f'{_vcount(variants[0]) if variants else 0:,} cases. Variants are too spread out to compare '
                        'one by one, so look at the map or group cases by an attribute instead.'
                    ),
                    'metric_value': tv / total_cases,
                    'recommendation': 'Hide rare steps on the map, or filter by a case attribute, to find the paths most cases share.',
                })
            elif tv >= 5 and total_cases > 0:
                # How many variants to cover 80% of cases?
                covered = 0
                needed = 0
                target = total_cases * 0.8
                for v in variants:
                    covered += _vcount(v)
                    needed += 1
                    if covered >= target:
                        break
                concentration = needed / tv
                if covered >= target and concentration > 0.6:
                    insights.append({
                        'category': 'variant',
                        'severity': 'warning',
                        'title': f'No dominant path, {needed:,} variants needed to cover 80% of cases',
                        'description': (
                            f'Out of {tv:,} variants, the {needed:,} most common cover 80% of cases. '
                            'A well-standardised process usually needs 20% of variants to cover 80% of cases.'
                        ),
                        'metric_value': concentration,
                        'recommendation': 'A long, flat variant distribution signals ad-hoc process execution. Look for the common subsequences that appear across many variants and turn them into a documented happy path.',
                    })
    except Exception:
        pass

    # ── 21. Four-eyes principle compliance ───────────────────────────────
    # Generic four-eyes check: does any resource ever both request and
    # approve within the same case? We scan activity names for common
    # request/approve pairs so this works without explicit configuration.
    # If there's no `org:resource` column we skip entirely.
    try:
        if RESOURCE_COL in df.columns:
            _ac = _enc.column_codes(df, ACTIVITY_COL)
            _names = _ac.uniques if _ac is not None else df[ACTIVITY_COL].dropna().unique()
            acts_lower = {str(a).lower(): str(a) for a in _names}
            req_acts = [orig for low, orig in acts_lower.items() if 'request' in low or 'submit' in low or 'create' in low]
            app_acts = [orig for low, orig in acts_lower.items() if 'approve' in low or 'sign' in low or 'authorize' in low]
            if req_acts and app_acts:
                res = engine.check_four_eyes(df, req_acts[0], app_acts[0])
                violations = res.get('violating_cases', 0)
                total = res.get('total_cases', total_cases) or 1
                viol_pct = (violations / total) * 100
                if violations > 0:
                    insights.append({
                        'category': 'compliance',
                        'severity': 'critical' if viol_pct > 5 else 'warning',
                        'title': f'Four-eyes violations: {violations} case{"s" if violations != 1 else ""}',
                        'description': (
                            f'{violations} of {total} cases ({viol_pct:.1f}%) have the same resource performing both '
                            f'"{req_acts[0]}" and "{app_acts[0]}", which breaks segregation of duties.'
                        ),
                        'metric_value': float(violations),
                        'recommendation': f'Enforce role separation in your workflow so the person requesting "{req_acts[0]}" cannot approve it. Each violation is an audit finding waiting to happen.',
                        'related_activities': [req_acts[0], app_acts[0]],
                        'support_cases': int(violations),
                    })
    except Exception:
        pass

    # ── 22. Concept drift (split-half comparison) ────────────────────────
    # Processes change over time — new variants appear, old ones die,
    # timing shifts. Split the log in half chronologically and compare
    # first-half vs second-half avg case duration. If the delta is
    # large it's worth flagging because most downstream analysis treats
    # the log as stationary.
    #
    # Cases that started shortly before the extract ends are still open:
    # their "duration" is only the part seen so far, which made a
    # stationary process look faster in the second half (A-206). Only
    # cases that started at least a typical case length (the 95th
    # percentile of first-half durations) before the end take part.
    try:
        if len(case_durations) >= 40:
            # Cases by start time, in the order sort_values() puts them.
            # ``by_start[k]`` is the row of the k-th case in case_durations,
            # which has the cases in the same order as the span table; that
            # saves looking a million case ids up three times.
            _first_seen = _enc.case_span(df, CASE_COL, TIMESTAMP_COL)["min"]
            by_start = _first_seen.array.argsort()
            case_starts = pd.Series(_first_seen.array.take(by_start))
            log_end = df[TIMESTAMP_COL].max()
            settle = float(case_durations.iloc[by_start[: len(case_starts) // 2]].quantile(0.95))
            settled = case_starts[case_starts <= log_end - pd.Timedelta(seconds=settle)]
            if len(settled) >= 40:
                midpoint = settled.iloc[len(settled) // 2]
                earlier = by_start[settled.index[(settled <= midpoint).to_numpy()].to_numpy()]
                later = by_start[settled.index[(settled > midpoint).to_numpy()].to_numpy()]
            else:
                earlier = later = by_start[:0]
            if len(earlier) > 10 and len(later) > 10:
                dur_early = float(case_durations.iloc[earlier].mean())
                dur_late = float(case_durations.iloc[later].mean())
                if dur_early > 0 and dur_late > 0:
                    drift = (dur_late - dur_early) / dur_early
                    if abs(drift) > 0.3:  # 30% shift
                        direction = 'slower' if drift > 0 else 'faster'
                        left_out = len(case_starts) - len(settled)
                        insights.append({
                            'category': 'drift',
                            'severity': 'warning' if abs(drift) > 0.5 else 'info',
                            'title': f'Process is getting {direction} over time',
                            'description': (
                                f'Cases in the second half of the log average {_fmt_dur(dur_late)}, '
                                f'compared to {_fmt_dur(dur_early)} in the first half, a {abs(drift)*100:.0f}% shift. '
                                f'The {left_out} case{"s" if left_out != 1 else ""} that started within '
                                f'{_fmt_dur(settle)} of the end of the log are left out, since they may still be open.'
                            ),
                            'metric_value': drift,
                            'recommendation': 'Concept drift means the mining results mix two different process realities. Consider re-running the analyses on the later half only to see what the current process actually looks like.',
                        })
    except Exception:
        pass

    # ── 23. Data-quality timestamp problems ──────────────────────────────
    # Ties (multiple events at the same timestamp) and inversions
    # (earlier timestamp after a later one in the same case) corrupt
    # every downstream ordering. We report a quick count so users know
    # their log needs repair before trusting the mining output.
    try:
        ts = pd.to_datetime(df[TIMESTAMP_COL], errors='coerce')
        if ts.notna().sum() > 0:
            # Ties: two events in the same case at the same timestamp.
            # Inversions: only visible if the frame kept the file's row order.
            # The loader sorts each case by timestamp, so on a loaded log this
            # is 0 and the file order is checked by the data quality report
            # instead (A-215). Don't claim "0 out of order" from it.
            ties, inversions = _ties_and_inversions(df, ts)
            if ties + inversions > 0 and (ties + inversions) / max(len(ts), 1) > 0.01:
                pct = (ties + inversions) / max(len(ts), 1) * 100
                insights.append({
                    'category': 'data_quality',
                    'severity': 'warning' if pct > 5 else 'info',
                    'title': f'Timestamp issues affect {pct:.1f}% of events',
                    'description': (
                        f'{ties:,} events share a timestamp with the previous event in the same case'
                        + (f', and {inversions:,} events appear out of chronological order.' if inversions else '.')
                        + ' The data quality report lists events that are out of order in the source file.'
                    ),
                    'metric_value': pct,
                    'recommendation': 'Run the timestamp-repair tool from the event log settings before trusting ordering-sensitive analyses (EFG, bottlenecks, temporal profile).',
                })
    except Exception:
        pass

    # ── 24. Activity coverage by resource group ──────────────────────────
    # If a single resource group handles a wildly disproportionate
    # share of the total workload, that's a capacity risk.
    try:
        if RESOURCE_COL in df.columns and (
            _enc.column_codes(df, RESOURCE_COL) is not None or df[RESOURCE_COL].notna().sum() > 0
        ):
            res_counts = _enc.value_counts(df, RESOURCE_COL)
            if len(res_counts) >= 3:
                top_share = res_counts.iloc[0] / res_counts.sum() * 100
                if top_share > 40:
                    insights.append({
                        'category': 'resource',
                        'severity': 'warning' if top_share > 60 else 'info',
                        'title': f'"{res_counts.index[0]}" handles {top_share:.0f}% of all events',
                        'description': (
                            f'Out of {len(res_counts)} resources, the top one is responsible for '
                            f'{int(res_counts.iloc[0]):,} of {int(res_counts.sum()):,} events.'
                        ),
                        'metric_value': top_share,
                        'recommendation': 'A single resource carrying most of the work is a single point of failure. Check whether this is a shared service account (normal) or a real person (capacity risk).',
                    })
    except Exception:
        pass

    # ── 25. Rare but slow variants (frequency-weighted impact) ───────────
    # A variant that only appears in 2% of cases but takes 10× longer
    # than the median drags the overall avg badly. Surface the worst
    # offender so it gets investigated.
    try:
        if variant_result:
            variants = variant_result.get('variants', [])
            if len(variants) >= 5:
                median_dur = float(pd.Series([
                    v.get('avg_duration') or 0 for v in variants if v.get('avg_duration')
                ]).median())
                worst_rare = None
                worst_score = 0.0
                for v in variants:
                    pct = v.get('percentage', 0)
                    dur = v.get('avg_duration') or 0
                    if pct < 10 and dur > 0 and median_dur > 0 and dur / median_dur > 3:
                        # Score by total wasted time
                        score = _vcount(v) * (dur - median_dur)
                        if score > worst_score:
                            worst_score = score
                            worst_rare = v
                if worst_rare:
                    ratio = (worst_rare.get('avg_duration') or 0) / max(median_dur, 1)
                    cc = _vcount(worst_rare)
                    insights.append({
                        'category': 'variant',
                        'severity': 'warning',
                        'title': f'Rare variant {ratio:.1f}x slower than the median',
                        'description': (
                            f'A variant covering only {worst_rare.get("percentage", 0):.1f}% of cases ({cc} cases) '
                            f'averages {_fmt_dur(worst_rare.get("avg_duration") or 0)}, '
                            f'{ratio:.1f}x the median variant.'
                        ),
                        'metric_value': ratio,
                        'recommendation': 'Rare-but-slow variants are usually exception-handling paths. Check whether they deserve their own SLA or can be eliminated by fixing the upstream trigger.',
                        'related_activities': (worst_rare.get('activities') or [])[:5],
                        'impact_estimate': f'Eliminating this variant would save ~{_fmt_dur(worst_score / max(cc, 1))} per affected case.',
                        'support_cases': cc,
                    })
    except Exception:
        pass

    # ── Severity needs enough cases (app.services.evidence_rules) ────────
    # A finding without its own case count rests on the whole log.
    for ins in insights:
        support = ins.pop('support_cases', None)
        support = total_cases if support is None else int(support)
        sev, label = calibrate_severity(ins['severity'], support, total_cases)
        ins['severity'] = sev
        ins['cases'] = support
        if label:
            ins['sample_label'] = label
            if f"{support:,} case" not in ins['description']:
                ins['description'] = f"{ins['description']} {label}"
        # A saving needs the same sample as a warning. "Would save ~227 days
        # per affected case" on 2 cases is a guess, not an estimate.
        if ins.get('impact_estimate') and max_severity(support, total_cases) == 'info':
            word = 'case' if support == 1 else 'cases'
            ins['impact_estimate'] = (
                f'Too few cases ({support:,} {word}) to estimate a saving. '
                f"A saving needs at least {WARNING_MIN_CASES} cases and {WARNING_MIN_SHARE:.1%} of the log's cases."
            )

    # ── Sort & summarize ─────────────────────────────────────────────────
    severity_order = {'critical': 0, 'warning': 1, 'info': 2}
    insights.sort(key=lambda i: severity_order.get(i['severity'], 9))

    critical_count = sum(1 for i in insights if i['severity'] == 'critical')
    warning_count = sum(1 for i in insights if i['severity'] == 'warning')
    automation_count = sum(1 for i in insights if i['category'] == 'automation')
    root_cause_count = sum(1 for i in insights if i['category'] == 'root_cause')

    summary = f"Your process has {total_activities} activities across {total_cases:,} cases ({total_events:,} events)."
    if critical_count > 0:
        summary += f" We found {critical_count} critical issue{'s' if critical_count > 1 else ''}."
    if warning_count > 0:
        summary += f" {warning_count} warning{'s' if warning_count > 1 else ''} to review."
    if automation_count > 0:
        summary += f" {automation_count} automation opportunit{'ies' if automation_count > 1 else 'y'} identified."
    if root_cause_count > 0:
        summary += " Key root cause factor identified."
    if critical_count == 0 and warning_count == 0:
        summary += " No critical issues detected."

    # One set of counts for every page that shows them (the project page and
    # the log page once disagreed, 11 against 17 findings and 2 against 3
    # flagged steps). "performance" is the number of flagged bottleneck
    # activities, the same rule as the Performance tab's badge.
    flagged = [
        b for b in ((bottleneck_result or {}).get('bottlenecks') or [])
        if b.get('is_bottleneck') and not b.get('too_few_events')
    ]
    counts = {
        'findings': len(insights),
        'needs_attention': critical_count + warning_count,
        'critical': critical_count,
        'warning': warning_count,
        'info': len(insights) - critical_count - warning_count,
        'performance': len(flagged),
    }
    return {'insights': insights, 'summary': summary, 'counts': counts}
