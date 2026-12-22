"""Reading a parquet file into a frame without the memory spike.

``pd.read_parquet`` loads the whole file as an Arrow table, converts it and
leaves the freed Arrow memory with the allocator: a 6.4M-event log that
needs about 400 MB as a frame peaks at 1.1 GB and the process stays there.
:func:`read_parquet` reads one row group at a time, joins the pieces one
column after another and hands the pool's unused memory back, so the
process peaks a little above the frame and rests at it.

The frame is the one ``pd.read_parquet`` returns. Files it cannot promise
that for (dictionary or nested columns, a stored index) go to
``pd.read_parquet``.
"""

from __future__ import annotations

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pyarrow.types as pat


def release_unused() -> None:
    """Give memory the Arrow pool holds but does not use back to the OS."""
    try:
        pa.default_memory_pool().release_unused()
    except Exception:  # noqa: BLE001, S110 - best effort, some pools cannot
        pass


def _plain(t: pa.DataType) -> bool:
    """Types whose pandas column is the same whether it is converted in one
    go or in pieces and joined."""
    return (
        pat.is_string(t)
        or pat.is_large_string(t)
        or pat.is_integer(t)
        or pat.is_floating(t)
        or pat.is_boolean(t)
        or pat.is_timestamp(t)
    )


def _range_index_only(schema: pa.Schema) -> bool:
    meta = schema.pandas_metadata
    if meta is None:
        return True
    if meta.get("attributes") or meta.get("column_indexes", [{}])[0].get("name") is not None:
        return False
    idx = meta.get("index_columns", [])
    if not idx:
        return True
    return (
        len(idx) == 1
        and isinstance(idx[0], dict)
        and idx[0].get("kind") == "range"
        and idx[0].get("name") is None
        and idx[0].get("start") == 0
        and idx[0].get("step") == 1
    )


def read_parquet(path: str) -> pd.DataFrame:
    """``pd.read_parquet(path)``, one row group at a time."""
    try:
        f = pq.ParquetFile(path)
        schema = f.schema_arrow
        simple = (
            f.num_row_groups > 1
            and len(set(schema.names)) == len(schema.names)
            and all(_plain(field.type) for field in schema)
            and _range_index_only(schema)
        )
    except Exception:  # noqa: BLE001 - let pandas raise its own error
        return pd.read_parquet(path)
    if not simple:
        f.close()
        df = pd.read_parquet(path)
        release_unused()
        return df
    parts = []
    try:
        for i in range(f.num_row_groups):
            # split_blocks: every column its own array, so that dropping a
            # column of a piece below frees it.
            parts.append(f.read_row_group(i).to_pandas(split_blocks=True, self_destruct=True))
            release_unused()
    finally:
        f.close()
    columns = list(parts[0].columns)
    data = {}
    for c in columns:
        data[c] = pd.concat([p.pop(c) for p in parts], ignore_index=True, copy=False)
    del parts
    df = pd.DataFrame(data, copy=False)
    release_unused()
    return df
