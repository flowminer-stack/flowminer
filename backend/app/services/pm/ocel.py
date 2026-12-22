"""Object-centric event logs: the ``OCEL`` type, OCEL 2.0 readers and
writers, flattening, OC-DFG, OC Petri nets, objects graph, features.

Owner: OCEL track. Rust side lives in ``rust_accel/src/ocel/``.

Formats follow the OCEL 2.0 specification (ocel-standard.org) and the older
OCEL 1.0 JSON/XML layouts. The algorithms follow van der Aalst and Berti,
"Discovering object-centric Petri nets" (2020). Results are checked against
pm4py 2.7.22.4 in ``tests/pm_parity/test_ocel.py``; the few places that
differ on purpose are noted there and below.

Frames use pm4py's column names, so code that read a pm4py OCEL reads this
one the same way:

* ``events``: ``ocel:eid``, ``ocel:timestamp``, ``ocel:activity`` and one
  column per event attribute, sorted by timestamp.
* ``objects``: ``ocel:oid``, ``ocel:type`` and the first value of every
  object attribute.
* ``relations``: ``ocel:eid``, ``ocel:activity``, ``ocel:timestamp``,
  ``ocel:oid``, ``ocel:type``, ``ocel:qualifier``.
* ``o2o``: ``ocel:oid``, ``ocel:oid_2``, ``ocel:qualifier``.
* ``e2e``: ``ocel:eid``, ``ocel:eid_2``, ``ocel:qualifier``.
* ``object_changes``: ``ocel:oid``, ``ocel:type``, ``ocel:timestamp``,
  ``ocel:field`` and the changed value under the attribute's own column.
"""

from __future__ import annotations

import os

import flowminer_accel as _rs
import numpy as np
import pandas as pd

EID = "ocel:eid"
EID_2 = "ocel:eid_2"
ACT = "ocel:activity"
TS = "ocel:timestamp"
OID = "ocel:oid"
OID_2 = "ocel:oid_2"
OTYPE = "ocel:type"
QUAL = "ocel:qualifier"
FIELD = "ocel:field"

_NUMERIC_TYPES = {"float", "double", "integer", "int", "long", "number"}
_TIME_TYPES = {"time", "date", "datetime", "timestamp"}


class OCEL:
    """An object-centric event log as a set of pandas frames."""

    def __init__(
        self,
        events: pd.DataFrame | None = None,
        objects: pd.DataFrame | None = None,
        relations: pd.DataFrame | None = None,
        globals: dict | None = None,  # noqa: A002 - pm4py's keyword
        parameters: dict | None = None,
        o2o: pd.DataFrame | None = None,
        e2e: pd.DataFrame | None = None,
        object_changes: pd.DataFrame | None = None,
    ):
        self.event_id_column = EID
        self.object_id_column = OID
        self.object_type_column = OTYPE
        self.event_activity = ACT
        self.event_timestamp = TS
        self.qualifier = QUAL
        self.changed_field = FIELD
        self.events = events if events is not None else pd.DataFrame(columns=[EID, TS, ACT])
        self.objects = objects if objects is not None else pd.DataFrame(columns=[OID, OTYPE])
        self.relations = (
            relations if relations is not None else pd.DataFrame(columns=[EID, ACT, TS, OID, OTYPE, QUAL])
        )
        self.o2o = o2o if o2o is not None else pd.DataFrame(columns=[OID, OID_2, QUAL])
        self.e2e = e2e if e2e is not None else pd.DataFrame(columns=[EID, EID_2, QUAL])
        self.object_changes = (
            object_changes if object_changes is not None else pd.DataFrame(columns=[OID, OTYPE, TS, FIELD])
        )
        self.globals = dict(globals or {})
        self.parameters = dict(parameters or {})

    def get_extended_table(self) -> pd.DataFrame:
        """One row per event, plus a column ``ocel:type:<type>`` per object
        type holding the list of related object ids."""
        out = self.events.copy()
        rel = self.relations
        if len(rel):
            lists = rel.groupby([EID, OTYPE], sort=False)[OID].agg(list).unstack(OTYPE)
            lists.columns = [f"ocel:type:{c}" for c in lists.columns]
            out = out.merge(lists, left_on=EID, right_index=True, how="left")
        return out

    def __repr__(self) -> str:
        return (
            f"OCEL({len(self.events)} events, {len(self.objects)} objects, "
            f"{len(self.relations)} relations)"
        )


# ── reading ──────────────────────────────────────────────────────────


def _to_utc(values) -> pd.Series:
    """ISO 8601 text (or datetimes) to ``datetime64[ns, UTC]``. Offsets are
    applied; text without an offset is read as UTC."""
    s = pd.Series(values, dtype=object) if not isinstance(values, pd.Series) else values
    try:
        out = pd.to_datetime(s, utc=True, format="ISO8601")
    except (ValueError, TypeError):
        out = pd.to_datetime(s, utc=True, format="mixed")
    return out.astype("datetime64[ns, UTC]")


def _typed(col: pd.Series, typ: str | None) -> pd.Series:
    """Apply an attribute's declared OCEL type to a column of raw values."""
    typ = (typ or "").lower()
    if typ in _TIME_TYPES:
        return pd.to_datetime(col, utc=True, errors="coerce", format="ISO8601").astype("datetime64[ns, UTC]")
    if typ in _NUMERIC_TYPES:
        return pd.to_numeric(col, errors="coerce")
    if typ == "boolean":
        lowered = col.map(lambda v: v.strip().lower() if isinstance(v, str) else v)
        return lowered.replace({"true": True, "false": False}).infer_objects()
    # Exporters write a missing string value as the text "null".
    if col.dtype == object:
        col = col.mask(col == "null", None)
    return col.infer_objects()


