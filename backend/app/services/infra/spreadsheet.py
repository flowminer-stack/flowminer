"""Make exported CSV and Excel files safe to open in a spreadsheet.

Activity names, case attributes and connector data are text other people
control. Excel, LibreOffice and Google Sheets run a CSV cell that starts with
``=``, ``+``, ``-`` or ``@`` as a formula, and treat a leading tab or carriage
return the same way, so an activity named ``=HYPERLINK("https://...")`` turns
into a live link or worse (CSV injection).

``neutralise_cell`` puts an apostrophe in front of such a cell, the usual
defence: spreadsheets show the text and don't evaluate it. Plain numbers such
as ``-5`` or ``+3.2e4`` stay as they are, so negative values still read as
numbers. For xlsx, ``defuse_xlsx_formulas`` stores formula-looking strings as
text cells, so the workbook shows the exact original text.

Every CSV or Excel export goes through this module.
"""

from __future__ import annotations

import csv
import io
import re
from typing import Any, Iterable, Iterator

_TRIGGERS = ("=", "+", "-", "@", "\t", "\r")
_NUMBER = re.compile(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?")


def neutralise_cell(value: Any) -> Any:
    """Return ``value`` with an apostrophe in front when a spreadsheet would
    read it as a formula. Non-strings and plain numbers pass through."""
    if not isinstance(value, str) or not value or value[0] not in _TRIGGERS:
        return value
    if _NUMBER.fullmatch(value):
        return value
    return "'" + value


def neutralise_row(row: dict) -> dict:
    return {k: neutralise_cell(v) for k, v in row.items()}


def csv_text(rows: Iterable[dict], fieldnames: list[str]) -> str:
    """CSV with a header row, every cell passed through ``neutralise_cell``."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(neutralise_row(row) for row in rows)
    return buf.getvalue()


def defuse_xlsx_formulas(workbook) -> None:
    """Turn every formula cell in an openpyxl workbook into a text cell.

    openpyxl stores any string that starts with ``=`` as a formula. Exports
    never write real formulas, so each formula cell holds data text.
    """
    for sheet in workbook.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if cell.data_type == "f":
                    cell.data_type = "s"


def dataframe_to_xlsx(df) -> bytes:
    """``df.to_excel`` through openpyxl with formulas stored as text."""
    import pandas as pd

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df.to_excel(writer, index=False)
        defuse_xlsx_formulas(writer.book)
    return buf.getvalue()


def neutralise_csv_lines(lines: Iterable[str]) -> Iterator[str]:
    """Re-write CSV text line by line with every cell neutralised.

    Reads with the ``csv`` module, so quoted cells that span lines stay one
    cell. Yields output in chunks of whole rows. The input should be decoded
    as latin-1 when its real encoding is unknown: delimiters and quotes are
    ASCII, so encoding the output as latin-1 again gives back the original
    bytes for every cell that didn't change.
    """
    # The default limit (128 KiB per cell) would stop a download half way.
    csv.field_size_limit(max(csv.field_size_limit(), 64 * 1024 * 1024))
    reader = csv.reader(lines)
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    for i, row in enumerate(reader, start=1):
        writer.writerow([neutralise_cell(cell) for cell in row])
        if i % 5000 == 0:
            yield out.getvalue()
            out.seek(0)
            out.truncate(0)
    rest = out.getvalue()
    if rest:
        yield rest
