"""Parity of app.services.pm.discovery with pm4py 2.7.22.4.

Trees compare as strings after pm4py's own fold and tree_sort (ours
reproduces both). Nets compare with ``net_signature`` because pm4py names
visible transitions with random uuids.
"""

from __future__ import annotations

import random

import pandas as pd
import pytest

from tests.pm_parity import logs
from tests.pm_parity.oracle import KEYS, net_from_pm4py, net_signature, pm4py, tree_from_pm4py

from app.services.pm import discovery as D
from app.services.pm.objects import to_string

LOGS = logs.SMALL + ["sepsis"]
THRESHOLDS = [0.0, 0.1, 0.2, 0.5]


def _pm_tree_string(tree) -> str:
    # pm4py prints a root leaf without quotes; go through our printer.
    return to_string(tree_from_pm4py(tree))


@pytest.mark.parametrize("name", LOGS)
@pytest.mark.parametrize("noise", THRESHOLDS)
def test_inductive_tree_matches(name, noise):
    df = logs.load(name)
    expected = pm4py.discover_process_tree_inductive(df.copy(), noise_threshold=noise, **KEYS)
    assert to_string(D.discover_process_tree_inductive(df, noise)) == _pm_tree_string(expected)


@pytest.mark.parametrize("name", LOGS)
@pytest.mark.parametrize("noise", THRESHOLDS)
def test_inductive_net_is_isomorphic(name, noise):
    df = logs.load(name)
    expected = net_from_pm4py(*pm4py.discover_petri_net_inductive(df.copy(), noise_threshold=noise, **KEYS))
    assert net_signature(*D.discover_petri_net_inductive(df, noise)) == net_signature(*expected)


# ── random trees: fold, tree_sort and the tree to net conversion ─────


def _random_tree(depth, rng):
    if depth == 0 or rng.random() < 0.3:
        return "tau" if rng.random() < 0.15 else repr(rng.choice("abcdefgh"))
    op = rng.choice(["->", "X", "+", "*"])
    n = 2 if op == "*" else rng.randint(1 if rng.random() < 0.1 else 2, 3)
    if op == "*" and rng.random() < 0.1:
        n = 3
    return op + "(" + ",".join(_random_tree(depth - 1, rng) for _ in range(n)) + ")"


def _random_trees(n, seed):
    rng = random.Random(seed)
    return [_random_tree(3, rng) for _ in range(n)]


@pytest.mark.parametrize("text", _random_trees(150, 7))
def test_fold_and_sort_match(text):
    from pm4py.objects.process_tree.utils.generic import fold, parse, tree_sort

    expected = fold(parse(text))
    tree_sort(expected)
    ours = D.fold(tree_from_pm4py(parse(text)))
    D.tree_sort(ours)
    assert to_string(ours) == _pm_tree_string(expected)


@pytest.mark.parametrize("text", _random_trees(150, 11))
def test_tree_to_net_is_isomorphic(text):
    """Unfolded trees too: the silent steps pm4py adds next to source and
    sink depend on where loops sit, and the shape must follow."""
    from pm4py.objects.process_tree.utils.generic import parse

    expected = net_from_pm4py(*pm4py.convert_to_petri_net(parse(text)))
    ours = D.convert_tree_to_petri_net(tree_from_pm4py(parse(text)))
    assert net_signature(*ours) == net_signature(*expected)


# ── Alpha, Heuristics, start/end ─────────────────────────────────────


@pytest.mark.parametrize("name", LOGS)
def test_alpha_net_is_isomorphic(name):
    df = logs.load(name)
    expected = net_from_pm4py(*pm4py.discover_petri_net_alpha(df.copy(), **KEYS))
    assert net_signature(*D.discover_petri_net_alpha(df)) == net_signature(*expected)