def _wide(owner: np.ndarray, names, values, n: int, types: dict) -> pd.DataFrame:
    """Long (owner, name, value) rows to one column per name, ``n`` rows.
    A later value for the same owner and name replaces an earlier one.
    Columns come in the order their names first appear. ``names`` is one
    name per row, or ``(codes, names)`` with one code per row."""
    if isinstance(names, tuple):
        # (codes, the names they stand for): the parser's own numbering.
        codes = np.asarray(names[0], dtype=np.int64)
        uniques = np.empty(len(names[1]), dtype=object)
        uniques[:] = names[1]
        if not len(codes):
            return pd.DataFrame(index=range(n))
    else:
        if not len(names):
            return pd.DataFrame(index=range(n))
        codes, uniques = pd.factorize(pd.Series(names, dtype=object).to_numpy())
    owner = np.asarray(owner, dtype=np.int64)
    vals = pd.Series(values, dtype=object).to_numpy()
    # The last row of every (owner, name) pair is the one that counts.
    keep = ~pd.Series(owner * len(uniques) + codes).duplicated(keep="last").to_numpy()
    keep &= (owner >= 0) & (owner < n)
    rows = np.flatnonzero(keep)
    kept_codes = codes[rows]
    # Rows grouped by name, in row order within a name.
    rows = rows[np.argsort(kept_codes, kind="stable")]
    ends = np.cumsum(np.bincount(kept_codes, minlength=len(uniques)))
    data = {}
    for c in pd.unique(kept_codes).tolist():
        group = rows[(ends[c - 1] if c else 0):ends[c]]
        col = np.empty(n, dtype=object)
        col[:] = np.nan
        col[owner[group]] = vals[group]
        name = uniques[c]
        data[name] = _typed(pd.Series(col, dtype=object), types.get(name))
    return pd.DataFrame(data, index=pd.RangeIndex(n))


def _last_occurrence(ids: pd.Series) -> np.ndarray:
    """Mask of the rows that are the last with their id (later entries
    replace earlier ones with the same id)."""
    return ~ids.duplicated(keep="last").to_numpy()


