"""Test-only bridge to pm4py, the parity oracle.

pm4py is a dev dependency. App code must never import it; these helpers
convert between pm4py objects and ``app.services.pm.objects`` so a parity
test can run the same input through both and compare.
"""

from __future__ import annotations

import pytest

pm4py = pytest.importorskip("pm4py")

from app.services.pm.objects import (  # noqa: E402
    Marking,
    Operator,
    PetriNet,
    ProcessTree,
    add_arc_from_to,
)

KEYS = dict(
    case_id_key="case:concept:name",
    activity_key="concept:name",
    timestamp_key="time:timestamp",
)


def net_from_pm4py(net, im, fm):
    """pm4py (net, im, fm) -> our (net, im, fm), keeping names and labels."""
    ours = PetriNet(net.name)
    pmap = {}
    for p in net.places:
        q = PetriNet.Place(p.name)
        ours.places.add(q)
        pmap[p] = q
    tmap = {}
    for t in net.transitions:
        u = PetriNet.Transition(t.name, t.label)
        ours.transitions.add(u)
        tmap[t] = u
    for a in net.arcs:
        src = pmap.get(a.source) or tmap[a.source]
        tgt = pmap.get(a.target) or tmap[a.target]
        add_arc_from_to(src, tgt, ours, a.weight)
    return ours, Marking({pmap[p]: n for p, n in im.items()}), Marking({pmap[p]: n for p, n in fm.items()})


def net_to_pm4py(net, im, fm):
    """Our (net, im, fm) -> pm4py objects, for feeding our models to pm4py."""
    from pm4py.objects.petri_net.obj import Marking as PM, PetriNet as PN
    from pm4py.objects.petri_net.utils.petri_utils import add_arc_from_to as pm_arc

    out = PN(net.name)
    pmap = {}
    for p in net.places:
        q = PN.Place(p.name)
        out.places.add(q)
        pmap[p] = q
    tmap = {}
    for t in net.transitions:
        u = PN.Transition(t.name, t.label)
        out.transitions.add(u)
        tmap[t] = u
    for a in net.arcs:
        src = pmap.get(a.source) or tmap[a.source]
        tgt = pmap.get(a.target) or tmap[a.target]
        pm_arc(src, tgt, out, a.weight)
    return out, PM({pmap[p]: n for p, n in im.items()}), PM({pmap[p]: n for p, n in fm.items()})


def tree_from_pm4py(tree, parent=None) -> ProcessTree:
    op = Operator(tree.operator.value) if tree.operator is not None else None
    ours = ProcessTree(operator=op, parent=parent, label=tree.label)
    ours.children = [tree_from_pm4py(c, ours) for c in tree.children]
    return ours


def net_signature(net, im, fm):
    """Name-independent structural fingerprint of a net, for parity checks
    where pm4py uses random names (uuid4 transition names).

    Iteratively refines node colours (Weisfeiler-Lehman style) from labels
    and markings; two isomorphic nets give the same signature.
    """
    nodes = list(net.places) + list(net.transitions)
    is_place = {n: n in net.places for n in nodes}
    colour = {}
    for n in nodes:
        if is_place[n]:
            colour[n] = ("P", im.get(n, 0), fm.get(n, 0))
        else:
            colour[n] = ("T", n.label)
    for _ in range(len(nodes)):
        new = {}
        for n in nodes:
            ins = tuple(sorted(repr((colour[a.source], a.weight)) for a in n.in_arcs))
            outs = tuple(sorted(repr((colour[a.target], a.weight)) for a in n.out_arcs))
            new[n] = repr((colour[n], ins, outs))
        if len(set(new.values())) == len(set(colour.values())):
            colour = new
            break
        colour = new
    return sorted(repr(colour[n]) for n in nodes)
