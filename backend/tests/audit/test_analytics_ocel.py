"""OCEL analytics on a hand-made OCEL 2.0 log with planted answers.

The log is ``ground_truth/ocel/planted_orders.json``. All times are UTC and
2024-01-01 is a Monday.

    e1 Create Order  01-01 09:00  o1, i1, i2
    e2 Create Order  01-01 09:00  o2, i3        (same timestamp as e1)
    e3 Pick Item     01-01 12:00  i1
    e4 Pick Item     01-01 13:00  i2
    e5 Pick Item     01-02 09:00  i3
    e6 Ship          01-02 10:00  o1, i1, i2
    e7 Invoice       01-03 09:00  o1, inv1
    e8 Ship          01-04 09:00  o2            (no item)
    e9 Pay           01-05 09:00  inv1

Objects: orders o1, o2 (attribute ``status``: "new", and o1 changes to
"invoiced" at 01-03 09:00), items i1, i2, i3 (``status`` "picked"), invoice
inv1. Hand-computed answers are in the assertions below.
"""

from __future__ import annotations

from collections import Counter

import pytest

from tests.audit.analytics_ocel_support import (  # noqa: F401  (fixture imports)
    PLANTED,
    mirror_rows,
    mirrored_sync_db,
    ocel_upload_dir,
    read_pm4py,
    upload_ocel,
)

DAY = 86400.0
HOUR = 3600.0

ACTIVITIES = ["Create Order", "Invoice", "Pay", "Pick Item", "Ship"]


@pytest.fixture
async def planted(audit, ocel_upload_dir):
    up = await upload_ocel(audit, PLANTED)
    return audit, up["id"], up


# ─── Counts and discovery: verified correct ────────────────────────────────


@pytest.mark.asyncio
async def test_upload_and_summary_counts(planted):
    audit, oid, up = planted
    assert up["event_count"] == 9 and up["object_count"] == 6
    s = await audit.get(f"/ocel/{oid}/summary")
    assert s["event_count"] == 9
    assert s["object_count"] == 6
    assert sorted(s["object_types"]) == ["invoice", "item", "order"]
    assert s["objects_per_type"] == {"order": 2, "item": 3, "invoice": 1}
    assert s["activities"] == ACTIVITIES


@pytest.mark.asyncio
async def test_ocdfg_matches_planted_and_pm4py(planted):
    pm4py = pytest.importorskip("pm4py")

    audit, oid, _ = planted
    g = await audit.get(f"/ocel/{oid}/discover")
    freq = {n["label"]: n["frequency"] for n in g["nodes"]}
    assert freq == {"Create Order": 2, "Pick Item": 3, "Ship": 2, "Invoice": 1, "Pay": 1}
    label = {n["id"]: n["label"] for n in g["nodes"]}
    edges = {(e["object_type"], label[e["source"]], label[e["target"]]): e["frequency"] for e in g["edges"]}
    assert edges == {
        ("order", "Create Order", "Ship"): 2,
        ("order", "Ship", "Invoice"): 1,
        ("item", "Create Order", "Pick Item"): 3,
        ("item", "Pick Item", "Ship"): 2,
        ("invoice", "Invoice", "Pay"): 1,
    }
    # frequency counts object traversals (pm4py "total_objects", A-418);
    # object_count counts distinct objects (pm4py "unique_objects"). On
    # this log no object repeats a transition, so the two agree.
    ref = pm4py.discover_ocdfg(read_pm4py(PLANTED))["edges"]
    for field, kind in (("frequency", "total_objects"), ("object_count", "unique_objects")):
        got = {(e["object_type"], label[e["source"]], label[e["target"]]): e[field] for e in g["edges"]}
        want = {(ot, a, b): len(s) for ot, d in ref[kind].items() for (a, b), s in d.items()}
        assert got == want, field


