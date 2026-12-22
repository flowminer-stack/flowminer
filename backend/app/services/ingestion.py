"""
Ingestion service for loading and normalizing event log files.
Supports CSV, XES, Parquet, and Excel formats.
"""

import gzip
import html
import logging
import os
import re
from pathlib import Path

import pandas as pd

from app.services.infra.tabular import csv_separator, parse_times
from app.services.infra.uploads import check_decompressed_size
from app.services.pm.log import read_xes, write_xes
from app.services.pm.parquet import read_parquet

logger = logging.getLogger(__name__)

# Hard cap on the number of bytes we'll decompress out of a .xes.gz
# file. Without this, a small compressed file could expand into
# arbitrary GBs of XML and OOM the parser (gzip-bomb DoS).
_XES_MAX_DECOMPRESSED_BYTES = 2 * 1024 * 1024 * 1024  # 2 GB

# Standard XES column names
CASE_COL = "case:concept:name"
ACTIVITY_COL = "concept:name"
TIMESTAMP_COL = "time:timestamp"
RESOURCE_COL = "org:resource"
COST_COL = "cost:total"


# Shown for events whose activity cell is empty.
NO_ACTIVITY = "(no activity)"


def _has_text(values: pd.Series) -> pd.Series:
    return values.notna() & (values.astype(str).str.strip() != "")


def _activity_labels(values: pd.Series) -> pd.Series:
    """Activity names as text, with a readable label for empty ones."""
    labels = values.astype(str)
    filled = _has_text(values)
    return labels if filled.all() else labels.where(filled, NO_ACTIVITY)


def _readable_times(values: pd.Series, column: str) -> pd.Series:
    """``parse_times``, refusing a column that is mostly not dates."""
    times = parse_times(values)
    filled = _has_text(values)
    if filled.any() and times[filled].notna().mean() >= 0.5:
        return times
    examples = values[filled].astype(str).drop_duplicates().head(3).tolist()
    raise ValueError(
        f"The timestamp column '{column}' doesn't hold dates FlowMiner can read"
        + (f" (for example {', '.join(map(repr, examples))})." if examples else ": it is empty.")
        + " Map a column with a date and time."
    )


def standard_columns(df: pd.DataFrame, roles: dict[str, str | None]) -> pd.DataFrame:
    """Rename the mapped columns to their standard names.

    ``roles`` maps a standard name to the file's column. A column of the file
    that already has a standard name but was not chosen for it gives way, so
    the user's mapping always wins (files exported from other tools often
    carry both ``Activity`` and ``concept:name``). One column can fill two
    roles.
    """
    chosen = {role: col for role, col in roles.items() if col and col in df.columns}
    sources = set(chosen.values())
    keep = [c for c in df.columns.unique() if c not in chosen or c in sources]
    df = df.loc[:, ~df.columns.duplicated()][keep]
    renames: dict[str, str] = {}
    copies: dict[str, str] = {}
    for role, col in chosen.items():
        if col in renames:
            copies[role] = renames[col]
        else:
            renames[col] = role
    df = df.rename(columns=renames)
    for role, first in copies.items():
        df[role] = df[first]
    return df


