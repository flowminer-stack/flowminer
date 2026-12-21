"""Footprints from a process tree equal footprints from its net's
reachability graph.

The app computes footprints of a discovered model from the Inductive Miner
tree, since the reachability graph of a tree with wide parallel blocks can
pass the 200k-marking limit (bpic2019 does). This checks the two agree
wherever the graph is small enough to build.
"""

import random

import pytest

from app.services.pm import conformance as C
from app.services.pm.discovery import convert_tree_to_petri_net, discover_process_tree_inductive
from app.services.pm.objects import Operator, ProcessTree

from . import logs

CASES = [(n, t) for n in logs.SMALL + ["sepsis"] for t in (0.0, 0.2)]


def _same(tree):
    net = convert_tree_to_petri_net(tree)
    try:
        by_net = C.footprints_from_net(*net)
    except ValueError:
        return None  # reachability graph too big for the reference side
    by_tree = C.footprints_from_tree(tree)
    for k in ("sequence", "parallel", "activities", "start_activities"):
        assert by_tree[k] == by_net[k], (k, str(tree))
    return net


@pytest.mark.parametrize("name,noise", CASES)
def test_tree_footprints_match_net(name, noise):
    df = logs.load(name)
    tree = discover_process_tree_inductive(df, noise)
    net = _same(tree)
    if net is None:
        pytest.skip("net reachability over the limit")
    per_net, fit_net = C.footprints_conformance(df, *net)
    per_tree, fit_tree = C.footprints_conformance_tree(df, tree)
    assert fit_tree == fit_net
    assert per_tree == per_net


@pytest.mark.parametrize("name", logs.SMALL + ["sepsis"])
def test_tree_footprints_match_net_on_sublogs(name):
    df = logs.load(name)
    cases = df["case:concept:name"].unique()
    rng = random.Random(7)
    checked = 0
    for _ in range(25):
        pick = set(rng.sample(list(cases), max(1, len(cases) // rng.choice([2, 4, 8, 16]))))
        sub = df[df["case:concept:name"].isin(pick)]
        for noise in (0.0, 0.3):
            if _same(discover_process_tree_inductive(sub, noise)) is not None:
                checked += 1
    assert checked > 0


def _random_tree(rng, depth, acts):
    if depth == 0 or rng.random() < 0.3:
        return ProcessTree(label=None if rng.random() < 0.15 else rng.choice(acts))
    op = rng.choice([Operator.SEQUENCE, Operator.XOR, Operator.PARALLEL, Operator.LOOP])
    n = 2 if op is Operator.LOOP else rng.randint(2, 3)
    t = ProcessTree(operator=op)
    for _ in range(n):
        c = _random_tree(rng, depth - 1, acts)
        c.parent = t
        t.children.append(c)
    return t


def test_tree_footprints_match_net_on_random_trees():
    rng = random.Random(11)
    acts = list("abcdefgh")
    checked = 0
    for _ in range(1500):
        # Distinct labels per tree: footprints from a tree with a repeated
        # label merge the two occurrences, as the net's do.
        tree = _random_tree(rng, 4, acts)
        if _same(tree) is not None:
            checked += 1
    assert checked > 1000
