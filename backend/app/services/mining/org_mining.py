"""Organisational mining: social network, SNA, org roles, staff assignment, four-eyes checks."""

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
from app.services.rust_accel import (
    discover_performance_dfg as _rs_perf_dfg,
    compute_efg as _rs_efg,
    compute_temporal_profile as _rs_temporal,
    compute_sna as _rs_sna,
    compute_case_overlap as _rs_case_overlap,
    compute_rework as _rs_rework,
    compute_edge_stats as _rs_edge_stats,
    compute_handover_network as _rs_handover_network,
)

logger = logging.getLogger(__name__)


def get_social_network(df: pd.DataFrame) -> dict:
    """
    Build a handover-of-work social network between resources.

    For each case, consecutive events performed by different resources
    constitute a handover. Returns nodes (resources) with their total event
    counts and directed edges with handover counts.

    If the org:resource column is absent, returns an empty network.

    Returns:
        dict with keys: nodes, edges, total_resources, total_handovers
    """
    if RESOURCE_COL not in df.columns:
        return {"nodes": [], "edges": [], "total_resources": 0, "total_handovers": 0}

    # Rust fast path (~80-90x faster than the per-case Python loop on large logs)
    rs_result = _rs_handover_network(df)
    if rs_result is not None:
        return rs_result

    resource_event_count: dict[str, int] = {}
    handover_count: dict[tuple[str, str], int] = {}

    for _, group in df.groupby(CASE_COL, sort=False):
        # Stable sort so that events sharing a timestamp keep their original
        # (ingestion) order — makes handover counts deterministic and matches
        # the Rust fast path. Day-granularity logs (e.g. SAP P2P) have many
        # tied timestamps, where the default quicksort would vary run-to-run.
        group = group.sort_values(TIMESTAMP_COL, kind="mergesort")
        resources_in_case = []
        for r in group[RESOURCE_COL]:
            if r is not None and not pd.isna(r):
                resources_in_case.append(str(r))
            else:
                resources_in_case.append(None)

        for r in resources_in_case:
            if r is not None:
                resource_event_count[r] = resource_event_count.get(r, 0) + 1

        for i in range(len(resources_in_case) - 1):
            src = resources_in_case[i]
            tgt = resources_in_case[i + 1]
            if src is not None and tgt is not None and src != tgt:
                key = (src, tgt)
                handover_count[key] = handover_count.get(key, 0) + 1

    nodes = [
        {"id": r, "label": r, "frequency": cnt}
        for r, cnt in sorted(resource_event_count.items())
    ]
    edges = [
        {"source": src, "target": tgt, "frequency": cnt}
        for (src, tgt), cnt in sorted(handover_count.items(), key=lambda x: -x[1])
    ]

    return {
        "nodes": nodes,
        "edges": edges,
        "total_resources": len(nodes),
        "total_handovers": sum(handover_count.values()),
    }


def get_sna(df: pd.DataFrame, network_type: str = "handover") -> dict:
    """
    Compute a Social Network Analysis matrix for the given network type.

    Supported types: handover, working_together, subcontracting.
    Returns empty matrix if no resource column is present.

    Returns:
        dict with keys: resources (list[str]), matrix (list[list[float]]),
        network_type (str)
    """
    if RESOURCE_COL not in df.columns:
        return {"resources": [], "matrix": [], "network_type": network_type}

    # Rust fast path
    rs_result = _rs_sna(df, network_type)
    if rs_result is not None:
        return _drop_self_handovers(rs_result)

    if network_type == "working_together":
        connections = _working_together_shares(df)
    elif network_type == "subcontracting":
        connections = _subcontracting_rates(df)
    elif network_type == "handover":
        import pm4py
        try:
            sna = pm4py.discover_handover_of_work_network(
                df.copy(deep=False),  # pm4py may add columns; not to the caller's frame
                resource_key=RESOURCE_COL,
                timestamp_key=TIMESTAMP_COL,
                case_id_key=CASE_COL,
            )
        except Exception:
            return {"resources": [], "matrix": [], "network_type": network_type}
        connections = dict(getattr(sna, "connections", None) or {})
    else:
        raise ValueError(f"Unknown network_type: {network_type}")

    resource_set: set[str] = set()
    for src, dst in connections.keys():
        resource_set.add(str(src))
        resource_set.add(str(dst))
    resources = sorted(resource_set)
    index = {r: i for i, r in enumerate(resources)}
    n = len(resources)
    matrix = [[0.0] * n for _ in range(n)]
    for (src, dst), weight in connections.items():
        try:
            matrix[index[str(src)]][index[str(dst)]] = float(weight)
        except (TypeError, ValueError):
            matrix[index[str(src)]][index[str(dst)]] = 0.0

    return _drop_self_handovers(
        {"resources": resources, "matrix": matrix, "network_type": network_type}
    )


