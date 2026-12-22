"""Build the full log of an approved plan."""

from __future__ import annotations

import asyncio
import os
import uuid

from app.services.process_finder.plan import Plan, builder_args, columns_needed
from app.services.process_finder.source import ConnectorSource, Source


def _prefixed(path: str, table: str) -> str:
    """A copy with every column named ``table.column``, without loading it."""
    import pyarrow.parquet as pq

    out = f"{path}.{uuid.uuid4().hex[:8]}.parquet"
    src = pq.ParquetFile(path)
    names = [f"{table}.{n}" for n in src.schema_arrow.names]
    writer = None
    try:
        for i in range(src.num_row_groups):
            part = src.read_row_group(i).rename_columns(names)
            writer = writer or pq.ParquetWriter(out, part.schema)
            writer.write_table(part)
        if writer is None:
            pq.write_table(src.schema_arrow.empty_table().rename_columns(names), out)
    finally:
        if writer is not None:
            writer.close()
    return out


async def build_from(source: Source, plan: Plan, output_path: str) -> dict:
    """Read the plan's tables one after another and write the log."""
    from app.services.log_builder import build_event_log

    files: list[str] = []
    try:
        plain: dict[str, str] = {}
        for table, columns in columns_needed(plan).items():
            plain[table] = await source.read(table, columns)
            files.append(plain[table])
        joined: dict[str, str] = {}
        for table in {j.table for t in plan.tables for j in t.joins}:
            joined[table] = await asyncio.to_thread(_prefixed, plain[table], table)
            files.append(joined[table])
        parts = [builder_args(t, {**joined, t.table: plain[t.table]}) for t in plan.tables]
        return await asyncio.to_thread(
            lambda: build_event_log(**parts[0], more_tables=parts[1:], output_path=output_path,
                                    activity_labels=plan.labels, hidden_activities=plan.hidden_steps))
    finally:
        for f in files:
            if os.path.exists(f):
                os.remove(f)


async def extract_log(config: dict, service, plan: dict) -> str:
    """The log of a connector with a saved plan, as a file for the sync."""
    from app.config import settings

    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
    path = os.path.join(settings.UPLOAD_DIR, f"discovered_{uuid.uuid4().hex}.csv")
    await build_from(ConnectorSource(service, config), Plan.model_validate(plan), path)
    return path