def _from_raw(raw: dict) -> OCEL:
    """Build an OCEL from the column dict the Rust parsers return. The dict
    is used up: the big arrays are taken out of it as they are read.

    The parsers know events and objects by row, so the clean-up that
    :func:`_finish` does by comparing id strings (which relation points at a
    known object, which pair is repeated, which events have relations) is
    done here on row numbers. On a log of millions of relations that is the
    difference between hashing every id several times and a few integer
    passes.
    """
    ev_types = {n: t for s, n, t in raw["attr_types"] if s == "event"}
    ob_types = {n: t for s, n, t in raw["attr_types"] if s == "object"}

    take = raw.pop
    n_ev = len(raw["ev_id"])
    # Plain ISO 8601 throughout: the parser read the times already, and
    # then gives no text for them.
    ev_time_ns = take("ev_time_ns", None)
    if ev_time_ns is not None:
        ns = np.asarray(ev_time_ns, dtype=np.int64)
        times = pd.Series(ns.view("datetime64[ns]")).dt.tz_localize("UTC")
        del ns, ev_time_ns
    else:
        times = take("ev_time")
    # An empty column given as a list is float64 in pandas, and the frames
    # of an empty log have always looked like that.
    events = pd.DataFrame({
        EID: pd.Series(take("ev_id"), dtype=object),
        TS: times if n_ev else [],
        ACT: take("ev_type") if n_ev else [],
    })
    timed = isinstance(times, pd.Series) and n_ev > 0
    del times
    ev_idx = np.asarray(take("ev_attr_idx"), dtype=np.int64)
    ev_names = (take("ev_attr_name"), take("ev_attr_names"))
    events = pd.concat([events, _wide(ev_idx, ev_names, take("ev_attr_val"), n_ev, ev_types)], axis=1)
    del ev_idx, ev_names
    # A repeated id replaces the earlier entry: the last row of an id counts.
    ev_keep = np.asarray(raw["ev_keep"], dtype=bool)

    n_ob = len(raw["ob_id"])
    ob_type = pd.Series(take("ob_type"), dtype=object).to_numpy()
    objects = pd.DataFrame({OID: pd.Series(take("ob_id"), dtype=object), OTYPE: ob_type if n_ob else []})
    ob_keep = np.asarray(raw["ob_keep"], dtype=bool)

    # Object attributes: the first value of each (object, attribute) is the
    # object's own value; later ones are changes.
    ob_names = take("ob_attr_names")
    oa = pd.DataFrame({
        "i": np.asarray(take("ob_attr_idx"), dtype=np.int64),
        "name": np.asarray(take("ob_attr_name"), dtype=np.int64),  # codes into ob_names
        "v": pd.Series(take("ob_attr_val"), dtype=object),
        "time": pd.Series(take("ob_attr_time"), dtype=object),
        "change": np.asarray(take("ob_attr_change"), dtype=bool),
    })
    oa = oa[ob_keep[oa["i"].to_numpy()]] if len(oa) else oa
    later = oa["time"].notna().to_numpy() & (
        oa["change"].to_numpy() | oa.duplicated(["i", "name"], keep="first").to_numpy()
    )
    first, changed = oa[~later], oa[later]
    objects = pd.concat(
        [objects, _wide(first["i"].to_numpy(), (first["name"].to_numpy(), ob_names), first["v"].tolist(), n_ob, ob_types)],
        axis=1,
    )
    changes, change_ob = None, None
    if len(changed):
        ch = changed.reset_index(drop=True)
        change_ob = ch["i"].to_numpy()
        wide = _wide(np.arange(len(ch)), (ch["name"].to_numpy(), ob_names), ch["v"].tolist(), len(ch), ob_types)
        names_arr = np.empty(len(ob_names), dtype=object)
        names_arr[:] = ob_names
        changes = pd.concat(
            [
                pd.DataFrame({
                    OID: objects[OID].to_numpy()[change_ob],
                    OTYPE: ob_type[change_ob],
                    TS: _to_utc(ch["time"]).array,
                    FIELD: names_arr[ch["name"].to_numpy()],
                }),
                wide,
            ],
            axis=1,
        )

    o2o_src = np.asarray(take("o2o_src"), dtype=np.int64)
    o2o = pd.DataFrame({
        OID: objects[OID].to_numpy()[o2o_src] if n_ob else pd.Series([], dtype=object),
        OID_2: pd.Series(take("o2o_tgt"), dtype=object),
        QUAL: pd.Series(take("o2o_q"), dtype=object),
    })
    o2o = o2o[ob_keep[o2o_src]] if len(o2o) else o2o

    # Relations as (event row, object row): of a kept event, to a known
    # object, and the last one of every pair. The parser's arrays are taken
    # out of ``raw`` as they are used, so each is freed once its rows have
    # been picked: on a log of ten million relations they are 80 MB apiece.
    rel_ev = np.asarray(take("rel_ev"), dtype=np.int64)
    rel_ob = np.asarray(take("rel_ob"), dtype=np.int64)
    n_rel = len(rel_ev)
    rows = take("rel_rows", None)
    if rows is not None:
        rows = np.asarray(rows, dtype=np.int64)  # the parser picked them
    else:
        rows = np.flatnonzero(ev_keep[rel_ev] & (rel_ob >= 0)) if len(rel_ev) else np.zeros(0, dtype=np.int64)
        pair = rel_ev[rows] * max(n_ob, 1) + rel_ob[rows]
        rows = rows[~pd.Series(pair).duplicated(keep="last").to_numpy()]
    # ``rows`` ascends, so it is every relation in file order exactly when
    # none was left out; a gather with it would be a plain copy.
    all_rows = len(rows) == n_rel
    if not all_rows:
        rel_ev, rel_ob = rel_ev[rows], rel_ob[rows]

    # Events and objects without any relation are dropped, as pm4py does.
    ev_used = np.zeros(n_ev, dtype=bool)
    ev_used[rel_ev] = True
    ob_used = np.zeros(n_ob, dtype=bool)
    ob_used[rel_ob] = True

    # A filter that keeps every row, or a sort of rows already in order,
    # would copy the frame for nothing: those are skipped.
    all_kept = bool(ev_keep.all())
    if not all_kept:
        events = events[ev_keep].copy()
    if not timed:
        events[TS] = _to_utc(events[TS])
    ev_rows = np.flatnonzero(ev_keep)
    with_rel = ev_used[ev_rows]
    if not with_rel.all():
        events, ev_rows = events[with_rel], ev_rows[with_rel]
        all_kept = False
    if not all_kept:
        events = events.reset_index(drop=True)
    in_order = bool(events[TS].is_monotonic_increasing)
    if not in_order:
        events = events.sort_values(TS, kind="mergesort")
    # Position of every original event row in the sorted frame.
    pos = np.full(n_ev, -1, dtype=np.int64)
    pos[ev_rows[events.index.to_numpy()]] = np.arange(len(events))
    if not in_order:
        events = events.reset_index(drop=True)

    # Relations keep their file order within a timestamp: that order decides
    # which of two simultaneous events comes first in an object's lifecycle.
    p = pos[rel_ev]
    del rel_ev, pos
    # Events are in time order, so relations whose event positions never
    # step back are in time order too, and a stable sort would leave them.
    if len(p) and bool((p[1:] >= p[:-1]).all()):
        by_time = None
    else:
        by_time = pd.Series(events[TS].array[p]).sort_values(kind="mergesort").index.to_numpy()
        p, rows, rel_ob = p[by_time], rows[by_time], rel_ob[by_time]
    as_parsed = all_rows and by_time is None
    del by_time

    def picked(key):
        col = pd.Series(take(key), dtype=object).to_numpy()
        return col if as_parsed else col[rows]

    cols = {EID: events[EID].to_numpy()[p], ACT: events[ACT].to_numpy()[p], TS: events[TS].array[p]}
    del p
    cols[OID] = picked("rel_oid")
    cols[OTYPE] = ob_type[rel_ob] if n_ob else np.zeros(0)  # float64, like the empty objects table
    cols[QUAL] = picked("rel_q")
    del rows
    # The arrays are new and nothing else holds them: no need for pandas to
    # copy them into blocks.
    rel = pd.DataFrame(cols, copy=False)
    del cols
    objects = objects[ob_keep & ob_used].reset_index(drop=True)
    if changes is not None:
        changes = changes[ob_used[change_ob]]
        changes = changes.sort_values(TS, kind="mergesort").reset_index(drop=True)
    return OCEL(
        events=events, objects=objects, relations=rel, globals=raw.get("globals") or {},
        parameters={"encoding": "utf-8"}, o2o=o2o.reset_index(drop=True), e2e=None, object_changes=changes,
    )


def _finish(events, objects, rel, o2o, changes, globals_, e2e=None) -> OCEL:
    """Common clean-up for every reader.

    Relations to unknown events or objects are dropped, a repeated
    (event, object) pair keeps its last qualifier, and events and objects
    without any relation are dropped, as pm4py does. Events and relations
    are sorted by timestamp, keeping file order for equal times.
    """
    rel = rel[rel[EID].isin(events[EID]) & rel[OID].isin(objects[OID])]
    rel = rel.drop_duplicates([EID, OID], keep="last")
    events = events[events[EID].isin(rel[EID])]
    objects = objects[objects[OID].isin(rel[OID])].reset_index(drop=True)
    events = events.sort_values(TS, kind="mergesort").reset_index(drop=True)

    # Relations keep their file order within a timestamp: that order decides
    # which of two simultaneous events comes first in an object's lifecycle.
    pos = pd.Series(np.arange(len(events)), index=pd.Index(events[EID]))
    rel = rel.assign(_p=rel[EID].map(pos).to_numpy().astype(np.int64))
    rel = rel.assign(_t=events[TS].array[rel["_p"].to_numpy()]).sort_values("_t", kind="mergesort")
    rel = pd.DataFrame({
        EID: rel[EID].to_numpy(),
        ACT: events[ACT].to_numpy()[rel["_p"].to_numpy()],
        TS: events[TS].array[rel["_p"].to_numpy()],
        OID: rel[OID].to_numpy(),
        OTYPE: objects.set_index(OID)[OTYPE].reindex(rel[OID]).to_numpy(),
        QUAL: rel[QUAL].fillna("").to_numpy(),
    })
    if changes is not None:
        changes = changes[changes[OID].isin(objects[OID])]
        changes = changes.sort_values(TS, kind="mergesort").reset_index(drop=True)
    o2o = o2o.reset_index(drop=True) if o2o is not None else None
    return OCEL(
        events=events, objects=objects, relations=rel, globals=globals_,
        parameters={"encoding": "utf-8"}, o2o=o2o, e2e=e2e, object_changes=changes,
    )


