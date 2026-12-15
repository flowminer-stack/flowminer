"""Symmetric encryption for sensitive JSON fields (connector credentials,
SMTP passwords, etc).

We use Fernet (AES-128-CBC + HMAC-SHA256, derived from a 32-byte key).
Key derivation order:

  1. ``FLOWMINER_ENCRYPTION_KEY`` env var — either a raw urlsafe-base64
     Fernet key or an arbitrary passphrase (SHA-256-hashed up to 32 B).
  2. Fall back to ``settings.SECRET_KEY`` — the JWT signing key. This
     is always present (``validate_production_secrets`` rejects empty
     / too-short values), so connector credentials are encrypted by
     default on every install. Operators who want a separate key can
     still set ``FLOWMINER_ENCRYPTION_KEY`` explicitly.

Rotating one key does not affect the other, but rotating
``SECRET_KEY`` without an explicit encryption key will make existing
encrypted connector configs unreadable — set ``FLOWMINER_ENCRYPTION_KEY``
before rotating ``SECRET_KEY`` in that case.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger(__name__)

_PREFIX = "fne::"  # marker so we know a value was encrypted by us


def _hash_to_fernet_key(passphrase: str) -> bytes:
    digest = hashlib.sha256(passphrase.encode()).digest()
    return base64.urlsafe_b64encode(digest)


def _derive_key() -> bytes | None:
    raw = os.getenv("FLOWMINER_ENCRYPTION_KEY", "")
    if raw:
        try:
            Fernet(raw.encode())  # already a valid Fernet key?
            return raw.encode()
        except Exception:
            return _hash_to_fernet_key(raw)

    # Fall back to the app's SECRET_KEY so encryption is on by default.
    try:
        from app.config import settings  # local import to avoid cycles
        secret = getattr(settings, "SECRET_KEY", "") or ""
    except Exception:
        secret = ""
    if not secret:
        return None
    return _hash_to_fernet_key(f"flowminer-connector-box::{secret}")


_KEY = _derive_key()
_FERNET = Fernet(_KEY) if _KEY else None

if _FERNET is None:
    logger.warning(
        "No encryption key available — connector credentials will be "
        "stored in plaintext. Set FLOWMINER_ENCRYPTION_KEY or SECRET_KEY."
    )


def encrypt_value(value: Any) -> Any:
    """Encrypt a JSON-serializable value. Non-strings are first serialized
    to JSON, the whole thing is Fernet-encrypted, and a sentinel prefix is
    attached so ``decrypt_value`` can tell the difference between an
    encrypted and a plaintext value."""
    if _FERNET is None or value is None:
        return value
    if isinstance(value, str) and value.startswith(_PREFIX):
        return value  # already encrypted
    try:
        serialized = json.dumps(value).encode()
    except (TypeError, ValueError):
        return value
    token = _FERNET.encrypt(serialized).decode()
    return f"{_PREFIX}{token}"


def decrypt_value(value: Any) -> Any:
    if _FERNET is None or value is None:
        return value
    if not isinstance(value, str) or not value.startswith(_PREFIX):
        return value
    try:
        plaintext = _FERNET.decrypt(value[len(_PREFIX):].encode()).decode()
        return json.loads(plaintext)
    except (InvalidToken, json.JSONDecodeError, ValueError):
        logger.warning("Failed to decrypt secret value — returning as-is")
        return value


# ─── Connector-specific helpers ──────────────────────────────────────────

# A connector config key holds a secret when any of these rules says so:
#
#  1. the connector's config schema declares it ``SecretStr``
#     (``app.services.connectors.config_schemas``);
#  2. its name, lower-cased with ``-`` and ``_`` removed, contains one of
#     ``_SECRET_NAME_PARTS`` (``api_token``, ``credentials_json``,
#     ``webhook_secret``, ``X-Api-Key`` ...);
#  3. it is in ``_SECRET_WHOLE_VALUE_KEYS``: values that may carry a secret
#     under any inner name, such as the REST connector's ``headers`` (an
#     ``Authorization`` header, or a vendor key header).
#
# Secret values are Fernet-encrypted at rest and never returned by the API:
# ``mask_connector_config`` replaces them with ``***`` (plus the last four
# characters for values of 12 or more characters).
_SECRET_NAME_PARTS = (
    "password",
    "passwd",
    "secret",
    "token",
    "apikey",
    "credential",
    "privatekey",
    "authorization",
    "cookie",
    "serviceaccountjson",
)
_SECRET_WHOLE_VALUE_KEYS = {"headers"}

MASK_PREFIX = "***"

def is_secret_key_name(key: str) -> bool:
    """Name-based rule (2): does this key name look like it holds a secret?"""
    if not isinstance(key, str):
        return False
    norm = key.lower().replace("-", "").replace("_", "")
    return any(part in norm for part in _SECRET_NAME_PARTS)


def _schema_secret_fields(connector_type: str | None) -> set[str]:
    if not connector_type:
        return set()
    try:
        from app.services.connectors.config_schemas import secret_fields
    except Exception:  # pragma: no cover - import cycle guard
        return set()
    return secret_fields(connector_type)


def connector_secret_keys(config: dict | None, connector_type: str | None = None) -> set[str]:
    """The keys of ``config`` that hold secrets (see the rules above)."""
    if not config:
        return set()
    schema = _schema_secret_fields(connector_type)
    return {
        k
        for k in config
        if k in schema or is_secret_key_name(k) or str(k).lower() in _SECRET_WHOLE_VALUE_KEYS
    }


def _is_empty(value: Any) -> bool:
    return value is None or value == "" or value == {} or value == []


def encrypt_connector_config(config: dict | None, connector_type: str | None = None) -> dict | None:
    """Return a new config dict with every secret value encrypted.

    Already-encrypted values are kept as they are, so this is also the
    upgrade path for rows stored before a key counted as secret.
    """
    if not config:
        return config
    secret = connector_secret_keys(config, connector_type)
    out = {}
    for k, v in config.items():
        if k in secret and not _is_empty(v):
            out[k] = encrypt_value(v)
        else:
            out[k] = v
    return out


def decrypt_connector_config(config: dict | None, connector_type: str | None = None) -> dict | None:
    """Return a new config dict with the secret values decrypted.

    Only keys the rules call secret are decrypted. Every key the old fixed
    list encrypted (password, api_key, token, access_token, refresh_token,
    private_key, client_secret, secret, sas_token, service_account_json)
    still matches the name rule, so older rows decrypt as before.
    """
    if not config:
        return config
    secret = connector_secret_keys(config, connector_type)
    return {k: (decrypt_value(v) if k in secret else v) for k, v in config.items()}


def contains_ciphertext(config: dict | None) -> bool:
    """True if a top-level value looks like one of our encrypted tokens.

    The API refuses such input: a client could otherwise paste a ciphertext it
    saw elsewhere into a secret field and have the server decrypt and use it.
    """
    return any(isinstance(v, str) and v.startswith(_PREFIX) for v in (config or {}).values())


def mask_secret(value: Any) -> str:
    """``***`` plus the last four characters of a long string secret."""
    if isinstance(value, str) and len(value) >= 12:
        return f"{MASK_PREFIX}{value[-4:]}"
    return MASK_PREFIX


def is_masked(value: Any) -> bool:
    return isinstance(value, str) and value.startswith(MASK_PREFIX)


def mask_connector_config(config: dict | None, connector_type: str | None = None) -> dict:
    """The config as the API returns it: secret values masked, never sent."""
    if not config:
        return {}
    plain = decrypt_connector_config(config, connector_type) or {}
    secret = connector_secret_keys(plain, connector_type)
    out = {}
    for k, v in plain.items():
        if k in secret and not _is_empty(v):
            out[k] = mask_secret(v)
        elif isinstance(v, str) and v.startswith(_PREFIX):
            # Encrypted but undecryptable (key rotated): still never return it.
            out[k] = MASK_PREFIX
        else:
            out[k] = v
    return out


def merge_connector_config(
    stored: dict | None, incoming: dict, connector_type: str | None = None
) -> dict:
    """Apply an update from the API to a stored (encrypted) config.

    The UI sends back the masked values it received. A secret whose incoming
    value is masked keeps its stored value; any other value replaces it.
    Returns the plaintext config to validate and encrypt.
    """
    plain_stored = decrypt_connector_config(stored or {}, connector_type) or {}
    secret = connector_secret_keys({**plain_stored, **incoming}, connector_type)
    out = dict(incoming)
    for k, v in incoming.items():
        if k in secret and is_masked(v):
            if k in plain_stored:
                out[k] = plain_stored[k]
            else:
                out.pop(k)
    return out
