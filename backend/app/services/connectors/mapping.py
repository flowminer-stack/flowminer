"""Where a connector's column mapping lives, and how a sync finds it.

The mapping belongs in ``connector.column_mapping``. Older versions of the
connector wizard put the case, activity and timestamp columns inside
``config`` instead, and the sync never read them there (B1). A data migration
moves them, ``split_legacy_mapping`` moves them on every create and update,
and ``effective_mapping`` still reads them from ``config`` as a last resort so
a row the migration missed keeps working.
"""

from __future__ import annotations

MAPPING_KEYS: tuple[str, ...] = (
    "case_id_column",
    "activity_column",
    "timestamp_column",
    "resource_column",
    "cost_column",
)
REQUIRED_KEYS: tuple[str, ...] = ("case_id_column", "activity_column", "timestamp_column")


def clean_mapping(mapping: dict | None) -> dict:
    """Keep the known mapping keys that name a column."""
    out: dict = {}
    for key in MAPPING_KEYS:
        value = (mapping or {}).get(key)
        if isinstance(value, str) and value.strip():
            out[key] = value.strip()
    return out


def is_complete(mapping: dict | None) -> bool:
    return all((mapping or {}).get(k) for k in REQUIRED_KEYS)


def split_legacy_mapping(config: dict | None) -> tuple[dict, dict]:
    """Return ``(config without mapping keys, mapping found in config)``."""
    config = dict(config or {})
    found: dict = {}
    for key in MAPPING_KEYS:
        if key in config:
            value = config.pop(key)
            if isinstance(value, str) and value.strip():
                found[key] = value.strip()
    return config, found


def effective_mapping(column_mapping: dict | None, config: dict | None, service=None) -> dict:
    """The mapping a sync applies.

    Order: the connector's own ``column_mapping``, then mapping keys left in
    ``config`` by older versions, then the connector's built-in default (Jira,
    Zendesk and the other connectors with a known schema). The manual and the
    scheduled sync both call this, so they can't disagree again (B3).
    """
    mapping = clean_mapping(column_mapping)
    if is_complete(mapping):
        return mapping
    _, legacy = split_legacy_mapping(config)
    merged = {**legacy, **mapping}
    if is_complete(merged):
        return merged
    default = None
    if service is not None:
        try:
            default = service.get_default_column_mapping(config or {})
        except Exception:
            default = None
    if default:
        return {**clean_mapping(default), **merged}
    return merged
