"""Typed render specs for Ask AI: the small charts and tables under an answer.

Only tools build these, from the numbers they computed. The model never
writes a spec, so a chart can't show a number the log doesn't hold.
``validate`` is the last step before a spec leaves the server: it drops
unknown types, caps sizes, turns NaN and infinity into null and keeps links
to app paths built by :mod:`chat_sources`.

Spec types (``type``):
  chart   bar or line. ``data`` rows hold ``x_key`` and ``y_key``; ``unit``
          says how to format the value (seconds, percent, count).
  table   ``columns`` [{key, label, unit?}] and ``rows``; ``link_key`` names
          the column whose value opens ``links[value]``.
  kpis    ``items`` [{label, value, hint?}], values already formatted.
  path    ``steps`` [{activity, wait?, at?}], one case or variant in order.
  filter_proposal  filter chips the user can apply to the page.
"""

from __future__ import annotations

import math
import re
from typing import Any

UNITS = ("seconds", "percent", "count")
MAX_BARS = 12
MAX_POINTS = 60
MAX_ROWS = 12
MAX_STEPS = 40
_TEXT = 160
_HREF = re.compile(r"^/[a-z-]+/[0-9a-fA-F-]{36}(\?[^\s#<>\"']*)?$")


def _text(v: Any, n: int = _TEXT) -> str:
    s = "" if v is None else str(v)
    return s if len(s) <= n else s[: n - 1] + "…"


def _num(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _links(raw: Any) -> dict[str, str]:
    if not isinstance(raw, dict):
        return {}
    return {_text(k): v for k, v in list(raw.items())[:MAX_POINTS] if isinstance(v, str) and _HREF.match(v)}


def chart(kind: str, title: str, rows: list[dict], x_key: str, y_key: str, *, unit: str, y_label: str,
          horizontal: bool = False, links: dict | None = None) -> dict:
    return {"type": "chart", "kind": kind, "title": title, "x_key": x_key, "y_key": y_key, "unit": unit,
            "y_label": y_label, "orientation": "horizontal" if horizontal else "vertical", "data": rows,
            "links": links or {}}


def table(title: str, columns: list[dict], rows: list[dict], *, link_key: str | None = None,
          links: dict | None = None) -> dict:
    return {"type": "table", "title": title, "columns": columns, "rows": rows, "link_key": link_key,
            "links": links or {}}


def kpis(title: str, items: list[dict]) -> dict:
    return {"type": "kpis", "title": title, "items": items}


def path(title: str, steps: list[dict]) -> dict:
    return {"type": "path", "title": title, "steps": steps}


def validate(spec: Any) -> dict | None:
    """A safe copy of ``spec``, or None when it isn't one we render."""
    if not isinstance(spec, dict):
        return None
    t = spec.get("type")
    if t == "chart":
        kind = spec.get("kind")
        if kind not in ("bar", "line"):
            return None
        x_key, y_key = str(spec.get("x_key") or ""), str(spec.get("y_key") or "")
        cap = MAX_BARS if kind == "bar" else MAX_POINTS
        rows = []
        for r in (spec.get("data") or [])[:cap]:
            if not isinstance(r, dict) or x_key not in r:
                continue
            rows.append({x_key: _text(r[x_key], 80), y_key: _num(r.get(y_key))})
        if not rows:
            return None
        unit = spec.get("unit") if spec.get("unit") in UNITS else "count"
        return {"type": "chart", "kind": kind, "title": _text(spec.get("title"), 90), "x_key": x_key,
                "y_key": y_key, "unit": unit, "y_label": _text(spec.get("y_label"), 40),
                "orientation": "horizontal" if spec.get("orientation") == "horizontal" else "vertical",
                "data": rows, "links": _links(spec.get("links"))}
    if t == "table":
        cols = []
        for c in (spec.get("columns") or [])[:6]:
            if isinstance(c, dict) and c.get("key"):
                unit = c.get("unit") if c.get("unit") in UNITS else None
                cols.append({"key": str(c["key"]), "label": _text(c.get("label") or c["key"], 40), "unit": unit})
        if not cols:
            return None
        keys = [c["key"] for c in cols]
        rows = []
        for r in (spec.get("rows") or [])[:MAX_ROWS]:
            if isinstance(r, dict):
                rows.append({k: (_num(r.get(k)) if isinstance(r.get(k), (int, float)) else _text(r.get(k), 80))
                             for k in keys})
        link_key = spec.get("link_key") if spec.get("link_key") in keys else None
        return {"type": "table", "title": _text(spec.get("title"), 90), "columns": cols, "rows": rows,
                "link_key": link_key, "links": _links(spec.get("links"))}
    if t == "kpis":
        items = [{"label": _text(i.get("label"), 40), "value": _text(i.get("value"), 40),
                  "hint": _text(i.get("hint"), 80) if i.get("hint") else None}
                 for i in (spec.get("items") or [])[:6] if isinstance(i, dict) and i.get("label")]
        return {"type": "kpis", "title": _text(spec.get("title"), 90), "items": items} if items else None
    if t == "path":
        steps = [{"activity": _text(s.get("activity"), 80), "wait": _text(s.get("wait"), 30) if s.get("wait") else None,
                  "at": _text(s.get("at"), 30) if s.get("at") else None}
                 for s in (spec.get("steps") or [])[:MAX_STEPS] if isinstance(s, dict) and s.get("activity") is not None]
        return {"type": "path", "title": _text(spec.get("title"), 90), "steps": steps,
                "more": max(0, len(spec.get("steps") or []) - MAX_STEPS)} if steps else None
    if t == "filter_proposal":
        chips = [c for c in (spec.get("chips") or [])[:10] if isinstance(c, dict) and c.get("type") and c.get("label")]
        return {"type": "filter_proposal", "title": _text(spec.get("title"), 90), "chips": chips}
    return None


__all__ = ["chart", "kpis", "path", "table", "validate", "UNITS"]
