"""Parity of app.services.pm.bpmn with pm4py 2.7.22.4: Petri net to BPMN,
BPMN to Petri net, XML export and import, PNML export.

BPMN graphs compare by a name-free structural signature (node kinds, task
labels, flows), Petri nets by ``net_signature``.
"""

from __future__ import annotations

import random

import pytest
from lxml import etree

from tests.pm_parity import logs
from tests.pm_parity.oracle import net_from_pm4py, net_signature, pm4py, tree_from_pm4py

from app.services.pm import bpmn as B
from app.services.pm import discovery as D

LOGS = logs.SMALL + ["sepsis"]


def _pm_kind(node) -> str:
    name = type(node).__name__
    for suffix, kind in (
        ("StartEvent", "start"),
        ("EndEvent", "end"),
        ("Task", "task"),
        ("ExclusiveGateway", "xor"),
        ("ParallelGateway", "and"),
        ("InclusiveGateway", "or"),
    ):
        if name.endswith(suffix):
            return kind
    return "event"


def _pm_graph(bpmn):
    nodes = list(bpmn.get_nodes())
    idx = {n: i for i, n in enumerate(nodes)}
    flows = [(idx[f.get_source()], idx[f.get_target()]) for f in bpmn.get_flows()]
    return [_pm_kind(n) for n in nodes], [n.get_name() for n in nodes], flows


def graph_signature(kinds, names, flows):
    n = len(kinds)
    colour = [repr((kinds[i], names[i] if kinds[i] == "task" else "")) for i in range(n)]
    for _ in range(n):
        new = [
            repr((colour[i], sorted(colour[b] for a, b in flows if a == i), sorted(colour[a] for a, b in flows if b == i)))
            for i in range(n)
        ]
        done = len(set(new)) == len(set(colour))
        colour = new
        if done:
            break
    return sorted(colour)


def _random_trees(n, seed):
    rng = random.Random(seed)

    def tree(depth):
        if depth == 0 or rng.random() < 0.3:
            return "tau" if rng.random() < 0.15 else repr(rng.choice("abcdefgh"))
        op = rng.choice(["->", "X", "+", "*"])
        return op + "(" + ",".join(tree(depth - 1) for _ in range(2 if op == "*" else rng.randint(2, 3))) + ")"

    return [tree(3) for _ in range(n)]


def _nets():
    from pm4py.objects.process_tree.utils.generic import parse

    out = [(f"log:{n}", D.discover_petri_net_inductive(logs.load(n), 0.2)) for n in LOGS]
    out += [(t, D.convert_tree_to_petri_net(tree_from_pm4py(parse(t)))) for t in _random_trees(120, 3)]
    return out


NETS = _nets()


@pytest.mark.parametrize("name,net", NETS, ids=[n for n, _ in NETS])
def test_net_to_bpmn_matches(name, net):
    from app.services.pm.objects import net_to_rust  # noqa: F401  (shape used by B)
    from tests.pm_parity.oracle import net_to_pm4py

    expected = pm4py.convert_to_bpmn(*net_to_pm4py(*net))
    ours = B.convert_to_bpmn(*net)
    assert graph_signature(ours.kinds, ours.names, ours.flows) == graph_signature(*_pm_graph(expected))


@pytest.mark.parametrize("name,net", NETS, ids=[n for n, _ in NETS])
def test_bpmn_to_net_matches(name, net):
    from tests.pm_parity.oracle import net_to_pm4py

    expected = net_from_pm4py(*pm4py.convert_to_petri_net(pm4py.convert_to_bpmn(*net_to_pm4py(*net))))
    assert net_signature(*B.convert_to_petri_net(B.convert_to_bpmn(*net))) == net_signature(*expected)


@pytest.mark.parametrize("name", LOGS)
def test_exported_xml_reads_back_in_pm4py(name):
    """What the export endpoint writes: pm4py's importer reads it and gets
    the same model, and every node and flow has diagram information."""
    from pm4py.objects.bpmn.importer.variants.lxml import import_xml_tree_from_root

    net = D.discover_petri_net_inductive(logs.load(name))
    graph = B.layout(B.convert_to_bpmn(*net))
    xml = B.to_xml(graph)
    root = etree.fromstring(xml.encode())
    pm_graph = import_xml_tree_from_root(root)
    assert graph_signature(*_pm_graph(pm_graph)) == graph_signature(graph.kinds, graph.names, graph.flows)
    assert net_signature(*net_from_pm4py(*pm4py.convert_to_petri_net(pm_graph))) == net_signature(
        *B.convert_to_petri_net(B.from_xml_root(root))
    )
    ns = {"bpmndi": "http://www.omg.org/spec/BPMN/20100524/DI"}
    shapes = root.findall(".//bpmndi:BPMNShape", ns)
    edges = root.findall(".//bpmndi:BPMNEdge", ns)
    assert len(shapes) == len(graph.kinds) and len(edges) == len(graph.flows)
    # tasks are wide enough for a label and no two shapes overlap
    for i, (x, y, w, h) in enumerate(graph.bounds):
        if graph.kinds[i] == "task":
            assert w >= 100 and h >= 60
    boxes = sorted(graph.bounds)
    for a, b in zip(boxes, boxes[1:]):
        ax, ay, aw, ah = a
        bx, by, bw, bh = b
        assert bx >= ax + aw or by >= ay + ah or ay >= by + bh