@pytest.mark.asyncio
async def test_object_lifecycle_matches_planted(planted):
    audit, oid, _ = planted
    body = await audit.get(f"/ocel/{oid}/object-lifecycle")
    lc = {r["object_type"]: r for r in body["lifecycles"]}
    # o1 01-01 09:00 -> 01-03 09:00 (2 d, 3 events); o2 -> 01-04 09:00 (3 d, 2 events)
    assert lc["order"]["object_count"] == 2
    assert lc["order"]["avg_lifecycle_duration"] == pytest.approx(2.5 * DAY)
    assert lc["order"]["avg_events_per_object"] == 2.5
    # i1, i2: 25 h, 3 events each. i3: 24 h, 2 events.
    assert lc["item"]["object_count"] == 3
    assert lc["item"]["avg_lifecycle_duration"] == pytest.approx((25 + 25 + 24) * HOUR / 3)
    assert lc["item"]["avg_events_per_object"] == 2.7
    assert lc["invoice"]["avg_lifecycle_duration"] == pytest.approx(2 * DAY)
    assert lc["invoice"]["avg_events_per_object"] == 2.0
    assert lc["order"]["activities"] == ["Create Order", "Invoice", "Ship"]
    assert lc["item"]["activities"] == ["Create Order", "Pick Item", "Ship"]


@pytest.mark.asyncio
async def test_oc_petri_net_activities_per_type(planted):
    pm4py = pytest.importorskip("pm4py")

    audit, oid, _ = planted
    body = await audit.get(f"/ocel/{oid}/oc-petri-net")
    acts = {r["object_type"]: r["activities"] for r in body["object_types"]}
    assert acts == {
        "order": ["Create Order", "Invoice", "Ship"],
        "item": ["Create Order", "Pick Item", "Ship"],
        "invoice": ["Invoice", "Pay"],
    }
    ref = pm4py.discover_oc_petri_net(read_pm4py(PLANTED))["petri_nets"]
    for ot, (net, _im, _fm) in ref.items():
        row = next(r for r in body["object_types"] if r["object_type"] == ot)
        assert row["place_count"] == len(net.places)
        assert row["arc_count"] == len(net.arcs)


@pytest.mark.asyncio
@pytest.mark.parametrize("graph_type", [
    "object_interaction", "object_descendants", "object_inheritance", "object_cobirth", "object_codeath",
])
async def test_objects_graph_totals_match_pm4py(planted, graph_type):
    pm4py = pytest.importorskip("pm4py")

    audit, oid, _ = planted
    body = await audit.get(f"/ocel/{oid}/objects-graph", graph_type=graph_type)
    ref = pm4py.discover_objects_graph(read_pm4py(PLANTED), graph_type=graph_type)
    assert body["total_edges"] == len(ref)
    assert sum(e["count"] for e in body["edges"]) == len(ref)


@pytest.mark.asyncio
async def test_objects_graph_interaction_planted(planted):
    audit, oid, _ = planted
    body = await audit.get(f"/ocel/{oid}/objects-graph", graph_type="object_interaction")
    # o1-i1, o1-i2, o2-i3 (item-order), i1-i2 (item-item), o1-inv1 (invoice-order)
    pairs = {(e["source_obj"], e["target_obj"]): e["count"] for e in body["edges"]}
    assert pairs == {("item", "order"): 3, ("item", "item"): 1, ("invoice", "order"): 1}


@pytest.mark.asyncio
async def test_features_one_row_per_object(planted):
    audit, oid, _ = planted
    body = await audit.get(f"/ocel/{oid}/features/order")
    assert body["total_objects"] == 2
    durations = sorted(r["@@object_lifecycle_duration"] for r in body["rows"])
    assert durations == [2 * DAY, 3 * DAY]


@pytest.mark.asyncio
async def test_insights_and_improvement_report_counts(planted):
    audit, oid, _ = planted
    ins = await audit.get(f"/ocel/{oid}/insights")
    assert ins["summary"].startswith("OCEL with 3 object types, 6 objects, 9 events.")
    rep = await audit.get(f"/ocel/{oid}/improvement-report")
    assert rep["ocel_event_count"] == 9 and rep["ocel_object_count"] == 6
    # Every flattened perspective has fewer than 20 events, so the report
    # skips them and says so instead of inventing findings.
    assert all(s["error"] and "too small" in s["error"] for s in rep["per_object_type"])


@pytest.mark.asyncio
async def test_html_report_renders(planted):
    audit, oid, _ = planted
    body = await audit.get(f"/ocel/{oid}/report")
    assert body["html"].startswith("<!DOCTYPE html>")
    assert "planted_orders.json" in body["html"]


# ─── Flatten, then the standard analytics: verified correct ───────────────