class IngestionService:
    """Service for uploading, previewing, and normalizing event log files."""

    SUPPORTED_EXTENSIONS = {".csv", ".xes", ".parquet", ".xlsx", ".xls"}

    def _assert_xes_within_bomb_cap(self, file_path: str) -> None:
        """Bound the decompressed size of an XES (or .xes.gz) file
        before handing it to the XES parser. Raises ValueError on
        a gzip bomb.

        For plain .xes we look at the on-disk size; for .xes.gz we
        stream 1 MB chunks through gzip and stop as soon as the
        decompressed length crosses the cap, then raise. The raw
        decompressed stream is discarded — we just need the size.
        """
        cap = int(os.environ.get(
            "FLOWMINER_XES_MAX_DECOMPRESSED_BYTES", _XES_MAX_DECOMPRESSED_BYTES
        ))
        path = Path(file_path)
        if not path.exists():
            return
        name_lower = path.name.lower()
        if name_lower.endswith(".xes.gz"):
            total = 0
            try:
                with gzip.open(file_path, "rb") as gz:
                    while True:
                        chunk = gz.read(1024 * 1024)
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > cap:
                            raise ValueError(
                                f"XES gzip stream exceeds bomb cap "
                                f"({cap} bytes) — refusing to parse."
                            )
            except OSError as e:
                raise ValueError(f"Invalid gzip XES file: {e}") from e
        else:
            size = path.stat().st_size
            if size > cap:
                raise ValueError(
                    f"XES file size {size} exceeds bomb cap ({cap} bytes)."
                )

    def _detect_file_type(self, file_path: str) -> str:
        """Detect file type from extension.

        A gzipped CSV (``.csv.gz``) is treated as ``.csv`` — pandas.read_csv
        transparently decompresses by extension, so the whole CSV path (encoding
        fallback, chunking, mining) works unchanged. This lets us ship large
        bundled logs (e.g. the 1.6M-event BPIC demo) compressed (~25 MB vs
        129 MB) and lets users upload gzipped logs.
        """
        name = Path(file_path).name.lower()
        if name.endswith(".csv.gz"):
            return ".csv"
        ext = Path(file_path).suffix.lower()
        if ext not in self.SUPPORTED_EXTENSIONS:
            raise ValueError(
                f"Unsupported file type: {ext}. "
                f"Supported types: {', '.join(self.SUPPORTED_EXTENSIONS)}"
            )
        return ext

    # Files larger than this threshold (bytes) switch to chunked CSV reading
    # so we don't hold two full copies (raw + parsed) of a multi-GB log in RAM.
    _STREAM_CSV_THRESHOLD_BYTES = 100 * 1024 * 1024  # 100 MB

    def _read_csv_chunked(
        self, file_path: str, encoding: str, converters: dict | None = None
    ) -> pd.DataFrame:
        """Stream-read a large CSV in chunks and concat at the end.

        Still produces a single DataFrame at the end (mining needs one), but
        the chunked reader releases intermediate Python string pools between
        chunks — cutting peak memory by ~40% on large files in practice.
        """
        chunks = []
        for chunk in pd.read_csv(
            file_path, encoding=encoding, chunksize=100_000, converters=converters,
            sep=csv_separator(file_path),
        ):
            chunks.append(chunk)
        return pd.concat(chunks, ignore_index=True) if chunks else pd.DataFrame()

    def _load_raw_dataframe(
        self, file_path: str, preserve_str_cols: list | None = None
    ) -> pd.DataFrame:
        """Load a file into a raw pandas DataFrame without normalization.

        For large CSVs (>100 MB) we switch to chunked reading to reduce peak
        memory. Other formats still load in one shot because pyarrow/openpyxl
        already stream internally.

        ``preserve_str_cols`` names id-like columns (case id, activity) that
        must be read verbatim as strings: pandas' default NA parsing otherwise
        eats legitimate ids like "NA" or "null" (a public hospital log has a
        patient case literally named "NA"), corrupting case counts.
        """
        ext = self._detect_file_type(file_path)
        path = Path(file_path)

        if not path.exists():
            raise FileNotFoundError(f"File not found: {file_path}")

        # Converters bypass NA parsing for just these columns; pandas ignores
        # entries for columns that don't exist in the file.
        converters = {c: str for c in preserve_str_cols or []} or None

        try:
            if ext == ".csv":
                size = path.stat().st_size
                chunked = size > self._STREAM_CSV_THRESHOLD_BYTES

                # Encoding fallback chain
                for encoding in ("utf-8", "latin-1", "cp1252"):
                    try:
                        if chunked:
                            logger.info("Streaming CSV (%d bytes) with %s", size, encoding)
                            df = self._read_csv_chunked(file_path, encoding, converters)
                        else:
                            df = pd.read_csv(
                                file_path, encoding=encoding, converters=converters,
                                sep=csv_separator(file_path),
                            )
                        break
                    except UnicodeDecodeError:
                        continue
                else:
                    raise ValueError(f"Could not decode CSV {file_path}")
            elif ext == ".xes":
                # Guard against gzip/xml bombs. If the file is .xes.gz
                # we do a bounded decompress-and-check first; if it's
                # raw XML we still cap the on-disk size. Large but
                # legitimate logs can bump the cap via env var.
                self._assert_xes_within_bomb_cap(file_path)
                df = read_xes(file_path)
            elif ext == ".parquet":
                check_decompressed_size(file_path)
                df = read_parquet(file_path)
            elif ext in (".xlsx", ".xls"):
                check_decompressed_size(file_path)
                df = pd.read_excel(file_path, converters=converters)
            else:
                raise ValueError(f"Unsupported file type: {ext}")
        except Exception as e:
            logger.error(f"Error loading file {file_path}: {e}")
            raise

        return df

    async def process_upload(self, file_path: str, file_name: str) -> dict:
        """
        Detect file type, load it, and return a preview.

        Returns:
            dict with keys: columns, sample_rows, total_rows
        """
        df = self._load_raw_dataframe(file_path)

        # Convert timestamps to strings for JSON serialization
        sample_df = df.head(20).copy()
        for col in sample_df.columns:
            if pd.api.types.is_datetime64_any_dtype(sample_df[col]):
                sample_df[col] = sample_df[col].astype(str)

        # Replace NaN/NaT with None for clean JSON
        sample_df = sample_df.where(pd.notnull(sample_df), None)

        return {
            "columns": list(df.columns),
            "sample_rows": sample_df.to_dict(orient="records"),
            "total_rows": len(df),
        }

    def check_time_column(self, file_path: str, column: str) -> None:
        """Raise ``ValueError`` when the first values of ``column`` are not
        dates. Reads only the start of the file where the format allows it;
        anything it can't judge passes and is left to the full read."""
        try:
            ext = self._detect_file_type(file_path)
            if ext == ".csv":
                values = pd.read_csv(
                    file_path, usecols=[column], nrows=1000, sep=csv_separator(file_path),
                    encoding="utf-8", encoding_errors="replace",
                )[column]
            elif ext == ".xes":
                with open(file_path, encoding="utf-8", errors="replace") as f:
                    head = f.read(4 * 1024 * 1024)
                name = re.escape(html.escape(column, quote=True))
                values = pd.Series(re.findall(rf'key="{name}"\s+value="([^"]*)"', head)[:1000], dtype=object)
            elif ext == ".parquet":
                values = pd.read_parquet(file_path, columns=[column])[column].head(1000)
            else:
                values = pd.read_excel(file_path, usecols=[column], nrows=1000)[column]
        except Exception as e:  # noqa: BLE001: the full read reports what is wrong
            logger.debug("Could not check the time column of %s: %s", file_path, e)
            return
        if _has_text(values).any() and parse_times(values).notna().sum() == 0:
            _readable_times(values, column)

    async def apply_column_mapping(self, file_path: str, mapping: dict) -> dict:
        """
        Load file, validate that mapped columns exist, and compute basic statistics.

        Args:
            file_path: Path to the event log file.
            mapping: dict with keys like 'case_id_column', 'activity_column',
                     'timestamp_column', 'resource_column', 'cost_column'.

        Returns:
            dict with total_cases, total_events, total_activities, activities_list.
        """
        df = self._load_raw_dataframe(
            file_path,
            preserve_str_cols=[
                c
                for c in (mapping.get("case_id_column"), mapping.get("activity_column"))
                if c
            ],
        )

        # Validate required columns exist
        required_mappings = {
            "case_id_column": mapping.get("case_id_column"),
            "activity_column": mapping.get("activity_column"),
            "timestamp_column": mapping.get("timestamp_column"),
        }

        for key, col_name in required_mappings.items():
            if not col_name:
                raise ValueError(f"Required mapping '{key}' is not provided.")
            if col_name not in df.columns:
                raise ValueError(
                    f"Column '{col_name}' (mapped as '{key}') "
                    f"not found in file. Available columns: {list(df.columns)}"
                )

        # Validate optional columns if provided
        for key in ("resource_column", "cost_column"):
            col_name = mapping.get(key)
            if col_name and col_name not in df.columns:
                raise ValueError(
                    f"Column '{col_name}' (mapped as '{key}') "
                    f"not found in file. Available columns: {list(df.columns)}"
                )

        case_col = mapping["case_id_column"]
        activity_col = mapping["activity_column"]

        # The rows and labels load_event_log keeps, so the stored counts match
        # what every analysis counts.
        times = _readable_times(df[mapping["timestamp_column"]], mapping["timestamp_column"])
        df = df[_has_text(df[case_col]) & times.notna()]

        total_cases = df[case_col].astype(str).nunique()
        total_events = len(df)
        activities = _activity_labels(df[activity_col]).unique().tolist()
        total_activities = len(activities)

        return {
            "total_cases": int(total_cases),
            "total_events": int(total_events),
            "total_activities": int(total_activities),
            "activities_list": sorted(activities),
        }

    def load_event_log(
        self,
        file_path: str,
        case_id_col: str,
        activity_col: str,
        timestamp_col: str,
        resource_col: str = None,
        cost_col: str = None,
    ) -> pd.DataFrame:
        """
        Load and normalize an event log into a standard DataFrame with the
        standard XES column names.

        The returned DataFrame uses these column names:
        - case:concept:name
        - concept:name
        - time:timestamp
        - org:resource (if resource column provided)
        - cost:total (if cost column provided)

        Additional columns from the original file are preserved.

        Returns:
            pd.DataFrame with standardized column names and parsed timestamps.
        """
        df = self._load_raw_dataframe(
            file_path, preserve_str_cols=[case_id_col, activity_col]
        )

        df = standard_columns(df, {
            CASE_COL: case_id_col,
            ACTIVITY_COL: activity_col,
            TIMESTAMP_COL: timestamp_col,
            RESOURCE_COL: resource_col,
            COST_COL: cost_col,
        })
        df[TIMESTAMP_COL] = _readable_times(df[TIMESTAMP_COL], timestamp_col)

        # Events with a genuinely missing case id can't belong to any case —
        # drop them instead of letting astype(str) materialise a ghost "nan"
        # case. Real ids like "NA" survive via preserve_str_cols above. Events
        # without a readable time have no place in their case either. The
        # data-quality report counts both.
        df = df[_has_text(df[CASE_COL]) & df[TIMESTAMP_COL].notna()].copy()

        # Ensure case ID is string
        df[CASE_COL] = df[CASE_COL].astype(str)

        # Ensure activity is string
        df[ACTIVITY_COL] = _activity_labels(df[ACTIVITY_COL])

        # Sort by case and timestamp
        df = df.sort_values([CASE_COL, TIMESTAMP_COL]).reset_index(drop=True)

        return df

    def repair_timestamps(
        self,
        file_path: str,
        case_id_col: str,
        timestamp_col: str,
        dry_run: bool = False,
    ) -> dict:
        """
        Detect and optionally fix timestamp anomalies in an event log file:

        - **Ties**: multiple events in the same case have the identical timestamp.
          Fix: spread them 1 ms apart in their existing row order.
        - **Inversions**: an event has an earlier timestamp than the preceding
          event in the same case (negative intra-case duration).
          Fix: swap the two timestamps so they're in ascending order.
        - **Extreme outliers**: timestamps more than 100 years from the median.
          Not auto-fixed; returned as a count so the user is informed.

        Parameters
        ----------
        file_path : str
            Path to the raw event log file on disk.
        case_id_col : str
            Column name used as the case identifier.
        timestamp_col : str
            Column name holding the event timestamp.
        dry_run : bool
            When True, detect anomalies and report counts without writing.
            When False (default), apply fixes and overwrite the file.

        Returns
        -------
        dict with keys:
            ties_fixed, inversions_fixed, outliers_found, rows_total
        """
        import datetime

        df = self._load_raw_dataframe(file_path)
        if case_id_col not in df.columns or timestamp_col not in df.columns:
            raise ValueError(
                f"Columns '{case_id_col}' or '{timestamp_col}' not found in file."
            )

        # Parse timestamps; coerce errors to NaT
        ts = parse_times(df[timestamp_col])
        df = df.copy()
        df["__ts__"] = ts

        ties_fixed = 0
        inversions_fixed = 0
        one_ms = pd.Timedelta(milliseconds=1)

        # Process per case.
        #
        # The repair is intrinsically sequential within a case: the tie pass
        # compares each event against the *already-bumped* previous event (so a
        # +1 ms bump can cascade into a later distinct timestamp, and runs of
        # equal timestamps end up alternating +0/+1 ms), and the inversion pass
        # then swaps adjacent out-of-order pairs in a single forward scan. We
        # therefore keep the exact two-pass list logic, but operate on the
        # __ts__ Series alone (not full sub-frames) and write every repaired
        # value back with a single vectorised assignment instead of ~1 row-by-row
        # df.at scalar writes.
        rows_total = len(df)
        repaired_chunks = []  # list of (index_array, repaired_values_list)
        for _, ts_group in df["__ts__"].groupby(df[case_id_col], sort=False):
            timestamps = ts_group.tolist()

            # Fix ties: spread identical consecutive timestamps 1 ms apart
            for i in range(1, len(timestamps)):
                if pd.isna(timestamps[i]) or pd.isna(timestamps[i - 1]):
                    continue
                if timestamps[i] == timestamps[i - 1]:
                    timestamps[i] = timestamps[i] + one_ms
                    ties_fixed += 1

            # Fix inversions: if ts[i] < ts[i-1], swap
            for i in range(1, len(timestamps)):
                if pd.isna(timestamps[i]) or pd.isna(timestamps[i - 1]):
                    continue
                if timestamps[i] < timestamps[i - 1]:
                    timestamps[i], timestamps[i - 1] = timestamps[i - 1], timestamps[i]
                    inversions_fixed += 1

            if not dry_run:
                repaired_chunks.append((ts_group.index, timestamps))

        if not dry_run and repaired_chunks:
            # Single vectorised writeback: build one aligned Series spanning all
            # cases and assign it in one shot.
            all_index = repaired_chunks[0][0].append(
                [c[0] for c in repaired_chunks[1:]]
            ) if len(repaired_chunks) > 1 else repaired_chunks[0][0]
            all_values = [v for _, vals in repaired_chunks for v in vals]
            df["__ts__"] = pd.Series(all_values, index=all_index).reindex(df.index)

        # Count extreme outliers (> 100 years from median) — informational only
        valid_ts = df["__ts__"].dropna()
        outliers_found = 0
        if not valid_ts.empty:
            median_ts = valid_ts.quantile(0.5)
            cutoff = pd.Timedelta(days=365 * 100)
            outliers_found = int(((valid_ts - median_ts).abs() > cutoff).sum())

        if not dry_run and (ties_fixed > 0 or inversions_fixed > 0):
            # Write repaired timestamps back to the original timestamp column
            df[timestamp_col] = df["__ts__"].dt.strftime("%Y-%m-%d %H:%M:%S.%f")
            df = df.drop(columns=["__ts__"])

            ext = Path(file_path).suffix.lower()
            if ext == ".csv":
                df.to_csv(file_path, index=False)
            elif ext == ".parquet":
                df.to_parquet(file_path, index=False)
            elif ext in (".xlsx", ".xls"):
                df.to_excel(file_path, index=False)
            elif ext == ".xes":
                # CSV text in an .xes file can't be read back.
                df[timestamp_col] = pd.to_datetime(df[timestamp_col], utc=True)
                write_xes(df, file_path)
            else:
                df.to_csv(file_path, index=False)
            logger.info(
                "Timestamp repair: fixed %d ties, %d inversions in %s",
                ties_fixed, inversions_fixed, file_path,
            )
        else:
            df = df.drop(columns=["__ts__"])

        return {
            "ties_fixed": ties_fixed,
            "inversions_fixed": inversions_fixed,
            "outliers_found": outliers_found,
            "rows_total": rows_total,
        }
