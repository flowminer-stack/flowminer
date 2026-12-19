"""OPerA object-centric performance metrics, computed from the OCEL itself.

After Park, Adams and van der Aalst, "OPerA: Object-Centric Performance
Analysis" (ER 2022). The paper replays tokens on an object-centric Petri net.
Here the places are the object lifecycles: an object "arrives" at an event
when its previous event finishes, so no net and no ocpa are needed.

For an event ``e`` with related objects ``O(e)``, let ``arr(o)`` be the time
of the previous event of object ``o`` (objects that start their life at ``e``
have no arrival and are left out). With ``start(e)`` and ``complete(e)``:

* waiting time       start(e) - max arr(o)       (from enabled to started)
* service time       complete(e) - start(e)      (only with start timestamps)
* sojourn time       complete(e) - max arr(o)    (waiting + service)
* synchronization    max arr(o) - min arr(o)     (first to last object)
* pooling (type t)   max arr(o in t) - min arr(o in t)
* lagging (type t)   max(0, max arr(o in t) - min arr(o not in t))
* flow time          complete(e) - min arr(o)    (synchronization + sojourn)

OCEL 2.0 events carry one timestamp, used as the completion time. When the
events also have a start timestamp attribute it is used as ``start(e)``;
otherwise the start equals the completion, waiting equals sojourn and the
service time is unknown (None).

Per activity the response gives the mean over its events that have at least
one arriving object. Pooling and lagging per event take the largest value over
the event's object types; the per-type means are in ``by_object_type``.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

EID, ACT, TS, OID, OTYPE = "ocel:eid", "ocel:activity", "ocel:timestamp", "ocel:oid", "ocel:type"

# Event attributes read as a start timestamp, in order of preference.
START_COLUMNS = ("start_timestamp", "ocel:start_timestamp", "start_time", "start")

METRICS = (
    "waiting_time",
    "service_time",
    "sojourn_time",
    "synchronization_time",
    "pooling_time",
    "lagging_time",
    "flow_time",
)


def _seconds(delta: pd.Series) -> pd.Series:
    return delta.dt.total_seconds()


def _start_times(events: pd.DataFrame) -> pd.Series | None:
    for col in START_COLUMNS:
        if col in events.columns:
            start = pd.to_datetime(events[col], errors="coerce", utc=True)
            if start.notna().any():
                return pd.Series(start.values, index=events[EID].values)
    return None


def compute_opera(ocel: Any) -> dict:
    """Per-activity OPerA metrics in seconds for a pm4py OCEL."""
    rel = ocel.relations[[EID, ACT, TS, OID, OTYPE]].copy()
    activities = sorted(ocel.events[ACT].dropna().unique().tolist())
    if rel.empty:
        return {"activities": [_empty(a, 0) for a in activities], "has_service_time": False}

    rel[TS] = pd.to_datetime(rel[TS], utc=True)
    # Event order inside an object's life: time, then event id for ties.
    rel = rel.drop_duplicates([EID, OID]).sort_values([OID, TS, EID], kind="mergesort")
    rel["arr"] = rel.groupby(OID, sort=False)[TS].shift(1)

    events = ocel.events[[EID, ACT, TS]].drop_duplicates(EID).copy()
    events[TS] = pd.to_datetime(events[TS], utc=True)
    events = events.set_index(EID)
    start = _start_times(ocel.events)
    has_service = start is not None
    events["start"] = start.reindex(events.index) if has_service else events[TS]
    events["start"] = events["start"].fillna(events[TS])

    arrived = rel.dropna(subset=["arr"])
    if arrived.empty:
        counts = events.groupby(ACT).size()
        return {
            "activities": [_empty(a, int(counts.get(a, 0))) for a in activities],
            "has_service_time": has_service,
        }

    per_event = arrived.groupby(EID)["arr"].agg(first="min", last="max")
    per_type = arrived.groupby([EID, OTYPE])["arr"].agg(first="min", last="max").reset_index()

    # Pooling per (event, type).
    per_type["pooling"] = _seconds(per_type["last"] - per_type["first"])

    # Lagging per (event, type): the type's last arrival after the first
    # arrival of any other type. The earliest other type is the event's
    # earliest type unless that is this type, then the second earliest.
    ordered = per_type.sort_values([EID, "first"], kind="mergesort")
    rank = ordered.groupby(EID).cumcount()
    first_min = ordered[rank == 0].set_index(EID)
    second_min = ordered[rank == 1].set_index(EID)["first"]
    per_type["min_type"] = per_type[EID].map(first_min[OTYPE])
    per_type["other_first"] = per_type[EID].map(first_min["first"])
    is_min = per_type[OTYPE] == per_type["min_type"]
    per_type.loc[is_min, "other_first"] = per_type.loc[is_min, EID].map(second_min)
    lag = _seconds(per_type["last"] - per_type["other_first"])
    per_type["lagging"] = lag.clip(lower=0).fillna(0.0)

    ev = events.join(per_event, how="inner")
    ev["waiting_time"] = _seconds(ev["start"] - ev["last"]).clip(lower=0)
    ev["service_time"] = _seconds(ev[TS] - ev["start"]).clip(lower=0) if has_service else float("nan")
    ev["sojourn_time"] = _seconds(ev[TS] - ev["last"])
    ev["synchronization_time"] = _seconds(ev["last"] - ev["first"])
    ev["flow_time"] = _seconds(ev[TS] - ev["first"])
    ev["pooling_time"] = per_type.groupby(EID)["pooling"].max()
    ev["lagging_time"] = per_type.groupby(EID)["lagging"].max()

    means = ev.groupby(ACT)[list(METRICS)].mean()
    measured = ev.groupby(ACT).size()
    counts = events.groupby(ACT).size()

    per_type[ACT] = per_type[EID].map(events[ACT])
    type_means = per_type.groupby([ACT, OTYPE])[["pooling", "lagging"]].mean()

    out = []
    for act in activities:
        if act not in means.index:
            out.append(_empty(act, int(counts.get(act, 0))))
            continue
        row = means.loc[act]
        by_type = {}
        if act in type_means.index.get_level_values(0):
            for ot, vals in type_means.loc[act].iterrows():
                by_type[str(ot)] = {
                    "pooling_time": _clean(vals["pooling"]),
                    "lagging_time": _clean(vals["lagging"]),
                }
        out.append(
            {
                "activity": act,
                "events": int(counts.get(act, 0)),
                "measured_events": int(measured.get(act, 0)),
                **{m: _clean(row[m]) for m in METRICS},
                "by_object_type": by_type,
            }
        )
    return {"activities": out, "has_service_time": has_service}


def _clean(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(f) else f


def _empty(activity: str, events: int) -> dict:
    return {
        "activity": activity,
        "events": events,
        "measured_events": 0,
        **{m: None for m in METRICS},
        "by_object_type": {},
    }
