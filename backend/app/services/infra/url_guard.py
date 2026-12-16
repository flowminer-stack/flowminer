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

Checking a name and then letting the HTTP client resolve it again leaves a
gap: a DNS server under an attacker's control can answer with a public
address for the check and with 127.0.0.1 for the connection (DNS rebinding).
``PinnedHTTPTransport`` and ``PinnedAsyncHTTPTransport`` close it. They run
the same check when they open a TCP connection and connect to the address
the check approved, so there is no second lookup. TLS still verifies the
certificate against the host name and the Host header keeps the name.
``public_client`` builds a client on them for user-supplied URLs.

This module is imported hot in request paths — keep it cheap.
"""

from __future__ import annotations

import functools
import ipaddress
import logging
import socket
from typing import Any, Callable, Iterable, Optional, Union
from urllib.parse import urlparse

import anyio
import httpcore
import httpx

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


_NAT64 = ipaddress.ip_network("64:ff9b::/96")


def _is_public_ip(addr: str) -> bool:
    """Return True iff `addr` is a globally routable unicast address.

    Rejects: loopback, link-local, private (RFC1918), multicast,
    reserved, unspecified, carrier-grade NAT (100.64.0.0/10, which holds
    Alibaba Cloud's metadata address 100.100.100.200) and the cloud
    metadata addresses. IPv4-mapped and NAT64 IPv6 addresses are judged by
    the IPv4 address they carry.
    """
    try:
        ip = ipaddress.ip_address(addr)
    except ValueError:
        return False
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    elif ip in _NAT64:
        ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    if ip in _METADATA_IPS:
        return False
    if (
        ip.is_loopback
        or ip.is_link_local
        or ip.is_private
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        return False
    # ``is_private`` misses shared address space (100.64.0.0/10); ``is_global``
    # catches it and the other special-purpose blocks.
    return ip.is_global


# Addresses no allowlist can open: cloud instance-metadata endpoints. Link-local,
# multicast and unspecified addresses are refused the same way (see
# ``_never_allowed``), even when ``allow_networks`` (the connector policy)
# names a range that covers them.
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


# ─── Pinned connections (DNS rebinding) ──────────────────────────────────────

# ``allow_networks`` for the transports below: ``None`` (public only), an
# iterable of networks, or a function returning one. A function is called on
# every connection, so an environment-driven policy such as the connector
# allowlist picks up its current value.
NetworkPolicy = Optional[Union[Iterable, Callable[[], Iterable]]]


def _networks(policy: NetworkPolicy):
    return policy() if callable(policy) else policy


def _approved_addresses(host: str, policy: NetworkPolicy) -> list[str]:
    host = (host or "").strip()
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    return check_host(host, allow_networks=_networks(policy))


class _PinnedBackend(httpcore.NetworkBackend):
    """Checks the host when a connection opens and connects to the address
    the check approved."""

    def __init__(self, policy: NetworkPolicy = None) -> None:
        self._inner = httpcore.SyncBackend()
        self._policy = policy

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        last_error: Exception | None = None
        for addr in _approved_addresses(host, self._policy):
            try:
                return self._inner.connect_tcp(
                    addr, port, timeout=timeout, local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                last_error = exc
        raise last_error or httpcore.ConnectError(f"Could not connect to {host}")

    def connect_unix_socket(self, path, timeout=None, socket_options=None):
        raise UnsafeUrlError("Unix sockets are not an allowed outbound target")

    def sleep(self, seconds: float) -> None:
        self._inner.sleep(seconds)


class _PinnedAsyncBackend(httpcore.AsyncNetworkBackend):
    """``_PinnedBackend`` for async clients. DNS runs in a worker thread."""

    def __init__(self, policy: NetworkPolicy = None) -> None:
        self._inner = httpcore.AnyIOBackend()
        self._policy = policy

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        addresses = await anyio.to_thread.run_sync(
            functools.partial(_approved_addresses, host, self._policy)
        )
        last_error: Exception | None = None
        for addr in addresses:
            try:
                return await self._inner.connect_tcp(
                    addr, port, timeout=timeout, local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as exc:
                last_error = exc
        raise last_error or httpcore.ConnectError(f"Could not connect to {host}")

    async def connect_unix_socket(self, path, timeout=None, socket_options=None):
        raise UnsafeUrlError("Unix sockets are not an allowed outbound target")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


_DEFAULT_LIMITS = httpx.Limits(max_connections=100, max_keepalive_connections=20)


def _pool_kwargs(verify, limits: httpx.Limits, http1: bool, http2: bool, retries: int) -> dict:
    return {
        # trust_env keeps SSL_CERT_FILE / SSL_CERT_DIR working for private CAs.
        "ssl_context": httpx.create_ssl_context(verify=verify, trust_env=True),
        "max_connections": limits.max_connections,
        "max_keepalive_connections": limits.max_keepalive_connections,
        "keepalive_expiry": limits.keepalive_expiry,
        "http1": http1,
        "http2": http2,
        "retries": retries,
    }


class PinnedHTTPTransport(httpx.HTTPTransport):
    """An ``httpx`` transport that connects only to checked addresses.

    Every new TCP connection resolves the host once, checks each address
    (``check_host`` with ``allow_networks``) and connects to an approved one.
    It never goes through a proxy; see ``pinning_enabled`` for installs that
    need one.
    """

    def __init__(
        self,
        *,
        allow_networks: NetworkPolicy = None,
        verify: Any = True,
        limits: httpx.Limits = _DEFAULT_LIMITS,
        http1: bool = True,
        http2: bool = False,
        retries: int = 0,
    ) -> None:
        kwargs = _pool_kwargs(verify, limits, http1, http2, retries)
        super().__init__(verify=kwargs["ssl_context"], trust_env=False, limits=limits,
                         http1=http1, http2=http2, retries=retries)
        self._pool = httpcore.ConnectionPool(
            network_backend=_PinnedBackend(allow_networks), **kwargs
        )


class PinnedAsyncHTTPTransport(httpx.AsyncHTTPTransport):
    """``PinnedHTTPTransport`` for ``httpx.AsyncClient``."""

    def __init__(
        self,
        *,
        allow_networks: NetworkPolicy = None,
        verify: Any = True,
        limits: httpx.Limits = _DEFAULT_LIMITS,
        http1: bool = True,
        http2: bool = False,
        retries: int = 0,
    ) -> None:
        kwargs = _pool_kwargs(verify, limits, http1, http2, retries)
        super().__init__(verify=kwargs["ssl_context"], trust_env=False, limits=limits,
                         http1=http1, http2=http2, retries=retries)
        self._pool = httpcore.AsyncConnectionPool(
            network_backend=_PinnedAsyncBackend(allow_networks), **kwargs
        )


def pinning_enabled() -> bool:
    """False when the environment routes outbound HTTP through a proxy.

    Behind an egress proxy (HTTP_PROXY, HTTPS_PROXY or ALL_PROXY) the proxy
    resolves names and opens the connections, so FlowMiner can't pin the
    address. Clients then keep using the proxy as before, the URL guard
    still checks every request, and the proxy's own rules decide the rest.
    """
    import urllib.request

    proxies = urllib.request.getproxies_environment()
    return not any(proxies.get(k) for k in ("http", "https", "all"))


def public_client(**kwargs: Any) -> httpx.Client:
    """A sync ``httpx.Client`` for user-supplied URLs (webhooks).

    Only public addresses, checked when each connection opens, and redirects
    off unless the caller turns them on.
    """
    kwargs.setdefault("follow_redirects", False)
    verify = kwargs.pop("verify", True)
    if pinning_enabled():
        kwargs["transport"] = PinnedHTTPTransport(verify=verify)
    else:
        kwargs["verify"] = verify
    return httpx.Client(**kwargs)


def public_async_client(**kwargs: Any) -> httpx.AsyncClient:
    """``public_client`` for async code."""
    kwargs.setdefault("follow_redirects", False)
    verify = kwargs.pop("verify", True)
    if pinning_enabled():
        kwargs["transport"] = PinnedAsyncHTTPTransport(verify=verify)
    else:
        kwargs["verify"] = verify
    return httpx.AsyncClient(**kwargs)