def generated_log(seed: int) -> pd.DataFrame:
    """A log played out from a random process tree, with some noise:
    choices, concurrency, loops, skipped and inserted events."""
    rng = random.Random(seed)
    acts = list("abcdefghijkl")[: rng.randint(4, 12)]

    def tree(depth):
        if depth == 0 or rng.random() < 0.3:
            return None if rng.random() < 0.1 else rng.choice(acts)
        op = rng.choice(["->", "X", "+", "*", "->"])
        return (op, [tree(depth - 1) for _ in range(2 if op == "*" else rng.randint(2, 3))])

    def play(node):
        if node is None:
            return []
        if isinstance(node, str):
            return [node]
        op, ch = node
        if op == "->":
            return [x for c in ch for x in play(c)]
        if op == "X":
            return play(rng.choice(ch))
        if op == "*":
            out = play(ch[0])
            while rng.random() < 0.4 and len(out) < 30:
                out += play(ch[1]) + play(ch[0])
            return out
        seqs = [play(c) for c in ch]
        out = []
        while any(seqs):
            s = rng.choice([s for s in seqs if s])
            out.append(s.pop(0))
        return out

    model = tree(4)
    noise = rng.choice([0, 0.02, 0.1])
    rows = []
    t0 = pd.Timestamp("2020-01-01", tz="UTC")
    for c in range(rng.randint(20, 300)):
        t = play(model)
        if t and rng.random() < noise:
            i = rng.randrange(len(t))
            if rng.random() < 0.5:
                t.pop(i)
            else:
                t.insert(i, rng.choice(acts))
        rows += [(f"c{c}", a, t0 + pd.Timedelta(minutes=i)) for i, a in enumerate(t)]
    return pd.DataFrame(rows, columns=[KEYS["case_id_key"], KEYS["activity_key"], KEYS["timestamp_key"]])


@pytest.mark.parametrize("name", LOGS)
@pytest.mark.parametrize("threshold", [0.5, 0.8, 0.95])
def test_heuristics_net_is_isomorphic(name, threshold):
    df = logs.load(name)
    expected = net_from_pm4py(*pm4py.discover_petri_net_heuristics(df.copy(), dependency_threshold=threshold, **KEYS))
    assert net_signature(*D.discover_petri_net_heuristics(df, threshold)) == net_signature(*expected)


@pytest.mark.parametrize("seed", range(80))
def test_heuristics_net_on_generated_logs(seed):
    """Generated logs reach the corners the bundled ones don't: length-two
    loops, activities left without connections, overlapping AND bindings."""
    df = generated_log(seed)
    if df.empty:
        pytest.skip("empty log")
    for threshold in (0.5, 0.9):
        expected = net_from_pm4py(
            *pm4py.discover_petri_net_heuristics(df.copy(), dependency_threshold=threshold, **KEYS)
        )
        assert net_signature(*D.discover_petri_net_heuristics(df, threshold)) == net_signature(*expected)


@pytest.mark.parametrize("seed", range(0, 80, 4))
@pytest.mark.parametrize("noise", [0.1, 0.3])
def test_imf_tree_on_generated_logs(seed, noise):
    df = generated_log(seed)
    if df.empty:
        pytest.skip("empty log")
    expected = pm4py.discover_process_tree_inductive(df.copy(), noise_threshold=noise, **KEYS)
    assert to_string(D.discover_process_tree_inductive(df, noise)) == _pm_tree_string(expected)


@pytest.mark.parametrize("name", LOGS)
@pytest.mark.parametrize("shuffled", [False, True])
def test_start_and_end_activities_match(name, shuffled):
    """pm4py reads the first and last event in row order, without sorting
    by time, and so do we. Key order is compared too."""
    df = logs.load(name)
    if shuffled:
        df = df.sample(frac=1, random_state=3)
    assert list(D.get_start_activities(df).items()) == list(pm4py.get_start_activities(df, **KEYS).items())
    assert list(D.get_end_activities(df).items()) == list(pm4py.get_end_activities(df, **KEYS).items())
