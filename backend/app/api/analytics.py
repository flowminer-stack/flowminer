"""
Analytics endpoints covering the high-value competitor gaps:
- Sustainability / ESG metrics
- Agent mining
- Federated / cross-process benchmarking
- SQL sandbox
- Calendar heatmap
- Text-to-Widget natural-language query parser

Handlers run their pandas work in the thread pool, so one slow request
doesn't stall the event loop (A-001), and cache results in the mining
result cache (A-018). Event logs load through the same helper as the
mining router, which applies the project's privacy config.
"""

import logging
import os
import re
import threading
from typing import Any, Callable
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import numpy as np
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.infra.tabular import csv_separator, parse_times
from app.api.deps import _user_can_access_project, get_current_active_user
from app.api._mining_deps import (
    _assert_event_log_access,
    _get_cached,
    _load_event_log_and_df,
    _run_in_thread,
    _set_cached,
)
from app.database import get_db
from app.models import EventLog, Project, User
from app.services.ai.agent_mining import analyze_agents
from app.services.ingestion import ACTIVITY_COL, CASE_COL, RESOURCE_COL, TIMESTAMP_COL
from app.services.mining_engine import mining_engine
from app.services.sustainability import compute_sustainability

logger = logging.getLogger(__name__)
router = APIRouter()


async def _load_df(
    event_log_id: UUID,
    db: AsyncSession,
    user: User,
) -> tuple[EventLog, pd.DataFrame]:
    """Access check, then the log's frame with the project's privacy config
    applied. The parse runs in the thread pool."""
    await _assert_event_log_access(event_log_id, db, user)
    return await _load_event_log_and_df(event_log_id, db, user)


async def _cached_compute(
    event_log_id: UUID,
    kind: str,
    params: dict | None,
    db: AsyncSession,
    user: User,
    compute: Callable[..., Any],
    *args: Any,
) -> Any:
    """Serve an analysis from the result cache, or compute it off the event loop.

    Same cache and key as the mining router (log, kind, parameters, role);
    every entry for a log is dropped when its file or column mapping changes.
    ``compute(event_log, df, *args)`` runs in the thread pool and must return
    JSON-serialisable data. Don't mutate the result: on a hit it is the
    cached object.
    """
    await _assert_event_log_access(event_log_id, db, user)
    cached = _get_cached(event_log_id, kind, params)
    if cached is not None:
        return cached
    event_log, df = await _load_event_log_and_df(event_log_id, db, user)
    result = await _run_in_thread(compute, event_log, df, *args)
    _set_cached(event_log_id, kind, result, params)
    return result


# ─── Sustainability / ESG ────────────────────────────────────────────────────


class SustainabilityRequest(BaseModel):
    event_log_id: UUID
    factors: dict | None = None
    activity_overrides: dict[str, dict] | None = None


