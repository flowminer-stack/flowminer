"""Read tables out of an uploaded SQLite database, for the log builder.

The file comes from a user, and SQLite runs what a schema says: a view over a
recursive query never ends, and a generated column can build a gigabyte per
row. So only stored columns of ordinary tables are listed and read. Views,
virtual tables and generated columns are left out, triggers never fire on a
read, and the file is opened read-only.
"""

import os
import sqlite3
import time
from contextlib import contextmanager
from urllib.parse import quote

SQLITE_EXTENSIONS = (".db", ".sqlite", ".sqlite3")

_LIST_SECONDS = 60
_COPY_SECONDS = 900
_MAX_VALUE_BYTES = 16 * 1024 * 1024
_ROWS_PER_READ = 100_000


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


@contextmanager
def _open(path: str, seconds: float):
    """A read-only connection that gives up after ``seconds``. SQLite errors
    become ``ValueError`` with a message for the user."""
    deadline = time.monotonic() + seconds
    con = None
    try:
        con = sqlite3.connect(f"file:{quote(os.path.abspath(path))}?mode=ro", uri=True)
        con.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, _MAX_VALUE_BYTES)
        con.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
        con.execute("PRAGMA trusted_schema = OFF")
        # Text that isn't UTF-8 (old Windows exports) is read, not refused.
        con.text_factory = lambda b: b.decode("utf-8", "replace")
        yield con
    except sqlite3.Error as e:
        if time.monotonic() > deadline:
            raise ValueError(f"Reading the database took longer than {seconds:g} seconds.") from e
        raise ValueError(f"The file is not a SQLite database FlowMiner can read: {e}") from e
    finally:
        if con is not None:
            con.close()


def _table_names(con) -> list[str]:
    return [
        name
        for name, sql in con.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table' ORDER BY name")
        if not name.lower().startswith("sqlite_")
        and not (sql or "").lstrip().upper().startswith("CREATE VIRTUAL TABLE")
    ]


def _columns(con, table: str) -> list[dict]:
    """The stored columns. ``hidden`` is 0 for those, 2 and 3 for generated ones."""
    return [
        {"name": name, "type": kind or ""}
        for _, name, kind, _, _, _, hidden in con.execute(f"PRAGMA table_xinfo({_q(table)})")
        if hidden == 0
    ]


def list_tables(path: str) -> list[dict]:
    """Every ordinary table: ``name``, ``columns``, ``row_count`` and
    ``foreign_keys`` (``column`` points at ``ref_column`` of ``ref_table``)."""
    from app.services.connectors.column_roles import looks_like_event_log

    with _open(path, _LIST_SECONDS) as con:
        out = []
        for table in _table_names(con):
            columns = _columns(con, table)
            links: dict[int, list] = {}
            for key, _, ref_table, col, ref_col, *_ in con.execute(f"PRAGMA foreign_key_list({_q(table)})"):
                links.setdefault(key, []).append((ref_table, col, ref_col))
            keys = []
            for parts in links.values():
                if len(parts) != 1:
                    continue  # the builder joins on one column
                ref_table, col, ref_col = parts[0]
                if ref_col is None:  # "REFERENCES orders" means its primary key
                    pk = [r[1] for r in con.execute(f"PRAGMA table_info({_q(ref_table)})") if r[5]]
                    if len(pk) != 1:
                        continue
                    ref_col = pk[0]
                keys.append({"column": col, "ref_table": ref_table, "ref_column": ref_col})
            out.append({
                "name": table,
                "columns": columns,
                "row_count": con.execute(f"SELECT count(*) FROM {_q(table)}").fetchone()[0],
                "foreign_keys": keys,
                "looks_like_event_log": looks_like_event_log(columns),
            })
        return out


def _column_types(con, table: str, names: list[str]):
    """An arrow type per column, None for one that holds only binary data.

    SQLite lets every row of a column have its own type, so the declared
    type isn't enough: what the rows hold decides, in one pass."""
    import pyarrow as pa

    out = {}
    for i in range(0, len(names), 400):  # a query returns at most 2,000 columns
        part = names[i : i + 400]
        wanted = ", ".join(
            f"total(typeof({_q(n)}) = '{k}')" for n in part for k in ("integer", "real", "text", "blob")
        )
        counts = con.execute(f"SELECT {wanted} FROM {_q(table)}").fetchone()
        for j, n in enumerate(part):
            ints, reals, texts, blobs = counts[4 * j : 4 * j + 4]
            if blobs and not (ints or reals or texts):
                out[n] = None
            elif texts or blobs:
                out[n] = pa.string()
            elif reals:
                out[n] = pa.float64()
            elif ints:
                out[n] = pa.int64()
            else:
                out[n] = pa.string()  # empty column
    return out


def copy_table(path: str, table: str, parquet_path: str) -> list[str]:
    """Write one table to a parquet file. Returns the columns left out
    because they hold binary data."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    with _open(path, _COPY_SECONDS) as con:
        if table not in _table_names(con):
            raise ValueError(f"The database has no table '{table}'.")
        types = _column_types(con, table, [c["name"] for c in _columns(con, table)])
        kept = {n: t for n, t in types.items() if t is not None}
        if not kept:
            raise ValueError(f"The table '{table}' has no columns FlowMiner can read.")
        schema = pa.schema(list(kept.items()))
        exprs = ", ".join(f"CAST({_q(n)} AS TEXT)" if t == pa.string() else _q(n) for n, t in kept.items())
        rows = con.execute(f"SELECT {exprs} FROM {_q(table)}")
        with pq.ParquetWriter(parquet_path, schema) as out:
            while batch := rows.fetchmany(_ROWS_PER_READ):
                cols = [pa.array(values, type=t) for values, t in zip(zip(*batch), kept.values())]
                out.write_table(pa.Table.from_arrays(cols, schema=schema))
        return [n for n, t in types.items() if t is None]
