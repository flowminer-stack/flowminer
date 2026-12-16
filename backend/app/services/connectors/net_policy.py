"""Where connectors may connect to, and where they may read files from.

Network targets
---------------
Every host or URL a connector reaches goes through ``check_url`` or
``check_host``: when the connector is saved (``at_create=True``) and again
right before each request or database connection. Both call the shared guard
in ``app.services.infra.url_guard``.

By default only public addresses pass. Self-hosted installs often keep their
databases, SAP gateways or Jira servers on a private network, so the operator
can allow private ranges with an environment variable::

    FLOWMINER_CONNECTOR_ALLOWED_NETWORKS=10.20.0.0/16,192.168.5.10

The value is a comma-separated list of CIDR ranges or single addresses. Only
whoever controls the deployment's environment can set it; no API call changes
it. Cloud metadata addresses (169.254.169.254, fd00:ec2::254,
100.100.100.200), link-local, multicast and unspecified addresses stay blocked
even when a listed range covers them.

Files
-----
File connectors read only from their own project's upload directory,
``<UPLOAD_DIR>/<project_id>/``. ``resolve_project_file`` resolves a path
(relative paths are taken from that directory), follows symlinks and refuses
anything that lands outside it.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import os
from functools import lru_cache

from app.services.infra.url_guard import UnsafeUrlError, check_host as _check_host
from app.services.infra.url_guard import validate_public_url

logger = logging.getLogger(__name__)

ALLOWED_NETWORKS_ENV = "FLOWMINER_CONNECTOR_ALLOWED_NETWORKS"

__all__ = [
    "ALLOWED_NETWORKS_ENV",
    "UnsafeUrlError",
    "allowed_networks",
    "check_url",
    "acheck_url",
    "check_host",
    "acheck_host",
    "resolve_project_file",
]


@lru_cache(maxsize=8)
def _parse_networks(raw: str) -> tuple:
    nets = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            nets.append(ipaddress.ip_network(part, strict=False))
        except ValueError:
            logger.warning("%s: ignoring invalid entry %r", ALLOWED_NETWORKS_ENV, part)
    return tuple(nets)


def allowed_networks() -> tuple:
    """The private networks the operator allows, read from the environment."""
    return _parse_networks(os.environ.get(ALLOWED_NETWORKS_ENV, ""))


_ALLOWLIST_HINT = (
    f". To allow it, an admin can add the address or its network to {ALLOWED_NETWORKS_ENV}."
)


def _with_allowlist_hint(err: UnsafeUrlError) -> UnsafeUrlError:
    """Name the setting that opens a private address (B10). Cloud metadata
    and other always-blocked addresses get no hint: the setting can't open
    them."""
    import re

    from app.services.infra.url_guard import _never_allowed

    msg = str(err)
    if "non-public" not in msg or ALLOWED_NETWORKS_ENV in msg:
        return err
    for token in re.findall(r"[0-9A-Fa-f:.]+", msg):
        try:
            ip = ipaddress.ip_address(token.strip(".:"))
        except ValueError:
            continue
        if _never_allowed(ip):
            return err
    return UnsafeUrlError(msg + _ALLOWLIST_HINT)


def check_url(url: str, *, at_create: bool = False) -> str:
    """Raise ``UnsafeUrlError`` unless ``url`` is an allowed http(s) target.

    ``at_create`` accepts a host name that does not resolve yet: the check
    runs again, without that allowance, before every request.
    """
    try:
        return validate_public_url(
            url, allow_networks=allowed_networks(), allow_unresolved=at_create
        )
    except UnsafeUrlError as e:
        raise _with_allowlist_hint(e) from None


def check_host(host: str, *, at_create: bool = False) -> list[str]:
    """Raise ``UnsafeUrlError`` unless ``host`` (a bare name or IP) is an
    allowed target. Returns the addresses it resolved to."""
    if not isinstance(host, str) or not host.strip():
        raise UnsafeUrlError("No host given")
    host = host.strip()
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    # A host field is a name or an address, nothing else. Anything with URL or
    # DSN syntax in it could smuggle a second host past this check.
    if any(ch in host for ch in "/?#@ \t\r\n,;\\") or (":" in host and not _is_ipv6(host)):
        raise UnsafeUrlError(f"Invalid host: {host!r}")
    try:
        return _check_host(
            host, allow_networks=allowed_networks(), allow_unresolved=at_create
        )
    except UnsafeUrlError as e:
        raise _with_allowlist_hint(e) from None


async def acheck_url(url: str) -> str:
    """``check_url`` for request time, with DNS off the event loop."""
    return await asyncio.to_thread(check_url, url)


async def acheck_host(host: str) -> list[str]:
    """``check_host`` for connect time, with DNS off the event loop."""
    return await asyncio.to_thread(check_host, host)


def _is_ipv6(value: str) -> bool:
    try:
        return ipaddress.ip_address(value).version == 6
    except ValueError:
        return False


# ─── Files ───────────────────────────────────────────────────────────────────


def project_upload_dir(project_id) -> str:
    from app.config import settings

    return os.path.join(settings.UPLOAD_DIR, str(project_id))


def resolve_project_file(
    raw_path: str, project_id, *, suffixes: tuple[str, ...]
) -> str:
    """Return the real path of ``raw_path`` inside the project's upload dir.

    Relative paths are resolved from ``<UPLOAD_DIR>/<project_id>/``. The
    containment test runs on real paths with ``os.path.commonpath`` (the same
    rule as the log builder's ``_validate_staging_path``), so ``..`` segments,
    symlinks and sibling directories such as ``<project_id>-other`` cannot
    escape. Raises ``ValueError`` with a message that names neither the
    resolved path nor whether a file outside the directory exists.
    """
    if project_id is None:
        raise ValueError("File connectors need a project")
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise ValueError("No file_path provided in config.")
    if "\x00" in raw_path:
        raise ValueError("Invalid file path")

    root = os.path.realpath(project_upload_dir(project_id))
    candidate = raw_path.strip()
    if not os.path.isabs(candidate):
        candidate = os.path.join(root, candidate)
    resolved = os.path.realpath(candidate)
    try:
        inside = os.path.commonpath([resolved, root]) == root
    except ValueError:
        inside = False
    if not inside or resolved == root:
        raise ValueError(
            "The file must be inside this project's upload folder "
            f"(<UPLOAD_DIR>/{project_id}/)."
        )
    name = os.path.basename(resolved).lower()
    if not any(name.endswith(s) for s in suffixes):
        raise ValueError(f"Unsupported file type; expected one of {', '.join(suffixes)}")
    if not os.path.isfile(resolved):
        raise ValueError("File not found in this project's upload folder.")
    return resolved
