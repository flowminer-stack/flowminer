"""Evidence links for Ask AI answers.

Every number the chat agent states comes from a tool, and every tool names
the page where the user can check it. The links are built here, on the
server, from the tool that produced the number, so they always point at a
real route with the right log id and a query the page understands. The
model never writes a link.

``ROUTES`` mirrors the log routes in frontend/src/App.tsx; a test checks
each template against that file.
"""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlencode

# kind -> (path template, query keys the page reads)
ROUTES: dict[str, tuple[str, frozenset[str]]] = {
    "process": ("/process/{id}", frozenset({"activity", "tab", "case", "analysis", "filters"})),
    "variants": ("/variants/{id}", frozenset()),
    "bottlenecks": ("/bottlenecks/{id}", frozenset({"activity", "view"})),
    "rework": ("/rework/{id}", frozenset({"activity"})),
    "conformance": ("/conformance/{id}", frozenset()),
    "cases_at_risk": ("/cases-at-risk/{id}", frozenset()),
    "health": ("/health/{id}", frozenset()),
    "ocpm": ("/ocpm/{id}", frozenset()),
}

_PROCESS_TABS = frozenset({"map", "city", "happy_path", "bpmn", "cases", "analysis"})
_BOTTLENECK_VIEWS = frozenset({"timing", "automation"})


def href(kind: str, log_id: Any, **query: Any) -> str:
    """The app path for ``kind`` on this log, with only the query keys that
    page reads. Raises ValueError on an unknown kind or a bad value, so a
    broken link fails in tests instead of in front of a user."""
    if kind not in ROUTES:
        raise ValueError(f"unknown source kind {kind!r}")
    template, allowed = ROUTES[kind]
    extra = set(query) - allowed
    if extra:
        raise ValueError(f"{kind} does not read {sorted(extra)}")
    if query.get("tab") is not None and query["tab"] not in _PROCESS_TABS:
        raise ValueError(f"unknown process tab {query['tab']!r}")
    if query.get("view") is not None and query["view"] not in _BOTTLENECK_VIEWS:
        raise ValueError(f"unknown bottlenecks view {query['view']!r}")
    path = template.format(id=str(log_id))
    clean: dict[str, str] = {}
    for k, v in query.items():
        if v is None or v == "":
            continue
        clean[k] = json.dumps(v, separators=(",", ":")) if isinstance(v, (dict, list)) else str(v)
    return f"{path}?{urlencode(clean)}" if clean else path


def source(kind: str, log_id: Any, label: str, *, subject: str | None = None, **query: Any) -> dict:
    """One evidence chip: ``{label, href}``. ``subject`` is the name the chip
    is about (an activity, a log); ``cited`` keeps it only when the answer
    names that subject."""
    out = {"label": label[:80], "href": href(kind, log_id, **query)}
    if subject:
        out["subject"] = str(subject)
    return out


def case_href(log_id: Any, case_id: Any) -> str:
    """Opens one case in the case explorer on the process page."""
    return href("process", log_id, tab="cases", case=str(case_id))


def dedupe(sources: list[dict], limit: int = 6) -> list[dict]:
    seen: set[str] = set()
    out = []
    for s in sources:
        h = s.get("href")
        if not h or h in seen:
            continue
        seen.add(h)
        out.append(s)
        if len(out) >= limit:
            break
    return out


def _position(subject: str, text: str) -> int:
    """Where the answer first names ``subject`` (any case, whole words), or -1."""
    pat = re.compile(rf"(?<![\w]){re.escape(subject)}(?![\w])", re.IGNORECASE)
    m = pat.search(text)
    return m.start() if m else -1


def cited(sources: list[dict], text: str, limit: int = 6) -> list[dict]:
    """The chips for one answer, in the order the answer cites them.

    Chips about a subject (an activity, a log) are kept only when the answer
    names it, ordered by where it is first named, so the chip for the fact
    the answer leads with comes first. Page-level chips (no subject) follow
    in tool order. When the answer names none of the subjects, each tool's
    page-level chip still links the evidence."""
    named = []
    for i, s in enumerate(sources):
        subj = s.get("subject")
        if subj:
            pos = _position(subj, text)
            if pos >= 0:
                named.append((pos, -len(subj), i, s))
    named.sort(key=lambda t: (t[0], t[1], t[2]))
    # The lead subject keeps all its chips (evidence page and map); every
    # other subject keeps its first, so one answer can't fill the row.
    kept, per, lead = [], {}, None
    for *_k, s in named:
        subj = s["subject"].lower()
        lead = lead or subj
        if per.get(subj, 0) < (2 if subj == lead else 1):
            per[subj] = per.get(subj, 0) + 1
            kept.append(s)
    general = [s for s in sources if not s.get("subject")]
    out = dedupe(kept + general, limit)
    return [{k: v for k, v in s.items() if k != "subject"} for s in out]


__all__ = ["ROUTES", "case_href", "cited", "dedupe", "href", "source"]
