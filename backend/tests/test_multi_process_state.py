"""State that used to pin the API to one process (S-011).

Two things were kept in one process's memory: the parsed OCEL, and the
WebSocket registries behind dashboard co-editing and live KPIs. These tests
stand two "processes" side by side. The Redis tests run when
FLOWMINER_TEST_REDIS_URL names a Redis server (CI starts one).
"""

from __future__ import annotations

import asyncio
import os
import uuid

import pytest

# ─── The parsed OCEL ─────────────────────────────────────────────────────────


def test_a_parsed_ocel_is_dropped_after_another_process_replaces_the_log():
    from app.services.infra.result_cache import cache_clear_event_log
    from app.services.ocel_store import _BoundedOcelStore

    store = _BoundedOcelStore()
    log_id = str(uuid.uuid4())
    store[log_id] = "parse of the old file"
    assert store.get(log_id) == "parse of the old file"
    assert log_id in store

    # Another process saves a new file for this log and clears its cache,
    # which moves the generation number all processes read.
    cache_clear_event_log(log_id)

    assert store.get(log_id) is None
    assert log_id not in store
    store[log_id] = "parse of the new file"
    assert store.get(log_id) == "parse of the new file"


def test_clearing_one_log_does_not_drop_the_others():
    from app.services.infra.result_cache import cache_clear_event_log
    from app.services.ocel_store import _BoundedOcelStore

    store = _BoundedOcelStore()
    a, b = str(uuid.uuid4()), str(uuid.uuid4())
    store[a], store[b] = "a", "b"
    cache_clear_event_log(a)
    assert store.get(a) is None and store.get(b) == "b"


def test_generation_survives_clearing_the_result_cache():
    from app.services.infra.result_cache import cache_clear_event_log, cache_set, event_log_generation

    log_id = str(uuid.uuid4())
    before = event_log_generation(log_id)
    cache_set(log_id, "x", {"v": 1})
    cache_clear_event_log(log_id)
    cache_clear_event_log(log_id)
    assert event_log_generation(log_id) == before + 2


# ─── Dashboard hub and live KPIs across processes ────────────────────────────


class _Socket:
    def __init__(self):
        self.sent: list[dict] = []

    async def send_json(self, message):
        self.sent.append(message)


class _SharedRedis:
    """What two Fanout objects share in these tests: the presence hashes."""

    def __init__(self):
        self.members: list["_FakeFanout"] = []
        self.presence: dict[str, dict[str, str]] = {}


class _FakeFanout:
    """A Fanout stand-in for one process, wired to the others through _SharedRedis."""

    def __init__(self, shared: _SharedRedis):
        self.shared = shared
        self.handlers: dict = {}
        shared.members.append(self)

    def register(self, kind, handler):
        self.handlers[kind] = handler

    async def publish(self, kind, topic, message, sender=None):
        for other in self.shared.members:
            if other is not self:
                await other.handlers[kind](topic, message, sender)

    async def presence_add(self, topic, connection_id, label):
        self.shared.presence.setdefault(topic, {})[connection_id] = label

    async def presence_remove(self, topic, connection_id):
        self.shared.presence.get(topic, {}).pop(connection_id, None)

    async def presence_list(self, topic):
        return list(self.shared.presence.get(topic, {}).values())


async def test_a_dashboard_edit_reaches_viewers_on_the_other_process():
    from app.api.streaming import DashboardHub

    shared = _SharedRedis()
    hub_a, hub_b = DashboardHub(_FakeFanout(shared)), DashboardHub(_FakeFanout(shared))
    ana, ben, cy = _Socket(), _Socket(), _Socket()
    await hub_a.connect("d1", ana, "ana@x.io")
    await hub_a.connect("d1", cy, "cy@x.io")
    await hub_b.connect("d1", ben, "ben@x.io")
    for s in (ana, ben, cy):
        s.sent.clear()

    await hub_a.broadcast("d1", {"type": "edit", "from": "ana@x.io"}, sender=ana)

    assert ana.sent == []  # the sender doesn't get its own edit back
    assert ben.sent == [{"type": "edit", "from": "ana@x.io"}]  # on the other process
    assert cy.sent == [{"type": "edit", "from": "ana@x.io"}]  # on the same process


async def test_presence_lists_viewers_on_every_process():
    from app.api.streaming import DashboardHub

    shared = _SharedRedis()
    hub_a, hub_b = DashboardHub(_FakeFanout(shared)), DashboardHub(_FakeFanout(shared))
    ana, ben = _Socket(), _Socket()
    await hub_a.connect("d1", ana, "ana@x.io")
    await hub_b.connect("d1", ben, "ben@x.io")

    last_for_ana = [m for m in ana.sent if m["type"] == "presence"][-1]
    assert last_for_ana["viewers"] == ["ana@x.io", "ben@x.io"] and last_for_ana["count"] == 2

    await hub_b.disconnect("d1", ben)
    last_for_ana = [m for m in ana.sent if m["type"] == "presence"][-1]
    assert last_for_ana["viewers"] == ["ana@x.io"] and last_for_ana["count"] == 1


