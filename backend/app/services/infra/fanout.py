"""Send a message to the WebSocket clients of every API process.

A WebSocket lives in the process that accepted it. With one API process that
is all there is to know. With several (``WEB_CONCURRENCY`` above 1, or more
than one Helm replica), a message sent from one process must also reach the
sockets held by the others. This module does that over Redis pub/sub, and it
keeps the list of who is viewing a dashboard in Redis, so the list covers
every process.

Without Redis everything stays local, which is correct for a single process.

How it works:

* ``publish(kind, topic, message)`` sends one JSON message on the channel
  ``flowminer:fanout:<kind>:<topic>``. The sender delivers to its own sockets
  directly. A listener task in every process receives the message, skips the
  ones it sent itself, and hands the rest to the handler registered for
  ``kind``, which delivers to that process's sockets.
* Presence is a Redis hash per topic (connection id to process id and label).
  Each process refreshes ``flowminer:hub:alive:<process id>`` every 10 s with
  a 30 s expiry. When the list is read, entries of a process whose key has
  expired (it was killed) are dropped.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable

logger = logging.getLogger(__name__)

CHANNEL_PREFIX = "flowminer:fanout:"
PRESENCE_PREFIX = "flowminer:hub:presence:"
ALIVE_PREFIX = "flowminer:hub:alive:"
ALIVE_SECONDS = 30
HEARTBEAT_SECONDS = 10
PRESENCE_TTL_SECONDS = 24 * 3600

Handler = Callable[[str, dict, "str | None"], Awaitable[None]]


class Fanout:
    def __init__(self, redis_url: Callable[[], str] | None = None) -> None:
        self.process_id = uuid.uuid4().hex
        self._redis_url = redis_url or _configured_redis_url
        self._handlers: dict[str, Handler] = {}
        self._client = None
        self._sub_client = None
        self._tasks: list[asyncio.Task] = []
        self._loop: asyncio.AbstractEventLoop | None = None
        self._disabled = False
        self._lock: asyncio.Lock | None = None
        self._subscribed: asyncio.Event | None = None

    def register(self, kind: str, handler: Handler) -> None:
        self._handlers[kind] = handler

    # ── connection ─────────────────────────────────────────────────
    async def _ensure(self):
        """The Redis client, with the listener running, or None."""
        loop = asyncio.get_running_loop()
        if self._client is not None and self._loop is loop:
            return self._client
        if self._disabled and self._loop is loop:
            return None
        if self._lock is None or self._loop is not loop:
            self._lock = asyncio.Lock()
        async with self._lock:
            if self._client is not None and self._loop is loop:
                return self._client
            await self._reset()
            self._loop = loop
            url = self._redis_url()
            if not url:
                self._disabled = True
                return None
            try:
                import redis.asyncio as redis

                client = redis.from_url(url, decode_responses=True, socket_timeout=2)
                await client.ping()
                # The listener blocks waiting for messages, so it can't share
                # the first client's 2 s socket timeout.
                sub_client = redis.from_url(url, decode_responses=True, health_check_interval=30)
            except Exception as e:  # noqa: BLE001
                logger.warning("WebSocket fan-out stays in this process: %s", e)
                self._disabled = True
                return None
            self._client, self._sub_client, self._disabled = client, sub_client, False
            await self._beat_once()
            self._subscribed = asyncio.Event()
            self._tasks = [
                loop.create_task(self._listen(), name="fanout-listen"),
                loop.create_task(self._heartbeat(), name="fanout-heartbeat"),
            ]
            # Don't hand the client out before the listener is subscribed, or
            # a message another process sends in that gap is missed.
            try:
                await asyncio.wait_for(self._subscribed.wait(), timeout=3)
            except asyncio.TimeoutError:
                logger.warning("fan-out listener was not subscribed after 3 s; continuing")
            return client

    async def _reset(self) -> None:
        for task in self._tasks:
            task.cancel()
        self._tasks = []
        for client in (self._client, self._sub_client):
            if client is not None:
                try:
                    await client.aclose()
                except Exception:  # noqa: BLE001  the old loop may be gone
                    pass
        self._client = self._sub_client = None

    async def close(self) -> None:
        await self._reset()

    # ── background tasks ───────────────────────────────────────────
    async def _beat_once(self) -> None:
        await self._client.set(f"{ALIVE_PREFIX}{self.process_id}", "1", ex=ALIVE_SECONDS)

    async def _heartbeat(self) -> None:
        while True:
            await asyncio.sleep(HEARTBEAT_SECONDS)
            try:
                await self._beat_once()
            except Exception as e:  # noqa: BLE001
                logger.warning("fan-out heartbeat failed: %s", e)

    async def _listen(self) -> None:
        delay = 1.0
        while True:
            pubsub = self._sub_client.pubsub()
            try:
                await pubsub.psubscribe(f"{CHANNEL_PREFIX}*")
                self._subscribed.set()
                delay = 1.0
                async for item in pubsub.listen():
                    if item.get("type") == "pmessage":
                        await self._receive(item["channel"], item["data"])
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                logger.warning("fan-out listener lost Redis (%s), retrying in %.0f s", e, delay)
            finally:
                try:
                    await pubsub.aclose()
                except Exception:  # noqa: BLE001
                    pass
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30.0)

    async def _receive(self, channel: str, data: str) -> None:
        kind, _, topic = channel[len(CHANNEL_PREFIX):].partition(":")
        handler = self._handlers.get(kind)
        if handler is None:
            return
        try:
            body = json.loads(data)
        except (TypeError, ValueError):
            return
        if body.get("o") == self.process_id:
            return  # this process delivered it to its own sockets already
        try:
            await handler(topic, body.get("m") or {}, body.get("s"))
        except Exception:  # noqa: BLE001
            logger.exception("fan-out handler for %s failed", kind)

    # ── sending ────────────────────────────────────────────────────
    async def publish(self, kind: str, topic: str, message: dict, sender: str | None = None) -> None:
        """Send ``message`` to the other processes. The caller delivers to
        its own sockets. Never raises: a Redis problem must not break the
        edit or the ingest that triggered the message."""
        client = await self._ensure()
        if client is None:
            return
        payload = json.dumps({"o": self.process_id, "s": sender, "m": message}, default=str)
        try:
            await client.publish(f"{CHANNEL_PREFIX}{kind}:{topic}", payload)
        except Exception as e:  # noqa: BLE001
            logger.warning("fan-out publish failed: %s", e)

    # ── presence ───────────────────────────────────────────────────
    async def presence_add(self, topic: str, connection_id: str, label: str) -> None:
        client = await self._ensure()
        if client is None:
            return
        key = f"{PRESENCE_PREFIX}{topic}"
        try:
            # process id, join time (so viewers list in the order they joined), label
            await client.hset(key, connection_id, f"{self.process_id}|{time.time():.6f}|{label}")
            await client.expire(key, PRESENCE_TTL_SECONDS)
        except Exception as e:  # noqa: BLE001
            logger.warning("presence write failed: %s", e)

    async def presence_remove(self, topic: str, connection_id: str) -> None:
        client = await self._ensure()
        if client is None:
            return
        try:
            await client.hdel(f"{PRESENCE_PREFIX}{topic}", connection_id)
        except Exception as e:  # noqa: BLE001
            logger.warning("presence delete failed: %s", e)

    async def presence_list(self, topic: str) -> list[str] | None:
        """Labels of everyone connected to ``topic`` in any live process, or
        None when Redis isn't available (the caller then uses its own)."""
        client = await self._ensure()
        if client is None:
            return None
        key = f"{PRESENCE_PREFIX}{topic}"
        try:
            entries = await client.hgetall(key)
            processes = {value.split("|", 1)[0] for value in entries.values()}
            alive: dict[str, bool] = {}
            for proc in processes:
                alive[proc] = bool(await client.exists(f"{ALIVE_PREFIX}{proc}")) or proc == self.process_id
            dead = [cid for cid, value in entries.items() if not alive[value.split("|", 1)[0]]]
            if dead:
                await client.hdel(key, *dead)
            live = [value.split("|", 2) for cid, value in entries.items() if cid not in dead]
            return [label for _proc, _joined, label in sorted(live, key=lambda parts: float(parts[1]))]
        except Exception as e:  # noqa: BLE001
            logger.warning("presence read failed: %s", e)
            return None


def _configured_redis_url() -> str:
    from app.config import settings

    return getattr(settings, "REDIS_URL", "") or ""


fanout = Fanout()
