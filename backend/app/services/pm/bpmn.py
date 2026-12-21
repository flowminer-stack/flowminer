"""BPMN: Petri net to BPMN, layout, BPMN 2.0 XML export and import, BPMN to
Petri net. Also PNML export.

Owner: discovery track. The graph algorithms (conversions, layout) are in
``rust_accel/src/discovery/bpmn.rs``; this module reads and writes XML.

Import takes an already parsed lxml element. Parse untrusted uploads with
entity resolution, DTDs and network access off, as
``app.services.reference_models._parse_xml`` does; nothing here parses bytes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from xml.sax.saxutils import escape, quoteattr

import flowminer_accel as _rs

from app.services.pm.objects import Marking, PetriNet, net_from_rust, net_to_rust

BPMN_NS = "http://www.omg.org/spec/BPMN/20100524/MODEL"

KINDS = ("start", "end", "task", "xor", "and", "or", "event")

# BPMN element (local name) -> node kind. Activities of every flavour are
# tasks; a sub-process or call activity counts as one task.
_ELEMENT_KIND = {
    "startEvent": "start",
    "endEvent": "end",
    "task": "task",
    "userTask": "task",
    "manualTask": "task",
    "serviceTask": "task",
    "scriptTask": "task",
    "businessRuleTask": "task",
    "sendTask": "task",
    "receiveTask": "task",
    "callActivity": "task",
    "subProcess": "task",
    "adHocSubProcess": "task",
    "transaction": "task",
    "exclusiveGateway": "xor",
    "eventBasedGateway": "xor",
    "complexGateway": "xor",
    "parallelGateway": "and",
    "inclusiveGateway": "or",
    "intermediateCatchEvent": "event",
    "intermediateThrowEvent": "event",
}

_KIND_ELEMENT = {
    "start": "startEvent",
    "end": "endEvent",
    "task": "task",
    "xor": "exclusiveGateway",
    "and": "parallelGateway",
    "or": "inclusiveGateway",
    "event": "intermediateThrowEvent",
}


@dataclass
class BpmnGraph:
    """A BPMN process as nodes and sequence flows.

    ``kinds[i]`` is one of :data:`KINDS`, ``names[i]`` the node's label,
    ``ids[i]`` its XML id; ``flows`` holds ``(source, target)`` node indices.
    ``bounds`` (x, y, w, h per node) and ``waypoints`` (per flow) are filled
    by :func:`layout`.
    """

    kinds: list[str] = field(default_factory=list)
    names: list[str] = field(default_factory=list)
    ids: list[str] = field(default_factory=list)
    flows: list[tuple[int, int]] = field(default_factory=list)
    bounds: list[tuple[float, float, float, float]] | None = None
    waypoints: list[list[tuple[float, float]]] | None = None

    def count(self, kind: str) -> int:
        return sum(1 for k in self.kinds if k == kind)


def convert_to_bpmn(net: PetriNet, im: Marking, fm: Marking) -> BpmnGraph:
    """BPMN graph of a Petri net, the same graph as pm4py's
    ``convert_to_bpmn``: tasks for visible transitions, exclusive gateways
    for places that branch or merge, parallel gateways for silent
    transitions and multi-place transitions."""
    d = _rs.petri_net_to_bpmn(net_to_rust(net, im, fm))
    kinds = list(d["kinds"])
    return BpmnGraph(
        kinds=kinds,
        names=list(d["names"]),
        ids=[f"{_KIND_ELEMENT[k]}_{i}" for i, k in enumerate(kinds)],
        flows=[tuple(f) for f in d["flows"]],
    )


def layout(graph: BpmnGraph) -> BpmnGraph:
    """Give every node bounds and every flow waypoints, left to right.
    Returns the same graph object."""
    bounds, waypoints = _rs.layout_bpmn(graph.kinds, graph.flows)
    graph.bounds = [tuple(b) for b in bounds]
    graph.waypoints = [[tuple(p) for p in w] for w in waypoints]
    return graph


def _num(x: float) -> str:
    return f"{x:.1f}"


def to_xml(graph: BpmnGraph, process_id: str = "process") -> str:
    """BPMN 2.0 XML with a BPMN DI diagram (lays the graph out first when it
    has no layout), readable by bpmn.io, Camunda Modeler, Signavio and
    pm4py."""
    if graph.bounds is None or graph.waypoints is None:
        layout(graph)
    incoming: list[list[str]] = [[] for _ in graph.kinds]
    outgoing: list[list[str]] = [[] for _ in graph.kinds]
    flow_ids = [f"flow_{i}" for i in range(len(graph.flows))]
    for fid, (a, b) in zip(flow_ids, graph.flows):
        outgoing[a].append(fid)
        incoming[b].append(fid)

    out = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<bpmn:definitions xmlns:bpmn="http://www.omg.org/spec/BPMN/20100524/MODEL" '
        'xmlns:bpmndi="http://www.omg.org/spec/BPMN/20100524/DI" '
        'xmlns:dc="http://www.omg.org/spec/DD/20100524/DC" '
        'xmlns:di="http://www.omg.org/spec/DD/20100524/DI" '
        'id="definitions" targetNamespace="http://flowminer.io/bpmn" exporter="FlowMiner">',
        f'  <bpmn:process id={quoteattr(process_id)} isExecutable="false">',
    ]
    for i, kind in enumerate(graph.kinds):
        tag = _KIND_ELEMENT[kind]
        attrs = f"id={quoteattr(graph.ids[i])}"
        if graph.names[i]:
            attrs += f" name={quoteattr(graph.names[i])}"
        if kind in ("xor", "and", "or"):
            n_in, n_out = len(incoming[i]), len(outgoing[i])
            direction = "Diverging" if n_in <= 1 < n_out else "Converging" if n_out <= 1 < n_in else "Mixed" if n_in > 1 else "Unspecified"
            attrs += f' gatewayDirection="{direction}"'
        children = [f"      <bpmn:incoming>{f}</bpmn:incoming>" for f in incoming[i]]
        children += [f"      <bpmn:outgoing>{f}</bpmn:outgoing>" for f in outgoing[i]]
        if children:
            out.append(f"    <bpmn:{tag} {attrs}>")
            out.extend(children)
            out.append(f"    </bpmn:{tag}>")
        else:
            out.append(f"    <bpmn:{tag} {attrs}/>")
    for fid, (a, b) in zip(flow_ids, graph.flows):
        out.append(
            f'    <bpmn:sequenceFlow id="{fid}" sourceRef={quoteattr(graph.ids[a])} targetRef={quoteattr(graph.ids[b])}/>'
        )
    out.append("  </bpmn:process>")
    out.append('  <bpmndi:BPMNDiagram id="diagram">')
    out.append(f'    <bpmndi:BPMNPlane id="plane" bpmnElement={quoteattr(process_id)}>')
    for i in range(len(graph.kinds)):
        x, y, w, h = graph.bounds[i]
        out.append(f'      <bpmndi:BPMNShape id="{escape(graph.ids[i])}_di" bpmnElement={quoteattr(graph.ids[i])}>')
        out.append(f'        <dc:Bounds x="{_num(x)}" y="{_num(y)}" width="{_num(w)}" height="{_num(h)}"/>')
        out.append("      </bpmndi:BPMNShape>")
    for fid, pts in zip(flow_ids, graph.waypoints):
        out.append(f'      <bpmndi:BPMNEdge id="{fid}_di" bpmnElement="{fid}">')
        out.extend(f'        <di:waypoint x="{_num(px)}" y="{_num(py)}"/>' for px, py in pts)
        out.append("      </bpmndi:BPMNEdge>")
    out.append("    </bpmndi:BPMNPlane>")
    out.append("  </bpmndi:BPMNDiagram>")
    out.append("</bpmn:definitions>")
    return "\n".join(out) + "\n"


def _local(tag) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def from_xml_root(root, process=None) -> BpmnGraph:
    """Read a BPMN graph from a parsed ``<definitions>`` element (lxml or
    ElementTree). Uses ``process`` when given, else the first ``<process>``
    with content. Elements that carry no control flow are skipped; a flow
    whose ends are not nodes of the process is dropped."""
    if process is None:
        processes = [el for el in root if _local(el.tag) == "process"]
        process = next((p for p in processes if len(p)), processes[0] if processes else None)
    if process is None:
        raise ValueError("The BPMN file holds no <process>.")
    graph = BpmnGraph()
    index: dict[str, int] = {}
    pending: list[tuple[str, str]] = []
    for el in process:
        name = _local(el.tag)
        kind = _ELEMENT_KIND.get(name)
        if kind is not None:
            node_id = el.get("id") or f"_node{len(graph.ids)}"
            index[node_id] = len(graph.kinds)
            graph.kinds.append(kind)
            graph.names.append(el.get("name") or "")
            graph.ids.append(node_id)
        elif name == "sequenceFlow":
            pending.append((el.get("sourceRef") or "", el.get("targetRef") or ""))
    graph.flows = [(index[a], index[b]) for a, b in pending if a in index and b in index]
    return graph


def convert_to_petri_net(graph: BpmnGraph) -> tuple[PetriNet, Marking, Marking]:
    """Petri net of a BPMN graph, isomorphic to pm4py's
    ``convert_to_petri_net`` for the same BPMN. Initial marking on
    ``source``, final on ``sink``; tasks are the labelled transitions."""
    return net_from_rust(_rs.bpmn_to_petri_net(graph.kinds, graph.names, graph.flows), "bpmn_net")


# ── PNML ─────────────────────────────────────────────────────────────


def to_pnml(net: PetriNet, im: Marking, fm: Marking, net_id: str = "net") -> str:
    """PNML (core model) text in the layout pm4py's ``write_pnml`` writes:
    silent transitions carry ProM's ``$invisible$`` marker and the final
    marking sits in ``<finalmarkings>``. Ids are made unique and XML-safe."""
    ids: dict[object, str] = {}
    used: set[str] = set()

    def ident(obj, base: str) -> str:
        if obj not in ids:
            cand = str(base) or "n"
            k = 1
            while cand in used:
                k += 1
                cand = f"{base}_{k}"
            used.add(cand)
            ids[obj] = cand
        return ids[obj]

    places = sorted(net.places, key=lambda p: str(p.name))
    transitions = sorted(net.transitions, key=lambda t: str(t.name))
    out = [
        "<?xml version='1.0' encoding='UTF-8'?>",
        "<pnml>",
        f'  <net id={quoteattr(net_id)} type="http://www.pnml.org/version-2009/grammar/pnmlcoremodel">',
        f"    <name>\n      <text>{escape(net_id)}</text>\n    </name>",
        '    <page id="n0">',
    ]
    for p in places:
        pid = ident(p, str(p.name))
        out.append(f"      <place id={quoteattr(pid)}>")
        out.append(f"        <name>\n          <text>{escape(str(p.name))}</text>\n        </name>")
        if im.get(p, 0):
            out.append(f"        <initialMarking>\n          <text>{int(im[p])}</text>\n        </initialMarking>")
        out.append("      </place>")
    for t in transitions:
        tid = ident(t, str(t.name))
        shown = t.label if t.label is not None else str(t.name)
        out.append(f"      <transition id={quoteattr(tid)}>")
        out.append(f"        <name>\n          <text>{escape(str(shown))}</text>\n        </name>")
        if t.label is None:
            out.append(
                f'        <toolspecific tool="ProM" version="6.4" activity="$invisible$" localNodeID={quoteattr(tid)}/>'
            )
        out.append("      </transition>")
    arcs = sorted(net.arcs, key=lambda a: (ids[a.source], ids[a.target]))
    for i, a in enumerate(arcs):
        weight = int(getattr(a, "weight", 1) or 1)
        line = f'      <arc id="arc{i}" source={quoteattr(ids[a.source])} target={quoteattr(ids[a.target])}'
        if weight != 1:
            out.append(line + ">")
            out.append(f"        <inscription>\n          <text>{weight}</text>\n        </inscription>")
            out.append("      </arc>")
        else:
            out.append(line + "/>")
    out.append("    </page>")
    out.append("    <finalmarkings>\n      <marking>")
    for p in places:
        if fm.get(p, 0):
            out.append(f"        <place idref={quoteattr(ids[p])}>\n          <text>{int(fm[p])}</text>\n        </place>")
    out.append("      </marking>\n    </finalmarkings>")
    out.append("  </net>")
    out.append("</pnml>")
    return "\n".join(out) + "\n"
