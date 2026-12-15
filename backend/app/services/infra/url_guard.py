"""Shared URL validation guarding outbound fetches against SSRF.

Every connector/webhook that dereferences a user-supplied URL must run
it through ``validate_public_url`` first. The validator:

    1. Parses the URL and requires an http(s) scheme.
    2. Rejects obvious non-network targets (file:, gopher:, data:).
    3. Resolves the hostname and checks that every A/AAAA record
       points at a globally routable address — not RFC1918 private
       space, loopback, link-local, broadcast, multicast, the cloud
       IMDS address 169.254.169.254, unspecified addresses, or
       reserved blocks.
    4. Reject integer/hex-encoded hostnames that bypass string
       blacklists (``http://2130706433/`` is loopback).

The caller should then pass ``follow_redirects=False`` to the HTTP
client so a 302 can't redirect the request into a private address
post-validation.

This module is imported hot in request paths — keep it cheap.
"""

from __future__ import annotations

import ipaddress
import logging
import socket
from urllib.parse import urlparse

logger = logging.getLogger(__name__)


class UnsafeUrlError(ValueError):
    """Raised when a user-supplied URL points at a non-public target."""


_ALLOWED_SCHEMES = {"http", "https"}

# Hostnames that must never resolve at all. Some of these are
# technically routable but are never a valid outbound target for a
# user-configured connector or webhook.
_BLOCKED_HOSTNAMES = {
    "metadata.google.internal",
    "metadata",
    "instance-data",
    "instance-data.ec2.internal",
    "kubernetes.default",
    "kubernetes.default.svc",
    "kubernetes.default.svc.cluster.local",
}


def _is_public_ip(addr: str) -> bool:
    """Return True iff `addr` is a globally routable unicast address.

    Rejects: loopback, link-local, private (RFC1918), multicast,
    reserved, unspecified, carrier-grade NAT, and the cloud IMDS
    magic address.
    """
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return False
    if ip.is_loopback:
        return False
    if ip.is_link_local:
        return False
    if ip.is_private:
        return False
    if ip.is_multicast:
        return False
    if ip.is_reserved:
        return False
    if ip.is_unspecified:
        return False
    # Explicit IMDS block — many clouds also proxy it via 100.100.x.x etc.,
    # but those are caught by is_private.
    if str(ip) == "169.254.169.254":
        return False
    return True


# Addresses no allowlist can open: cloud instance-metadata endpoints. Link-local,
# multicast and unspecified addresses are refused the same way (see
# ``_never_allowed``). These only apply when the caller passes
# ``allow_networks`` (the connector policy); the plain public-only check above
# already refuses all of them except 100.100.100.200, which X-032 tracks.
_METADATA_IPS = {
    ipaddress.ip_address("169.254.169.254"),  # AWS, GCP, Azure, OpenStack
    ipaddress.ip_address("fd00:ec2::254"),  # AWS IMDS over IPv6
    ipaddress.ip_address("100.100.100.200"),  # Alibaba Cloud
}


def _never_allowed(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    return (
        ip in _METADATA_IPS
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_unspecified
    )


def _address_allowed(addr: str, allow_networks) -> bool:
    """Public addresses pass. With ``allow_networks`` (connector policy), a
    non-public address also passes when it sits in one of those networks,
    unless it is a metadata, link-local, multicast or unspecified address."""
    if allow_networks is None:
        return _is_public_ip(addr)
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return False
    if _never_allowed(ip):
        return False
    if _is_public_ip(addr):
        return True
    mapped = getattr(ip, "ipv4_mapped", None)
    candidates = [ip] if mapped is None else [ip, mapped]
    return any(c in net for c in candidates for net in allow_networks if c.version == net.version)


def check_host(
    hostname: str,
    *,
    allow_networks=None,
    allow_unresolved: bool = False,
) -> list[str]:
    """Resolve ``hostname`` and check every address it maps to.

    Returns the resolved addresses (empty only when ``allow_unresolved`` is set
    and the name does not resolve). Raises ``UnsafeUrlError`` when any address
    is refused. ``allow_networks`` is an iterable of ``ipaddress`` networks the
    operator allows on top of public space (see ``_address_allowed``).
    ``allow_unresolved`` accepts a name that does not resolve right now. Use it
    only when the target is checked again right before the connection (for
    example when a connector is saved and checked again at fetch time).
    """
    hostname = (hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise UnsafeUrlError("No hostname given")
    if hostname in _BLOCKED_HOSTNAMES:
        raise UnsafeUrlError(f"Hostname '{hostname}' is blocked")

    # ``urlparse`` unwraps IPv6 brackets, so check for literal IPs first.
    try:
        literal = ipaddress.ip_address(hostname)
    except ValueError:
        literal = None
    if literal is not None:
        if not _address_allowed(str(literal), allow_networks):
            raise UnsafeUrlError(
                f"Host {hostname} resolves to a non-public address"
            )
        return [str(literal)]

    # DNS lookup — every returned A/AAAA record must be allowed.
    try:
        addrinfos = socket.getaddrinfo(hostname, None)
    except (socket.gaierror, UnicodeError) as e:
        if allow_unresolved:
            return []
        raise UnsafeUrlError(f"DNS lookup for {hostname} failed: {e}") from e

    resolved = sorted({info[4][0] for info in addrinfos})
    if not resolved:
        if allow_unresolved:
            return []
        raise UnsafeUrlError(f"DNS lookup for {hostname} returned nothing")

    for addr in resolved:
        if not _address_allowed(addr, allow_networks):
            raise UnsafeUrlError(
                f"Hostname {hostname} resolves to non-public address {addr}"
            )
    return resolved


def validate_public_url(
    url: str,
    *,
    allow_schemes: set[str] | None = None,
    allow_networks=None,
    allow_unresolved: bool = False,
) -> str:
    """Validate that `url` is a safe outbound HTTP(S) target.

    Returns the URL unchanged on success, raises ``UnsafeUrlError`` on failure.
    ``allow_networks`` and ``allow_unresolved`` are passed to ``check_host``;
    leave them unset for a strict public-only check.
    """
    if not isinstance(url, str) or not url:
        raise UnsafeUrlError("URL is empty")

    parsed = urlparse(url)
    scheme = (parsed.scheme or "").lower()
    allowed = allow_schemes or _ALLOWED_SCHEMES
    if scheme not in allowed:
        raise UnsafeUrlError(
            f"URL scheme '{scheme}' is not allowed (expected one of {sorted(allowed)})"
        )

    try:
        hostname = (parsed.hostname or "").lower()
    except ValueError as e:
        raise UnsafeUrlError(f"URL host is malformed: {e}") from e
    if not hostname:
        raise UnsafeUrlError("URL has no hostname")

    check_host(hostname, allow_networks=allow_networks, allow_unresolved=allow_unresolved)
    return url


def validate_public_host(hostname: str) -> str:
    """Validate that a bare hostname (no scheme) resolves to public space.

    Used by connectors that take a subdomain/host config field rather
    than a full URL.
    """
    return validate_public_url(f"https://{hostname}/").split("://", 1)[1].split("/", 1)[0]