def read_ocel_json(path: str) -> OCEL:
    """Read OCEL 2.0 JSON or OCEL 1.0 JSON (jsonocel)."""
    return _from_raw(_rs.ocel_parse_json(os.fspath(path)))


def read_ocel_xml(path: str) -> OCEL:
    """Read OCEL 2.0 XML or OCEL 1.0 XML (xmlocel). DTDs and external
    entities are never processed."""
    return _from_raw(_rs.ocel_parse_xml(os.fspath(path)))


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def read_ocel_sqlite(path: str, con=None) -> OCEL:
    """Read an OCEL 2.0 SQLite file, or the older layout with EVENTS,
    OBJECTS and RELATIONS tables.

    ``con`` is an open read-only connection; the caller owns its limits
    (see ``ocel_store._check_sqlite_ocel``). Without one the file is opened
    read-only here.
    """
    import sqlite3
    from urllib.parse import quote

    own = con is None
    if own:
        con = sqlite3.connect(f"file:{quote(os.path.abspath(path))}?mode=ro", uri=True)
    try:
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}

        def q(sql: str) -> pd.DataFrame:
            return pd.read_sql_query(sql, con)

        if {"EVENTS", "OBJECTS", "RELATIONS"} <= tables and "event" not in tables:
            events = q('SELECT * FROM "EVENTS"')
            objects = q('SELECT * FROM "OBJECTS"')
            rel = q('SELECT * FROM "RELATIONS"')
            if QUAL not in rel.columns:
                rel[QUAL] = ""
            events[TS] = _to_utc(events[TS])
            events = events[_last_occurrence(events[EID])]
            objects = objects[_last_occurrence(objects[OID])]
            return _finish(events, objects, rel[[EID, OID, QUAL]], None, None, {})

        for t in ("event", "object", "event_object"):
            if t not in tables:
                raise ValueError(f"The SQLite file has no '{t}' table, so it is not an OCEL 2.0 log. To build a log from its tables, open it in the event log builder.")

        def typed_tables(kind: str) -> list[tuple[str, str]]:
            mt = f"{kind}_map_type"
            if mt not in tables:
                return []
            pairs = q(f"SELECT ocel_type, ocel_type_map FROM {_quote(mt)}").itertuples(index=False)
            return [(str(t), f"{kind}_{m}") for t, m in pairs if f"{kind}_{m}" in tables]

        # Events: ids and types from "event", times and attributes from the
        # per-type tables.
        ev = q('SELECT ocel_id, ocel_type FROM "event"')
        parts = []
        for _, table in typed_tables("event"):
            part = q(f"SELECT * FROM {_quote(table)}")
            parts.append(part.drop(columns=[c for c in part.columns if c == ACT]))
        detail = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=["ocel_id", "ocel_time"])
        detail = detail.drop_duplicates("ocel_id", keep="last")
        # Rows keep the per-type tables' order, which decides ties in time.
        ev = detail.merge(ev.drop_duplicates("ocel_id", keep="last"), on="ocel_id", how="inner")
        events = ev.rename(columns={"ocel_id": EID, "ocel_type": ACT, "ocel_time": TS})
        events = events[[EID, TS, ACT] + [c for c in events.columns if c not in (EID, TS, ACT)]]
        events[TS] = _to_utc(events[TS])
        events[EID] = events[EID].astype(str)

        # Objects: rows without ocel_changed_field are the first values,
        # the rest are changes.
        ob = q('SELECT ocel_id, ocel_type FROM "object"').drop_duplicates("ocel_id", keep="last")
        ob["ocel_id"] = ob["ocel_id"].astype(str)
        first_parts, change_parts = [], []
        for otype, table in typed_tables("object"):
            part = q(f"SELECT * FROM {_quote(table)}")
            part["ocel_id"] = part["ocel_id"].astype(str)
            if "ocel_changed_field" in part.columns:
                is_change = part["ocel_changed_field"].notna()
            else:
                is_change = pd.Series(False, index=part.index)
            init = part[~is_change].drop(columns=["ocel_changed_field", "ocel_time"], errors="ignore")
            first_parts.append(init.drop_duplicates("ocel_id", keep="first"))
            ch = part[is_change]
            if len(ch):
                ch = ch.rename(columns={"ocel_id": OID, "ocel_changed_field": FIELD, "ocel_time": TS})
                ch.insert(1, OTYPE, otype)
                change_parts.append(ch)
        objects = ob.rename(columns={"ocel_id": OID, "ocel_type": OTYPE})
        if first_parts:
            attrs = pd.concat(first_parts, ignore_index=True).drop_duplicates("ocel_id", keep="first")
            objects = objects.merge(attrs.rename(columns={"ocel_id": OID}), on=OID, how="left")
        changes = None
        if change_parts:
            changes = pd.concat(change_parts, ignore_index=True)
            changes[TS] = _to_utc(changes[TS])
            # Keep only the changed field's value on each row.
            for c in changes.columns:
                if c not in (OID, OTYPE, TS, FIELD):
                    changes[c] = changes[c].where(changes[FIELD] == c)
            changes = changes[[OID, OTYPE, TS, FIELD] + [c for c in changes.columns if c not in (OID, OTYPE, TS, FIELD)]]

        rel = q('SELECT * FROM "event_object"').rename(
            columns={"ocel_event_id": EID, "ocel_object_id": OID, "ocel_qualifier": QUAL}
        )
        rel[EID] = rel[EID].astype(str)
        rel[OID] = rel[OID].astype(str)
        if QUAL not in rel.columns:
            rel[QUAL] = ""
        o2o = None
        if "object_object" in tables:
            o2o = q('SELECT * FROM "object_object"').rename(
                columns={"ocel_source_id": OID, "ocel_target_id": OID_2, "ocel_qualifier": QUAL}
            )[[OID, OID_2, QUAL]]
            o2o = o2o[o2o[OID].isin(objects[OID]) & o2o[OID_2].isin(objects[OID])]
        return _finish(events, objects, rel[[EID, OID, QUAL]], o2o, changes, {})
    finally:
        if own:
            con.close()


