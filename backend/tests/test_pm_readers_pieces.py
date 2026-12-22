"""The XES and OCEL readers work through a file in pieces: XES is cut at
trace starts and parsed on all cores, OCEL 2.0 JSON is read a stretch at a
time. Both take the piece size as an argument, so these tests can put a
cut between every two traces and a reload inside every value, and compare
with one pass over the whole document.
"""

from __future__ import annotations

import gzip
import json
import math
import random

import flowminer_accel as rs
import numpy as np
import pytest

from app.services.pm import ocel as pmo


def _plain(o):
    if isinstance(o, np.ndarray):
        return [_plain(x) for x in o.tolist()]
    if isinstance(o, float):
        return "nan" if math.isnan(o) else repr(o)
    if isinstance(o, dict):
        return {k: _plain(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_plain(x) for x in o]
    if hasattr(o, "value") and hasattr(o, "isoformat"):
        return ("ts", o.value)
    return repr(o)


def _xes(seed: int) -> bytes:
    r = random.Random(seed)

    def attr(depth=0):
        tag = r.choice(["string", "string", "date", "int", "float", "boolean", "id"] + (["list"] if depth < 1 else []))
        key = r.choice(["concept:name", "time:timestamp", "org:resource", "amount", "flag", "mix", ""])
        if tag == "list":
            return f'<list key="{key}">' + "".join(attr(depth + 1) for _ in range(r.randint(0, 2))) + "</list>"
        val = {
            "date": r.choice(["2020-01-02T03:04:05Z", "2021-12-31T23:59:59.5+02:00", "bad"]),
            "int": r.choice(["1", "-5", "3.5", "abc"]),
            "float": r.choice(["1.5", "x", "0"]),
            "boolean": r.choice(["true", "false", "1"]),
        }.get(tag, r.choice(["a", "A &amp; B", "ünï", "", "&lt;trace&gt;"]))
        body = f'<{tag} key="{key}" value="{val}"'
        return body + ("/>" if r.random() < 0.5 else f"></{tag}>")

    out = ['<?xml version="1.0"?>', "<!-- written by a test, <trace> in a comment -->", '<log xes.version="1.0">',
           '<global scope="event"><string key="concept:name" value="U"/></global>']
    for _ in range(r.randint(1, 9)):
        if r.random() < 0.15:
            out.append(r.choice(["<!-- note -->", "<!-- <trace> fake -->", "<![CDATA[ <trace> ]]>", "<trace/>"]))
        if r.random() < 0.1:
            out.append("<event>" + attr() + "</event>")  # an event outside any trace
        out.append("<trace>" + "".join(attr() for _ in range(r.randint(0, 3))))
        for _ in range(r.randint(0, 5)):
            out.append("<event>" + "".join(attr() for _ in range(r.randint(0, 6))) + "</event>")
        out.append("</trace>")
    out.append("</log>")
    return "\n".join(out).encode()


def _xes_ids(seed: int) -> bytes:
    """Traces of many events whose id column is distinct on nearly every
    row: the reader joins such a column without looking its strings up.
    Some ids come back in later traces, some cells are missing, and one
    trace switches the column to numbers."""
    r = random.Random(seed)
    out = ['<?xml version="1.0"?>', '<log xes.version="1.0">']
    k = 0
    for t in range(r.randint(3, 6)):
        out.append(f'<trace><string key="concept:name" value="case {t}"/><string key="tid" value="t{t % 2}"/>')
        for _ in range(r.randint(60, 150)):
            k += 1
            ident = f"id-{k}" if r.random() < 0.97 else f"id-{r.randint(1, k)}"
            cells = [f'<string key="concept:name" value="{r.choice("abc")}"/>']
            if r.random() < 0.98:
                cells.append(f'<string key="identity:id" value="{ident}"/>')
            if seed % 4 == 3 and t == 2:
                cells.append(f'<int key="identity:id" value="{k}"/>')
            cells.append(f'<string key="uuid" value="u&amp;{k}"/>')
            out.append("<event>" + "".join(cells) + "</event>")
        out.append("</trace>")
    out.append("</log>")
    return "\n".join(out).encode()


@pytest.mark.parametrize("seed", range(12))
def test_xes_id_columns_in_pieces(seed):
    doc = _xes_ids(seed)
    whole = _plain(rs.xes_read(doc, 1 << 30))
    for piece in (16, 9000, 30000):
        assert _plain(rs.xes_read(doc, piece)) == whole, piece


@pytest.mark.parametrize("seed", range(60))
def test_xes_in_pieces_is_xes_in_one_pass(seed, tmp_path):
    doc = _xes(seed)
    whole = _plain(rs.xes_read(doc, 1 << 30))
    for piece in (16, 200, 3000):
        assert _plain(rs.xes_read(doc, piece)) == whole, piece
    path = tmp_path / "log.xes.gz"
    path.write_bytes(gzip.compress(doc))
    assert _plain(rs.xes_read_path(str(path), 64)) == whole
    # Trace attributes given once per trace, repeated here, are the same columns.
    compact = rs.xes_read(doc, 200, True)
    for col in compact["columns"]:
        if "repeat" in col:
            col["data"] = np.repeat(col["data"], col.pop("repeat"))
    assert _plain(compact) == whole


def _ocel(seed: int) -> dict:
    r = random.Random(seed)
    oids = [f"o{r.randint(0, 6)}" for _ in range(r.randint(1, 8))]  # ids repeat on purpose
    objects = []
    for oid in oids:
        o = {"id": oid, "type": r.choice(["order", "item"])}
        if r.random() < 0.7:
            o["attributes"] = [
                {"name": r.choice(["price", "note"]), "value": r.choice([1, 2.5, "x", None, [1, "a"], {"b": 1}]),
                 "time": r.choice(["1970-01-01T00:00:00Z", "2021-03-04T10:00:00Z"])}
                for _ in range(r.randint(0, 3))
            ]
        if r.random() < 0.5:
            o["relationships"] = [{"objectId": f"o{r.randint(0, 8)}", "qualifier": r.choice(["part", ""])}]
        objects.append(o)
    events = []
    for _ in range(r.randint(1, 15)):
        e = {"id": f"e{r.randint(0, 12)}", "type": r.choice(["create", "pay", "ünï"]),
             "time": f"2021-01-0{r.randint(1, 3)}T0{r.randint(0, 2)}:00:00Z"}
        if r.random() < 0.6:
            e["attributes"] = [{"name": r.choice(["cost", "who"]), "value": r.choice([3, "a\"b", 1.5, None])}]
        if r.random() < 0.9:
            e["relationships"] = [{"objectId": f"o{r.randint(0, 8)}", "qualifier": r.choice(["a", None])}
                                  for _ in range(r.randint(0, 4))]
        events.append(e)
    doc = {"objectTypes": [{"name": "order", "attributes": [{"name": "price", "type": "float"}]}],
           "eventTypes": [{"name": "create", "attributes": [{"name": "cost", "type": "float"}]}],
           "extra": {"ignored": [1, 2, {"x": None}]}, "n": 12, "flag": True}
    # Key order varies: events before or after objects, extras anywhere.
    items = list(doc.items()) + [("objects", objects), ("events", events)]
    r.shuffle(items)
    return dict(items)


@pytest.mark.parametrize("seed", range(40))
def test_ocel_json_in_stretches_is_ocel_json_in_one_read(seed, tmp_path):
    path = tmp_path / "log.json"
    path.write_text(json.dumps(_ocel(seed), indent=r if (r := seed % 3) else None), encoding="utf-8")
    whole = _plain(rs.ocel_parse_json(str(path), 1 << 30))
    for stretch in (1, 13, 300):
        assert _plain(rs.ocel_parse_json(str(path), stretch)) == whole, stretch
    ocel = pmo.read_ocel_json(str(path))
    # Every relation is of a kept event and a known object, once per pair.
    rel = ocel.relations
    assert set(rel["ocel:eid"]) == set(ocel.events["ocel:eid"])
    assert set(rel["ocel:oid"]) == set(ocel.objects["ocel:oid"])
    assert not rel.duplicated(["ocel:eid", "ocel:oid"]).any()
    assert ocel.events["ocel:eid"].is_unique and ocel.objects["ocel:oid"].is_unique


@pytest.mark.parametrize(
    "text",
    [
        '{"events": [], "objects": [], "events": []}',          # a repeated key
        '{"events": [{"id": "a", "type": "t"}], "objects": []}',  # an event without a time
        '{"events": {"a": 1}, "objects": []}',                   # not an array
        '{"events": [], "objects": []} trailing',
        '{"events": [{"id": "a", "type": "t", "time": "x"}',     # cut off
    ],
)
def test_ocel_json_that_is_not_the_usual_shape_is_refused_as_before(text, tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(text)
    with pytest.raises(ValueError, match="invalid OCEL JSON"):
        rs.ocel_parse_json(str(path), 5)


def test_ocel_1_0_json_goes_the_plain_way(tmp_path):
    doc = {
        "ocel:global-log": {"ocel:attribute-names": [], "ocel:object-types": ["order"]},
        "ocel:events": {"e1": {"ocel:activity": "create", "ocel:timestamp": "2021-01-01T00:00:00Z",
                               "ocel:omap": ["o1"], "ocel:vmap": {}}},
        "ocel:objects": {"o1": {"ocel:type": "order", "ocel:ovmap": {}}},
    }
    path = tmp_path / "log.jsonocel"
    path.write_text(json.dumps(doc))
    raw = rs.ocel_parse_json(str(path), 3)
    assert raw["version"] == "1.0" and raw["ev_id"].tolist() == ["e1"] and raw["rel_oid"].tolist() == ["o1"]


def _time(r: random.Random, kind: str) -> str:
    s = (f"{r.choice([1700, 1970, 1999, 2020, 2100]):04d}-{r.randint(1, 12):02d}-{r.randint(1, 28):02d}"
         f"T{r.randint(0, 23):02d}:{r.randint(0, 59):02d}:{r.randint(0, 59):02d}")
    if r.random() < 0.5:
        s += "." + "".join(r.choice("0123456789") for _ in range(r.randint(1, 9)))
    return s + {"naive": "", "z": "Z", "offset": r.choice(["+01:00", "-05:30", "+14:00"])}[kind]


@pytest.mark.parametrize("kinds", [["naive"], ["z"], ["offset"], ["z", "offset"], ["naive", "offset"]],
                         ids=lambda k: "+".join(k))
def test_ocel_event_times_read_in_rust_are_the_times_pandas_reads(kinds, tmp_path):
    import pandas as pd

    r = random.Random(len(kinds) * 7 + len(kinds[0]))
    times = [_time(r, r.choice(kinds)) for _ in range(60)]
    doc = {"events": [{"id": f"e{i}", "type": "t", "time": t, "relationships": [{"objectId": "o", "qualifier": ""}]}
                      for i, t in enumerate(times)],
           "objects": [{"id": "o", "type": "k"}]}
    path = tmp_path / "log.json"
    path.write_text(json.dumps(doc))
    ns = rs.ocel_parse_json(str(path))["ev_time_ns"]
    if kinds == ["naive", "offset"]:
        # pandas gives a time without an offset the offset of its
        # neighbours in such a column; the parser leaves it to pandas.
        assert ns is None
    else:
        ref = pd.to_datetime(pd.Series(times, dtype=object), utc=True, format="ISO8601")
        assert ns.tolist() == ref.astype("datetime64[ns, UTC]").astype("int64").tolist()
    ocel = pmo.read_ocel_json(str(path))
    ref = pmo._to_utc(pd.Series(times, dtype=object))
    assert sorted(ocel.events["ocel:timestamp"].astype("int64").tolist()) == sorted(ref.astype("int64").tolist())


@pytest.mark.parametrize("time", ["2021-01-01", "2021-01-01 10:00:00", "2021-01-01T10:00", "2021-02-30T10:00:00",
                                  "2021-01-01T24:00:00", "1500-01-01T00:00:00", "2021-01-01T10:00:00+0100", ""])
def test_ocel_event_times_in_other_forms_are_left_to_pandas(time, tmp_path):
    doc = {"events": [{"id": "e", "type": "t", "time": time, "relationships": []}], "objects": []}
    path = tmp_path / "log.json"
    path.write_text(json.dumps(doc))
    assert rs.ocel_parse_json(str(path))["ev_time_ns"] is None


@pytest.mark.parametrize("stretch", [1, 40, 1 << 20])
def test_ocel_json_with_event_like_objects_inside_values_reads_right(stretch, tmp_path):
    # The reader cuts the events array where an element with a leading "id"
    # seems to start. Here such objects sit inside attribute values, so a
    # cut can fall in the middle of an event: the pieces then do not fit
    # and the file must be read the plain way, with the same result.
    nested = [{"id": "x1", "type": "t", "time": "2021-01-01T00:00:00Z"}, {"id": "x2", "type": "t", "time": "2021-01-01T00:00:00Z"}]
    events = [
        {"id": f"e{i}", "type": "create", "time": f"2021-01-01T00:00:{i % 60:02d}Z",
         "attributes": [{"name": "payload", "value": nested}, {"name": "n", "value": i}],
         "relationships": [{"objectId": f"o{i % 5}", "qualifier": "q"}, {"objectId": f"o{(i + 1) % 5}", "qualifier": ""}]}
        for i in range(40)
    ]
    objects = [{"type": "order", "id": f"o{i}"} for i in range(5)]  # the id is not the first key here
    path = tmp_path / "log.json"
    path.write_text(json.dumps({"events": events, "objects": objects}))
    raw = rs.ocel_parse_json(str(path), stretch)
    assert raw["ev_id"].tolist() == [e["id"] for e in events]
    assert raw["ob_id"].tolist() == [o["id"] for o in objects]
    assert raw["rel_ev"].tolist() == [i for i in range(40) for _ in range(2)]
    names = [raw["ev_attr_names"][c] for c in raw["ev_attr_name"].tolist()]
    payloads = [v for n, v in zip(names, raw["ev_attr_val"].tolist()) if n == "payload"]
    assert payloads == [json.dumps(nested, sort_keys=True, separators=(",", ":"))] * 40
    assert [v for n, v in zip(names, raw["ev_attr_val"].tolist()) if n == "n"] == list(range(40))


def test_ocel_without_cuts_reads_like_with_cuts(tmp_path):
    """Elements that do not start with their id are parsed one by one on
    the reading thread, whose own string table starts over every 65,536
    strings; elements that do are parsed in pieces on all cores. Both must
    give the same columns."""
    n = 45_000
    objects = [{"id": f"o{k}", "type": "thing", "attributes": [{"name": "label", "time": "1970-01-01T00:00:00Z", "value": f"label {k % 50}"}]}
               for k in range(300)]
    events = [
        {
            "id": f"e{k}",
            "type": f"act {k % 7}",
            "time": f"2024-01-{1 + k % 28:02d}T00:00:{k % 60:02d}Z",
            "attributes": [{"name": "note", "value": f"note {k}"}, {"name": "kind", "value": f"k{k % 3}"}],
            "relationships": [{"objectId": f"o{k % 300}", "qualifier": "uses"}, {"objectId": f"o{(k * 7) % 300}", "qualifier": f"q{k % 2}"}],
        }
        for k in range(n)
    ]
    head = {
        "objectTypes": [{"name": "thing", "attributes": [{"name": "label", "type": "string"}]}],
        "eventTypes": [{"name": f"act {k}", "attributes": [{"name": "note", "type": "string"}, {"name": "kind", "type": "string"}]} for k in range(7)],
    }

    def id_last(el):
        return {**{k: v for k, v in el.items() if k != "id"}, "id": el["id"]}

    with_cuts, without = tmp_path / "a.json", tmp_path / "b.json"
    with_cuts.write_text(json.dumps({**head, "events": events, "objects": objects}))
    without.write_text(json.dumps({**head, "events": [id_last(e) for e in events], "objects": [id_last(o) for o in objects]}))
    a = rs.ocel_parse_json(str(with_cuts), 1 << 16)
    b = rs.ocel_parse_json(str(without), 1 << 16)
    assert len(a["ev_id"]) == n and len(a["rel_ev"]) == 2 * n
    assert _plain(a) == _plain(b)
    assert _plain(rs.ocel_parse_json(str(with_cuts))) == _plain(a)