@pytest.mark.asyncio
async def test_flatten_order_then_standard_analytics(planted):
    audit, oid, _ = planted
    fl = await audit.post(f"/ocel/{oid}/flatten/order")
    assert (fl["total_cases"], fl["total_events"], fl["total_activities"]) == (2, 5, 3)
    lid = fl["event_log_id"]
    st = await audit.get(f"/mining/statistics/{lid}")
    assert st["total_cases"] == 2 and st["total_events"] == 5
    assert st["avg_case_duration"] == pytest.approx(2.5 * DAY)
    variants = await audit.get(f"/mining/variants/{lid}")
    got = Counter({tuple(v["activities"]): v["frequency"] for v in variants["variants"]})
    assert got == Counter({("Create Order", "Ship", "Invoice"): 1, ("Create Order", "Ship"): 1})
    dfg = await audit.post("/mining/discover", {"event_log_id": lid, "algorithm": "dfg"})
    label = {n["id"]: n["label"] for n in dfg["nodes"]}
    edges = {(label[e["source"]], label[e["target"]]): e["frequency"] for e in dfg["edges"]}
    assert edges == {("Create Order", "Ship"): 2, ("Ship", "Invoice"): 1}


@pytest.mark.asyncio
async def test_flatten_item_then_variants(planted):
    audit, oid, _ = planted
    fl = await audit.post(f"/ocel/{oid}/flatten/item")
    assert (fl["total_cases"], fl["total_events"]) == (3, 8)
    variants = await audit.get(f"/mining/variants/{fl['event_log_id']}")
    got = Counter({tuple(v["activities"]): v["frequency"] for v in variants["variants"]})
    assert got == Counter({("Create Order", "Pick Item", "Ship"): 2, ("Create Order", "Pick Item"): 1})


@pytest.mark.asyncio
async def test_flatten_unknown_type_is_a_clean_400(planted):
    audit, oid, _ = planted
    r = await audit.raw("POST", f"/ocel/{oid}/flatten/pallet")
    assert r.status_code == 400 and "not found" in r.json()["detail"]


# ─── Clean failure without optional parts ──────────────────────────────────


@pytest.mark.asyncio
async def test_opera_metrics_match_hand_computed_answers(planted):
    """An object arrives at an event when its previous event ends.

    Pick Item: i1 09:00->12:00, i2 09:00->13:00, i3 day1 09:00->day2 09:00.
    Ship e6 at day2 10:00: o1 from 09:00, i1 from 12:00, i2 from 13:00.
    Ship e8 at day4 09:00: o2 from day1 09:00.
    Invoice e7: o1 from Ship day2 10:00, inv1 is new. Pay e9: inv1 from day3.
    """
    audit, oid, _ = planted
    r = await audit.get(f"/ocel/{oid}/opera-performance")
    acts = {a["activity"]: a for a in r["activities"]}
    assert sorted(acts) == ACTIVITIES
    assert r["has_service_time"] is False

    # Every object starts its life at Create Order, so nothing arrives.
    co = acts["Create Order"]
    assert co["events"] == 2 and co["measured_events"] == 0 and co["flow_time"] is None

    pick = acts["Pick Item"]
    assert pick["flow_time"] == pytest.approx((3 + 4 + 24) / 3 * HOUR)
    assert pick["synchronization_time"] == 0
    assert pick["sojourn_time"] == pick["flow_time"] == pick["waiting_time"]

    ship = acts["Ship"]
    assert ship["flow_time"] == pytest.approx((25 + 72) / 2 * HOUR)
    assert ship["synchronization_time"] == pytest.approx(2 * HOUR)  # (4h + 0) / 2
    assert ship["sojourn_time"] == pytest.approx((21 + 72) / 2 * HOUR)
    assert ship["pooling_time"] == pytest.approx(0.5 * HOUR)  # items 12:00..13:00 at e6
    assert ship["lagging_time"] == pytest.approx(2 * HOUR)  # items last 13:00 after o1 09:00
    assert ship["by_object_type"]["item"]["lagging_time"] == pytest.approx(4 * HOUR)
    assert ship["by_object_type"]["order"]["lagging_time"] == 0
    assert ship["service_time"] is None

    assert acts["Invoice"]["flow_time"] == pytest.approx(23 * HOUR)
    assert acts["Pay"]["flow_time"] == pytest.approx(2 * DAY)

    # flow = synchronization + sojourn, for every measured activity.
    for a in r["activities"]:
        if a["measured_events"]:
            assert a["flow_time"] == pytest.approx(a["synchronization_time"] + a["sojourn_time"])


