"""Process-model objects used across FlowMiner.

These replace the pm4py object classes. The attribute names match the ones
the app already reads (``net.places``, ``t.label``, ``arc.source``,
``tree.operator``...), so code that walked a pm4py net walks these the same
way. The algorithms that build and consume them live in the Rust crate
``flowminer_accel``; this module only holds the data.

Places, transitions and arcs hash by identity, like pm4py's, so two places
with the same name are still two places.
"""

from __future__ import annotations

from collections import Counter
from enum import Enum


class Marking(Counter):
    """Tokens per place. A ``Counter`` keyed by ``PetriNet.Place``."""

    def __hash__(self):  # markings are used as dict keys during search
        return hash(frozenset((p, n) for p, n in self.items() if n))

    def __eq__(self, other):
        if not isinstance(other, Marking):
            return NotImplemented
        return {p: n for p, n in self.items() if n} == {p: n for p, n in other.items() if n}

    def __repr__(self):
        items = sorted(f"{p.name}:{n}" for p, n in self.items() if n)
        return "[" + ", ".join(items) + "]"


class PetriNet:
    """A labelled place/transition net. Silent transitions have ``label=None``."""

    class Place:
        __slots__ = ("name", "in_arcs", "out_arcs", "properties")

        def __init__(self, name, in_arcs=None, out_arcs=None, properties=None):
            self.name = name
            self.in_arcs = set(in_arcs or ())
            self.out_arcs = set(out_arcs or ())
            self.properties = dict(properties or {})

        def __repr__(self):
            return str(self.name)

    class Transition:
        __slots__ = ("name", "label", "in_arcs", "out_arcs", "properties")

        def __init__(self, name, label=None, in_arcs=None, out_arcs=None, properties=None):
            self.name = name
            self.label = label
            self.in_arcs = set(in_arcs or ())
            self.out_arcs = set(out_arcs or ())
            self.properties = dict(properties or {})

        def __repr__(self):
            return f"({self.name}, {self.label!r})"

    class Arc:
        __slots__ = ("source", "target", "weight", "properties")

        def __init__(self, source, target, weight=1, properties=None):
            self.source = source
            self.target = target
            self.weight = weight
            self.properties = dict(properties or {})

        def __repr__(self):
            return f"{self.source!r}->{self.target!r}"

    def __init__(self, name: str = "", places=None, transitions=None, arcs=None, properties=None):
        self.name = name
        self.places = set(places or ())
        self.transitions = set(transitions or ())
        self.arcs = set(arcs or ())
        self.properties = dict(properties or {})

    def __repr__(self):
        return f"PetriNet({self.name!r}, {len(self.places)} places, {len(self.transitions)} transitions)"


def add_arc_from_to(source, target, net: PetriNet, weight: int = 1) -> PetriNet.Arc:
    arc = PetriNet.Arc(source, target, weight)
    net.arcs.add(arc)
    source.out_arcs.add(arc)
    target.in_arcs.add(arc)
    return arc


def remove_arc(net: PetriNet, arc: PetriNet.Arc) -> None:
    net.arcs.discard(arc)
    arc.source.out_arcs.discard(arc)
    arc.target.in_arcs.discard(arc)


def remove_place(net: PetriNet, place: PetriNet.Place) -> None:
    for arc in list(place.in_arcs) + list(place.out_arcs):
        remove_arc(net, arc)
    net.places.discard(place)


def remove_transition(net: PetriNet, trans: PetriNet.Transition) -> None:
    for arc in list(trans.in_arcs) + list(trans.out_arcs):
        remove_arc(net, arc)
    net.transitions.discard(trans)


def preset(node) -> set:
    return {a.source for a in node.in_arcs}


def postset(node) -> set:
    return {a.target for a in node.out_arcs}


# ── process trees ────────────────────────────────────────────────────


class Operator(Enum):
    SEQUENCE = "->"
    XOR = "X"
    PARALLEL = "+"
    LOOP = "*"
    OR = "O"
    INTERLEAVING = "<>"

    def __str__(self):
        return self.value


