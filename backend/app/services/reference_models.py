"""Reference models: what a log is checked against in conformance.

A reference model is a Petri net stored next to the log's file as a JSON
sidecar (``<file>.refmodel.json``, written by
``app.services.log_builder_recipes``). It comes from a process recipe when
the log was built, or from a BPMN or PNML file a user uploads.

Conformance, the dashboard widget, the PDF report and the MCP tool all get
their model from ``resolve_model`` and say which one they used with
``describe_model``, so the four surfaces can't disagree about it.

Uploads are untrusted XML:

- They are parsed by lxml with entity resolution, DTD loading and network
  access turned off, and a document that declares a DOCTYPE or an entity is
  refused before parsing. No entity expansion or external fetch can happen.
- PNML is read here and never by a library importer: pm4py's PNML importer
  runs ``eval`` on data guards (pm4py issue #579). Guards and tool-specific
  data are ignored; arc weights and markings above 1 are refused.
- BPMN is parsed here, and only the parsed tree goes to the BPMN reader and
  converter in ``app.services.pm.bpmn``. Data stores, data objects and
  associations are removed first; they carry no control flow.
- Size and element counts are capped (``MAX_MODEL_BYTES``, ``MAX_NODES``,
  ``MAX_ARCS``), so a parse or a conversion can't run away.
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections import deque
from datetime import datetime, timezone
from typing import Any

from app.services.log_builder_recipes import (
    read_reference_model_sidecar,
    reference_model_sidecar_path,
)

logger = logging.getLogger(__name__)

MAX_MODEL_BYTES = 5 * 1024 * 1024
MAX_NODES = 2_000  # places, and transitions, each
MAX_ARCS = 10_000
# Reachable (marking, last activity) states explored to draw the model.
MAX_GRAPH_STATES = 20_000

FORMATS = ("bpmn", "pnml")
MODEL_CHOICES = ("auto", "reference", "discovered")

_FORBIDDEN_XML = re.compile(rb"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE)
_WS = re.compile(r"\s+")

# BPMN elements that carry no control flow (pm4py's importer also crashed on
# some of them, pm4py issue #578). They are dropped before conversion.
_BPMN_DROP = {
    "dataStoreReference",
    "dataStore",
    "dataObject",
    "dataObjectReference",
    "dataInput",
    "dataOutput",
    "dataInputAssociation",
    "dataOutputAssociation",
    "ioSpecification",
    "association",
    "textAnnotation",
    "group",
    "category",
    "extensionElements",
    "documentation",
}


class ModelImportError(ValueError):
    """An upload that can't be used as a reference model. The message is
    shown to the user as is."""


class NoStoredModel(LookupError):
    """``model=reference`` was asked for, and the log has no stored model."""


# ─── Labels ──────────────────────────────────────────────────────────────────


def normalize_label(label: str | None) -> str | None:
    """Model labels as the log spells activities: modelling tools wrap long
    task names onto several lines, so runs of whitespace become one space."""
    if label is None:
        return None
    text = _WS.sub(" ", str(label)).strip()
    return text or None


# ─── Safe XML ────────────────────────────────────────────────────────────────


def _parse_xml(data: bytes):
    """Parse untrusted XML with every external and entity feature off."""
    from lxml import etree

    if not data or not data.strip():
        raise ModelImportError("The file is empty.")
    if len(data) > MAX_MODEL_BYTES:
        raise ModelImportError(
            f"The file is larger than {MAX_MODEL_BYTES // (1024 * 1024)} MB. "
            "Reference models are usually far smaller; export the process without diagrams or attachments."
        )
    if _FORBIDDEN_XML.search(data):
        raise ModelImportError(
            "The file declares a DOCTYPE or entities. Export the model again without them."
        )
    parser = etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        dtd_validation=False,
        huge_tree=False,
        remove_comments=True,
        remove_pis=True,
    )
    try:
        root = etree.fromstring(data, parser)
    except etree.XMLSyntaxError as e:
        raise ModelImportError(f"The file is not valid XML: {e.msg or e}.") from e
    if root is None:
        raise ModelImportError("The file is not valid XML.")
    return root


def _local(tag: Any) -> str:
    """Tag name without its namespace."""
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1]


def _children(el, name: str):
    return [c for c in el if _local(c.tag) == name]


def _text_of(el) -> str | None:
    """PNML ``<x><text>value</text></x>`` → value."""
    for c in el:
        if _local(c.tag) == "text":
            return (c.text or "").strip()
    return None


def detect_format(filename: str | None, data: bytes) -> str:
    """``bpmn`` or ``pnml``, from the file name and then the root element."""
    name = (filename or "").lower()
    if name.endswith(".bpmn") or name.endswith(".bpmn20.xml") or name.endswith(".bpmn2"):
        return "bpmn"
    if name.endswith(".pnml"):
        return "pnml"
    head = data[:4096].lower()
    if b"<pnml" in head:
        return "pnml"
    if b"definitions" in head and b"bpmn" in head:
        return "bpmn"
    raise ModelImportError("Upload a BPMN 2.0 file (.bpmn) or a Petri net in PNML (.pnml).")


# ─── PNML ────────────────────────────────────────────────────────────────────


def _int_text(el, default: int = 1) -> int:
    """A marking or arc weight. Only 0 and 1 are supported: conformance
    replays the net with one token per marked place and unit arcs (the Rust
    replay reads it that way), so anything else would be checked wrongly."""
    raw = _text_of(el)
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ModelImportError(f"'{raw[:40]}' is not a whole number of tokens.")
    if value not in (0, 1):
        raise ModelImportError(
            "The model uses arc weights or markings above 1. Conformance supports one token "
            "per place and arcs of weight 1."
        )
    return value


def import_pnml(data: bytes) -> dict:
    """A Petri net in PNML as the stored model dict.

    Read without pm4py (see the module docstring). Supports the PNML core
    model with nested pages, one-token initial markings, and the
    ``finalmarkings`` element pm4py and ProM write. Without final markings,
    the places with no outgoing arc are the final marking. A transition is
    silent when ProM marks it ``$invisible$`` or it has no name.
    """
    root = _parse_xml(data)
    if _local(root.tag) != "pnml":
        raise ModelImportError("This is not a PNML file: its root element is not <pnml>.")
    nets = [el for el in root.iter() if _local(el.tag) == "net"]
    if not nets:
        raise ModelImportError("The PNML file holds no <net>.")
    if len(nets) > 1:
        raise ModelImportError("The PNML file holds more than one net. Upload one net per file.")
    net = nets[0]

    places: dict[str, dict] = {}
    transitions: dict[str, dict] = {}
    arcs: list[dict] = []
    initial: dict[str, int] = {}
    final: dict[str, int] = {}

    def node_id(el, what: str) -> str:
        nid = el.get("id")
        if not nid:
            raise ModelImportError(f"A {what} has no id.")
        if nid in places or nid in transitions:
            raise ModelImportError(f"The id {nid[:40]!r} is used twice.")
        return nid

    def walk(container, depth: int = 0) -> None:
        # Places, transitions and arcs sit in the net or in (nested) pages.
        if depth > 20:
            raise ModelImportError("The PNML pages are nested more than 20 levels deep.")
        for el in container:
            kind = _local(el.tag)
            if kind == "page":
                walk(el, depth + 1)
            elif kind == "place":
                pid = node_id(el, "place")
                places[pid] = {"name": pid}
                for m in _children(el, "initialMarking"):
                    tokens = _int_text(m, default=0)
                    if tokens:
                        initial[pid] = tokens
            elif kind == "transition":
                tid = node_id(el, "transition")
                label = None
                for n in _children(el, "name"):
                    label = normalize_label(_text_of(n))
                for ts in _children(el, "toolspecific"):
                    if ts.get("activity") == "$invisible$":
                        label = None
                transitions[tid] = {"name": tid, "label": label}
            elif kind == "arc":
                for ins in _children(el, "inscription"):
                    if _int_text(ins, default=1) != 1:
                        raise ModelImportError("An arc has weight 0. Remove the arc or give it weight 1.")
                arcs.append({"source": el.get("source"), "target": el.get("target")})
            if len(places) > MAX_NODES or len(transitions) > MAX_NODES or len(arcs) > MAX_ARCS:
                raise _too_large()

    walk(net)

    # pm4py and ProM write the final marking in <finalmarkings>; the first
    # marking listed is the one used.
    for fm_el in _children(net, "finalmarkings"):
        markings = _children(fm_el, "marking")
        if markings:
            for p in _children(markings[0], "place"):
                tokens = _int_text(p, default=1)
                ref = p.get("idref")
                if ref and tokens:
                    final[ref] = tokens
            break

    return _finish_model(places, transitions, arcs, initial, final)


def _too_large() -> ModelImportError:
    return ModelImportError(
        f"The model has more than {MAX_NODES:,} places or transitions, or more than "
        f"{MAX_ARCS:,} arcs. Upload a smaller model."
    )


def _finish_model(places, transitions, arcs, initial, final) -> dict:
    """Validate a parsed net and return the stored dict, with short unique
    node names so ids from the file never reach the sidecar."""
    if not transitions:
        raise ModelImportError("The model has no transitions.")
    if not any(t["label"] for t in transitions.values()):
        raise ModelImportError("Every transition in the model is silent, so no activity can match the log.")
    clash = set(places) & set(transitions)
    if clash:
        raise ModelImportError("A place and a transition share the id " + repr(sorted(clash)[0]) + ".")

    for a in arcs:
        s, t = a["source"], a["target"]
        ok = (s in places and t in transitions) or (s in transitions and t in places)
        if not ok:
            raise ModelImportError(
                "An arc does not connect a place and a transition "
                f"({str(s)[:40]} to {str(t)[:40]})."
            )

    has_out = {a["source"] for a in arcs if a["source"] in places}
    has_in = {a["target"] for a in arcs if a["target"] in places}
    if not initial:
        initial = {p: 1 for p in places if p not in has_in}
    if not final:
        final = {p: 1 for p in places if p not in has_out}
    if not initial:
        raise ModelImportError("The model has no start: no place has an initial token or lacks incoming arcs.")
    if not final:
        raise ModelImportError("The model has no end: no final marking and no place without outgoing arcs.")
    for p in list(initial) + list(final):
        if p not in places:
            raise ModelImportError(f"A marking refers to an unknown place ({str(p)[:40]}).")

    pname = {p: f"p{i}" for i, p in enumerate(places)}
    tname = {t: f"t{i}" for i, t in enumerate(transitions)}
    node = {**pname, **tname}
    return {
        "places": [{"name": pname[p]} for p in places],
        "transitions": [{"name": tname[t], "label": transitions[t]["label"]} for t in transitions],
        "arcs": [{"source": node[a["source"]], "target": node[a["target"]]} for a in arcs],
        "initial_marking": sorted(pname[p] for p in initial),
        "final_marking": sorted(pname[p] for p in final),
    }


# ─── BPMN ────────────────────────────────────────────────────────────────────


def import_bpmn(data: bytes) -> dict:
    """A BPMN 2.0 process as the stored model dict, through the BPMN to
    Petri net conversion in ``app.services.pm.bpmn`` (the same net as
    pm4py's). Only one process (pool) is supported."""
    root = _parse_xml(data)
    if _local(root.tag) != "definitions":
        raise ModelImportError("This is not a BPMN 2.0 file: its root element is not <definitions>.")
    processes = [el for el in root if _local(el.tag) == "process"]
    if not processes:
        raise ModelImportError("The BPMN file holds no <process>.")
    if len([p for p in processes if any(True for _ in p)]) > 1:
        raise ModelImportError(
            "The BPMN file has more than one pool with a process. Upload one process per file."
        )

    n_nodes = sum(1 for el in root.iter() if isinstance(el.tag, str))
    if n_nodes > MAX_NODES * 10:
        raise _too_large()

    for el in list(root.iter()):
        if isinstance(el.tag, str) and _local(el.tag) in _BPMN_DROP:
            parent = el.getparent()
            if parent is not None:
                parent.remove(el)

    from app.services.pm import bpmn as pm_bpmn

    try:
        graph = pm_bpmn.from_xml_root(root)
        if not graph.count("start") or not graph.count("end") or not graph.flows:
            raise ValueError("no start event, end event or sequence flow")
        net, im, fm = pm_bpmn.convert_to_petri_net(graph)
    except ModelImportError:
        raise
    except Exception as e:  # noqa: BLE001 — odd models fail in many ways
        logger.info("BPMN conversion failed: %s", e, exc_info=True)
        raise ModelImportError(
            "The BPMN model could not be converted to a Petri net. Check that every task is "
            "connected by sequence flows from a start event to an end event."
        ) from e
    return net_to_model(net, im, fm)


def net_to_model(net, im, fm) -> dict:
    """A Petri net as the stored model dict."""
    places: dict[str, dict] = {}
    transitions: dict[str, dict] = {}
    ids: dict[int, str] = {}
    for i, p in enumerate(net.places):
        key = f"p{i}"
        ids[id(p)] = key
        places[key] = {"name": key}
    for i, t in enumerate(net.transitions):
        key = f"t{i}"
        ids[id(t)] = key
        transitions[key] = {"name": key, "label": normalize_label(t.label)}
    if len(places) > MAX_NODES or len(transitions) > MAX_NODES or len(net.arcs) > MAX_ARCS:
        raise _too_large()
    if any(int(getattr(a, "weight", 1) or 1) != 1 for a in net.arcs) or any(
        n > 1 for n in list(im.values()) + list(fm.values())
    ):
        raise ModelImportError(
            "The model uses arc weights or markings above 1. Conformance supports one token "
            "per place and arcs of weight 1."
        )
    arcs = [{"source": ids[id(a.source)], "target": ids[id(a.target)]} for a in net.arcs]
    initial = {ids[id(p)]: 1 for p, n in im.items() if n}
    final = {ids[id(p)]: 1 for p, n in fm.items() if n}
    return _finish_model(places, transitions, arcs, initial, final)


# ─── Import, store, remove ───────────────────────────────────────────────────


def import_model(filename: str | None, data: bytes, *, uploaded_by: str | None = None) -> dict:
    """Parse an uploaded file into a model dict with its ``meta`` block."""
    fmt = detect_format(filename, data)
    model = import_bpmn(data) if fmt == "bpmn" else import_pnml(data)
    name = os.path.basename(filename or "") or f"model.{fmt}"
    model["meta"] = {
        "name": name[:200],
        "format": fmt,
        "source": "upload",
        "uploaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "uploaded_by": uploaded_by,
    }
    return model


def store_model(log_file_path: str, model: dict) -> None:
    """Write the model as the log's reference model, replacing any other.
    Written to a temporary file and renamed, so a reader never sees half."""
    path = reference_model_sidecar_path(log_file_path)
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(model, fh)
    os.replace(tmp, path)


def delete_model(log_file_path: str | None) -> bool:
    """Remove the log's reference model. True when there was one."""
    if not log_file_path:
        return False
    try:
        os.remove(reference_model_sidecar_path(log_file_path))
        return True
    except FileNotFoundError:
        return False


def stored_model(log_file_path: str | None) -> dict | None:
    """The reference model stored with the log, or None."""
    return read_reference_model_sidecar(log_file_path)


# ─── Which model a request uses, and how it is described ─────────────────────


def normalize_choice(choice: str | None) -> str:
    choice = (choice or "auto").strip().lower()
    if choice not in MODEL_CHOICES:
        raise ValueError("model must be one of: " + ", ".join(MODEL_CHOICES))
    return choice


def resolve_model(
    log_file_path: str | None,
    choice: str = "auto",
    explicit: dict | None = None,
) -> tuple[dict | None, dict | None]:
    """``(model to check against, stored model)``.

    ``explicit`` (a model passed with the request) wins. Otherwise
    ``auto`` uses the stored model when there is one and discovers a model
    from the log when not, ``reference`` needs the stored model (raises
    ``NoStoredModel``), and ``discovered`` always discovers one. The stored
    model is returned too, so a response can say it was skipped.
    """
    choice = normalize_choice(choice)
    stored = stored_model(log_file_path)
    if explicit is not None:
        return {**explicit, "meta": {"source": "request", **(explicit.get("meta") or {})}}, stored
    if choice == "discovered":
        return None, stored
    if choice == "reference" and stored is None:
        raise NoStoredModel("This event log has no stored reference model. Upload a BPMN or PNML file first.")
    return stored, stored


def model_meta(model: dict | None) -> dict:
    """``name``, ``format`` and ``source`` of a model; ``recipe`` for one
    stored without a meta block (written by a process recipe)."""
    if model is None:
        return {}
    meta = dict(model.get("meta") or {})
    meta.setdefault("source", "recipe")
    meta.setdefault("format", "json" if meta["source"] == "request" else "recipe")
    return meta


def describe_model(model: dict | None, stored: dict | None = None) -> dict:
    """The fields every conformance answer carries about its model.

    ``model_source`` is ``reference_model`` or ``discovered_from_log``;
    ``model`` says the same in a sentence; ``model_name`` and
    ``model_format`` name the file for an uploaded model.
    """
    if model is not None:
        meta = model_meta(model)
        source = meta.get("source")
        if source == "upload":
            when = (meta.get("uploaded_at") or "")[:10]
            who = meta.get("uploaded_by")
            added = " ".join(filter(None, [f"uploaded {when}" if when else "uploaded", f"by {who}" if who else None]))
            sentence = (
                f"Reference model \"{meta.get('name')}\" ({str(meta.get('format')).upper()}, {added}), "
                "stored with this event log and checked as stored."
            )
        elif source == "request":
            sentence = "Reference model passed with this request, checked as passed."
        else:
            sentence = (
                "Reference model attached to this event log when it was built from a process "
                "recipe, checked as stored."
            )
        return {
            "model_source": "reference_model",
            "model": sentence,
            "model_name": meta.get("name") or ("Process recipe model" if source == "recipe" else None),
            "model_format": meta.get("format"),
        }
    sentence = (
        "No reference model is stored with this log, so it was checked against a model "
        "the Inductive Miner discovered from the same cases. Fitness near 100% is expected "
        "by construction and is no evidence of compliance."
    )
    if stored is not None:
        name = model_meta(stored).get("name") or "the stored reference model"
        sentence = (
            f"Checked against a model the Inductive Miner discovered from the same cases, as "
            f"asked, not against {name}. Fitness near 100% is expected by construction and is "
            "no evidence of compliance."
        )
    return {
        "model_source": "discovered_from_log",
        "model": sentence,
        "model_name": None,
        "model_format": None,
    }


# ─── What the UI shows about a stored model ──────────────────────────────────


def _net_parts(model: dict):
    """(place index, transitions as (label, inputs, outputs), initial, final)
    with markings as tuples of token counts."""
    places = [p["name"] for p in model.get("places", [])]
    index = {p: i for i, p in enumerate(places)}
    inputs: dict[str, list] = {t["name"]: [] for t in model.get("transitions", [])}
    outputs: dict[str, list] = {t["name"]: [] for t in model.get("transitions", [])}
    for a in model.get("arcs", []):
        if a["source"] in index and a["target"] in inputs:
            inputs[a["target"]].append((index[a["source"]], 1))
        elif a["source"] in outputs and a["target"] in index:
            outputs[a["source"]].append((index[a["target"]], 1))
    trans = [
        (normalize_label(t.get("label")), inputs[t["name"]], outputs[t["name"]])
        for t in model.get("transitions", [])
    ]

    def marking(raw) -> tuple:
        m = [0] * len(places)
        items = raw.items() if isinstance(raw, dict) else ((p, 1) for p in (raw or []))
        for p, n in items:
            if p in index and int(n) > 0:
                m[index[p]] = 1
        return tuple(m)

    return trans, marking(model.get("initial_marking")), marking(model.get("final_marking"))


def model_activities(model: dict) -> list[str]:
    return sorted({normalize_label(t.get("label")) for t in model.get("transitions", []) if normalize_label(t.get("label"))})


def model_graph(model: dict, max_states: int = MAX_GRAPH_STATES) -> dict:
    """Which activity can directly follow which in the model.

    Explores the reachable markings (with the last activity fired) up to
    ``max_states``. Silent transitions are passed through, so A then a
    silent step then B draws A to B. ``truncated`` is True when the model
    has more states than that; the edges found so far are still returned.
    """
    trans, start, final = _net_parts(model)
    edges: set[tuple[str, str]] = set()
    starts: set[str] = set()
    ends: set[str] = set()
    seen = {(start, None)}
    queue = deque(seen)
    truncated = False
    while queue:
        marking, last = queue.popleft()
        if marking == final and last is not None:
            ends.add(last)
        for label, ins, outs in trans:
            if any(marking[i] < w for i, w in ins):
                continue
            nxt = list(marking)
            for i, w in ins:
                nxt[i] -= w
            for i, w in outs:
                nxt[i] += w
            if label is not None:
                if last is None:
                    starts.add(label)
                else:
                    edges.add((last, label))
                state = (tuple(nxt), label)
            else:
                state = (tuple(nxt), last)
            if state in seen:
                continue
            if len(seen) >= max_states:
                truncated = True
                continue
            seen.add(state)
            queue.append(state)
    acts = model_activities(model)
    return {
        "nodes": [{"activity": a, "is_start": a in starts, "is_end": a in ends} for a in acts],
        "edges": [{"source": s, "target": t} for s, t in sorted(edges)],
        "truncated": truncated,
    }


def model_summary(model: dict, log_activities: set[str] | None = None) -> dict:
    """What the conformance page shows about a stored model, including the
    activities that don't match the log (the usual cause of low fitness on
    an uploaded model)."""
    meta = model_meta(model)
    acts = model_activities(model)
    silent = sum(1 for t in model.get("transitions", []) if not normalize_label(t.get("label")))
    out = {
        "name": meta.get("name") or ("Process recipe model" if meta.get("source") == "recipe" else None),
        "format": meta.get("format"),
        "source": meta.get("source"),
        "uploaded_at": meta.get("uploaded_at"),
        "uploaded_by": meta.get("uploaded_by"),
        "activities": acts,
        "visible_transitions": len(model.get("transitions", [])) - silent,
        "silent_transitions": silent,
        "places": len(model.get("places", [])),
    }
    if log_activities is not None:
        log_acts = {str(a) for a in log_activities}
        model_only = [a for a in acts if a not in log_acts]
        log_only = sorted(a for a in log_acts if a not in set(acts))
        by_lower: dict[str, list[str]] = {}
        for a in log_only:
            by_lower.setdefault(a.lower(), []).append(a)
        near = [
            {"model": a, "log": by_lower[a.lower()][0]}
            for a in model_only
            if a.lower() in by_lower
        ]
        out.update({
            "matched_activities": len(acts) - len(model_only),
            "model_activities_not_in_log": model_only,
            "log_activities_not_in_model": log_only,
            "case_mismatches": near,
        })
    return out


def log_overlay(graph: dict, df) -> dict:
    """Add how often the log runs each model activity and each model edge
    (``log_count``), and the log's directly-follows pairs the model has no
    edge for (``log_only_edges``, most frequent first, at most 50)."""
    from app.services.ingestion import ACTIVITY_COL, CASE_COL, TIMESTAMP_COL

    if df is None or df.empty:
        return {**graph, "log_only_edges": []}
    ordered = df[[CASE_COL, ACTIVITY_COL, TIMESTAMP_COL]].sort_values(
        [CASE_COL, TIMESTAMP_COL], kind="stable"
    )
    acts = ordered[ACTIVITY_COL].astype(str).to_numpy()
    cases = ordered[CASE_COL].to_numpy()
    same = cases[1:] == cases[:-1]
    pairs: dict[tuple[str, str], int] = {}
    for a, b in zip(acts[:-1][same], acts[1:][same]):
        pairs[(a, b)] = pairs.get((a, b), 0) + 1
    counts = ordered[ACTIVITY_COL].astype(str).value_counts().to_dict()
    model_edges = {(e["source"], e["target"]) for e in graph["edges"]}
    log_only = sorted(
        ((a, b, n) for (a, b), n in pairs.items() if (a, b) not in model_edges),
        key=lambda x: (-x[2], x[0], x[1]),
    )
    return {
        **graph,
        "nodes": [{**n, "log_count": int(counts.get(n["activity"], 0))} for n in graph["nodes"]],
        "edges": [{**e, "log_count": int(pairs.get((e["source"], e["target"]), 0))} for e in graph["edges"]],
        "log_only_edges": [{"source": a, "target": b, "log_count": int(n)} for a, b, n in log_only[:50]],
    }


def reference_model_info(model: dict | None, df=None) -> dict:
    """Everything ``GET /mining/reference-model/{id}`` returns."""
    base = {"stored": model is not None, "max_upload_bytes": MAX_MODEL_BYTES}
    if model is None:
        return base
    log_acts = None
    if df is not None and not df.empty:
        from app.services.ingestion import ACTIVITY_COL

        log_acts = set(df[ACTIVITY_COL].dropna().astype(str).unique())
    graph = log_overlay(model_graph(model), df)
    return {**base, **model_summary(model, log_acts), "graph": graph}
