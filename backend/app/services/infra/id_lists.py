"""Ids kept as a list inside one cell.

Systems without a link table write the ids a row belongs to into one column:
``["SO-0004","RFQ-0004"]``, ``{"refs": ["SO-0004"]}`` or ``SO-0004;RFQ-0004``.
Such a column is unpacked into one column per kind of id, which then works
like any other: as the case id, as an object type, as a join key.
"""

import json
import re

import pandas as pd

# Between the ids of one cell. No id holds this character, so ordinary text
# is never split by accident.
LIST_SEP = "\x1f"
# The name of an unpacked column is "<column>: <kind>".
ANY_KIND = "ids"

_MAX_KINDS = 40
_SAMPLE = 200
# An id: no spaces, and both a letter and a digit, so "1,234" and "a, b" stay.
_ID = re.compile(r"(?=.*[A-Za-z])(?=.*\d)[^\s,;|]{2,100}")
_BEFORE_NUMBER = re.compile(r"^(.*?)[-_:/.#]?\d")


def _scalars(value) -> list[str] | None:
    """The ids of a JSON list, None when it holds anything else."""
    if not isinstance(value, list):
        return None
    if any(isinstance(v, (dict, list, bool)) for v in value):
        return None
    return [str(v).strip() for v in value if v is not None and str(v).strip()]


def _read_json(cell: str) -> dict[str, list[str]]:
    """The lists in a cell by their key, "" for a cell that is a list."""
    try:
        value = json.loads(cell)
    except ValueError:
        return {}
    if isinstance(value, dict):
        return {k: ids for k, v in value.items() if (ids := _scalars(v)) is not None}
    ids = _scalars(value)
    return {} if ids is None else {"": ids}


def _separator(sample: pd.Series) -> str | None:
    """The separator of a plain list such as ``SO-4;RFQ-4``."""
    for sep in (";", "|", ","):
        parts = [[p.strip() for p in cell.split(sep)] for cell in sample]
        if any(len(p) > 1 for p in parts) and all(_ID.fullmatch(p) for cell in parts for p in cell if p):
            return sep
    return None


def _kind(value: str) -> str:
    """What comes before the number: ``FF-SALESORDER`` for FF-SALESORDER-0004."""
    found = _BEFORE_NUMBER.match(value)
    return found.group(1).strip("-_:/.# ") if found else value


def _short_names(kinds: list[str]) -> dict[str, str]:
    """``SALESORDER`` for ``FF-SALESORDER``, unless two kinds end the same."""
    last = {k: re.split(r"[-_:/.#]", k)[-1] or ANY_KIND for k in kinds}
    ends = list(last.values())
    return {k: v if ends.count(v) == 1 else k or ANY_KIND for k, v in last.items()}


def unpack_id_lists(df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, str]]:
    """The table with a column added per kind of id for each column of id
    lists, and those new columns with their kind."""
    added: dict[str, pd.Series] = {}
    kind_of: dict[str, str] = {}
    for col in df.columns:
        if pd.api.types.is_numeric_dtype(df[col]) or pd.api.types.is_datetime64_any_dtype(df[col]):
            continue
        cells = df[col].dropna()
        cells = cells[cells.map(lambda c: isinstance(c, str) and c.strip() != "")]
        sample = cells.head(_SAMPLE)
        if sample.empty:
            continue
        if sample.str.lstrip().str.startswith(("[", "{")).all():
            codes, distinct = pd.factorize(cells)
            read = [_read_json(c) for c in distinct]
        elif sep := _separator(sample):
            codes, distinct = pd.factorize(cells)
            read = [{"": [p.strip() for p in c.split(sep) if p.strip()]} for c in distinct]
        else:
            continue
        for key in dict.fromkeys(k for lists in read for k in lists):
            lists = [r.get(key, []) for r in read]
            kinds = sorted({_kind(i) for ids in lists for i in ids})
            if not kinds:
                continue
            # Ids without a common start (UUIDs) are all of one kind.
            names = _short_names(kinds) if len(kinds) <= _MAX_KINDS else dict.fromkeys(kinds, ANY_KIND)
            cells_of: dict[str, list] = {n: [None] * len(lists) for n in names.values()}
            for at, ids in enumerate(lists):
                by_name: dict[str, dict] = {}
                for i in ids:
                    by_name.setdefault(names[_kind(i)], {})[i] = None
                for name, unique in by_name.items():
                    cells_of[name][at] = LIST_SEP.join(unique)
            for name, values in cells_of.items():
                new = f"{col}.{key}: {name}" if key else f"{col}: {name}"
                if new not in df.columns:
                    added[new] = pd.Series(values, dtype=object).take(codes).set_axis(cells.index).reindex(df.index)
                    kind_of[new] = name
    return (pd.concat([df, pd.DataFrame(added, index=df.index)], axis=1) if added else df), kind_of


def readable(col: pd.Series) -> pd.Series:
    """The ids of a cell with commas between them, for people and files."""
    if pd.api.types.is_numeric_dtype(col) or pd.api.types.is_datetime64_any_dtype(col):
        return col
    return col.map(lambda v: v.replace(LIST_SEP, ", ") if isinstance(v, str) else v)
