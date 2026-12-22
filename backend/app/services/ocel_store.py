"""
Process-wide in-memory OCEL store and OCEL file-reading helpers.

This module owns the SINGLE module-level OCEL store singleton that the OCPM
router, the demo seeder, and the event-logs router all share. It must be
imported (never re-instantiated) so that the demo warm-up and later queries
see the same parsed OCEL objects. Splitting this out of ``app.api.ocel``
keeps shared state in the services layer rather than inside a router module.
"""

import logging
import os
import re
import threading as _threading
from uuid import UUID

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# In-memory store: ocel_id -> OCEL object (app.services.pm.ocel.OCEL)
# Bounded to avoid unbounded memory growth (OCEL objects can be large).
# ---------------------------------------------------------------------------
class _BoundedOcelStore:
    """Simple LRU-ish bounded store for OCEL objects (maxsize=50).

    A cache of what is on disk: ``_get_ocel_or_404`` re-reads the file when an
    entry is missing. Every entry carries the log's generation number
    (``event_log_generation``). With several API processes, one can replace
    a log's file, or re-map it, while the others hold the old parse. That
    bumps the number, and the others drop their entry on the next ``get``.
    """
    def __init__(self, maxsize: int = 50):
        self._data: dict = {}
        self._generations: dict = {}
        self._maxsize = maxsize

    def __setitem__(self, key, value):
        if len(self._data) >= self._maxsize:
            # Remove oldest 20% of entries
            keys_to_remove = list(self._data.keys())[:max(1, self._maxsize // 5)]
            for k in keys_to_remove:
                self._data.pop(k, None)
                self._generations.pop(k, None)
        self._data[key] = value
        self._generations[key] = _generation(key)

    def get(self, key, default=None):
        value = self._data.get(key)
        if value is None:
            return default
        if self._generations.get(key) != _generation(key):
            self._data.pop(key, None)
            self._generations.pop(key, None)
            return default
        return value

    def __contains__(self, key):
        return self.get(key) is not None

    def clear(self):
        """Drop all cached OCEL objects. Used by the demo reset so a purge
        cycle doesn't leave stale (now-deleted) ocel_id entries behind."""
        self._data.clear()
        self._generations.clear()

    def __len__(self):
        return len(self._data)


def _generation(ocel_id) -> int:
    from app.services.infra.result_cache import event_log_generation

    return event_log_generation(str(ocel_id))


_ocel_store = _BoundedOcelStore(maxsize=50)


# Per-ocel_id locks so that when multiple threadpool requests miss the
# in-memory store at the same time (the panel-loading thundering herd
# on the first OCPM page visit) only ONE thread re-parses the file from
# disk; the rest wait and reuse the resulting OCEL object.
_ocel_load_locks: dict[str, _threading.Lock] = {}
_ocel_load_locks_guard = _threading.Lock()


def _get_ocel_load_lock(ocel_id: str) -> _threading.Lock:
    with _ocel_load_locks_guard:
        lock = _ocel_load_locks.get(ocel_id)
        if lock is None:
            lock = _threading.Lock()
            _ocel_load_locks[ocel_id] = lock
        return lock

# Allowed OCEL file extensions
_OCEL_EXTENSIONS = {".jsonocel", ".xmlocel", ".sqlite", ".db", ".json", ".xml"}

# Bounds for a SQLite OCEL, checked before the reader opens it (X-024).
SQLITE_OCEL_TIME_LIMIT_SECONDS = 30.0
SQLITE_OCEL_MAX_ROWS = 50_000_000
_SQLITE_MAX_VALUE_BYTES = 16 * 1024 * 1024


def _check_sqlite_ocel(file_path: str) -> None:
    """Refuse a SQLite OCEL that could hang or exhaust the parser.

    A SQLite file is a program as much as data: a view over a recursive CTE
    never finishes ``SELECT * FROM event``, and a generated column can build
    a 1 GB value per row. A reader takes whatever it is given, and SQLite can't
    be interrupted from another thread or by a signal. So before the reader opens
    the file, this check opens it read-only and:

      * refuses files over ``MAX_UPLOAD_SIZE``;
      * refuses views, triggers, virtual tables and generated columns, so
        every later read only returns stored rows;
      * counts the rows of every table and refuses more than
        ``SQLITE_OCEL_MAX_ROWS`` in total;
      * caps any single value at 16 MB and aborts after
        ``SQLITE_OCEL_TIME_LIMIT_SECONDS``, through a progress handler.

    Raises ``ValueError`` with a message for the user.
    """
    import sqlite3
    import time
    from urllib.parse import quote

    from app.config import settings

    max_size = int(getattr(settings, "MAX_UPLOAD_SIZE", 500 * 1024 * 1024))
    if os.path.getsize(file_path) > max_size:
        raise ValueError(f"The SQLite OCEL file is larger than the upload limit ({max_size} bytes).")

    deadline = time.monotonic() + SQLITE_OCEL_TIME_LIMIT_SECONDS
    too_slow = ValueError(
        f"Checking the SQLite OCEL file took longer than {SQLITE_OCEL_TIME_LIMIT_SECONDS:g} seconds."
    )
    try:
        con = sqlite3.connect(f"file:{quote(os.path.abspath(file_path))}?mode=ro", uri=True)
    except sqlite3.Error as e:
        raise ValueError("The file is not a SQLite database FlowMiner can open.") from e
    try:
        con.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, _SQLITE_MAX_VALUE_BYTES)
        con.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
        entries = con.execute("SELECT type, name, sql FROM sqlite_master").fetchall()
        tables: list[str] = []
        for kind, name, sql in entries:
            if kind in ("view", "trigger"):
                raise ValueError(
                    "The SQLite OCEL file contains views or triggers. "
                    "Export it again with plain tables only."
                )
            if kind != "table" or name.startswith("sqlite_"):
                continue
            if (sql or "").lstrip().upper().startswith("CREATE VIRTUAL TABLE"):
                raise ValueError(
                    "The SQLite OCEL file contains virtual tables. "
                    "Export it again with plain tables only."
                )
            tables.append(name)

        total = 0
        for name in tables:
            if time.monotonic() > deadline:
                raise too_slow
            quoted = '"' + name.replace('"', '""') + '"'
            columns = con.execute(f"PRAGMA table_xinfo({quoted})").fetchall()
            # table_xinfo's "hidden" field is 2 or 3 for generated columns.
            if any(col[6] in (2, 3) for col in columns):
                raise ValueError(
                    "The SQLite OCEL file contains computed columns. "
                    "Export it again with plain tables only."
                )
            total += con.execute(f"SELECT count(*) FROM {quoted}").fetchone()[0]
            if total > SQLITE_OCEL_MAX_ROWS:
                raise ValueError(
                    f"The SQLite OCEL file has more than {SQLITE_OCEL_MAX_ROWS:,} rows."
                )
    except sqlite3.OperationalError as e:
        if "interrupted" in str(e).lower():
            raise too_slow from None
        raise ValueError("The SQLite OCEL file could not be read.") from e
    except sqlite3.DatabaseError as e:
        raise ValueError("The file is not a SQLite database FlowMiner can open.") from e
    finally:
        con.close()


def _shown_name(file_path: str) -> str:
    """The name the user gave the file, without the id the upload put in front."""
    return re.sub(r"^[0-9a-f]{32}_", "", os.path.basename(file_path))


def _read_ocel(file_path: str):
    """
    Read an OCEL file from disk with the reader for its extension
    (``app.services.pm.ocel``). JSON covers OCEL 2.0 and the OCEL 1.0
    ``jsonocel`` layout, XML covers OCEL 2.0 and ``xmlocel``, and SQLite
    covers OCEL 2.0 and the older EVENTS/OBJECTS/RELATIONS layout.

    Raises ValueError for unsupported extensions or files the reader can't
    parse, never anything else, so callers can map it to a clean 4xx.
    """
    from app.services.pm import ocel as pm_ocel

    ext = os.path.splitext(file_path)[1].lower()
    if ext not in _OCEL_EXTENSIONS:
        raise ValueError(
            f"Unsupported OCEL file extension: {ext}. "
            f"Supported: {', '.join(sorted(_OCEL_EXTENSIONS))}"
        )

    try:
        if ext in (".sqlite", ".db"):
            _check_sqlite_ocel(file_path)
            return _read_sqlite_ocel(file_path)
        if ext in (".xml", ".xmlocel"):
            return pm_ocel.read_ocel_xml(file_path)
        return pm_ocel.read_ocel_json(file_path)
    except ValueError as e:
        if ext in (".sqlite", ".db"):
            # The SQLite check and reader word their errors for the user.
            raise
        raise ValueError(f"Could not read OCEL file '{_shown_name(file_path)}': {e}") from e
    except Exception as e:
        logger.debug("OCEL read failed for %s: %s", os.path.basename(file_path), e)
        raise ValueError(
            f"Could not read OCEL file '{_shown_name(file_path)}': "
            f"the file may be corrupted or in an unsupported format ({e})."
        ) from e


def _read_sqlite_ocel(file_path: str):
    """Read a SQLite OCEL that passed ``_check_sqlite_ocel``.

    Opens it read-only with the same 16 MB cap on any single value, so the
    reader only ever sees the stored rows the check counted.
    """
    import sqlite3
    from urllib.parse import quote

    from app.services.pm import ocel as pm_ocel

    try:
        con = sqlite3.connect(f"file:{quote(os.path.abspath(file_path))}?mode=ro", uri=True)
    except sqlite3.Error as e:
        raise ValueError("The file is not a SQLite database FlowMiner can open.") from e
    try:
        con.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, _SQLITE_MAX_VALUE_BYTES)
        return pm_ocel.read_ocel_sqlite(file_path, con=con)
    except sqlite3.Error as e:
        raise ValueError(f"The SQLite OCEL file could not be read: {e}") from e
    finally:
        con.close()


def _ocel_counts(ocel) -> tuple[int, int]:
    """Return (event_count, object_count) for an OCEL object.

    Uses O(1) attribute reads (``ocel.events`` / ``ocel.objects`` are already
    materialised DataFrames on the OCEL object) instead of the previous approach
    of calling ``ocel.get_extended_table()`` (builds a full denormalised
    events×objects join) and ``ocel_objects_summary()`` (a per-object pass)
    just to get row counts.
    """
    try:
        event_count = len(ocel.events)
    except Exception:
        event_count = 0

    try:
        object_count = len(ocel.objects)
    except Exception:
        object_count = 0

    return event_count, object_count


# Ownership map for OCELs that had no EventLog row. Nothing writes it any
# more: uploads need a project and conversions are saved as event logs, so
# access checks go through the row. Kept so older importers don't break.
_ocel_owners: dict[str, UUID] = {}


def write_ocel_to_disk(ocel, output_path: str) -> str:
    """Persist an OCEL object to ``output_path`` as OCEL 2.0 JSON.
    Returns ``output_path`` for chaining."""
    from app.services.pm import ocel as pm_ocel

    pm_ocel.write_ocel2_json(ocel, output_path)
    return output_path