@pytest.mark.asyncio
async def test_object_attributes_list_states_with_counts(planted):
    """Orders start "new" and o1 changes to "invoiced", so status has one
    change and two values for orders."""
    audit, oid, _ = planted
    r = await audit.get(f"/ocel/{oid}/object-attributes", object_type="order")
    assert r["object_count"] == 2
    status_attr = next(a for a in r["attributes"] if a["name"] == "status")
    assert status_attr["changes"] == 1
    assert status_attr["objects_with_value"] == 2
    assert {v["value"]: v["count"] for v in status_attr["top_values"]} == {"new": 2, "invoiced": 1}
    everything = await audit.get(f"/ocel/{oid}/object-attributes")
    assert everything["object_count"] == 6


@pytest.mark.asyncio
async def test_relationship_graph_reads_object_to_object_relations(planted):
    """The planted log records no object-to-object relations, so the
    relationship graph is empty, not an error. The helper reads the o2o
    table of a log that has one."""
    import pandas as pd

    from app.api.ocel import _o2o_edges

    audit, oid, _ = planted
    body = await audit.get(f"/ocel/{oid}/objects-graph", graph_type="object_relationship")
    assert body["edges"] == [] and body["total_edges"] == 0

    class _Log:
        o2o = pd.DataFrame({"ocel:oid": ["o1", "o2"], "ocel:oid_2": ["inv1", "i3"], "ocel:qualifier": ["bills", "has"]})

    assert _o2o_edges(_Log()) == [("o1", "inv1"), ("o2", "i3")]


@pytest.mark.asyncio
async def test_narrate_and_explain_without_llm_fail_cleanly(planted):
    audit, oid, _ = planted
    narr = await audit.post(f"/ocel/{oid}/improvement-report/narrate")
    assert narr["llm_configured"] is False
    exp = await audit.post(
        f"/ocel/{oid}/improvement-report/explain",
        {"finding": {"severity": "info", "category": "x", "title": "t", "description": "d"}},
    )
    assert exp["llm_configured"] is False


# ─── Wrong results ─────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_temporal_summary_counts_every_event(planted):
    audit, oid, _ = planted
    body = await audit.get(f"/ocel/{oid}/temporal-summary")
    by_hour = {b["hour"]: b["count"] for b in body["events_by_hour"]}
    by_day = {b["date"]: b["count"] for b in body["events_by_day"]}
    assert sum(by_hour.values()) == 9
    assert by_hour[9] == 6  # e1, e2, e5, e7, e8, e9
    assert by_day["2024-01-01"] == 4  # e1, e2, e3, e4


@pytest.mark.asyncio
async def test_temporal_activity_timeline_counts_events(planted):
    audit, oid, _ = planted
    body = await audit.get(f"/ocel/{oid}/temporal-summary")
    counts = {a["activity"]: a["event_count"] for a in body["activity_timeline"]}
    assert counts == {"Create Order": 2, "Pick Item": 3, "Ship": 2, "Invoice": 1, "Pay": 1}


@pytest.mark.asyncio
async def test_object_interactions_count_each_pair_once(planted):
    audit, oid, _ = planted
    body = await audit.get(f"/ocel/{oid}/object-interactions")
    seen = Counter(frozenset((i["type_a"], i["type_b"])) for i in body["interactions"])
    assert all(n == 1 for n in seen.values()), seen
    counts = {frozenset((i["type_a"], i["type_b"])): i["interaction_count"] for i in body["interactions"]}
    # Object pairs that share an event: o1-i1, o1-i2 (e1, e6 count once
    # each as a pair, so 2 + 2), o2-i3 (e2), and o1-inv1 (e7).
    assert counts[frozenset(("order", "item"))] == 5
    assert counts[frozenset(("order", "invoice"))] == 1
    assert body["total_interactions"] == sum(counts.values())


@pytest.mark.asyncio
async def test_activity_object_type_averages(planted):
    audit, oid, _ = planted
    body = await audit.get(f"/ocel/{oid}/activity-object-types")
    rows = {r["activity"]: r["object_types"] for r in body["activities"]}
    assert rows["Create Order"]["item"] == pytest.approx(1.5)  # e1 has 2 items, e2 has 1
    assert rows["Ship"]["item"] == pytest.approx(1.0)  # e6 has 2 items, e8 has none


