"""Reading what people actually upload: CSV files with any common separator,
and dates in whatever form the source system wrote them.

Every place that reads an uploaded table goes through these helpers, so the
mapping preview, the analyses and the data-quality report see the same rows.
"""

from __future__ import annotations

import csv
import gzip
import io
import re

import pandas as pd

_SEPARATORS = (",", ";", "\t", "|")
_SNIFF_BYTES = 256 * 1024
_SNIFF_ROWS = 50

# 07-01-2013, 7/1/2013 08:17, 07.01.13: a day and a month, in either order.
_DAY_MONTH = re.compile(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})(?!\d)")
# The range of epoch values, by unit, that fall between 1990 and 2100.
_EPOCH_UNITS = (("s", 6.3e8, 4.2e9), ("ms", 6.3e11, 4.2e12), ("us", 6.3e14, 4.2e15), ("ns", 6.3e17, 4.2e18))


def csv_separator(path: str) -> str:
    """The separator of a CSV file: the one of ``, ; tab |`` that splits its
    first rows into the most columns, the same number in every row. A comma
    when none does."""
    opener = gzip.open if str(path).lower().endswith(".gz") else open
    with opener(path, "rb") as f:
        head = f.read(_SNIFF_BYTES)
    text = head.decode("utf-8-sig", errors="replace")
    whole = len(head) < _SNIFF_BYTES
    best, best_key = ",", (False, 1)
    for sep in _SEPARATORS:
        try:
            rows = []
            for row in csv.reader(io.StringIO(text), delimiter=sep):
                if row:
                    rows.append(len(row))
                if len(rows) > _SNIFF_ROWS:
                    break
        except csv.Error:
            continue
        if not whole and len(rows) <= _SNIFF_ROWS:
            rows = rows[:-1]  # the last row may be cut off
        if not rows or rows[0] < 2:
            continue
        # Same width everywhere beats more columns: a comma inside free text
        # splits some rows of a semicolon file and not others.
        key = (all(n == rows[0] for n in rows), rows[0])
        if key > best_key:
            best, best_key = sep, key
    return best


def _day_first(text: pd.Series) -> bool:
    """True when some value can only be read with the day before the month."""
    parts = text.str.extract(_DAY_MONTH)
    first = pd.to_numeric(parts[0], errors="coerce")
    second = pd.to_numeric(parts[1], errors="coerce")
    return bool((first > 12).any() and not (second > 12).any())


def _from_numbers(values: pd.Series) -> pd.Series:
    middle = values.abs().median()
    # 20230102 and 20230102162800, the way SAP writes them. As epoch values
    # they would be in 1970 or in no unit at all.
    for form, low, high in (("%Y%m%d", 19000101, 21001231), ("%Y%m%d%H%M%S", 19000101000000, 21001231235959)):
        if low <= middle <= high:
            text = pd.Series(pd.NA, index=values.index, dtype="string")
            whole = values.notna() & (values % 1 == 0) & values.between(low, high)
            text[whole] = values[whole].astype("int64").astype("string")
            return pd.to_datetime(text, format=form, utc=True, errors="coerce")
    for unit, low, high in _EPOCH_UNITS:
        if low <= middle <= high:
            return pd.to_datetime(values, unit=unit, utc=True, errors="coerce")
    return pd.to_datetime(values, utc=True, errors="coerce")


def plain_ids(col: pd.Series) -> pd.Series:
    """Ids as they were in the table. A column of whole numbers with gaps,
    from the table itself or from a join, is read as decimals, and order 17
    would become "17.0", a different object from 17."""
    if pd.api.types.is_float_dtype(col):
        filled = col.dropna()
        if len(filled) and (filled % 1 == 0).all() and filled.abs().max() < 2**53:
            return col.astype("Int64")
    return col


def parse_clock(values: pd.Series) -> pd.Series:
    """A time of day as the time since midnight, NaT where it can't be read:
    ``16:28``, ``16:28:00``, ``162800`` (SAP; ``70500`` once a CSV reader has
    made it a number) or seconds since midnight."""
    text = values.astype("string").str.strip().str.replace(r"^(\d+)\.0+$", r"\1", regex=True)
    digits = text.str.fullmatch(r"\d{1,6}").fillna(False).astype(bool)
    out = pd.to_timedelta(
        text.where(~digits).str.replace(r"^(\d{1,2}:\d{2})$", r"\1:00", regex=True), errors="coerce"
    )
    if digits.any():
        n = text[digits].astype("int64")
        h, m, s = n // 10000, n // 100 % 100, n % 100
        # Seconds since midnight soon show a minute or second over 59, and
        # a name like posting_seconds says it for a short table.
        as_clock = (h < 24) & (m < 60) & (s < 60)
        of_day = n < 86400
        if of_day.all() and (re.search("sec", str(values.name), re.I) or not as_clock.all()):
            out[digits] = pd.to_timedelta(n, unit="s")
        else:
            out[digits] = pd.to_timedelta((h * 3600 + m * 60 + s).where(as_clock), unit="s")
    return out.where((out >= pd.Timedelta(0)) & (out < pd.Timedelta(days=1)))


def parse_times(values: pd.Series) -> pd.Series:
    """Dates and times as UTC, with NaT where a value can't be read.

    Times without a zone count as UTC. Handles text in any mix of formats,
    day-first dates (when at least one value proves the order) and epoch
    numbers in seconds, milliseconds, microseconds or nanoseconds.
    """
    if pd.api.types.is_datetime64_any_dtype(values):
        tz = values.dt.tz
        return values.dt.tz_localize("UTC") if tz is None else values.dt.tz_convert("UTC")
    if pd.api.types.is_numeric_dtype(values) and not pd.api.types.is_bool_dtype(values):
        return _from_numbers(values)
    try:
        return pd.to_datetime(values, utc=True)  # one format throughout
    except (ValueError, TypeError, OverflowError):
        pass
    codes, unique = pd.factorize(values)
    text = pd.Series(unique, dtype=object).astype(str).str.strip()
    numbers = pd.to_numeric(text, errors="coerce")
    if len(numbers) and numbers.notna().mean() > 0.5:
        parsed = _from_numbers(numbers)
    else:
        parsed = pd.to_datetime(text, utc=True, errors="coerce", format="mixed", dayfirst=_day_first(text))
    out = parsed.reindex(codes) if len(parsed) else pd.Series(pd.NaT, index=range(len(codes)), dtype="datetime64[ns, UTC]")
    out.index = values.index
    return out
