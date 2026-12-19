"""Plain messages for low-level connection errors.

Socket and TLS errors reach the connector screens as text like
"[Errno -2] Name or service not known". ``plain_connection_error`` maps the
common cases to a sentence a user can act on. The raw text goes to the log
so an admin can still see it.
"""

from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

DNS_MESSAGE = "The server name could not be found. Check the address."
REFUSED_MESSAGE = "The server refused the connection. Check the port, and that the service is running."
TIMEOUT_MESSAGE = (
    "The server did not answer in time. Check the address and port, "
    "and that a firewall lets FlowMiner through."
)
UNREACHABLE_MESSAGE = "FlowMiner has no network route to the server. Check the address."
RESET_MESSAGE = "The server closed the connection. Try again, and check that the port is right."
CERT_MESSAGE = (
    "The server's security certificate is not trusted. It may be expired, "
    "self-signed or issued for another name."
)
SSL_MESSAGE = (
    "The secure connection could not be set up. Check that the address and "
    "port expect a secure (https or TLS) connection."
)
AUTH_MESSAGE = "The server turned down the sign-in. Check the user name, password or token."

# Order matters: the first match wins. Certificate before the general TLS
# rule, and DNS before timeouts ("Temporary failure in name resolution").
_RULES: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(
        r"name or service not known|nodename nor servname|getaddrinfo failed|"
        r"name resolution|no address associated with hostname|could not resolve|"
        r"dns lookup for .* failed|errno -[235]\b|errno 8\b|errno 11001\b|unknown host",
        re.I), DNS_MESSAGE),
    (re.compile(r"certificate verify failed|certificate_verify_failed|self[- ]signed certificate|"
                r"certificate has expired|hostname mismatch|certificate is not valid", re.I), CERT_MESSAGE),
    (re.compile(r"\bssl\b|\btls\b|wrong version number|handshake failure|sslerror", re.I), SSL_MESSAGE),
    (re.compile(r"connection refused|actively refused|errno 111\b|errno 61\b|errno 10061\b", re.I),
     REFUSED_MESSAGE),
    (re.compile(r"network is unreachable|no route to host|host is unreachable|"
                r"errno 101\b|errno 113\b|errno 65\b|errno 51\b", re.I), UNREACHABLE_MESSAGE),
    (re.compile(r"connection reset|reset by peer|broken pipe|errno 104\b|errno 54\b|errno 32\b|"
                r"remote end closed connection|server disconnected", re.I), RESET_MESSAGE),
    (re.compile(r"timed out|timeout|errno 110\b|errno 60\b|errno 10060\b", re.I), TIMEOUT_MESSAGE),
    (re.compile(r"\bHTTP 40[13]\b|\bunauthori[sz]ed\b|\bforbidden\b|authentication failed|"
                r"invalid credentials|invalid_grant|invalid api key|access denied for user", re.I),
     AUTH_MESSAGE),
)


def plain_connection_error(raw) -> str:
    """The plain message for a raw connection error (text or exception).

    Text that matches none of the known cases comes back unchanged, so
    messages that are already plain ("The database rejected the user name or
    password.") and policy refusals ("... resolves to a non-public address")
    keep their wording.
    """
    text = str(raw or "")
    if not text:
        return text
    for pattern, message in _RULES:
        if pattern.search(text):
            if message != text:
                logger.info("connection error shown as plain text: %s", text)
            return message
    return text