@pytest.mark.asyncio
async def test_state_aware_sees_object_attribute_changes(planted):
    audit, oid, _ = planted
    body = await audit.post(f"/ocel/{oid}/state-aware", state_column="status", persist="false")
    assert "invoiced" in body["distinct_states"].get("order", [])
    changes = [t for t in body["state_transitions"] if t["oid"] == "o1" and t["to_state"] == "invoiced"]
    assert len(changes) == 1 and changes[0]["from_state"] == "new"
    assert changes[0]["timestamp"].startswith("2024-01-03T09:00:00")


@pytest.mark.asyncio
async def test_state_aware_annotated_events_counts_events(planted):
    audit, oid, _ = planted
    body = await audit.post(f"/ocel/{oid}/state-aware", state_column="status", persist="false")
    # e1..e8 each touch at least one order or item; e9 only touches inv1,
    # which has no status.
    assert body["annotated_events"] == 8


@pytest.mark.asyncio
async def test_state_aware_persist_refreshes_cached_results(planted, mirrored_sync_db):
    """A-407. Persisting used to overwrite the source log without clearing
    its cached results, so the summary and the OC-DFG described different
    logs. Now the enriched log is saved separately and its cache is
    dropped every time it is rewritten."""
    from app.api.ocel import _ocel_cache_set

    audit, oid, _ = planted
    await mirror_rows(audit, mirrored_sync_db, oid)
    before = await audit.get(f"/ocel/{oid}/summary")
    assert before["event_count"] == 9
    first = await audit.post(f"/ocel/{oid}/state-aware", state_column="status", persist="true")
    derived = first["derived_ocel_id"]
    # Summary and OC-DFG must describe the same log, for the source and
    # for the enriched copy.
    for log_id in (oid, derived):
        after = await audit.get(f"/ocel/{log_id}/summary")
        dfg = await audit.get(f"/ocel/{log_id}/discover")
        dfg_acts = {n["label"] for n in dfg["nodes"]}
        assert dfg_acts <= set(after["activities"]), dfg_acts - set(after["activities"])
    assert (await audit.get(f"/ocel/{oid}/summary"))["event_count"] == 9
    # A stale entry for the derived log is dropped when it is rewritten.
    _ocel_cache_set(derived, "ocel_summary", {**before, "ocel_id": derived, "event_count": -1})
    again = await audit.post(f"/ocel/{oid}/state-aware", state_column="status", persist="true")
    assert again["derived_ocel_id"] == derived
    assert (await audit.get(f"/ocel/{derived}/summary"))["event_count"] == 15


@pytest.mark.asyncio
async def test_state_aware_persist_is_idempotent(planted, mirrored_sync_db):
    """A-408. The OCPM page called state-aware without ``persist``, which
    defaulted to true and rewrote the uploaded file, adding the synthetic
    events again on every click (9, 14, 19 events). Now the default only
    computes, and persist writes a separate log, the same one each time,
    built from the source without earlier synthetic events."""
    import uuid

    from sqlalchemy.orm import Session

    from app.models import EventLog

    audit, oid, _ = planted
    await mirror_rows(audit, mirrored_sync_db, oid)
    with Session(mirrored_sync_db) as s:
        path = s.get(EventLog, uuid.UUID(oid)).file_path
    await audit.post(f"/ocel/{oid}/state-aware", state_column="status")  # the default: no write
    assert len(read_pm4py(type(PLANTED)(path)).events) == 9
    ids, sizes = [], []
    for _ in range(2):
        body = await audit.post(f"/ocel/{oid}/state-aware", state_column="status", persist="true")
        ids.append(body["derived_ocel_id"])
        audit.db_session.expire_all()
        derived = await audit.db_session.get(EventLog, uuid.UUID(body["derived_ocel_id"]))
        sizes.append(len(read_pm4py(type(PLANTED)(derived.file_path)).events))
    assert len(read_pm4py(type(PLANTED)(path)).events) == 9  # the upload is untouched
    assert ids[0] == ids[1]
    # 5 initial states (o1, o2, i1, i2, i3) plus o1's change to "invoiced".
    assert sizes == [9 + 6, 9 + 6]
    # Enriching the enriched log again doesn't stack a second copy.
    again = await audit.post(f"/ocel/{ids[0]}/state-aware", state_column="status")
    assert again["new_events_count"] == 6


