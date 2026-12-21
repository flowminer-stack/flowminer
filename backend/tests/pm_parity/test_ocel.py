"""OCEL parity: app.services.pm.ocel against pm4py 2.7.22.4.

Readers are compared frame by frame after normalising row order and
dtypes. Known, intended differences:

* Timestamps with a UTC offset: pm4py's OCEL 2.0 JSON reader drops the
  offset (``...T00:00:00+02:00`` reads as 00:00 UTC). We apply it.
* An object id that appears twice: both readers keep the last entry, but
  pm4py also keeps attribute changes of the replaced entry. We don't.
* All-empty attribute columns: pm4py sometimes keeps them and sometimes
  drops them; the comparison ignores columns with no values.
* OC-DFG returns counts where pm4py returns sets; the counts are compared
  to the sizes of pm4py's sets.
* OC Petri nets: we run the Inductive Miner on each object type's
  flattened log (van der Aalst and Berti 2020). pm4py's
  ``discover_oc_petri_net`` runs it on the type's directly-follows graph
  instead, which gives a different net for some types. The test compares
  with pm4py's IM on pm4py's flattened log.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from tests.pm_parity import oracle
from tests.pm_parity.logs import OCEL_FILES

pm4py = oracle.pm4py

from app.services.pm import ocel as ours  # noqa: E402

GRAPHS = ["object_interaction", "object_descendants", "object_inheritance", "object_cobirth", "object_codeath"]

CRAFTED = {
    "objectTypes": [
        {"name": "T", "attributes": [
            {"name": "x", "type": "integer"}, {"name": "y", "type": "string"},
            {"name": "z", "type": "string"}, {"name": "b", "type": "boolean"}, {"name": "d", "type": "time"},
        ]},
        {"name": "U", "attributes": []},
    ],
    "eventTypes": [
        {"name": "A", "attributes": [{"name": "cost", "type": "float"}, {"name": "who", "type": "string"}]},
        {"name": "B", "attributes": []},
    ],
    "objects": [
        {"id": "o1", "type": "T", "attributes": [
            {"name": "x", "value": 1, "time": "2024-01-03T00:00:00Z"},
            {"name": "x", "value": 2, "time": "2024-01-02T00:00:00Z"},
            {"name": "y", "value": "007", "time": "2024-01-05T00:00:00Z"},
            {"name": "z", "value": "abc", "time": "1970-01-01T00:00:00Z"},
            {"name": "b", "value": True, "time": "1970-01-01T00:00:00Z"},
            {"name": "d", "value": "2024-02-01T10:00:00Z", "time": "1970-01-01T00:00:00Z"},
        ], "relationships": [{"objectId": "u1", "qualifier": "has"}]},
        {"id": "u1", "type": "U"},
        {"id": "lonely", "type": "U"},
        {"id": "o2", "type": "T", "attributes": [
            {"name": "y", "value": "12", "time": "2024-01-01T00:00:00Z"},
            {"name": "y", "value": "null", "time": "2024-01-01T00:00:00Z"},
        ]},
    ],
    "events": [
        {"id": "e2", "type": "B", "time": "2024-01-02T00:00:00Z", "relationships": [{"objectId": "o1", "qualifier": "q"}]},
        {"id": "e1", "type": "A", "time": "2024-01-01T00:00:00Z",
         "attributes": [{"name": "cost", "value": 3.5}, {"name": "who", "value": "bob"}],
         "relationships": [{"objectId": "o1", "qualifier": "q1"}, {"objectId": "u1", "qualifier": ""},
                           {"objectId": "o2", "qualifier": "q2"}]},
        {"id": "e3", "type": "A", "time": "2024-01-01T00:00:00Z", "attributes": [{"name": "cost", "value": 4}],
         "relationships": []},
        {"id": "e4", "type": "B", "time": "2024-01-04T00:00:00.5Z", "relationships": [
            {"objectId": "o2", "qualifier": "q"}, {"objectId": "o2", "qualifier": "again"},
            {"objectId": "ghost", "qualifier": "q"}]},
        {"id": "e5", "type": "A", "time": "2024-01-05T00:00:00Z", "attributes": [{"name": "cost", "value": 1.0}],
         "relationships": [{"objectId": "o2", "qualifier": "q"}, {"objectId": "o1", "qualifier": "q"}]},
    ],
}


# ── comparison helpers ───────────────────────────────────────────────


def _norm(v):
    if v is None or v is pd.NaT or (isinstance(v, float) and math.isnan(v)):
        return None
    if isinstance(v, pd.Timestamp):
        return ("t", (v.tz_convert("UTC") if v.tzinfo else v).value)
    if isinstance(v, (bool, np.bool_)):
        return ("b", bool(v))
    if isinstance(v, (int, float, np.integer, np.floating)):
        return ("n", round(float(v), 6))
    if isinstance(v, str):
        try:
            return ("n", round(float(v), 6))
        except ValueError:
            return ("s", v)
    if isinstance(v, (list, tuple)):
        return ("l", tuple(_norm(x) for x in v))
    if isinstance(v, (set, frozenset)):
        return ("S", frozenset(_norm(x) for x in v))
    return ("?", str(v))


def assert_frames_match(a: pd.DataFrame, b: pd.DataFrame, keys: list[str]):
    """Same rows and values after sorting by ``keys``; columns with no
    values and pm4py's internal ``@@`` columns are ignored."""
    def keep(df):
        return df[[c for c in df.columns if not str(c).startswith("@@") and not df[c].isna().all()]]

    a, b = keep(a), keep(b)
    assert set(a.columns) == set(b.columns)
    assert len(a) == len(b)
    if not len(a):
        return
    cols = sorted(a.columns)

    def prep(df):
        df = df[cols].astype(object).apply(lambda c: c.map(_norm))
        key = df[keys].astype(str).agg("|".join, axis=1)
        return df.assign(_k=key).sort_values("_k", kind="mergesort").drop(columns="_k").reset_index(drop=True)

    pa, pb = prep(a), prep(b)
    for c in cols:
        bad = pd.Series([x != y for x, y in zip(pa[c], pb[c])], dtype=bool)
        assert not bad.any(), f"column {c}: {pa.loc[bad, c].head(3).tolist()} vs {pb.loc[bad, c].head(3).tolist()}"