class ProcessTree:
    """A process tree node. A leaf has ``operator=None``; a leaf with
    ``label=None`` is a silent step (tau)."""

    __slots__ = ("operator", "parent", "children", "label", "properties")

    def __init__(self, operator: Operator | None = None, parent=None, children=None, label=None):
        self.operator = operator
        self.parent = parent
        self.children = list(children or [])
        self.label = label
        self.properties = {}

    def __repr__(self):
        return to_string(self)


def to_string(tree: ProcessTree) -> str:
    """Canonical text form, e.g. ``->( 'a', X( 'b', tau ) )``."""
    if tree.operator is None:
        return "tau" if tree.label is None else "'" + str(tree.label).replace("'", "\\'") + "'"
    return f"{tree.operator.value}( " + ", ".join(to_string(c) for c in tree.children) + " )"


def tree_from_nested(node, parent: ProcessTree | None = None) -> ProcessTree:
    """Build a ``ProcessTree`` from the nested form the Rust miner returns:
    ``str`` is an activity, ``None`` is tau, ``(symbol, [children])`` an operator."""
    if node is None:
        return ProcessTree(parent=parent)
    if isinstance(node, str):
        return ProcessTree(parent=parent, label=node)
    sym, kids = node
    t = ProcessTree(operator=Operator(sym), parent=parent)
    t.children = [tree_from_nested(k, t) for k in kids]
    return t


def tree_to_nested(tree: ProcessTree):
    """Inverse of :func:`tree_from_nested`, the form passed into Rust."""
    if tree.operator is None:
        return tree.label
    return (tree.operator.value, [tree_to_nested(c) for c in tree.children])


# ── Rust interchange ─────────────────────────────────────────────────


def net_to_rust(net: PetriNet, im: Marking, fm: Marking) -> dict:
    """Serialise a net for the Rust functions.

    Place and transition indices follow a sorted-by-name order, so the same
    net always serialises the same way and Rust results are deterministic.
    Labels use ``None`` for silent transitions.
    """
    places = sorted(net.places, key=lambda p: str(p.name))
    p_idx = {p: i for i, p in enumerate(places)}
    transitions = sorted(net.transitions, key=lambda t: str(t.name))
    return {
        "places": [str(p.name) for p in places],
        "transitions": [
            {
                "name": str(t.name),
                "label": t.label,
                "inputs": sorted((p_idx[a.source], int(a.weight)) for a in t.in_arcs),
                "outputs": sorted((p_idx[a.target], int(a.weight)) for a in t.out_arcs),
            }
            for t in transitions
        ],
        "initial_marking": sorted((p_idx[p], int(n)) for p, n in im.items() if n),
        "final_marking": sorted((p_idx[p], int(n)) for p, n in fm.items() if n),
        "_place_objs": places,
        "_trans_objs": transitions,
    }


def net_from_rust(d: dict, name: str = "net") -> tuple[PetriNet, Marking, Marking]:
    """Build ``(net, im, fm)`` from the dict shape the Rust functions return:

    ``{"places": [name...], "transitions": [{"name", "label", "inputs", "outputs"}...],
    "initial_marking": [(place_idx, n)...], "final_marking": [...]}`` where
    ``inputs``/``outputs`` are ``(place_idx, weight)`` pairs (a bare int
    means weight 1).
    """
    net = PetriNet(name)
    places = [PetriNet.Place(n) for n in d["places"]]
    net.places.update(places)

    def _pairs(xs):
        for x in xs:
            yield (x, 1) if isinstance(x, int) else (x[0], x[1])

    for t in d["transitions"]:
        tr = PetriNet.Transition(t["name"], t.get("label"))
        net.transitions.add(tr)
        for pi, w in _pairs(t.get("inputs", ())):
            add_arc_from_to(places[pi], tr, net, w)
        for pi, w in _pairs(t.get("outputs", ())):
            add_arc_from_to(tr, places[pi], net, w)
    im, fm = Marking(), Marking()
    for pi, n in _pairs(d.get("initial_marking", ())):
        im[places[pi]] = n
    for pi, n in _pairs(d.get("final_marking", ())):
        fm[places[pi]] = n
    return net, im, fm