@pytest.mark.asyncio
async def test_objects_graph_keeps_direction(planted):
    audit, oid, _ = planted
    body = await audit.get(f"/ocel/{oid}/objects-graph", graph_type="object_descendants")
    # pm4py: o1 (order) is the ancestor of inv1 (invoice).
    assert body["edges"] == [{"source_obj": "order", "target_obj": "invoice", "count": 1}]


@pytest.mark.asyncio
async def test_connected_components_sizes(planted, mirrored_sync_db):
    audit, oid, _ = planted
    await mirror_rows(audit, mirrored_sync_db, oid)  # the handler checks access via the sync engine
    body = await audit.get(f"/ocel/{oid}/connected-components")
    # Sizes count objects: {o1, i1, i2, inv1} and {o2, i3}, linked through
    # e1, e3, e4, e6, e7, e9 and e2, e5, e8.
    assert body["total_components"] == 2
    assert body["largest_component_size"] == 4
    assert body["avg_component_size"] == 3.0
    assert body["size_distribution"] == [{"size": 2, "count": 1}, {"size": 4, "count": 1}]


def test_connected_components_count_objects_not_events():
    """Hand-built log. a1 and b1 share e1, b1 and c1 share e2, so {a1, b1, c1}
    is one group of 3 objects even though 3 events link it. d1 is alone with
    e4. z1 has no event and is a group of 1. e5 has no object and is not a
    group of objects at all."""
    import pandas as pd

    from app.api.ocel import _compute_connected_components

    class _Log:
        relations = pd.DataFrame(
            {
                "ocel:eid": ["e1", "e1", "e2", "e2", "e3", "e4"],
                "ocel:oid": ["a1", "b1", "b1", "c1", "c1", "d1"],
            }
        )
        objects = pd.DataFrame({"ocel:oid": ["a1", "b1", "c1", "d1", "z1"]})
        events = pd.DataFrame({"ocel:eid": ["e1", "e2", "e3", "e4", "e5"]})

    r = _compute_connected_components(_Log())
    assert r["total_components"] == 3
    assert r["largest_component_size"] == 3
    assert r["size_distribution"] == [{"size": 1, "count": 2}, {"size": 3, "count": 1}]
    assert r["avg_component_size"] == round(5 / 3, 2)


@pytest.mark.asyncio
async def test_narrate_not_cached_while_llm_missing(planted, monkeypatch):
    from app.services.ai import llm as llm_service

    audit, oid, _ = planted
    first = await audit.post(f"/ocel/{oid}/improvement-report/narrate")
    assert first["llm_configured"] is False
    # The admin configures a provider afterwards.
    monkeypatch.setattr(llm_service, "is_llm_configured", lambda: True)
    monkeypatch.setattr(llm_service, "complete", lambda *_a, **_k: "Real narrative.")
    second = await audit.post(f"/ocel/{oid}/improvement-report/narrate")
    assert second["llm_configured"] is True
    assert second["narrative"] == "Real narrative."


@pytest.mark.asyncio
async def test_flatten_after_ocpm_page_upload(audit, ocel_upload_dir):
    """A-413. The OCPM page posted uploads without a project, the OCEL lived
    only in memory, and flatten then crashed on the NOT NULL project_id.
    The page now sends the project, and the API refuses an upload without
    one with a 400 before it writes anything."""
    refused = await upload_ocel(audit, PLANTED, with_project=False, expect=400)
    assert "project" in refused["detail"]
    assert not [p for p in ocel_upload_dir.rglob("*") if p.is_file()]
    up = await upload_ocel(audit, PLANTED)
    r = await audit.raw("POST", f"/ocel/{up['id']}/flatten/order")
    assert r.status_code == 200, r.text


@pytest.mark.asyncio
async def test_flatten_after_convert(audit, ocel_upload_dir):
    """A-413, the conversion half: a converted OCEL lands in the source
    log's project, so its flattened log has a project too."""
    import pandas as pd

    df = pd.DataFrame({
        "case": ["c1", "c1", "c2"], "activity": ["A", "B", "A"],
        "timestamp": ["2024-01-01T09:00:00Z", "2024-01-01T10:00:00Z", "2024-01-02T09:00:00Z"],
        "resource": ["r", "r", "r"], "order_ref": ["o1", "o1", "o2"],
    })
    lid = await audit.add_log(df, name="to-convert.csv")
    conv = await audit.post(f"/ocel/convert/{lid}", {"object_type_columns": ["order_ref"]})
    fl = await audit.post(f"/ocel/{conv['ocel_id']}/flatten/order_ref")
    assert (fl["total_cases"], fl["total_events"]) == (2, 3)