def read_ocel(path: str) -> OCEL:
    """Read an OCEL file, choosing the reader by extension."""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".json", ".jsonocel"):
        return read_ocel_json(path)
    if ext in (".xml", ".xmlocel"):
        return read_ocel_xml(path)
    if ext in (".sqlite", ".sqlite3", ".db"):
        return read_ocel_sqlite(path)
    raise ValueError(f"Unsupported OCEL file extension: {ext}")


# ── writing ──────────────────────────────────────────────────────────


def _attr_type(col: pd.Series) -> str:
    if pd.api.types.is_bool_dtype(col):
        return "boolean"
    if pd.api.types.is_integer_dtype(col):
        return "integer"
    if pd.api.types.is_float_dtype(col):
        return "float"
    if pd.api.types.is_datetime64_any_dtype(col):
        return "time"
    return "string"


def _ns(col: pd.Series) -> np.ndarray:
    """Timestamps to int64 ns since the epoch; naive values count as UTC."""
    s = pd.to_datetime(col, utc=True)
    return s.astype("datetime64[ns, UTC]").array.asi8.copy()


def _plain(col: pd.Series) -> list:
    """Values as plain Python objects for the writer: datetimes become ISO
    text, missing values None."""
    if pd.api.types.is_datetime64_any_dtype(col):
        s = pd.to_datetime(col, utc=True)
        text = s.dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        return text.where(s.notna(), None).tolist()
    return col.astype(object).where(col.notna(), None).tolist()


def _attr_columns(df: pd.DataFrame, fixed: set) -> list[str]:
    return [c for c in df.columns if c not in fixed]


def _is_text(col: pd.Series) -> bool:
    """True for an object column, not empty, with a plain str in every
    cell. (A column of str subclasses is not: it takes the general path,
    which writes the same text.)"""
    return col.dtype == object and _rs.log_all_str(col.to_numpy())


def _text_array(col: pd.Series, fill: bool = False) -> np.ndarray:
    """``col.astype(str)`` (after ``fillna("")`` with ``fill``) as an object
    array, which is the column's own array when every cell is a str
    already: the writer reads the strs where they are."""
    if _is_text(col):
        return col.to_numpy()
    return (col.fillna("") if fill else col).astype(str).to_numpy(dtype=object)


def _rows_of(index: pd.Index, keys: pd.Series) -> np.ndarray:
    """``index.get_indexer(keys.astype(str))``: the row of each key in a
    column of distinct ids, -1 for a key that is not there. Both sides as
    plain str go through one pass of the Rust coder instead of a hash index
    over millions of Python strings."""
    ids = index.to_numpy()
    if _is_text(keys) and ids.dtype == object and len(ids):
        res = _rs.log_factorize_str(np.concatenate([ids, keys.to_numpy()]), False)
        if res is not None:
            codes, first = res
            n = len(ids)
            if int(codes[:n].max()) == n - 1:  # the ids are distinct: codes 0..n-1 in order
                # A code that first shows up among the ids is an id's row.
                row_of_code = np.where(first < n, first, -1)
                return row_of_code[codes[n:]].astype(np.intp)
    return index.get_indexer(keys.astype(str))