def _resource_events(df: pd.DataFrame) -> pd.DataFrame:
    """Case, resource and time, stable-sorted by case and time, without
    events that have no resource."""
    d = df[[CASE_COL, RESOURCE_COL, TIMESTAMP_COL]].dropna(subset=[RESOURCE_COL])
    d = d.assign(**{RESOURCE_COL: d[RESOURCE_COL].astype(str)})
    return d.sort_values([CASE_COL, TIMESTAMP_COL], kind="mergesort")


def _working_together_shares(df: pd.DataFrame) -> dict[tuple[str, str], float]:
    """Share of cases in which both resources worked.

    pm4py divides the shared-case count by the number of EVENTS, a unit
    nobody reads correctly. This divides by the number of cases.
    """
    n_cases = int(df[CASE_COL].nunique())
    pairs = _resource_events(df)[[CASE_COL, RESOURCE_COL]].drop_duplicates()
    if n_cases == 0 or pairs.empty:
        return {}
    joined = pairs.merge(pairs, on=CASE_COL, suffixes=("_a", "_b"))
    joined = joined[joined[f"{RESOURCE_COL}_a"] != joined[f"{RESOURCE_COL}_b"]]
    counts = joined.groupby([f"{RESOURCE_COL}_a", f"{RESOURCE_COL}_b"]).size()
    return {(a, b): c / n_cases for (a, b), c in counts.items()}


def _subcontracting_rates(df: pd.DataFrame) -> dict[tuple[str, str], float]:
    """A -> B -> A runs per case: how often resource A handed work to B and
    got it straight back, divided by the number of cases.

    pm4py counts only the first such run of each resource in the whole log
    (its ``sum_i_to_j`` entry is filled once), so a second Mike -> Sara ->
    Mike went uncounted. Every run counts here, as on the Rust path.
    """
    n_cases = int(df[CASE_COL].nunique())
    d = _resource_events(df)
    if n_cases == 0 or len(d) < 3:
        return {}
    case = d[CASE_COL].to_numpy()
    res = d[RESOURCE_COL].to_numpy()
    same_case = (case[:-2] == case[1:-1]) & (case[1:-1] == case[2:])
    a, b, back = res[:-2], res[1:-1], res[2:]
    hit = same_case & (a == back) & (a != b)
    if not hit.any():
        return {}
    counts = pd.Series(1, index=pd.MultiIndex.from_arrays([a[hit], b[hit]])).groupby(level=[0, 1]).sum()
    return {(x, y): c / n_cases for (x, y), c in counts.items()}


def _drop_self_handovers(result: dict) -> dict:
    """One handover definition for every view (A-310).

    pm4py's handover-of-work matrix counts two consecutive steps by the same
    person (alice -> alice) as a handover. ``get_social_network`` does not,
    so the two views disagreed on which pairs were handovers. Work that stays
    with one person is not handed over, so the diagonal is cleared here, on
    both the Rust and the pm4py path. The other cells keep pm4py's meaning:
    the share of all consecutive steps in which work passed from the row
    resource to the column resource.
    """
    if result.get("network_type") != "handover":
        return result
    matrix = [list(row) for row in result.get("matrix", [])]
    for i, row in enumerate(matrix):
        if i < len(row):
            row[i] = 0.0
    return {**result, "matrix": matrix}


def get_org_roles(df: pd.DataFrame) -> dict:
    """
    Discover organizational roles: groups of resources that share similar
    activity profiles.

    Returns empty list if no resource column is present.

    Returns:
        dict with key: roles (list of {activities: list[str], resources: list[str]})
    """
    import pm4py

    if RESOURCE_COL not in df.columns:
        return {"roles": []}

    try:
        roles_raw = pm4py.discover_organizational_roles(
            df.copy(deep=False),  # pm4py may add columns; not to the caller's frame
            activity_key=ACTIVITY_COL,
            resource_key=RESOURCE_COL,
            timestamp_key=TIMESTAMP_COL,
            case_id_key=CASE_COL,
        )
    except Exception:
        logger.warning("Organizational role discovery failed", exc_info=True)
        return {"roles": []}

    roles = []
    for item in roles_raw:
        # pm4py 2.7 returns Role objects (activities, originator_importance);
        # older releases returned (activities, resources) pairs. Reading only
        # the pairs dropped every role (A-302).
        if hasattr(item, "activities") and hasattr(item, "originator_importance"):
            acts, res = item.activities, item.originator_importance
        elif isinstance(item, (tuple, list)) and len(item) == 2:
            acts, res = item
        else:
            continue
        roles.append({
            "activities": sorted(str(a) for a in acts),
            "resources": sorted(str(r) for r in res),
        })

    return {"roles": roles}