async def test_dashboards_stay_separate_across_processes():
    from app.api.streaming import DashboardHub

    shared = _SharedRedis()
    hub_a, hub_b = DashboardHub(_FakeFanout(shared)), DashboardHub(_FakeFanout(shared))
    ana, ben = _Socket(), _Socket()
    await hub_a.connect("d1", ana, "ana@x.io")
    await hub_b.connect("d2", ben, "ben@x.io")
    ben.sent.clear()
    await hub_a.broadcast("d1", {"type": "edit"}, sender=ana)
    assert ben.sent == []


async def test_live_kpis_reach_subscribers_on_the_other_process():
    from app.api.streaming import LiveMetrics

    shared = _SharedRedis()
    a, b = LiveMetrics(_FakeFanout(shared)), LiveMetrics(_FakeFanout(shared))
    watcher_a, watcher_b = _Socket(), _Socket()
    a.subscribe("log1", watcher_a)
    b.subscribe("log1", watcher_b)

    await a.broadcast("log1", {"type": "kpi_update", "data": {"total_events": 3}})

    assert watcher_a.sent == watcher_b.sent == [{"type": "kpi_update", "data": {"total_events": 3}}]


async def test_without_redis_the_hub_works_in_one_process():
    from app.api.streaming import DashboardHub
    from app.services.infra.fanout import Fanout

    hub = DashboardHub(Fanout(redis_url=lambda: ""))
    ana, ben = _Socket(), _Socket()
    await hub.connect("d1", ana, "ana@x.io")
    await hub.connect("d1", ben, "ben@x.io")
    await hub.broadcast("d1", {"type": "edit"}, sender=ana)
    assert {"type": "edit"} in ben.sent and {"type": "edit"} not in ana.sent
    assert [m for m in ben.sent if m["type"] == "presence"][-1]["viewers"] == ["ana@x.io", "ben@x.io"]


# ─── Against a real Redis ────────────────────────────────────────────────────

REDIS_URL = os.getenv("FLOWMINER_TEST_REDIS_URL", "")
needs_redis = pytest.mark.skipif(not REDIS_URL, reason="set FLOWMINER_TEST_REDIS_URL to run against Redis")


async def _wait_for(predicate, timeout=5.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if predicate():
            return True
        await asyncio.sleep(0.05)
    return predicate()


@needs_redis
async def test_two_processes_share_edits_and_presence_through_redis():
    from app.api.streaming import DashboardHub
    from app.services.infra.fanout import Fanout

    # Two Fanout objects have different process ids, like two uvicorn workers.
    fan_a, fan_b = Fanout(lambda: REDIS_URL), Fanout(lambda: REDIS_URL)
    hub_a, hub_b = DashboardHub(fan_a), DashboardHub(fan_b)
    topic = f"dash-{uuid.uuid4().hex}"
    ana, ben = _Socket(), _Socket()
    try:
        await hub_a.connect(topic, ana, "ana@x.io")
        await asyncio.sleep(0.3)  # let both listeners subscribe
        await hub_b.connect(topic, ben, "ben@x.io")

        assert await _wait_for(lambda: any(m.get("count") == 2 for m in ana.sent if m["type"] == "presence"))
        assert await _wait_for(lambda: any(m.get("count") == 2 for m in ben.sent if m["type"] == "presence"))

        await hub_a.broadcast(topic, {"type": "edit", "widget": "w1"}, sender=ana)
        assert await _wait_for(lambda: {"type": "edit", "widget": "w1"} in ben.sent)
        assert {"type": "edit", "widget": "w1"} not in ana.sent

        await hub_b.disconnect(topic, ben)
        assert await _wait_for(lambda: [m for m in ana.sent if m["type"] == "presence"][-1]["count"] == 1)
    finally:
        await fan_a.close()
        await fan_b.close()


@needs_redis
async def test_presence_of_a_killed_process_is_dropped():
    from app.services.infra.fanout import ALIVE_PREFIX, Fanout

    survivor, victim = Fanout(lambda: REDIS_URL), Fanout(lambda: REDIS_URL)
    topic = f"dash-{uuid.uuid4().hex}"
    try:
        await survivor.presence_add(topic, "c1", "ana@x.io")
        await victim.presence_add(topic, "c2", "ben@x.io")
        assert await survivor.presence_list(topic) == ["ana@x.io", "ben@x.io"]

        # The victim is killed: its heartbeat key expires.
        client = await survivor._ensure()
        await client.delete(f"{ALIVE_PREFIX}{victim.process_id}")

        assert await survivor.presence_list(topic) == ["ana@x.io"]
        await client.delete(f"flowminer:hub:presence:{topic}")
    finally:
        await survivor.close()
        await victim.close()


@needs_redis
def test_generation_numbers_are_shared_through_redis(monkeypatch):
    from app.services.infra import result_cache

    cache = result_cache.RedisResultCache(__import__("redis").from_url(REDIS_URL, decode_responses=True))
    monkeypatch.setattr(result_cache, "_cache", cache)
    log_id = str(uuid.uuid4())
    other_process = result_cache.RedisResultCache(__import__("redis").from_url(REDIS_URL, decode_responses=True))
    assert result_cache.event_log_generation(log_id) == 0
    other_process.bump(result_cache._generation_key(log_id))
    assert result_cache.event_log_generation(log_id) == 1