def write_ocel2_json(ocel: OCEL, path: str) -> str:
    """Write ``ocel`` as OCEL 2.0 JSON. Object attribute values from
    ``objects`` get the time 1970-01-01T00:00:00Z (their initial value),
    rows of ``object_changes`` their own time."""
    events, objects, rel = ocel.events, ocel.objects, ocel.relations
    ev_cols = _attr_columns(events, {EID, TS, ACT})
    ob_cols = _attr_columns(objects, {OID, OTYPE})
    changes = ocel.object_changes if ocel.object_changes is not None else pd.DataFrame(columns=[OID, TS, FIELD])
    ch_cols = _attr_columns(changes, {OID, OTYPE, TS, FIELD})

    ob_index = pd.Index(objects[OID].astype(str))
    ob_type_of = pd.Series(objects[OTYPE].astype(str).to_numpy(), index=ob_index)

    # Object attributes as a long table: initial values, then changes. The
    # attribute of each row is a code into ``ob_names``: a list of names
    # with one entry per value is millions of pointers for nothing.
    ob_names: list[str] = []
    a_obj, a_name, a_time, a_val = [], [], [], []

    def name_code(names: list[str], c: str) -> int:
        if c not in names:
            names.append(c)
        return names.index(c)

    for c in ob_cols:
        mask = objects[c].notna().to_numpy()
        a_obj.append(np.flatnonzero(mask))
        a_name.append(np.full(int(mask.sum()), name_code(ob_names, c), dtype=np.int64))
        a_time.append(np.zeros(int(mask.sum()), dtype=np.int64))
        a_val += _plain(objects[c][mask])
    decl_ob: dict[str, dict[str, str]] = {}
    for c in ob_cols:
        for t in objects.loc[objects[c].notna(), OTYPE].astype(str).unique():
            decl_ob.setdefault(t, {})[c] = _attr_type(objects[c])
    if len(changes):
        ch = changes[changes[OID].astype(str).isin(ob_index)]
        ch_pos = ob_index.get_indexer(ch[OID].astype(str))
        ch_ns = _ns(ch[TS])
        for c in ch_cols:
            mask = ((ch[FIELD] == c) & ch[c].notna()).to_numpy()
            a_obj.append(ch_pos[mask])
            a_name.append(np.full(int(mask.sum()), name_code(ob_names, c), dtype=np.int64))
            a_time.append(ch_ns[mask])
            a_val += _plain(ch[c][mask])
            for t in ob_type_of.iloc[ch_pos[mask]].unique():
                decl_ob.setdefault(t, {}).setdefault(c, _attr_type(ch[c][mask].infer_objects()))
    a_obj = np.concatenate(a_obj) if a_obj else np.zeros(0, dtype=np.int64)
    a_name = np.concatenate(a_name) if a_name else np.zeros(0, dtype=np.int64)
    a_time = np.concatenate(a_time) if a_time else np.zeros(0, dtype=np.int64)
    # Initial values first, then changes by time, for each object.
    order = np.lexsort((a_time, a_obj))
    a_obj = a_obj[order]
    a_time = a_time[order]
    a_name = a_name[order]
    a_val = np.asarray(a_val + [None], dtype=object)[:-1][order]

    ev_index = pd.Index(events[EID].astype(str))
    ev_names: list[str] = []
    e_ev, e_name, e_val = [], [], []
    decl_ev: dict[str, dict[str, str]] = {}
    for c in ev_cols:
        mask = events[c].notna().to_numpy()
        e_ev.append(np.flatnonzero(mask))
        e_name.append(np.full(int(mask.sum()), name_code(ev_names, c), dtype=np.int64))
        e_val += _plain(events[c][mask])
        for t in events.loc[mask, ACT].astype(str).unique():
            decl_ev.setdefault(t, {})[c] = _attr_type(events[c])
    e_ev = np.concatenate(e_ev) if e_ev else np.zeros(0, dtype=np.int64)
    e_name = np.concatenate(e_name) if e_name else np.zeros(0, dtype=np.int64)
    order = np.argsort(e_ev, kind="stable")
    e_ev = e_ev[order]
    e_name = e_name[order]
    e_val = np.asarray(e_val + [None], dtype=object)[:-1][order]

    r_ev = _rows_of(ev_index, rel[EID])
    r_ok = (r_ev >= 0) if _is_text(rel[OID]) else (r_ev >= 0) & rel[OID].notna().to_numpy()
    qual = rel[QUAL] if QUAL in rel.columns else pd.Series("", index=rel.index)

    o2o = ocel.o2o if ocel.o2o is not None else pd.DataFrame(columns=[OID, OID_2, QUAL])
    o_src = _rows_of(ob_index, o2o[OID]) if len(o2o) else np.zeros(0, dtype=np.int64)
    o_ok = o_src >= 0

    object_types = sorted(set(objects[OTYPE].astype(str)))
    event_types = sorted(set(events[ACT].astype(str)))
    _rs.ocel_write_json(
        path,
        [(t, sorted(decl_ob.get(t, {}).items())) for t in object_types],
        [(t, sorted(decl_ev.get(t, {}).items())) for t in event_types],
        _text_array(objects[OID]),
        _text_array(objects[OTYPE]),
        a_obj.astype(np.int64),
        [str(c) for c in ob_names],
        a_name,
        a_time.astype(np.int64),
        a_val,
        o_src[o_ok].astype(np.int64),
        _text_array(o2o[OID_2][o_ok]),
        _text_array(o2o[QUAL][o_ok], fill=True),
        _text_array(events[EID]),
        _text_array(events[ACT]),
        _ns(events[TS]),
        e_ev.astype(np.int64),
        [str(c) for c in ev_names],
        e_name,
        e_val,
        r_ev[r_ok].astype(np.int64),
        _text_array(rel[OID][r_ok]),
        _text_array(qual[r_ok], fill=True),
    )
    return path


# ── encoding for the Rust algorithms ─────────────────────────────────


def _unique_rows(df: pd.DataFrame, key: str) -> pd.DataFrame:
    """``df`` with one row per ``key`` and a 0..n index; the frame itself
    (no copy) when it already is."""
    if df[key].is_unique and isinstance(df.index, pd.RangeIndex) and df.index.start == 0 and df.index.step == 1:
        return df
    return df.drop_duplicates(key).reset_index(drop=True)


class _Codes:
    """The OCEL as integer arrays: events in frame order, objects in frame
    order, relations as (event position, object position)."""

    def __init__(self, ocel: OCEL):
        events = _unique_rows(ocel.events, EID)
        objects = _unique_rows(ocel.objects, OID)
        rel = ocel.relations
        self.events, self.objects = events, objects
        self.act_codes, self.act_names = pd.factorize(events[ACT].astype(str))
        self.act_codes = self.act_codes.astype(np.int32)
        self.ev_ns = _ns(events[TS]) if len(events) else np.zeros(0, dtype=np.int64)
        self.oids = objects[OID].astype(str).to_numpy()
        self.types = object_types(ocel)
        type_pos = {t: i for i, t in enumerate(self.types)}
        self.obj_type = objects[OTYPE].astype(str).map(type_pos).fillna(-1).astype(np.int32).to_numpy()
        ev_pos = pd.Index(events[EID]).get_indexer(rel[EID])
        ob_pos = pd.Index(objects[OID]).get_indexer(rel[OID])
        ok = (ev_pos >= 0) & (ob_pos >= 0)
        self.rel_ev = ev_pos[ok].astype(np.int64)
        self.rel_obj = ob_pos[ok].astype(np.int64)
        # Rank of each object id in text order, to orient symmetric pairs.
        rank = np.empty(len(self.oids), dtype=np.int64)
        rank[np.argsort(self.oids, kind="stable")] = np.arange(len(self.oids))
        self.rank = rank

    @staticmethod
    def of(ocel: OCEL) -> "_Codes":
        """The codes for ``ocel``, built once per set of frames. Replacing a
        frame (``ocel.events = ...``) builds them again."""
        key = tuple((id(f), len(f)) for f in (ocel.events, ocel.objects, ocel.relations))
        cached = getattr(ocel, "_codes", None)
        if cached is None or cached[0] != key:
            cached = (key, _Codes(ocel))
            ocel._codes = cached
        return cached[1]