def discover_staff_assignment(df: pd.DataFrame) -> dict:
    """Staff assignment mining — who does what, with confidence."""
    if RESOURCE_COL not in df.columns:
        return {"assignments": [], "reason": "no resource column"}

    activity_totals = df[ACTIVITY_COL].value_counts().to_dict()
    pair_counts = df.groupby([ACTIVITY_COL, RESOURCE_COL]).size().reset_index(name="count")

    assignments: list[dict] = []
    for _, row in pair_counts.iterrows():
        activity = row[ACTIVITY_COL]
        resource = row[RESOURCE_COL]
        count = int(row["count"])
        total = activity_totals.get(activity, count)
        if count < 3:
            continue
        assignments.append({
            "activity": str(activity),
            "resource": str(resource),
            "event_count": count,
            "confidence": round(count / total if total else 0, 3),
            "activity_total": int(total),
        })
    assignments.sort(key=lambda a: (a["activity"], -a["confidence"]))

    by_resource: dict[str, list[dict]] = {}
    for a in assignments:
        by_resource.setdefault(a["resource"], []).append(a)

    resource_profiles = []
    for resource, assigns in by_resource.items():
        assigns_sorted = sorted(assigns, key=lambda a: -a["confidence"])
        top = assigns_sorted[0] if assigns_sorted else None
        resource_profiles.append({
            "resource": resource,
            "activities_handled": len(assigns),
            "primary_activity": top["activity"] if top else None,
            "primary_confidence": top["confidence"] if top else 0,
            "events": sum(a["event_count"] for a in assigns),
        })
    resource_profiles.sort(key=lambda p: -p["events"])

    return {
        "assignments": assignments[:500],
        "resource_profiles": resource_profiles[:100],
    }


def check_four_eyes(df: pd.DataFrame, activity1: str, activity2: str
) -> dict:
    """
    Find cases that violate the four-eyes principle: cases where the same
    resource performs both activity1 and activity2.

    Each case's resources for the two activities are intersected directly.
    ``pm4py.filter_four_eyes_principle`` is not used: with its default
    ``keep_violations=False`` it returns the compliant cases, which this
    function used to report as the violations (A-301). When both names are
    the same activity, a violation is one resource doing it twice in a case.

    Returns:
        dict with keys: violations (list of {case_id, resource}),
        total_cases (int), violating_cases (int)
    """
    total_cases = int(df[CASE_COL].nunique())
    empty = {"violations": [], "total_cases": total_cases, "violating_cases": 0}
    if RESOURCE_COL not in df.columns:
        return empty

    events = df.loc[
        df[ACTIVITY_COL].isin([activity1, activity2]) & df[RESOURCE_COL].notna(),
        [CASE_COL, ACTIVITY_COL, RESOURCE_COL],
    ]
    if events.empty:
        return empty
    events = events.assign(
        **{CASE_COL: events[CASE_COL].astype(str), RESOURCE_COL: events[RESOURCE_COL].astype(str)}
    )

    if activity1 == activity2:
        counts = events.groupby([CASE_COL, RESOURCE_COL], sort=True).size()
        both = counts[counts > 1].reset_index()[[CASE_COL, RESOURCE_COL]]
    else:
        pairs = events[[CASE_COL, RESOURCE_COL]]
        first = pairs[events[ACTIVITY_COL] == activity1].drop_duplicates()
        second = pairs[events[ACTIVITY_COL] == activity2].drop_duplicates()
        both = first.merge(second, on=[CASE_COL, RESOURCE_COL]).sort_values(
            [CASE_COL, RESOURCE_COL], kind="stable"
        )

    violations = [
        {"case_id": case_id, "resource": resource}
        for case_id, resource in zip(both[CASE_COL], both[RESOURCE_COL])
    ]
    return {
        "violations": violations,
        "total_cases": total_cases,
        "violating_cases": int(both[CASE_COL].nunique()),
    }