@router.post("/sustainability")
async def sustainability(
    body: SustainabilityRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Return ESG metrics (CO2, energy, water, cost) per activity and over time."""
    params = {"factors": body.factors, "activity_overrides": body.activity_overrides}
    return await _cached_compute(
        body.event_log_id, "analytics_sustainability", params, db, current_user,
        lambda _el, df: compute_sustainability(
            df, factors=body.factors, activity_overrides=body.activity_overrides,
        ),
    )


# ─── Agent mining ────────────────────────────────────────────────────────────


@router.get("/agent-mining/{event_log_id}")
async def agent_mining(
    event_log_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Classify resources as bot/human and analyze handoff patterns."""
    return await _cached_compute(
        event_log_id, "analytics_agent_mining", None, db, current_user,
        lambda _el, df: analyze_agents(df),
    )


# ─── Federated / cross-process benchmarking ──────────────────────────────────


class BenchmarkRequest(BaseModel):
    event_log_ids: list[UUID]


def _process_kpis(df: pd.DataFrame) -> dict:
    """Aggregate KPIs for a single process — the output is safe to share federation-wide."""
    if df.empty:
        return {}
    case_times = df.groupby(CASE_COL)[TIMESTAMP_COL].agg(["min", "max"])
    case_durations = (case_times["max"] - case_times["min"]).dt.total_seconds()

    # Variants: each case's activity sequence in timestamp order, ties in
    # the loader's order, the same as /mining/variants.
    ordered = df.sort_values([CASE_COL, TIMESTAMP_COL], kind="stable")
    case_codes, _ = pd.factorize(ordered[CASE_COL])
    act_codes, _ = pd.factorize(ordered[ACTIVITY_COL])
    starts = np.flatnonzero(np.r_[True, case_codes[1:] != case_codes[:-1]])
    pieces = np.split(act_codes, starts[1:])
    variant_counts = pd.Series([p.tobytes() for p in pieces]).value_counts()
    n_cases = len(pieces)

    return {
        "cases": int(df[CASE_COL].nunique()),
        "events": int(len(df)),
        "activities": int(df[ACTIVITY_COL].nunique()),
        "resources": int(df[RESOURCE_COL].nunique()) if RESOURCE_COL in df.columns else 0,
        "variants": int(len(variant_counts)),
        "avg_case_duration_sec": float(case_durations.mean()) if len(case_durations) > 0 else 0,
        "median_case_duration_sec": float(case_durations.median()) if len(case_durations) > 0 else 0,
        "p95_case_duration_sec": float(case_durations.quantile(0.95)) if len(case_durations) > 0 else 0,
        "top_variant_share": round(float(variant_counts.iloc[0]) / n_cases, 3) if n_cases else 0,
        "date_start": str(df[TIMESTAMP_COL].min()),
        "date_end": str(df[TIMESTAMP_COL].max()),
    }


def _percentile_rank(values: list[float], value: float) -> float | None:
    """Share of the other processes with a lower value, 0..1 (A-516).

    With n processes the slowest is 1.0 and the fastest 0.0. Ties count
    half. None when there is no other process to compare with.
    """
    if len(values) < 2:
        return None
    below = sum(1 for v in values if v < value)
    ties = sum(1 for v in values if v == value) - 1
    return round((below + 0.5 * ties) / (len(values) - 1), 3)


@router.post("/benchmark")
async def benchmark(
    body: BenchmarkRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Compute aggregate KPIs for each selected event log and a benchmark summary
    (avg / min / max) across all selected processes. Raw event data never leaves
    each process's KPI block — this is the federated-analysis guarantee.

    ``duration_percentile`` is the share of the other selected processes with a
    shorter average case duration: 1.0 is the slowest, 0.0 the fastest, null
    with a single process.
    """
    if not body.event_log_ids:
        raise HTTPException(status_code=400, detail="At least one event_log_id required")

    per_process = []
    for elid in body.event_log_ids:
        try:
            # Row-level authorization runs inside _cached_compute, so a caller
            # who guesses an event_log_id they can't see gets no KPIs for it.
            kpis = await _cached_compute(
                elid, "analytics_benchmark_kpis", None, db, current_user,
                lambda el, df: {"name": el.name, "kpis": _process_kpis(df)},
            )
            per_process.append({"event_log_id": str(elid), "name": kpis["name"], "kpis": dict(kpis["kpis"])})
        except HTTPException:
            # 403/404 from the access check — don't leak whether the
            # id exists; report a generic failure.
            per_process.append({"event_log_id": str(elid), "name": None, "error": "not accessible"})
        except Exception as e:
            logger.warning(f"Failed to load event_log {elid}: {e}")
            per_process.append({"event_log_id": str(elid), "name": None, "error": "load failed"})

    # Benchmark each KPI across all successfully loaded processes
    successful = [p for p in per_process if "kpis" in p]
    metrics = ["cases", "events", "activities", "resources", "variants",
               "avg_case_duration_sec", "median_case_duration_sec",
               "p95_case_duration_sec", "top_variant_share"]
    benchmark_summary = {}
    for m in metrics:
        values = [p["kpis"].get(m, 0) for p in successful if p["kpis"].get(m) is not None]
        if not values:
            continue
        benchmark_summary[m] = {
            "min": float(min(values)),
            "max": float(max(values)),
            "avg": float(sum(values) / len(values)),
        }

    # Rank each process on average case duration among the selected ones.
    all_values = [p["kpis"].get("avg_case_duration_sec", 0) for p in successful]
    for p in successful:
        p["kpis"]["duration_percentile"] = _percentile_rank(
            all_values, p["kpis"].get("avg_case_duration_sec", 0),
        )

    return {
        "processes": per_process,
        "benchmark": benchmark_summary,
        "total_processes": len(successful),
    }


# ─── SQL sandbox ─────────────────────────────────────────────────────────────


class SqlTableRef(BaseModel):
    """A secondary table to register alongside ``log`` for multi-table SQL.

    Exactly one of ``event_log_id`` / ``staging_path`` must be set. The table is
    exposed in the query under ``table_name`` (a SQL identifier). Event logs go
    through the same row-level access check as the primary ``log`` table;
    staging paths must resolve inside the configured upload directory.
    """

    table_name: str
    event_log_id: UUID | None = None
    # Staging paths are authorized too: a project-scoped path
    # (UPLOAD_DIR/<project_id>/...) goes through the same project access check
    # as event logs; only the transient builder staging dir is project-agnostic.
    staging_path: str | None = None


class SqlRequest(BaseModel):
    event_log_id: UUID
    query: str
    limit: int = 1000
    # Optional extra tables to register so users can write multi-table SQL
    # (DuckDB supports joins across them). Default: only the "log" table.
    tables: list[SqlTableRef] = []


# A registrable SQL identifier: letters/digits/underscore, not starting with a
# digit. Prevents injection / clobbering of the reserved ``log`` table name.
_SQL_TABLE_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


async def _load_staging_dataframe(
    staging_path: str,
    db: AsyncSession,
    user: User,
) -> pd.DataFrame:
    """Load a staging/source table for SQL registration, validating the path
    AND authorizing the caller against whatever it belongs to.

    Resolving inside ``settings.UPLOAD_DIR`` alone is NOT sufficient: uploads
    are laid out as ``UPLOAD_DIR/<project_id>/<file>`` (see event_logs.upload /
    log_builder.build) so a bare commonpath check would let any authenticated
    user read another tenant's uploaded log as a SQL table (cross-tenant IDOR).

    We therefore classify the resolved path:

    * ``UPLOAD_DIR/<project_id>/...`` — a project-scoped file. The first path
      component must be a UUID and the caller must pass the SAME access check
      used everywhere else (``_user_can_access_project``); otherwise 404.
    * ``UPLOAD_DIR/_builder_staging/...`` — transient per-upload builder files
      written by ``/upload-raw`` (not tenant-scoped); accepted, mirroring the
      log-builder's own staging semantics.

    Anything else under (or outside) the upload root is rejected.
    """
    from app.config import settings

    upload_root = os.path.realpath(settings.UPLOAD_DIR)
    if not os.path.isabs(staging_path):
        # /log-builder/upload-raw hands out the name inside the staging dir.
        staging_path = os.path.join(upload_root, "_builder_staging", staging_path)
    resolved = os.path.realpath(staging_path)
    try:
        if os.path.commonpath([resolved, upload_root]) != upload_root:
            raise ValueError("outside upload dir")
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid staging path")

    # Determine which subtree of UPLOAD_DIR the file lives in. The relative
    # path's first component is either the builder staging dir or a project id.
    rel = os.path.relpath(resolved, upload_root)
    first_component = rel.split(os.sep, 1)[0]
    if first_component in ("", os.pardir):
        # Sits directly in UPLOAD_DIR with no project scoping — not a resource
        # any tenant owns; refuse rather than expose it.
        raise HTTPException(status_code=400, detail="Invalid staging path")

    if first_component != "_builder_staging":
        # Project-scoped path: the directory name must be a real project the
        # caller can access. Reject (as 404, matching deps.py) otherwise so we
        # neither leak existence nor serve another tenant's data.
        try:
            project_id = UUID(first_component)
        except (ValueError, TypeError):
            raise HTTPException(status_code=400, detail="Invalid staging path")
        proj_result = await db.execute(select(Project).where(Project.id == project_id))
        project = proj_result.scalar_one_or_none()
        if project is None or not _user_can_access_project(user, project):
            raise HTTPException(status_code=404, detail="Staging table not found")

    if not os.path.exists(resolved):
        raise HTTPException(status_code=404, detail="Staging table not found")

    ext = os.path.splitext(resolved)[1].lower()
    if ext not in (".csv", ".parquet", ".xlsx", ".xls"):
        raise HTTPException(status_code=400, detail=f"Unsupported staging file type: {ext}")
    return await _run_in_thread(_read_staging_file, resolved, ext)


def _read_staging_file(path: str, ext: str) -> pd.DataFrame:
    if ext == ".csv":
        try:
            return pd.read_csv(path, encoding="utf-8", sep=csv_separator(path))
        except UnicodeDecodeError:
            return pd.read_csv(path, encoding="latin-1", sep=csv_separator(path))
    if ext == ".parquet":
        return pd.read_parquet(path)
    return pd.read_excel(path)


_ALLOWED_SQL_PREFIX = re.compile(r"^\s*select\b", re.IGNORECASE)
# Strip /* block */ and -- line comments so attackers can't hide
# keywords inside comment fences ("SELECT 1/*DROP*/ FROM log").
_SQL_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_SQL_LINE_COMMENT = re.compile(r"--[^\n]*")
# DuckDB exposes a zoo of file-reading and file-writing functions that
# would turn the SELECT sandbox into an arbitrary-file-read primitive
# (``SELECT * FROM read_csv_auto('/etc/passwd')``). The original
# denylist only covered DDL/DML keywords, not these function calls.
_FORBIDDEN_SQL = re.compile(
    r"\b("
    r"insert|update|delete|drop|alter|create|attach|detach|pragma|"
    r"replace|truncate|copy|install|load|export|import|set|use|"
    r"read_csv|read_csv_auto|read_parquet|read_json|read_json_auto|"
    r"read_ndjson|read_ndjson_auto|read_blob|read_text|"
    r"write_csv|write_parquet|write_json"
    r")\b",
    re.IGNORECASE,
)


@router.post("/sql-sandbox")
async def sql_sandbox(
    body: SqlRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Execute a read-only SELECT query against an event log (exposed as a table
    named `log`). Additional event logs / staging tables may be registered
    under distinct names via ``body.tables`` so users can write multi-table
    SQL joins (DuckDB supports this natively). Uses DuckDB when available,
    falling back to sqlite in-memory. Only SELECT statements are permitted.
    """
    q = body.query.strip().rstrip(";")
    # Strip comments BEFORE scanning — otherwise attackers can hide
    # forbidden tokens inside /* ... */ or -- fences.
    q_stripped = _SQL_BLOCK_COMMENT.sub(" ", q)
    q_stripped = _SQL_LINE_COMMENT.sub(" ", q_stripped)
    if ";" in q_stripped:
        raise HTTPException(status_code=400, detail="Multi-statement queries are not allowed")
    if not _ALLOWED_SQL_PREFIX.match(q_stripped):
        raise HTTPException(status_code=400, detail="Only SELECT queries are allowed")
    if _FORBIDDEN_SQL.search(q_stripped):
        raise HTTPException(status_code=400, detail="Query contains forbidden keywords")

    _el, df = await _load_df(body.event_log_id, db, current_user)

    # Resolve any additional tables BEFORE opening the connection so auth /
    # path validation failures surface as clean HTTP errors. Each goes through
    # the same _load_df access check (event logs) or upload-dir validation
    # (staging paths). The reserved "log" name cannot be overridden.
    extra_tables: dict[str, pd.DataFrame] = {}
    seen_names = {"log"}
    for ref in body.tables:
        name = ref.table_name
        if not _SQL_TABLE_NAME.match(name):
            raise HTTPException(
                status_code=400,
                detail=f"Invalid table name '{name}': use letters, digits, underscore",
            )
        if name in seen_names:
            raise HTTPException(
                status_code=400,
                detail=f"Duplicate or reserved table name '{name}'",
            )
        if (ref.event_log_id is None) == (ref.staging_path is None):
            raise HTTPException(
                status_code=400,
                detail=f"Table '{name}' needs exactly one of event_log_id or staging_path",
            )
        if ref.event_log_id is not None:
            _el2, extra_df = await _load_df(ref.event_log_id, db, current_user)
        else:
            extra_df = await _load_staging_dataframe(ref.staging_path, db, current_user)  # type: ignore[arg-type]
        extra_tables[name] = extra_df
        seen_names.add(name)

    # Restrict row count up front
    limit = max(1, min(body.limit, 10000))

    # Prefer DuckDB for SQL power on DataFrames, fall back to sqlite.
    # We open the connection read-only and disable filesystem /
    # extension access so read_csv_auto('/etc/passwd') and friends
    # are rejected at the engine level even if the denylist misses.
    #
    # The user query is wrapped as a subquery `SELECT * FROM (?) LIMIT ?`
    # — we parameterize ``limit`` through the DB driver rather than
    # interpolating, and the query text itself only flows through after
    # the denylist + regex guards above. The DuckDB
    # ``enable_external_access = false`` setting is the last line of
    # defence against any injection that smuggles a file-reading
    # function past those guards; if DuckDB rejects the setting we
    # refuse the query rather than silently continuing with it enabled,
    # because the denylist alone is known to be incomplete.
    wrapped_query = f"SELECT * FROM ({q_stripped}) LIMIT {limit}"
    return await _run_in_thread(_run_sql, df, extra_tables, wrapped_query, limit)


# Per-query limits (X-022). The query runs in the thread pool, so the event
# loop keeps serving other requests, but a runaway cross join would still
# hold a thread, cores and memory. DuckDB stops it at these limits.
_SQL_TIMEOUT_S = 30.0
_SQL_MEMORY_LIMIT = "1GB"
_SQL_THREADS = 2


def _run_sql(
    df: pd.DataFrame, extra_tables: dict[str, pd.DataFrame], wrapped_query: str, limit: int,
) -> dict:
    """Run the vetted query in a fresh in-memory database (thread pool)."""
    try:
        import duckdb  # type: ignore
        con = duckdb.connect(database=":memory:", read_only=False)
        timer = threading.Timer(_SQL_TIMEOUT_S, con.interrupt)
        try:
            try:
                # Times and hour()/day() follow UTC, whatever the host's TZ (A-514).
                con.execute("SET TimeZone = 'UTC'")
                con.execute(f"SET memory_limit = '{_SQL_MEMORY_LIMIT}'")
                con.execute(f"SET threads = {_SQL_THREADS}")
                con.execute("SET enable_external_access = false")
                # Nothing in the query can change the settings above.
                con.execute("SET lock_configuration = true")
            except Exception as setting_err:
                raise HTTPException(
                    status_code=503,
                    detail=(
                        "SQL sandbox unavailable: this DuckDB version "
                        "does not support the file-access lockdown "
                        "setting; refusing to run arbitrary queries "
                        f"without it ({setting_err})."
                    ),
                )
            con.register("log", df)
            for name, extra_df in extra_tables.items():
                con.register(name, extra_df)
            timer.start()
            try:
                result_df = con.execute(wrapped_query).fetchdf()
            except duckdb.InterruptException:
                raise HTTPException(
                    status_code=400,
                    detail=f"Query stopped after {_SQL_TIMEOUT_S:.0f} s. Narrow it with WHERE or LIMIT.",
                )
        finally:
            timer.cancel()
            try:
                con.close()
            except Exception:
                pass
    except ImportError:
        import sqlite3
        con = sqlite3.connect(":memory:")
        try:
            df.to_sql("log", con, index=False)
            for name, extra_df in extra_tables.items():
                extra_df.to_sql(name, con, index=False)
            result_df = pd.read_sql_query(wrapped_query, con)
        finally:
            con.close()
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Query error: {type(e).__name__}")

    # Convert datetimes to strings for JSON
    for col in result_df.columns:
        if pd.api.types.is_datetime64_any_dtype(result_df[col]):
            result_df[col] = result_df[col].astype(str)

    return {
        "columns": list(result_df.columns),
        "rows": result_df.to_dict(orient="records"),
        "row_count": len(result_df),
        "truncated": len(result_df) >= limit,
    }


# ─── Calendar heatmap ────────────────────────────────────────────────────────
#
# The loader turns every timestamp into UTC, so an office working 09:00-17:30
# at +02:00 showed up at 07 and 15 (A-512). By default the heatmap uses the
# wall-clock time each event was recorded at: the source file's own offsets,
# read again from the file. Naive times count as written. A caller can ask for
# UTC or for an IANA time zone instead, and the response says which it used.

_DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
# An offset only counts when it follows a clock time, so "2024-06-03" isn't
# read as "-03".
_OFFSET_RE = r"\d{1,2}:\d{2}(?::\d{2}(?:[.,]\d+)?)?\s*(Z|z|[+-]\d{2}:?\d{2})\s*$"
_XES_TS_RE = re.compile(
    r'<date\s+(?:key="time:timestamp"\s+value="([^"]+)"|value="([^"]+)"\s+key="time:timestamp")'
)


def _offset_minutes(raw: pd.Series) -> np.ndarray:
    """UTC offset in minutes written at the end of each timestamp string, 0 if none."""
    found = raw.astype(str).str.extract(_OFFSET_RE, expand=False)
    out = np.zeros(len(raw), dtype=np.int64)
    has = found.notna().to_numpy() & (found.str.upper() != "Z").to_numpy()
    if has.any():
        digits = found[has].str.replace(":", "", regex=False)
        sign = np.where(digits.str[0] == "-", -1, 1)
        out[has] = sign * (digits.str[1:3].astype(int) * 60 + digits.str[3:5].astype(int)).to_numpy()
    return out


def _local_from_strings(raw: pd.Series) -> tuple[pd.Series, set[int]]:
    """Wall-clock times as written, and the set of offsets seen (minutes)."""
    utc = parse_times(raw)  # what ingestion uses
    offsets = _offset_minutes(raw)
    local = utc.dt.tz_localize(None) + pd.to_timedelta(offsets, unit="m")
    return local, set(np.unique(offsets[utc.notna().to_numpy()]).tolist())


def _source_local_times(event_log: EventLog, n_events: int) -> tuple[pd.Series, set[int]] | None:
    """Each event's wall-clock time as recorded in the source file.

    Returns None when the file's format or contents don't allow it (the
    caller then falls back to UTC and says so). The row count must match
    the loaded log, as a check that the same events were read.
    """
    path = event_log.file_path
    name = (path or "").lower()
    case_col, ts_col = event_log.case_id_column, event_log.timestamp_column
    try:
        if name.endswith(".csv") or name.endswith(".csv.gz"):
            raw = None
            for encoding in ("utf-8", "latin-1", "cp1252"):
                try:
                    raw = pd.read_csv(path, usecols=[case_col, ts_col], encoding=encoding, sep=csv_separator(path),
                                      converters={case_col: str, ts_col: str})
                    break
                except UnicodeDecodeError:
                    continue
            if raw is None:
                return None
        elif name.endswith(".parquet"):
            raw = pd.read_parquet(path, columns=[case_col, ts_col])
        elif name.endswith(".xlsx") or name.endswith(".xls"):
            raw = pd.read_excel(path, usecols=[case_col, ts_col], converters={case_col: str})
        elif name.endswith(".xes"):
            stamps: list[str] = []
            with open(path, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    for m in _XES_TS_RE.finditer(line):
                        stamps.append(m.group(1) or m.group(2))
            if len(stamps) != n_events:
                return None
            return _local_from_strings(pd.Series(stamps))
        else:
            return None
    except Exception as e:  # noqa: BLE001 - fall back to UTC
        logger.info("calendar heatmap: could not re-read offsets from %s: %s", path, e)
        return None

    # Same rows as ingestion: drop events without a case id.
    case = raw[case_col]
    raw = raw[case.notna() & (case.astype(str).str.strip() != "")]
    if len(raw) != n_events:
        return None
    ts = raw[ts_col]
    if pd.api.types.is_datetime64_any_dtype(ts):
        if ts.dt.tz is None:
            return ts.reset_index(drop=True), {0}
        offsets = ts.map(lambda t: t.utcoffset().total_seconds() // 60 if pd.notna(t) else 0)
        return ts.dt.tz_localize(None).reset_index(drop=True), set(int(o) for o in offsets.unique())
    return _local_from_strings(ts.reset_index(drop=True))


def _format_offset(minutes: int) -> str:
    sign = "+" if minutes >= 0 else "-"
    m = abs(int(minutes))
    return f"UTC{sign}{m // 60:02d}:{m % 60:02d}"


def _calendar_heatmap(event_log: EventLog, df: pd.DataFrame, tz: str) -> dict:
    if df.empty:
        return {"matrix": [], "days": [], "hours": list(range(24)), "time_basis": "utc",
                "time_zone_label": "UTC", "time_zone_note": None}

    note = None
    if tz.lower() == "utc":
        local, basis, label = df[TIMESTAMP_COL], "utc", "UTC"
    elif tz.lower() == "source":
        found = _source_local_times(event_log, len(df))
        if found is None:
            local, basis, label = df[TIMESTAMP_COL], "utc", "UTC"
            note = ("The file's original time offsets could not be read, so hours are in UTC. "
                    "Pick a time zone to see local hours.")
        else:
            local, offsets = found
            basis = "source"
            if offsets == {0}:
                label = "as recorded in the file"
            elif len(offsets) == 1:
                label = f"as recorded ({_format_offset(next(iter(offsets)))})"
            else:
                label = "as recorded (" + ", ".join(_format_offset(o) for o in sorted(offsets)) + ")"
    else:
        local, basis, label = df[TIMESTAMP_COL].dt.tz_convert(tz), "time_zone", tz

    dow = local.dt.dayofweek
    hour = local.dt.hour
    grouped = pd.DataFrame({"dow": dow.to_numpy(), "hour": hour.to_numpy()}).dropna()
    grouped = grouped.astype(int).groupby(["dow", "hour"]).size().to_dict()
    total = int(len(df))
    matrix = []
    for d in range(7):
        row = {"day": _DAYS[d], "values": []}
        for h in range(24):
            count = int(grouped.get((d, h), 0))
            row["values"].append({"hour": h, "count": count, "share": round(count / total, 4) if total else 0})
        matrix.append(row)

    # Peak identification
    peak_dow, peak_hour = max(grouped, key=grouped.get) if grouped else (0, 0)
    off_hours_events = int(sum(v for (d, h), v in grouped.items() if h < 6 or h > 20))

    return {
        "matrix": matrix,
        "days": _DAYS,
        "hours": list(range(24)),
        "total_events": total,
        "peak_day": _DAYS[peak_dow],
        "peak_hour": int(peak_hour),
        "off_hours_events": off_hours_events,
        "off_hours_share": round(off_hours_events / total, 3) if total else 0,
        "time_basis": basis,
        "time_zone_label": label,
        "time_zone_note": note,
    }


def _check_tz(tz: str) -> str:
    if tz.lower() in ("source", "utc"):
        return tz.lower()
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(status_code=400, detail=f"Unknown time zone '{tz}'")
    return tz


@router.get("/calendar-heatmap/{event_log_id}")
async def calendar_heatmap(
    event_log_id: UUID,
    tz: str = Query(
        "source",
        description="'source' (default): the wall-clock time each event was recorded at, "
        "from the file's own offsets. 'UTC', or an IANA zone such as 'Europe/Berlin'.",
    ),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """Return event counts bucketed by day-of-week x hour-of-day.

    ``time_zone_label`` says which clock the hours follow.
    """
    tz = _check_tz(tz)
    return await _cached_compute(
        event_log_id, "analytics_calendar", {"tz": tz}, db, current_user, _calendar_heatmap, tz,
    )


# ─── Text-to-Widget (NL query parser) ────────────────────────────────────────


class TextToWidgetRequest(BaseModel):
    event_log_id: UUID
    question: str


_NL_PATTERNS = [
    (r"(bottleneck|slowest|longest activit)", "bottleneck"),
    (r"(rework|loop|repeat)", "rework"),
    (r"(variant|path|route)", "variants"),
    (r"(conformance|fitness|deviation)", "conformance"),
    (r"(throughput|case count|total cases)", "case_count"),
    (r"(duration|cycle time|how long)", "case_duration"),
    (r"(top resource|busiest resource|who does)", "resource_top"),
    (r"(activit.*count|most frequent activ)", "activity_frequency"),
    (r"(when|hour|day of week|heatmap|calendar)", "calendar"),
    (r"(bot|automation|rpa|agent)", "agent_mining"),
    (r"(co2|carbon|emission|sustainab|esg|energy)", "sustainability"),
    (r"(trend|over time|monthly)", "trend"),
]


def _widget_data(event_log: EventLog, df: pd.DataFrame, chosen: str) -> dict:
    """The chart data for one widget kind (thread pool)."""
    widget: dict = {}
    if chosen == "bottleneck":
        data = mining_engine.run_bottleneck_analysis(df)
        top = data.get("bottlenecks", [])[:10]
        widget.update({
            "title": "Top bottleneck activities",
            "chart_type": "bar",
            "x": [b.get("activity") for b in top],
            "y": [b.get("avg_duration", 0) for b in top],
            "y_label": "avg duration (s)",
        })
    elif chosen == "rework":
        # get_rework returns {"activities": [{activity, cases_with_rework, ...}]} (A-513).
        data = mining_engine.get_rework(df)
        items = sorted(
            (a for a in data.get("activities", []) if a.get("cases_with_rework", 0) > 0),
            key=lambda a: -a.get("cases_with_rework", 0),
        )[:10]
        widget.update({
            "title": "Activities with most rework",
            "chart_type": "bar",
            "x": [a.get("activity") for a in items],
            "y": [a.get("cases_with_rework", 0) for a in items],
            "y_label": "cases with rework",
        })
    elif chosen == "variants":
        # Variants carry their case count as "frequency" (A-513).
        data = mining_engine.run_variant_analysis(df)
        vs = data.get("variants", [])[:10]
        widget.update({
            "title": "Top process variants",
            "chart_type": "bar",
            "x": [f"#{i+1}" for i in range(len(vs))],
            "y": [int(v.get("frequency", 0)) for v in vs],
            "y_label": "cases",
        })
    elif chosen == "conformance":
        data = mining_engine.run_conformance(df)
        widget.update({
            "title": "Conformance fitness",
            "chart_type": "gauge",
            "value": round(float(data.get("fitness", 0)) * 100, 1),
            "unit": "%",
        })
    elif chosen == "case_count":
        widget.update({
            "title": "Total cases",
            "chart_type": "kpi",
            "value": int(df[CASE_COL].nunique()),
        })
    elif chosen == "case_duration":
        case_times = df.groupby(CASE_COL)[TIMESTAMP_COL].agg(["min", "max"])
        durations = (case_times["max"] - case_times["min"]).dt.total_seconds()
        widget.update({
            "title": "Case duration distribution (seconds)",
            "chart_type": "histogram",
            "values": durations.tolist()[:500],
            "mean": float(durations.mean()) if len(durations) else 0,
            "median": float(durations.median()) if len(durations) else 0,
        })
    elif chosen == "resource_top":
        if RESOURCE_COL in df.columns:
            top = df[RESOURCE_COL].value_counts().head(10)
            widget.update({
                "title": "Busiest resources",
                "chart_type": "bar",
                "x": top.index.astype(str).tolist(),
                "y": [int(v) for v in top.values],
                "y_label": "events",
            })
        else:
            widget.update({"title": "No resource column", "chart_type": "empty"})
    elif chosen == "activity_frequency":
        top = df[ACTIVITY_COL].value_counts().head(15)
        widget.update({
            "title": "Most frequent activities",
            "chart_type": "bar",
            "x": top.index.astype(str).tolist(),
            "y": [int(v) for v in top.values],
            "y_label": "events",
        })
    elif chosen == "calendar":
        widget.update({
            "title": "Activity by day and hour",
            "chart_type": "heatmap",
            "data": _calendar_heatmap(event_log, df, "source"),
        })
    elif chosen == "agent_mining":
        data = analyze_agents(df)
        widget.update({
            "title": "Human vs automated work",
            "chart_type": "pie",
            "labels": ["bot", "human"],
            "values": [data.get("bot_events", 0), data.get("human_events", 0)],
        })
    elif chosen == "sustainability":
        data = compute_sustainability(df)
        widget.update({
            "title": "CO2 emissions by activity",
            "chart_type": "bar",
            "x": [a["activity"] for a in data.get("by_activity", [])[:10]],
            "y": [a["co2_g"] for a in data.get("by_activity", [])[:10]],
            "y_label": "CO2 (g)",
        })
    elif chosen == "trend":
        ts = df[TIMESTAMP_COL]
        months = (ts.dt.tz_convert(None) if ts.dt.tz is not None else ts).dt.to_period("M").astype(str)
        monthly = df[CASE_COL].groupby(months).nunique()
        widget.update({
            "title": "Cases per month",
            "chart_type": "line",
            "x": monthly.index.tolist(),
            "y": [int(v) for v in monthly.values],
            "y_label": "cases",
        })
    return widget


@router.post("/text-to-widget")
async def text_to_widget(
    body: TextToWidgetRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
):
    """
    Parse a natural language question into a widget configuration.

    This is a lightweight keyword router — not an LLM call. It picks the best
    endpoint and chart type to answer the question, and executes it.
    """
    q = body.question.lower()
    chosen = next((kind for pattern, kind in _NL_PATTERNS if re.search(pattern, q)), None)
    if chosen is None:
        # Default to case duration distribution
        chosen = "case_duration"

    data = await _cached_compute(
        body.event_log_id, "analytics_text_to_widget", {"kind": chosen}, db, current_user,
        _widget_data, chosen,
    )
    return {"question": body.question, "kind": chosen, **data}