_H = '<?xml version="1.0"?><definitions xmlns="http://www.omg.org/spec/BPMN/20100524/MODEL"><process id="p">'
_T = "</process></definitions>"


def _flows(*pairs):
    return "".join(f'<sequenceFlow id="f{i}" sourceRef="{a}" targetRef="{b}"/>' for i, (a, b) in enumerate(pairs))


IMPORT_CASES = {
    "inclusive": '<startEvent id="s"/><inclusiveGateway id="g1"/><task id="a" name="A"/><task id="b" name="B"/>'
    '<inclusiveGateway id="g2"/><userTask id="u" name="U"/><endEvent id="e"/>'
    + _flows(("s", "g1"), ("g1", "a"), ("g1", "b"), ("a", "g2"), ("b", "g2"), ("g2", "u"), ("u", "e")),
    "inclusive-long-branch": '<startEvent id="s"/><inclusiveGateway id="g1"/><task id="a" name="A"/>'
    '<task id="a2" name="A2"/><task id="b" name="B"/><task id="c" name="C"/><inclusiveGateway id="g2"/><endEvent id="e"/>'
    + _flows(("s", "g1"), ("g1", "a"), ("a", "a2"), ("a2", "g2"), ("g1", "b"), ("g1", "c"), ("b", "g2"), ("c", "g2"), ("g2", "e")),
    "task-with-two-outgoing-flows": '<startEvent id="s"/><task id="a" name="A"/><task id="b" name="B"/>'
    '<task id="c" name="C"/><endEvent id="e"/>' + _flows(("s", "a"), ("a", "b"), ("a", "c"), ("b", "e"), ("c", "e")),
    "parallel": '<startEvent id="s"/><parallelGateway id="g1"/><task id="a" name="A"/><serviceTask id="b" name="B"/>'
    '<parallelGateway id="g2"/><endEvent id="e"/>'
    + _flows(("s", "g1"), ("g1", "a"), ("g1", "b"), ("a", "g2"), ("b", "g2"), ("g2", "e")),
    "loop": '<startEvent id="s"/><exclusiveGateway id="g1"/><task id="a" name="A"/><exclusiveGateway id="g2"/>'
    '<endEvent id="e"/>' + _flows(("s", "g1"), ("g1", "a"), ("a", "g2"), ("g2", "g1"), ("g2", "e")),
    "two-starts": '<startEvent id="s"/><startEvent id="s2"/><task id="a" name="A"/><task id="b" name="B"/>'
    '<endEvent id="e"/><endEvent id="e2"/>' + _flows(("s", "a"), ("s2", "b"), ("a", "e"), ("b", "e2")),
}


@pytest.mark.parametrize("case", IMPORT_CASES)
def test_bpmn_import_matches(case):
    from pm4py.objects.bpmn.importer.variants.lxml import import_xml_tree_from_root

    root = etree.fromstring((_H + IMPORT_CASES[case] + _T).encode())
    expected = net_from_pm4py(*pm4py.convert_to_petri_net(import_xml_tree_from_root(root)))
    assert net_signature(*B.convert_to_petri_net(B.from_xml_root(root))) == net_signature(*expected)


def test_intermediate_event_is_a_silent_step():
    """Deliberate difference. pm4py's importer drops intermediate events and
    leaves their flows dangling, so A can never reach B and the model has
    no way to the end. We keep the event as a silent step: the only trace
    is <A, B>."""
    from app.services.pm.objects import preset, postset

    root = etree.fromstring(
        (
            _H
            + '<startEvent id="s"/><task id="a" name="A"/><intermediateCatchEvent id="ie"/><task id="b" name="B"/>'
            '<endEvent id="e"/>' + _flows(("s", "a"), ("a", "ie"), ("ie", "b"), ("b", "e"))
            + _T
        ).encode()
    )
    net, im, fm = B.convert_to_petri_net(B.from_xml_root(root))
    a = next(t for t in net.transitions if t.label == "A")
    b = next(t for t in net.transitions if t.label == "B")
    after_a = postset(a)
    reach = set(after_a)
    for t in net.transitions:
        if t.label is None and preset(t) <= after_a:
            reach |= postset(t)
    assert preset(b) <= reach
    assert postset(b) == set(fm)


@pytest.mark.parametrize("name", LOGS)
def test_pnml_reads_back(name, tmp_path):
    from app.services import reference_models as rm

    net = D.discover_petri_net_inductive(logs.load(name), 0.2)
    text = B.to_pnml(*net)
    path = tmp_path / "m.pnml"
    path.write_text(text, encoding="utf-8")
    assert net_signature(*net_from_pm4py(*pm4py.read_pnml(str(path)))) == net_signature(*net)
    model = rm.import_pnml(text.encode())
    assert len(model["transitions"]) == len(net[0].transitions)
    assert sorted(t["label"] for t in model["transitions"] if t["label"]) == sorted(
        t.label for t in net[0].transitions if t.label
    )