@pytest.mark.asyncio
async def test_ocpm_page_upload_survives_restart(audit, ocel_upload_dir, mirrored_sync_db, monkeypatch):
    """A-414. OCPM-page uploads and conversions were kept in process memory
    only, so a restart, an eviction or a second worker answered 404. Both
    are now event logs with a file on disk and reload from it."""
    import pandas as pd

    from app.services import ocel_store

    up = await upload_ocel(audit, PLANTED)
    df = pd.DataFrame({
        "case": ["c1", "c1", "c2"], "activity": ["A", "B", "A"],
        "timestamp": ["2024-01-01T09:00:00Z", "2024-01-01T10:00:00Z", "2024-01-02T09:00:00Z"],
        "resource": ["r", "r", "r"], "order_ref": ["o1", "o1", "o2"],
    })
    lid = await audit.add_log(df, name="to-convert.csv")
    conv = await audit.post(f"/ocel/convert/{lid}", {"object_type_columns": ["order_ref"]})
    await mirror_rows(audit, mirrored_sync_db, up["id"], conv["ocel_id"])
    # A backend restart (or a second worker) starts with empty in-process maps.
    monkeypatch.setattr(ocel_store._ocel_store, "_data", {})
    monkeypatch.setattr("app.api.ocel._ocel_owners", {})
    for oid in (up["id"], conv["ocel_id"]):
        r = await audit.raw("GET", f"/ocel/{oid}/discover")
        assert r.status_code == 200, r.text
    g = (await audit.raw("GET", f"/ocel/{conv['ocel_id']}/discover")).json()
    assert {n["label"]: n["frequency"] for n in g["nodes"]} == {"A": 2, "B": 1}


@pytest.mark.asyncio
async def test_convert_requires_access_to_the_source_log(audit, make_user, ocel_upload_dir):
    import pandas as pd

    df = pd.DataFrame({
        "case": ["c1", "c1", "c2"], "activity": ["A", "B", "A"],
        "timestamp": ["2024-01-01T09:00:00Z", "2024-01-01T10:00:00Z", "2024-01-02T09:00:00Z"],
        "resource": ["r", "r", "r"], "order_ref": ["o1", "o1", "o2"],
    })
    lid = await audit.add_log(df, name="private.csv")
    _other, other_token = await make_user()
    r = await audit.client.post(
        f"/api/v1/ocel/convert/{lid}", json={"object_type_columns": ["order_ref"]},
        headers={"Authorization": f"Bearer {other_token}"},
    )
    assert r.status_code == 404, r.text


@pytest.mark.asyncio
async def test_convert_counts(audit, ocel_upload_dir):
    """Convert a standard log: one event per row, one object per distinct id."""
    import pandas as pd

    df = pd.DataFrame({
        "case": ["c1", "c1", "c2", "c2"], "activity": ["A", "B", "A", "C"],
        "timestamp": ["2024-01-01T09:00:00Z", "2024-01-01T10:00:00Z",
                      "2024-01-02T09:00:00Z", "2024-01-02T11:00:00Z"],
        "resource": ["r", "r", "r", "r"],
        "order_ref": ["o1", "o1", "o2", "o2"], "item_ref": ["i1", "i2", "i3", "i3"],
    })
    lid = await audit.add_log(df, name="convert.csv")
    conv = await audit.post(f"/ocel/convert/{lid}", {"object_type_columns": ["order_ref", "item_ref"]})
    assert conv["event_count"] == 4
    assert conv["object_count"] == 5  # o1, o2, i1, i2, i3
    s = await audit.get(f"/ocel/{conv['ocel_id']}/summary")
    assert s["objects_per_type"] == {"order_ref": 2, "item_ref": 3}


@pytest.mark.asyncio
async def test_project_upload_reloads_from_disk_after_restart(planted, mirrored_sync_db, monkeypatch):
    """OCELs uploaded into a project survive a restart: the store re-reads
    the file the EventLog row points at."""
    from app.services import ocel_store

    audit, oid, _ = planted
    await mirror_rows(audit, mirrored_sync_db, oid)
    monkeypatch.setattr(ocel_store._ocel_store, "_data", {})
    g = await audit.get(f"/ocel/{oid}/discover")
    assert {n["label"]: n["frequency"] for n in g["nodes"]}["Pick Item"] == 3
