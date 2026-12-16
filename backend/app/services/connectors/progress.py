"""Row-count progress that a connector can report while it fetches.

The sync runner installs a callback for the length of one fetch. A connector
calls ``await report_rows(n)`` with the number of rows read so far, for
example after each page. Outside a sync (tests, previews) there is no callback
and the call does nothing, so connectors need no special case.
"""

from __future__ import annotations

import contextlib
from contextvars import ContextVar
from typing import Awaitable, Callable

ProgressCallback = Callable[[int], Awaitable[None]]

_callback: ContextVar[ProgressCallback | None] = ContextVar("connector_progress", default=None)


async def report_rows(rows: int) -> None:
    cb = _callback.get()
    if cb is None:
        return
    try:
        await cb(int(rows))
    except Exception:  # progress is cosmetic; never fail a fetch over it
        pass


@contextlib.contextmanager
def progress_callback(cb: ProgressCallback | None):
    token = _callback.set(cb)
    try:
        yield
    finally:
        _callback.reset(token)