def assert_ocel_match(o, p, skip=()):
    for name, keys in [
        ("events", ["ocel:eid"]),
        ("objects", ["ocel:oid"]),
        ("relations", ["ocel:eid", "ocel:oid"]),
        ("o2o", ["ocel:oid", "ocel:oid_2", "ocel:qualifier"]),
        ("object_changes", ["ocel:oid", "ocel:timestamp", "ocel:field"]),
    ]:
        if name in skip:
            continue
        a, b = getattr(o, name), getattr(p, name)
        a = a if a is not None else pd.DataFrame()
        b = b if b is not None else pd.DataFrame()
        if len(a) == 0 and len(b) == 0:
            continue
        assert_frames_match(a, b, keys)


# ── fixtures ─────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    """Every reader format, written by pm4py from the bundled logs, with
    the pm4py reader for each."""
    d = tmp_path_factory.mktemp("ocel")
    om = pm4py.read_ocel_json(str(OCEL_FILES["order-management"]))
    cl = pm4py.read_ocel2_json(str(OCEL_FILES["container-logistics"]))
    out = {
        "om.jsonocel": (str(OCEL_FILES["order-management"]), pm4py.read_ocel_json),
        "cl.json": (str(OCEL_FILES["container-logistics"]), pm4py.read_ocel2_json),
    }
    for tag, log in [("om", om), ("cl", cl)]:
        writes = [
            (f"{tag}2.xml", pm4py.write_ocel2_xml, pm4py.read_ocel2_xml),
            (f"{tag}2.sqlite", pm4py.write_ocel2_sqlite, pm4py.read_ocel2_sqlite),
            (f"{tag}1.jsonocel", pm4py.write_ocel_json, pm4py.read_ocel_json),
        ]
        if tag == "om":
            writes += [
                (f"{tag}2.json", pm4py.write_ocel2_json, pm4py.read_ocel2_json),
                (f"{tag}1.xmlocel", pm4py.write_ocel_xml, pm4py.read_ocel_xml),
                (f"{tag}1.sqlite", pm4py.write_ocel_sqlite, pm4py.read_ocel_sqlite),
            ]
        for name, write, read in writes:
            path = str(d / name)
            write(log, path)
            out[name] = (path, read)
    crafted = d / "crafted.json"
    import json

    crafted.write_text(json.dumps(CRAFTED))
    out["crafted.json"] = (str(crafted), pm4py.read_ocel2_json)
    return out


@pytest.fixture(scope="module")
def logs():
    """The two bundled logs, read by both."""
    return {
        "order-management": (ours.read_ocel(str(OCEL_FILES["order-management"])),
                             pm4py.read_ocel_json(str(OCEL_FILES["order-management"]))),
        "container-logistics": (ours.read_ocel(str(OCEL_FILES["container-logistics"])),
                                pm4py.read_ocel2_json(str(OCEL_FILES["container-logistics"]))),
    }


LOG_NAMES = ["order-management", "container-logistics"]


# ── readers and writer ───────────────────────────────────────────────


@pytest.mark.parametrize("name", [
    "om.jsonocel", "cl.json", "om2.xml", "om2.sqlite", "om2.json", "om1.jsonocel", "om1.xmlocel", "om1.sqlite",
    "cl2.xml", "cl2.sqlite", "cl1.jsonocel", "crafted.json",
])
def test_reader_matches_pm4py(files, name):
    path, read = files[name]
    assert_ocel_match(ours.read_ocel(path), read(path))


def test_reader_applies_utc_offsets(tmp_path):
    """pm4py ignores the offset here; 22:00 UTC is the right reading."""
    import json

    log = json.loads(json.dumps(CRAFTED))
    log["events"][0]["time"] = "2024-01-02T00:00:00+02:00"
    path = tmp_path / "offset.json"
    path.write_text(json.dumps(log))
    ev = ours.read_ocel(str(path)).events.set_index("ocel:eid")
    assert ev.loc["e2", "ocel:timestamp"] == pd.Timestamp("2024-01-01T22:00:00Z")


def test_reader_cleanup_rules(files):
    """Isolated objects and events go, unknown objects are skipped, a
    repeated (event, object) pair keeps its last qualifier."""
    o = ours.read_ocel(files["crafted.json"][0])
    assert "lonely" not in set(o.objects["ocel:oid"])
    assert "e3" not in set(o.events["ocel:eid"])
    assert "ghost" not in set(o.relations["ocel:oid"])
    rel = o.relations.set_index(["ocel:eid", "ocel:oid"])
    assert rel.loc[("e4", "o2"), "ocel:qualifier"] == "again"
    assert o.objects.set_index("ocel:oid").loc["o1", "x"] == 1
    assert list(o.object_changes["ocel:field"]) == ["y", "x"]


@pytest.mark.parametrize("log", LOG_NAMES)
def test_writer_round_trip(logs, tmp_path, log):
    o, _ = logs[log]
    path = str(tmp_path / "out.json")
    ours.write_ocel2_json(o, path)
    back = ours.read_ocel(path)
    # pm4py reads our file to the same frames we do.
    assert_ocel_match(back, pm4py.read_ocel2_json(path))
    # Events, objects and relations survive. A change of an attribute the
    # object had no first value for comes back as the first value, as
    # with pm4py's own writer and reader.
    assert_ocel_match(back, o, skip=("objects", "object_changes"))
    assert len(back.objects) == len(o.objects)


def test_xml_entities_are_not_expanded(tmp_path):
    path = tmp_path / "evil.xml"
    path.write_text(
        '<?xml version="1.0"?><!DOCTYPE log [<!ENTITY x "boom">]>'
        '<log><objects><object id="&x;" type="t"/></objects>'
        '<events><event id="e" type="a" time="2024-01-01T00:00:00Z"><objects>'
        '<relationship object-id="&x;" qualifier=""/></objects></event></events></log>'
    )
    with pytest.raises(ValueError):
        ours.read_ocel(str(path))


def test_unreadable_json_raises_valueerror(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text('{"events": [{"id": 1}]')
    with pytest.raises(ValueError):
        ours.read_ocel(str(path))


# ── queries ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("log", LOG_NAMES)
def test_object_types_and_activities(logs, log):
    o, p = logs[log]
    assert ours.ocel_get_object_types(o) == list(pm4py.ocel_get_object_types(p))
    assert ours.ocel_object_type_activities(o) == pm4py.ocel_object_type_activities(p)


@pytest.mark.parametrize("log", LOG_NAMES)
def test_objects_summary(logs, log):
    o, p = logs[log]
    a, b = ours.ocel_objects_summary(o), pm4py.ocel_objects_summary(p)
    assert list(a.columns) == list(b.columns)
    assert list(a["ocel:oid"]) == list(b["ocel:oid"])
    assert_frames_match(a, b, ["ocel:oid"])


@pytest.mark.parametrize("log", LOG_NAMES)
def test_flattening(logs, log):
    o, p = logs[log]
    for ot in ours.ocel_get_object_types(o):
        a, b = ours.ocel_flattening(o, ot), pm4py.ocel_flattening(p, ot)
        assert list(a.columns) == list(b.columns)
        assert_frames_match(a, b, ["case:concept:name", "ocel:eid"])
        # Same event order within each case.
        def order(df):
            return df.sort_values("case:concept:name", kind="stable")[["case:concept:name", "ocel:eid"]].values.tolist()
        assert order(a) == order(b)


@pytest.mark.parametrize("log", LOG_NAMES)
def test_ocdfg(logs, log):
    o, p = logs[log]
    a, b = ours.discover_ocdfg(o), pm4py.discover_ocdfg(p)
    assert a["activities"] == b["activities"]
    assert a["activities_indep"]["events"] == {k: len(v) for k, v in b["activities_indep"]["events"].items()}
    for view in ("total_objects", "unique_objects", "event_couples"):
        assert a["edges"][view] == {
            ot: {k: len(v) for k, v in m.items()} for ot, m in b["edges"][view].items()
        }


@pytest.mark.parametrize("log", LOG_NAMES)
@pytest.mark.parametrize("graph", GRAPHS)
def test_objects_graph(logs, log, graph):
    o, p = logs[log]
    assert ours.discover_objects_graph(o, graph) == pm4py.discover_objects_graph(p, graph_type=graph)


@pytest.mark.parametrize("log,types", [
    ("order-management", None),
    ("container-logistics", ["Truck", "Vehicle"]),
])
def test_features(logs, log, types):
    o, p = logs[log]
    for ot in types or ours.ocel_get_object_types(o):
        a, b = ours.extract_ocel_features(o, ot), pm4py.extract_ocel_features(p, obj_type=ot)
        assert list(a.columns) == list(b.columns)
        assert a.shape == b.shape
        np.testing.assert_allclose(a.to_numpy(float), b.to_numpy(float), rtol=1e-9, atol=1e-6)


@pytest.mark.parametrize("log", LOG_NAMES)
def test_oc_petri_net(logs, log):
    """Each type's net is the Inductive Miner net of its flattened log,
    checked against pm4py's IM on pm4py's flattening."""
    o, p = logs[log]
    nets = ours.discover_oc_petri_net(o)["petri_nets"]
    assert list(nets) == ours.ocel_get_object_types(o)
    for ot, net in nets.items():
        ref = pm4py.discover_petri_net_inductive(pm4py.ocel_flattening(p, ot), **oracle.KEYS)
        assert oracle.net_signature(*net) == oracle.net_signature(*oracle.net_from_pm4py(*ref)), ot


def test_convert_log_to_ocel():
    df = pd.DataFrame({
        "order": ["o1", "o1", None, "o2 AND o3", "o2"],
        "item": ["i1", None, "i2", "i3", "i1"],
        "concept:name": ["A", "B", "C", "D", "A"],
        "time:timestamp": pd.to_datetime(["2024-01-01", "2024-01-02", "2024-01-03", "2024-01-02", "2024-01-01"]),
        "extra": [1, 2, 3, 4, 5],
    }, index=[5, 3, 9, 1, 0])
    for c in ("order", "item"):
        df[c] = df[c].astype("string")
    a = ours.convert_log_to_ocel(df, object_types=["order", "item"])
    b = pm4py.convert_log_to_ocel(df, activity_column="concept:name", timestamp_column="time:timestamp",
                                  object_types=["order", "item"])
    assert_ocel_match(a, b)
    assert list(a.objects["ocel:oid"]) == list(b.objects["ocel:oid"])
    assert list(a.events["ocel:eid"]) == list(b.events["ocel:eid"])


def test_xml_object_elements_as_relationships(tmp_path):
    """Some exporters write ``<object object-id=..>`` instead of
    ``<relationship object-id=..>`` inside an event's ``<objects>``."""
    path = tmp_path / "alt.xml"
    path.write_text(
        '<?xml version="1.0"?><log><objects><object id="o1" type="t"><attributes/>'
        '<objects><object object-id="o2" qualifier="q"/></objects></object>'
        '<object id="o2" type="t"/></objects>'
        '<events><event id="e" type="a" time="2024-01-01T00:00:00Z"><objects>'
        '<object object-id="o1" qualifier="x"/><object object-id="o2" qualifier="y"/>'
        '</objects></event></events></log>'
    )
    o = ours.read_ocel(str(path))
    assert sorted(o.relations["ocel:oid"]) == ["o1", "o2"]
    assert o.o2o[["ocel:oid", "ocel:oid_2"]].values.tolist() == [["o1", "o2"]]
