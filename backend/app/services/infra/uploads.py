"""Saving uploaded files: the size cap, safe file names, and caps on how far
a compressed upload may expand.

Every upload route streams the request body to disk through ``save_upload``,
so ``MAX_UPLOAD_SIZE`` holds whether or not nginx sits in front (X-026).
xlsx and parquet files are compressed: a 1 MB xlsx can hold a sheet that
expands to gigabytes of XML, and a parquet file can hold a billion equal
values in a few bytes. ``check_decompressed_size`` reads the sizes the file
declares for its uncompressed contents and refuses anything over
``FLOWMINER_MAX_DECOMPRESSED_BYTES`` (2 GiB by default) before a parser
opens it. Python's zipfile stops at the declared size, so a file that lies
about it fails to parse instead of expanding further.
"""

from __future__ import annotations

import os
import re

from fastapi import HTTPException, UploadFile, status

_DEFAULT_MAX_DECOMPRESSED_BYTES = 2 * 1024 * 1024 * 1024
_CHUNK = 1024 * 1024
_UNSAFE_NAME_CHARS = re.compile(r"[^A-Za-z0-9._-]+")


def max_upload_size() -> int:
    from app.config import settings

    return int(getattr(settings, "MAX_UPLOAD_SIZE", 500 * 1024 * 1024))


def max_decompressed_size() -> int:
    return int(os.environ.get("FLOWMINER_MAX_DECOMPRESSED_BYTES", _DEFAULT_MAX_DECOMPRESSED_BYTES))


def safe_filename(filename: str | None, default: str = "upload") -> str:
    """A file name with no directory part and only ``A-Z a-z 0-9 . _ -``.

    Like werkzeug's ``secure_filename``: other characters become ``_`` and
    leading dots are dropped, so the result never names a parent directory
    or a hidden file. Callers still add a uuid to keep names unique.
    """
    name = (filename or "").replace("\\", "/").replace("\x00", "")
    name = os.path.basename(name)
    name = _UNSAFE_NAME_CHARS.sub("_", name).strip("._")
    if not name:
        return default
    stem, ext = os.path.splitext(name)
    return stem[: 120 - len(ext)] + ext


async def save_upload(file: UploadFile, path: str, *, already_read: bytes = b"") -> int:
    """Stream ``file`` to ``path``, stopping at ``MAX_UPLOAD_SIZE``.

    ``already_read`` is written first, for callers that sniffed the start of
    the stream. Over the limit, the partial file is deleted and the caller
    gets a 413. Returns the number of bytes written.
    """
    import aiofiles

    limit = max_upload_size()
    written = 0
    too_large = False
    try:
        async with aiofiles.open(path, "wb") as out:
            chunk = already_read
            while True:
                if chunk:
                    written += len(chunk)
                    if written > limit:
                        too_large = True
                        break
                    await out.write(chunk)
                chunk = await file.read(_CHUNK)
                if not chunk:
                    break
    except BaseException:
        _remove(path)
        raise
    if too_large:
        _remove(path)
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"The file is larger than the upload limit ({limit} bytes).",
        )
    return written


def gunzip_upload(path: str) -> str:
    """Replace an uploaded ``name.ext.gz`` with the plain ``name.ext``.

    Event logs are mostly published gzipped, and the readers want the plain
    file. Raises ``ValueError`` for a broken archive or one that expands past
    ``max_decompressed_size()``; neither file is left behind then.
    """
    import gzip
    import zlib

    plain = path[: -len(".gz")]
    limit = max_decompressed_size()
    written = 0
    try:
        with gzip.open(path, "rb") as src, open(plain, "wb") as out:
            while chunk := src.read(_CHUNK):
                written += len(chunk)
                if written > limit:
                    raise ValueError(f"The file expands past the limit of {limit} bytes.")
                out.write(chunk)
    except (gzip.BadGzipFile, EOFError, zlib.error) as e:
        _remove(plain)
        raise ValueError("The .gz file is damaged and can't be unpacked.") from e
    except BaseException:
        _remove(plain)
        raise
    finally:
        _remove(path)
    return plain


def check_decompressed_size(path: str) -> None:
    """Raise ``ValueError`` when an xlsx or parquet file would expand past
    ``max_decompressed_size()``. Other file types pass unchecked."""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".xlsx":
        _check_zip(path)
    elif ext == ".parquet":
        _check_parquet(path)


def _check_zip(path: str) -> None:
    import zipfile

    limit = max_decompressed_size()
    try:
        with zipfile.ZipFile(path) as archive:
            total = sum(info.file_size for info in archive.infolist())
    except zipfile.BadZipFile as e:
        raise ValueError("The xlsx file is damaged or not an xlsx file.") from e
    if total > limit:
        raise ValueError(
            f"The xlsx file expands to more than {limit} bytes. Split it or save it as CSV."
        )


def _check_parquet(path: str) -> None:
    import pyarrow.parquet as pq

    limit = max_decompressed_size()
    try:
        meta = pq.read_metadata(path)
    except Exception as e:
        raise ValueError("The parquet file is damaged or not a parquet file.") from e
    # total_byte_size is the encoded size, and run-length encoding packs a
    # billion equal values into a few bytes. Once loaded, every value takes
    # at least 8 bytes, so count that too.
    encoded = sum(meta.row_group(i).total_byte_size for i in range(meta.num_row_groups))
    total = max(encoded, meta.num_rows * meta.num_columns * 8)
    if total > limit:
        raise ValueError(
            f"The parquet file expands to more than {limit} bytes. Split it into smaller files."
        )


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass
