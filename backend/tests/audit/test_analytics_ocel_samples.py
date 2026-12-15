"""OCEL analytics on the two shipped samples, checked against pm4py 2.7.22.4.

* ``container_logistics.json``: OCEL 2.0, 35,372 events, 13,882 objects,
  7 object types, 5,136 object attribute changes.
* ``sample-order-management.jsonocel``: OCEL 1.0, 190 events, 66 objects,
  4 object types.

The reference numbers come from direct pm4py calls on the same file, read
with the same reader chain, so a difference means FlowMiner's own handling
(not the parser) changed the answer.
"""

from __future__ import annotations

import asyncio
from collections import Counter

import pytest

from tests.audit.analytics_ocel_support import (  # noqa: F401  (fixture import)
    CONTAINER,
    ORDERS,
    ocel_upload_dir,
    read_pm4py,
    upload_ocel,
)

SAMPLES = [ORDERS, CONTAINER]
IDS = ["order_management", "container_logistics"]


def _flat_reference(ocel, object_type):
    import pm4py

    flat = pm4py.ocel_flattening(ocel, object_type)
    return flat.sort_values(["case:concept:name", "time:timestamp"], kind="stable")


@pytest.mark.asyncio
@pytest.mark.parametrize("path", SAMPLES, ids=IDS)
async def test_summary_matches_pm4py(audit, ocel_upload_dir, path):
    import pm4py

    up = await upload_ocel(audit, path)
    s = await audit.get(f"/ocel/{up['id']}/summary")
    ref = read_pm4py(path)
    assert s["event_count"] == len(ref.events)
    assert s["object_count"] == len(ref.objects)
    assert sorted(s["object_types"]) == sorted(pm4py.ocel_get_object_types(ref))
    assert s["objects_per_type"] == ref.objects["ocel:type"].value_counts().to_dict()
    assert s["activities"] == sorted(ref.events["ocel:activity"].unique())


@pytest.mark.asyncio
@pytest.mark.parametrize("path", SAMPLES, ids=IDS)
async def test_ocdfg_matches_pm4py(audit, ocel_upload_dir, path):
    import pm4py

    up = await upload_ocel(audit, path)
    g = await audit.get(f"/ocel/{up['id']}/discover")
    ref_log = read_pm4py(path)
    ref = pm4py.discover_ocdfg(ref_log)
    label = {n["id"]: n["label"] for n in g["nodes"]}
    edges = {(e["object_type"], label[e["source"]], label[e["target"]]): e["frequency"] for e in g["edges"]}
    ref_edges = {
        (ot, a, b): len(objs)
        for ot, d in ref["edges"]["unique_objects"].items()
        for (a, b), objs in d.items()
    }
    assert edges == ref_edges
    freq = {n["label"]: n["frequency"] for n in g["nodes"]}
    assert freq == ref_log.events["ocel:activity"].value_counts().to_dict()


@pytest.mark.asyncio
@pytest.mark.parametrize("path", SAMPLES, ids=IDS)
async def test_object_lifecycle_matches_pm4py(audit, ocel_upload_dir, path):
    import pm4py

    up = await upload_ocel(audit, path)
    body = await audit.get(f"/ocel/{up['id']}/object-lifecycle")
    ref = read_pm4py(path)
    summ = pm4py.ocel_objects_summary(ref).merge(ref.objects[["ocel:oid", "ocel:type"]], on="ocel:oid")
    per_obj = ref.relations.groupby("ocel:oid").size()
    for row in body["lifecycles"]:
        sub = summ[summ["ocel:type"] == row["object_type"]]
        assert row["object_count"] == len(sub)
        assert row["avg_lifecycle_duration"] == pytest.approx(sub["lifecycle_duration"].mean())
        assert row["avg_events_per_object"] == round(per_obj.reindex(sub["ocel:oid"]).mean(), 1)


@pytest.mark.asyncio
@pytest.mark.parametrize("path", SAMPLES, ids=IDS)
async def test_flatten_then_analyse_matches_pm4py(audit, ocel_upload_dir, path):
    """Flatten every object type, then run the standard statistics,
    variants and DFG endpoints on the new log. All 11 object types across
    both samples must match pm4py's own flattening exactly."""
    up = await upload_ocel(audit, path)
    ref_log = read_pm4py(path)
    for ot in up["object_types"]:
        fl = await audit.post(f"/ocel/{up['id']}/flatten/{ot}")
        lid = fl["event_log_id"]
        flat = _flat_reference(ref_log, ot)
        groups = [list(g["concept:name"]) for _, g in flat.groupby("case:concept:name")]
        assert fl["total_cases"] == flat["case:concept:name"].nunique(), ot
        assert fl["total_events"] == len(flat), ot

        st = await audit.get(f"/mining/statistics/{lid}")
        assert (st["total_cases"], st["total_events"]) == (fl["total_cases"], fl["total_events"]), ot

        variants = await audit.get(f"/mining/variants/{lid}")
        got = Counter({tuple(v["activities"]): v["frequency"] for v in variants["variants"]})
        assert got == Counter(tuple(t) for t in groups), ot

        dfg = await audit.post("/mining/discover", {"event_log_id": lid, "algorithm": "dfg"})
        label = {n["id"]: n["label"] for n in dfg["nodes"]}
        edges = {(label[e["source"]], label[e["target"]]): e["frequency"] for e in dfg["edges"]}
        ref_edges = Counter(p for t in groups for p in zip(t, t[1:]))
        assert edges == dict(ref_edges), ot


