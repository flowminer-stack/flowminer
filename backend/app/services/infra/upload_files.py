"""Helpers for writing uploads to the upload volume.

A write that stops half way (full disk, client gone, request cancelled)
leaves a partial file that no database row points to. Nothing else
deletes it, and on a full disk it keeps the disk full (S-022).
"""

from __future__ import annotations

import errno
import logging
import os

logger = logging.getLogger(__name__)

# ENOSPC is "no space left on device". EDQUOT is the same for a quota.
_DISK_FULL_ERRNOS = {errno.ENOSPC, errno.EDQUOT}


def is_disk_full(exc: BaseException) -> bool:
    """True if ``exc`` is an OSError for a full disk or an exceeded quota."""
    return isinstance(exc, OSError) and exc.errno in _DISK_FULL_ERRNOS


def remove_partial_upload(file_path: str) -> None:
    """Delete a half-written upload. Never raises: the caller is already
    handling the error that stopped the write."""
    try:
        os.remove(file_path)
    except FileNotFoundError:
        pass
    except OSError as e:
        logger.warning("Could not remove partial upload %s: %s", file_path, e)