# ── queries ──────────────────────────────────────────────────────────


def object_types(ocel: OCEL) -> list[str]:
    """Object types in order of first appearance in ``objects``."""
    return [str(t) for t in pd.unique(ocel.objects[OTYPE].dropna())]


def ocel_get_object_types(ocel: OCEL) -> list[str]:
    return object_types(ocel)


def ocel_object_type_activities(ocel: OCEL) -> dict[str, set[str]]:
    """Activities of the events each object type takes part in."""
    pairs = ocel.relations[[OTYPE, ACT]].dropna().drop_duplicates()
    return {str(t): set(g[ACT].astype(str)) for t, g in pairs.groupby(OTYPE, sort=False)}


def ocel_objects_summary(ocel: OCEL) -> pd.DataFrame:
    """One row per object with at least one event, sorted by id: the
    activities of its lifecycle, first and last timestamp, duration in
    seconds, and the set of objects it shares an event with."""
    c = _Codes.of(ocel)
    out = _rs.ocel_objects_summary(
        c.act_codes, c.ev_ns, c.rel_ev, c.rel_obj, list(c.act_names), c.oids.tolist(),
    )
    has = out["start"] != np.iinfo(np.int64).min
    start = pd.to_datetime(out["start"][has], utc=True)
    end = pd.to_datetime(out["end"][has], utc=True)
    df = pd.DataFrame({
        OID: c.oids[has],
        "activities_lifecycle": [a for a, h in zip(out["activities"], has) if h],
        "lifecycle_start": start,
        "lifecycle_end": end,
        "lifecycle_duration": (out["end"][has] - out["start"][has]) / 1e9,
        "interacting_objects": [s for s, h in zip(out["interacting"], has) if h],
    })
    return df.sort_values(OID, kind="mergesort").reset_index(drop=True)


def ocel_flattening(ocel: OCEL, object_type: str) -> pd.DataFrame:
    """The classic event log of one object type: every event of every
    object of that type, the object as the case. Event attributes stay as
    columns; object attributes get the ``case:`` prefix. Rows follow the
    event order, then the relation order within an event."""
    c = _Codes.of(ocel)
    t = c.types.index(str(object_type)) if str(object_type) in c.types else -2
    mask = c.obj_type[c.rel_obj] == t
    order = np.argsort(c.rel_ev[mask], kind="stable")
    ev_pos = c.rel_ev[mask][order]
    ob_pos = c.rel_obj[mask][order]
    events = c.events.take(ev_pos).reset_index(drop=True)
    objects = c.objects.take(ob_pos).reset_index(drop=True)
    out = pd.DataFrame({EID: events[EID], "time:timestamp": events[TS], "concept:name": events[ACT]})
    for col in events.columns:
        if col not in (EID, TS, ACT):
            out[col] = events[col]
    out["case:concept:name"] = objects[OID]
    out["case:ocel:type"] = objects[OTYPE]
    for col in objects.columns:
        if col not in (OID, OTYPE):
            out["case:" + col] = objects[col]
    return out


def discover_ocdfg(ocel: OCEL) -> dict:
    """Object-centric directly-follows graph.

    Same keys as pm4py's result for what the app reads, but every set is
    replaced by its size:

    * ``activities``: set of activity names;
    * ``object_types``: set of object types;
    * ``activities_indep["events"]``: {activity: number of events};
    * ``edges[view][object type][(a, b)]`` for view ``total_objects``
      (traversals: one per object per consecutive pair of its events),
      ``unique_objects`` (distinct objects) and ``event_couples``
      (distinct event pairs).
    """
    c = _Codes.of(ocel)
    out = _rs.ocel_ocdfg(c.act_codes, c.ev_ns, c.rel_ev, c.rel_obj, c.obj_type)
    edges: dict[str, dict] = {"event_couples": {}, "unique_objects": {}, "total_objects": {}}
    names = list(c.act_names)
    for t, a, b, tot, uniq, coup in zip(
        out["type"], out["a"], out["b"], out["total"], out["unique_objects"], out["event_couples"]
    ):
        if t < 0:
            continue
        ot, key = c.types[t], (names[a], names[b])
        edges["total_objects"].setdefault(ot, {})[key] = int(tot)
        edges["unique_objects"].setdefault(ot, {})[key] = int(uniq)
        edges["event_couples"].setdefault(ot, {})[key] = int(coup)
    counts = pd.Series(c.act_codes).value_counts()
    return {
        "activities": set(names),
        "object_types": set(c.types),
        "activities_indep": {"events": {names[i]: int(n) for i, n in counts.items()}},
        "edges": edges,
    }


_GRAPH_TYPES = {
    "object_interaction", "object_descendants", "object_inheritance", "object_cobirth", "object_codeath",
}


def discover_objects_graph(ocel: OCEL, graph_type: str = "object_interaction") -> set[tuple[str, str]]:
    """Object-level graph as a set of (object, object) pairs.

    * ``object_interaction``: the two objects share an event.
    * ``object_cobirth``: both lifecycles start in the same event.
    * ``object_codeath``: both lifecycles end in the same event.
    * ``object_descendants``: (a, b) when b's lifecycle starts in an event
      of a that is not a's first.
    * ``object_inheritance``: (a, b) when a's lifecycle ends in the event
      that starts b's, unless both objects live only in that event.

    The symmetric graphs list each pair once, smaller id first.
    """
    if graph_type not in _GRAPH_TYPES:
        raise ValueError(f"Unknown graph type {graph_type!r}")
    c = _Codes.of(ocel)
    src, tgt = _rs.ocel_objects_graph(graph_type, c.ev_ns, c.rel_ev, c.rel_obj, c.rank)
    return set(zip(c.oids[src].tolist(), c.oids[tgt].tolist()))


def extract_ocel_features(ocel: OCEL, obj_type: str, limit: int | None = None) -> pd.DataFrame:
    """Numeric features of each object of ``obj_type``, one row per object
    in ``objects`` order; with ``limit``, only the first ``limit`` objects
    (the columns are the same, they come from the whole log). Columns, all
    float:

    * lifecycle length (events), duration (s), start and end (epoch s);
    * degree centrality and degree in the interaction graph; in- and
      out-degree in the descendants and inheritance graphs; degree in the
      co-birth and co-death graphs;
    * ``@@ocel_lif_activity_<a>``: events of activity a, for every activity;
    * ``@@object_interaction_graph_<t>``: interacting objects of type t;
    * ``@@object_lifecycle_unq_act``: distinct activities;
    * ``@@ocel_lif_path_<a>##<b>``: times b directly follows a, for every
      pair seen in any object's lifecycle, sorted by name.
    """
    c = _Codes.of(ocel)
    rows = np.flatnonzero(c.objects[OTYPE].astype(str).to_numpy() == str(obj_type))
    if limit is not None:
        rows = rows[: max(int(limit), 0)]
    out = _rs.ocel_features(
        c.act_codes, c.ev_ns, c.rel_ev, c.rel_obj, c.obj_type, c.rank,
        rows.astype(np.int64), len(c.act_names), len(c.types),
    )
    names = list(c.act_names)
    fixed = [
        "@@object_lifecycle_length", "@@object_lifecycle_duration",
        "@@object_lifecycle_start_timestamp", "@@object_lifecycle_end_timestamp",
        "@@object_degree_centrality", "@@object_general_interaction_graph",
        "@@object_general_descendants_graph_ascendants", "@@object_general_descendants_graph_descendants",
        "@@object_general_inheritance_graph_ascendants", "@@object_general_inheritance_graph_descendants",
        "@@object_cobirth", "@@object_codeath",
    ]
    cols = (
        fixed
        + ["@@ocel_lif_activity_" + a for a in names]
        + ["@@object_interaction_graph_" + t for t in c.types]
        + ["@@object_lifecycle_unq_act"]
    )
    df = pd.DataFrame(out["matrix"], columns=cols)
    path_names = [f"{names[a]}##{names[b]}" for a, b in zip(out["path_a"], out["path_b"])]
    order = sorted(range(len(path_names)), key=lambda i: path_names[i])
    col_of = np.empty(len(path_names), dtype=np.int64)
    col_of[order] = np.arange(len(order))
    paths = np.zeros((len(rows), len(path_names)))
    paths[out["path_row"], col_of[out["path_id"]]] = out["path_count"]
    path_df = pd.DataFrame(paths, columns=["@@ocel_lif_path_" + path_names[i] for i in order])
    return pd.concat([df, path_df], axis=1)


def discover_oc_petri_net(ocel: OCEL) -> dict:
    """Object-centric Petri net: per object type, the Inductive Miner net
    of the flattened log. Returns ``{"petri_nets": {type: (net, im, fm)},
    "object_types": set, "activities": set}``; types are in the order of
    ``ocel_get_object_types``."""
    from app.services.pm.discovery import discover_petri_net_inductive

    nets = {}
    for ot in object_types(ocel):
        flat = ocel_flattening(ocel, ot)
        if flat.empty:
            continue
        nets[str(ot)] = discover_petri_net_inductive(flat)
    return {
        "petri_nets": nets,
        "object_types": set(nets),
        "activities": set(ocel.events[ACT].astype(str)),
    }


# ── conversion ───────────────────────────────────────────────────────


def convert_log_to_ocel(
    df: pd.DataFrame,
    activity_column: str = "concept:name",
    timestamp_column: str = "time:timestamp",
    object_types: list[str] | None = None,
    obj_separator: str = " AND ",
) -> OCEL:
    """A classic event table to an OCEL. Each row is an event (id = its
    position); each column in ``object_types`` is an object type whose ids
    the row lists, several split by ``obj_separator``. Rows keep their
    order and their timestamps as given."""
    if not object_types:
        raise ValueError("object_types must name at least one column")
    n = len(df)
    eids = pd.Series(np.arange(n).astype(str), dtype=object)
    events = pd.DataFrame({
        EID: eids.to_numpy(),
        ACT: df[activity_column].to_numpy(),
        TS: df[timestamp_column].array,
    })
    parts = []
    for k, col in enumerate(object_types):
        vals = df[col].reset_index(drop=True)
        vals = vals[vals.notna()].astype(str).str.split(obj_separator, regex=False).explode()
        vals = vals[vals.notna() & (vals != "")]
        sub = pd.DataFrame({"_row": vals.index.to_numpy(), "_col": k, OID: vals.to_numpy(), OTYPE: col})
        sub["_seq"] = sub.groupby("_row").cumcount()
        parts.append(sub)
    rel = pd.concat(parts, ignore_index=True).sort_values(["_row", "_col", "_seq"], kind="mergesort")
    rel = rel.drop_duplicates(["_row", OID])
    objects = rel.drop_duplicates(OID)[[OID, OTYPE]].reset_index(drop=True)
    relations = pd.DataFrame({
        EID: eids.to_numpy()[rel["_row"].to_numpy()],
        ACT: events[ACT].to_numpy()[rel["_row"].to_numpy()],
        TS: events[TS].array[rel["_row"].to_numpy()],
        OID: rel[OID].to_numpy(),
        OTYPE: rel[OTYPE].to_numpy(),
        QUAL: "",
    })
    return OCEL(events=events, objects=objects, relations=relations.reset_index(drop=True))
