"""
Per-log settings: the SLA target and the step roles a person set.

They live in ``event_logs.settings`` (JSON). Shape::

    {
        "sla_target_days": 9,                      # or absent
        "activity_roles": {"Admission NC": "transfer"},
        "changed_by": {                            # who set each part
            "sla_target_days": {"user_id": "...", "name": "Ana", "at": "..."},
            "activity_roles": {"Admission NC": {"user_id": "...", "name": "Ana", "at": "..."}},
        },
    }

The step roles change rework, bottlenecks, findings and Blueprint, so:

* the loader copies them onto every frame (``apply_to_frame``), where the
  rules in ``app.services.evidence_rules`` read them, and
* every per-log cache key carries a hash of them (``hash_for``), so a
  change recomputes. The hash is remembered whenever an EventLog row is
  loaded from the database, which every mining route does before it reads
  the cache.
"""

from __future__ import annotations

import hashlib
import json
import threading
from typing import Any

from sqlalchemy import event

from app.models import EventLog
from app.services.evidence_rules import STEP_ROLES, STEP_ROLES_ATTR

_HASHES: dict[str, str] = {}
_LOCK = threading.Lock()


def roles_of(settings: dict | None) -> dict[str, str]:
    roles = (settings or {}).get("activity_roles") or {}
    return {str(a): str(r) for a, r in roles.items() if r in STEP_ROLES}


def sla_target_of(settings: dict | None) -> float | None:
    value = (settings or {}).get("sla_target_days")
    try:
        days = float(value) if value is not None else None
    except (TypeError, ValueError):
        return None
    return days if days and days > 0 else None


def sla_set_by(settings: dict | None) -> str | None:
    meta = ((settings or {}).get("changed_by") or {}).get("sla_target_days") or {}
    return meta.get("name") or None


def settings_hash(settings: dict | None) -> str | None:
    """A short hash of the parts of the settings that change analyses (the
    step roles). None when there are none, so logs without settings keep
    their cache keys."""
    roles = roles_of(settings)
    if not roles:
        return None
    return hashlib.sha256(json.dumps(roles, sort_keys=True).encode()).hexdigest()[:16]


def remember(log_id: Any, settings: dict | None) -> None:
    h = settings_hash(settings)
    with _LOCK:
        if h:
            _HASHES[str(log_id)] = h
        else:
            _HASHES.pop(str(log_id), None)


def hash_for(log_id: Any) -> str | None:
    return _HASHES.get(str(log_id))


def apply_to_frame(df, settings: dict | None) -> None:
    """Put the step roles on the frame (or take them off) for the rules."""
    if df is None:
        return
    roles = roles_of(settings)
    if roles:
        df.attrs[STEP_ROLES_ATTR] = roles
    else:
        df.attrs.pop(STEP_ROLES_ATTR, None)


@event.listens_for(EventLog, "load")
def _on_load(target: EventLog, _context) -> None:
    remember(target.id, target.settings)


@event.listens_for(EventLog, "refresh")
def _on_refresh(target: EventLog, _context, _attrs) -> None:
    remember(target.id, target.settings)
