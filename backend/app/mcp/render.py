"""Text and image renderings of mining results for MCP clients.

Two opt-in formats for the directly-follows graph, chosen with
``get_dfg(format=...)``:

- ``mermaid``: a Mermaid ``flowchart`` that chat clients able to render
  Mermaid show as a diagram, and every other client shows as readable text.
- ``png``: a Graphviz rendering returned as MCP ``ImageContent``. It needs
  the ``dot`` binary, which the backend image ships.

Labels come from the event log, so they are user data: both renderers escape
them and cap their length, so a hostile activity name can't break out of the
diagram syntax.
"""

from __future__ import annotations

import re
import shutil
import subprocess

_LABEL_MAX = 60


def _short(label: str, limit: int = _LABEL_MAX) -> str:
    label = " ".join(str(label).split())
    return label if len(label) <= limit else label[: limit - 1] + "…"


def _mermaid_label(label: str) -> str:
    # Mermaid strings are quoted; '#quot;' is its entity for a double quote.
    # Brackets, pipes and backticks are replaced so no label can close the
    # node shape, start an edge label or switch to markdown strings.
    text = _short(label)
    text = text.replace('"', "#quot;")
    return re.sub(r"[\[\]{}()|`<>]", " ", text).strip() or "(blank)"


def _fmt_duration(seconds: float | None) -> str:
    if seconds is None:
        return ""
    s = float(seconds)
    if s >= 86400:
        return f"{s / 86400:.1f} d"
    if s >= 3600:
        return f"{s / 3600:.1f} h"
    if s >= 60:
        return f"{s / 60:.0f} min"
    return f"{s:.0f} s"


def dfg_mermaid(nodes: list[dict], edges: list[dict]) -> str:
    """A Mermaid flowchart for the DFG. Edge labels are case counts and
    average transition times."""
    used = {e["source"] for e in edges} | {e["target"] for e in edges}
    ids = {n["activity"]: f"a{i}" for i, n in enumerate(nodes) if n["activity"] in used}
    lines = ["flowchart LR"]
    for n in nodes:
        if n["activity"] not in ids:
            continue
        # No start/end styling: in real logs most activities start or end some
        # case, so the marker carried no information.
        label = f'{_mermaid_label(n["activity"])} ({n.get("count", "")})'
        lines.append(f'  {ids[n["activity"]]}["{label}"]')
    for e in edges:
        src, dst = ids.get(e["source"]), ids.get(e["target"])
        if not src or not dst:
            continue
        label = f'{e.get("count", "")}'
        if e.get("avg_duration_seconds") is not None:
            label += f", {_fmt_duration(e['avg_duration_seconds'])}"
        lines.append(f'  {src} -->|"{label}"| {dst}')
    return "\n".join(lines)


def _dot_label(label: str) -> str:
    return _short(label).replace("\\", "\\\\").replace('"', '\\"')


def dfg_dot(nodes: list[dict], edges: list[dict]) -> str:
    used = {e["source"] for e in edges} | {e["target"] for e in edges}
    ids = {n["activity"]: f"a{i}" for i, n in enumerate(nodes) if n["activity"] in used}
    top = max((e.get("count") or 0 for e in edges), default=1) or 1
    out = [
        "digraph dfg {",
        '  rankdir=LR; bgcolor="white"; pad=0.2;',
        '  node [shape=box, style="rounded,filled", fillcolor="#eef3fb", color="#4a6fa5", '
        'fontname="Helvetica", fontsize=11];',
        '  edge [color="#4a6fa5", fontname="Helvetica", fontsize=9, fontcolor="#333333"];',
    ]
    for n in nodes:
        if n["activity"] not in ids:
            continue
        out.append(f'  {ids[n["activity"]]} [label="{_dot_label(n["activity"])}\\n{n.get("count", "")}"];')
    for e in edges:
        src, dst = ids.get(e["source"]), ids.get(e["target"])
        if not src or not dst:
            continue
        width = 0.6 + 3.4 * ((e.get("count") or 0) / top)
        label = f'{e.get("count", "")}'
        if e.get("avg_duration_seconds") is not None:
            label += f"\\n{_fmt_duration(e['avg_duration_seconds'])}"
        out.append(f'  {src} -> {dst} [label="{label}", penwidth={width:.2f}];')
    out.append("}")
    return "\n".join(out)


class RenderUnavailable(RuntimeError):
    """The renderer this format needs isn't installed."""


def dfg_png(nodes: list[dict], edges: list[dict], *, dpi: int = 96) -> bytes:
    """PNG bytes of the DFG, rendered with Graphviz ``dot``."""
    dot = shutil.which("dot")
    if dot is None:
        raise RenderUnavailable("format='png' needs Graphviz (the 'dot' binary), which isn't installed here")
    proc = subprocess.run(
        [dot, "-Tpng", f"-Gdpi={dpi}"],
        input=dfg_dot(nodes, edges).encode(),
        capture_output=True,
        timeout=30,
        check=False,
    )
    if proc.returncode != 0:
        raise RenderUnavailable(f"Graphviz failed: {proc.stderr.decode(errors='replace')[:200]}")
    return proc.stdout