@pytest.mark.asyncio
async def test_improvement_report_matches_flattened_insights(audit, ocel_upload_dir):
    """Each per-object-type section of the improvement report must carry the
    same findings as /mining/insights on the flattened log for that type."""
    up = await upload_ocel(audit, ORDERS)
    rep = await audit.get(f"/ocel/{up['id']}/improvement-report")
    sections = {s["object_type"]: s for s in rep["per_object_type"]}
    for ot in up["object_types"]:
        fl = await audit.post(f"/ocel/{up['id']}/flatten/{ot}")
        ins = await audit.get(f"/mining/insights/{fl['event_log_id']}")
        assert sections[ot]["total_cases"] == fl["total_cases"], ot
        assert sections[ot]["total_events"] == fl["total_events"], ot
        assert sorted(f["title"] for f in sections[ot]["findings"]) == sorted(i["title"] for i in ins["insights"]), ot


@pytest.mark.xfail(strict=True, reason="A-418: OC-DFG edge 'frequency' counts distinct objects, unlike its nodes and the flattened map")
@pytest.mark.asyncio
async def test_ocdfg_edges_match_flattened_map(audit, ocel_upload_dir):
    """The OC-DFG colours edges by object type and labels them 'frequency'.
    Its nodes count events. After 'Flatten' on the same object type, the
    process map shows how often each transition happened. The two views must
    agree. They don't: order 'Pick Items -> Pack Items' is 20 on the OC-DFG
    (20 orders) and 32 on the flattened order map (32 transitions)."""
    up = await upload_ocel(audit, ORDERS)
    g = await audit.get(f"/ocel/{up['id']}/discover")
    label = {n["id"]: n["label"] for n in g["nodes"]}
    for ot in up["object_types"]:
        oc_edges = {(label[e["source"]], label[e["target"]]): e["frequency"]
                    for e in g["edges"] if e["object_type"] == ot}
        fl = await audit.post(f"/ocel/{up['id']}/flatten/{ot}")
        dfg = await audit.post("/mining/discover", {"event_log_id": fl["event_log_id"], "algorithm": "dfg"})
        flab = {n["id"]: n["label"] for n in dfg["nodes"]}
        flat_edges = {(flab[e["source"]], flab[e["target"]]): e["frequency"] for e in dfg["edges"]}
        assert oc_edges == flat_edges, ot


@pytest.mark.xfail(strict=True, reason="A-401: temporal summary counts distinct timestamps, not events")
@pytest.mark.asyncio
@pytest.mark.parametrize("path", SAMPLES, ids=IDS)
async def test_temporal_summary_totals_equal_event_count(audit, ocel_upload_dir, path):
    up = await upload_ocel(audit, path)
    body = await audit.get(f"/ocel/{up['id']}/temporal-summary")
    # Order management: 172 of 190 events counted. Container: 28,391 of 35,372.
    assert sum(b["count"] for b in body["events_by_hour"]) == up["event_count"]
    assert sum(b["count"] for b in body["events_by_day"]) == up["event_count"]


@pytest.mark.xfail(strict=True, reason="A-402: temporal activity timeline counts event-object links, not events")
@pytest.mark.asyncio
async def test_temporal_activity_counts_match_events(audit, ocel_upload_dir):
    up = await upload_ocel(audit, ORDERS)
    body = await audit.get(f"/ocel/{up['id']}/temporal-summary")
    ref = read_pm4py(ORDERS).events["ocel:activity"].value_counts().to_dict()
    # The timeline sums to 363 (the relation count), not 190 events.
    assert {a["activity"]: a["event_count"] for a in body["activity_timeline"]} == ref


async def _max_loop_stall(coro) -> tuple[float, object]:
    """Run ``coro`` while a 5 ms ticker records the longest event-loop stall."""
    loop = asyncio.get_running_loop()
    gaps = [0.0]
    done = False

    async def ticker():
        last = loop.time()
        while not done:
            await asyncio.sleep(0.005)
            now = loop.time()
            gaps.append(now - last)
            last = now

    task = asyncio.create_task(ticker())
    await asyncio.sleep(0.02)
    try:
        result = await coro
    finally:
        done = True
        await task
    return max(gaps), result


@pytest.mark.xfail(strict=True, reason="A-416: OCEL handlers run pm4py on the event loop and stall every request")
@pytest.mark.asyncio
async def test_ocdfg_does_not_block_the_event_loop(audit, ocel_upload_dir):
    """While the OC-DFG for a 35k-event OCEL is computed, other requests
    (health checks, logins, every other user's page) must still be served.
    The handler is ``async def`` and calls pm4py inline, so the loop stalls
    for the whole computation (about 2.7 s in the audit venv)."""
    up = await upload_ocel(audit, CONTAINER)
    stall, r = await _max_loop_stall(audit.raw("GET", f"/ocel/{up['id']}/discover"))
    assert r.status_code == 200
    assert stall < 0.5, f"event loop stalled for {stall:.2f}s"
