"""Temporally-constrained counterfactual explanations for non-conformant cases.

Implements a genetic-algorithm approach inspired by Buliga, Di
Francescomarino, Ghidini, Montali & Ronzani (AAAI 2025, arXiv
2503.01792) — *"Generating Counterfactual Explanations Under Temporal
Constraints"*. Given a case whose trace doesn't conform to the
discovered reference model, we search for the minimum-edit rewrite
that would conform, while respecting temporal ordering constraints
(activities that must precede others cannot be re-ordered freely).

The search space is the set of edit operations (insert, delete, swap)
applied to the original trace. The fitness function combines:
    - conformance improvement (via the existing conformance engine)
    - edit distance to the original trace (smaller is better)
    - temporal-constraint compliance (hard reject on violation)

For logs with dozens of activities the search space is enormous, so
we use a small population (32) + few generations (20) and early-stop
when a conformant candidate is found. Good enough for an explainer,
not a solver.
"""

from __future__ import annotations

import logging
import random
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from app.services.ingestion import CASE_COL, ACTIVITY_COL, TIMESTAMP_COL

logger = logging.getLogger(__name__)


@dataclass
class _Candidate:
    trace: list[str]
    edits: list[str]  # human-readable diff log

    def edit_distance(self, original: list[str]) -> int:
        return _edit_distance(original, self.trace)


def _edit_distance(a: list[str], b: list[str]) -> int:
    """Levenshtein distance, a whole row per step (Myers 1999, in Hyyrö's
    form): a 900-event case takes a millisecond instead of a third of a
    second, and the search asks for hundreds of them."""
    if not a or not b:
        return len(a) + len(b)
    where: dict[str, int] = {}
    for i, x in enumerate(a):
        where[x] = where.get(x, 0) | 1 << i
    full, last = (1 << len(a)) - 1, 1 << (len(a) - 1)
    up, down, dist = full, 0, len(a)
    for x in b:
        eq = where.get(x, 0)
        diag = (((eq & up) + up) ^ up) | eq | down
        right_up = down | (full & ~(diag | up))
        right_down = up & diag
        if right_up & last:
            dist += 1
        elif right_down & last:
            dist -= 1
        right_up = right_up << 1 | 1
        up = full & (right_down << 1 | ~(diag | right_up))
        down = full & right_up & diag
    return dist


def _extract_temporal_constraints(df: pd.DataFrame, strength: float = 0.95) -> set[tuple[str, str]]:
    """Mine hard *"A must precede B"* constraints from the log.

    An ordering (A, B) is promoted to a hard constraint if, in every
    trace where both appear, A strictly precedes B — with at least
    ``strength`` coverage. These are the LTLp-style constraints the
    AAAI 2025 paper enforces via their genetic operator; we enforce
    them as a filter on mutation moves.
    """
    pair_evidence: dict[tuple[str, str], tuple[int, int]] = {}
    for _case_id, group in df.sort_values(TIMESTAMP_COL).groupby(CASE_COL, sort=False):
        acts = group[ACTIVITY_COL].astype(str).tolist()
        seen: dict[str, int] = {}
        for idx, a in enumerate(acts):
            if a not in seen:
                seen[a] = idx
        unique_acts = list(seen.keys())
        for i, a in enumerate(unique_acts):
            for b in unique_acts[i + 1 :]:
                total, ordered = pair_evidence.get((a, b), (0, 0))
                pair_evidence[(a, b)] = (total + 1, ordered + 1)
                total_r, ordered_r = pair_evidence.get((b, a), (0, 0))
                pair_evidence[(b, a)] = (total_r + 1, ordered_r)

    constraints: set[tuple[str, str]] = set()
    for (a, b), (total, ordered) in pair_evidence.items():
        if total == 0 or a == b:
            continue
        if ordered / total >= strength and total >= 5:
            constraints.add((a, b))
    return constraints


def _violates_constraints(trace: list[str], constraints: set[tuple[str, str]]) -> bool:
    positions: dict[str, int] = {}
    for idx, act in enumerate(trace):
        if act not in positions:
            positions[act] = idx
    for a, b in constraints:
        if a in positions and b in positions and positions[a] > positions[b]:
            return True
    return False


def _mutate(
    cand: _Candidate,
    activities: list[str],
    constraints: set[tuple[str, str]],
    max_attempts: int = 8,
) -> _Candidate:
    """Apply a random edit that preserves temporal constraints."""
    for _ in range(max_attempts):
        if not cand.trace:
            new_trace = [random.choice(activities)]
            new_edits = cand.edits + [f"insert@0 {new_trace[0]}"]
        else:
            op = random.choice(["insert", "delete", "swap", "replace"])
            new_trace = list(cand.trace)
            new_edits = list(cand.edits)
            if op == "insert":
                pos = random.randint(0, len(new_trace))
                act = random.choice(activities)
                new_trace.insert(pos, act)
                new_edits.append(f"insert@{pos} {act}")
            elif op == "delete" and len(new_trace) > 1:
                pos = random.randint(0, len(new_trace) - 1)
                removed = new_trace.pop(pos)
                new_edits.append(f"delete@{pos} {removed}")
            elif op == "swap" and len(new_trace) >= 2:
                pos = random.randint(0, len(new_trace) - 2)
                new_trace[pos], new_trace[pos + 1] = new_trace[pos + 1], new_trace[pos]
                new_edits.append(f"swap@{pos}")
            elif op == "replace":
                pos = random.randint(0, len(new_trace) - 1)
                old = new_trace[pos]
                act = random.choice(activities)
                if act != old:
                    new_trace[pos] = act
                    new_edits.append(f"replace@{pos} {old}→{act}")
                else:
                    continue
            else:
                continue

        if not _violates_constraints(new_trace, constraints):
            return _Candidate(trace=new_trace, edits=new_edits)
    return cand  # give up — return unchanged


def _score(
    cand: _Candidate,
    original: list[str],
    fitness_fn,
) -> tuple[float, float, int]:
    """Score a candidate: higher fitness + lower edit distance is better."""
    try:
        fit = float(fitness_fn(cand.trace))
    except Exception:
        fit = 0.0
    dist = cand.edit_distance(original)
    # Combined score: fitness dominates, edit cost is a mild penalty
    combined = fit - 0.02 * dist
    return combined, fit, dist


def _net_to_reference_dict(net, initial_marking, final_marking) -> dict:
    """Serialize a Petri net to the dict form ``check_conformance`` accepts.

    Produces exactly the structure consumed by
    ``ConformanceService._reference_model_to_petri_net`` (places, transitions,
    arcs, initial/final marking by place name) so the discovered reference
    model can be discovered ONCE and reused across every fitness evaluation
    instead of being re-discovered per candidate.
    """
    return {
        "places": [{"name": p.name} for p in net.places],
        "transitions": [{"name": t.name, "label": t.label} for t in net.transitions],
        "arcs": [
            {"source": a.source.name, "target": a.target.name} for a in net.arcs
        ],
        "initial_marking": [p.name for p in initial_marking],
        "final_marking": [p.name for p in final_marking],
    }


# Inductive Miner infrequent: directly-follows behaviour seen in fewer than
# this share of the cases at a split is left out of the reference model.
DEFAULT_NOISE_THRESHOLD = 0.2


def _discover_filtered_model(df: pd.DataFrame, noise_threshold: float) -> dict:
    """A reference model that leaves out rare behaviour.

    The plain Inductive Miner guarantees that every trace of the log fits
    the model it mines, so scoring the log's own cases against it always
    gave fitness 1.0 and the counterfactual never suggested an edit (A-311).
    """
    from app.services.pm.discovery import discover_petri_net_inductive

    net, im, fm = discover_petri_net_inductive(df, noise_threshold=noise_threshold)
    return _net_to_reference_dict(net, im, fm)


def generate_counterfactual(
    df: pd.DataFrame,
    case_id: str,
    reference_model: dict | None = None,
    max_generations: int = 20,
    population_size: int = 32,
    random_seed: int = 42,
    noise_threshold: float = DEFAULT_NOISE_THRESHOLD,
) -> dict[str, Any]:
    """Generate a minimum-edit counterfactual for a non-conformant case.

    Without a ``reference_model`` the case is checked against a model of
    the log's usual behaviour: the Inductive Miner with infrequent
    behaviour (below ``noise_threshold``) filtered out.

    Returns a dict with the original trace, the repaired trace, the
    edit log, the fitness before/after, the reference model used and the
    mined temporal constraints that bounded the search.
    """
    rng = random.Random(random_seed)
    random.seed(random_seed)

    case_df = df[df[CASE_COL].astype(str) == str(case_id)].sort_values(TIMESTAMP_COL)
    if case_df.empty:
        return {"error": f"Case '{case_id}' not found in event log"}

    original = case_df[ACTIVITY_COL].astype(str).tolist()
    if not original:
        return {"error": "Case has no events"}

    activities = sorted(df[ACTIVITY_COL].astype(str).unique().tolist())
    if len(activities) < 2:
        return {"error": "Need at least 2 distinct activities to mutate"}

    constraints = _extract_temporal_constraints(df)

    # Build a fitness function bound to the current log + model. We
    # evaluate candidates by materializing a frame with one case per
    # candidate and synthetic timestamps, and replaying it on the model.
    from app.services.conformance import ConformanceService
    from app.services.pm.conformance import replay_variants

    svc = ConformanceService()
    base_time = case_df[TIMESTAMP_COL].iloc[0]

    # Discover the reference model ONCE, up front, and reuse it for every
    # candidate. Previously each _fitness call passed reference_model=None,
    # which made check_conformance re-run the Inductive Miner
    # for every one of the ~population_size * generations candidates — and,
    # because discovery ran on the candidate's own one-case synthetic frame,
    # it trivially fit itself (fitness ≡ 1.0). Discovering once from the FULL
    # log gives a stable reference process to score every candidate against,
    # which is what the counterfactual search actually needs, and collapses
    # ~700 redundant discoveries down to one.
    prebuilt_model = reference_model
    reference_info: dict[str, Any] = {"kind": "supplied"}
    if prebuilt_model is None:
        try:
            prebuilt_model = _discover_filtered_model(df, noise_threshold)
            reference_info = {
                "kind": "inductive_miner_infrequent",
                "noise_threshold": noise_threshold,
                "description": (
                    "Mined from this log with behaviour seen in fewer than "
                    f"{noise_threshold:.0%} of cases at a choice left out."
                ),
            }
        except Exception as e:  # noqa: BLE001
            return {"error": f"Could not mine a reference model: {e}"}

    # Many candidates repeat across generations; score each trace once.
    fitness_cache: dict[tuple[str, ...], float] = {}

    try:
        net, im, fm = svc._reference_model_to_petri_net(prebuilt_model)
    except Exception as e:  # noqa: BLE001
        return {"error": f"Could not read the reference model: {e}"}

    def _score_all(traces: list[list[str]]) -> None:
        """Replay the traces not seen before, all in one go: a replay per
        candidate rebuilt the net and a frame hundreds of times."""
        new = list({tuple(t) for t in traces if t} - fitness_cache.keys())
        if not new:
            return
        ids = [str(i) for i in range(len(new))]
        frame = pd.DataFrame({
            CASE_COL: np.repeat(ids, [len(t) for t in new]),
            ACTIVITY_COL: [a for t in new for a in t],
        })
        frame[TIMESTAMP_COL] = base_time + pd.to_timedelta(np.arange(len(frame)) * 60, unit="s")
        try:
            done = replay_variants(frame, net, im, fm)
            for cid, v in zip(done.case_ids, done.variant_of_case.tolist()):
                fitness_cache[new[int(cid)]] = float(done.variants[v]["trace_fitness"])
        except Exception as e:  # noqa: BLE001
            logger.warning("Could not replay the candidate traces: %s", e)
        for t in new:
            fitness_cache.setdefault(t, 0.0)

    def _fitness(trace: list[str]) -> float:
        if not trace:
            return 0.0
        _score_all([trace])
        return fitness_cache[tuple(trace)]

    initial_fitness = _fitness(original)
    if initial_fitness >= 0.999:
        return {
            "case_id": str(case_id),
            "original_trace": original,
            "counterfactual_trace": original,
            "edits": [],
            "initial_fitness": initial_fitness,
            "final_fitness": initial_fitness,
            "edit_distance": 0,
            "constraints_used": sorted([f"{a} ≺ {b}" for a, b in constraints])[:30],
            "reference_model": reference_info,
            "note": "The case already fits the reference model; nothing to fix.",
        }

    # Seed population with the original + small random perturbations
    population: list[_Candidate] = [_Candidate(trace=list(original), edits=[])]
    while len(population) < population_size:
        seed = _Candidate(trace=list(original), edits=[])
        for _ in range(rng.randint(1, 3)):
            seed = _mutate(seed, activities, constraints)
        population.append(seed)

    _score_all([c.trace for c in population])
    best = max(population, key=lambda c: _score(c, original, _fitness)[0])
    best_score, best_fit, best_dist = _score(best, original, _fitness)

    for gen in range(max_generations):
        scored = [(c, *_score(c, original, _fitness)) for c in population]
        scored.sort(key=lambda x: -x[1])
        # Elitism: keep top 4
        elite = [s[0] for s in scored[:4]]
        # Offspring: mutate the elites
        offspring = []
        while len(offspring) < population_size - len(elite):
            parent = rng.choice(elite)
            child = _mutate(
                _Candidate(trace=list(parent.trace), edits=list(parent.edits)),
                activities,
                constraints,
            )
            offspring.append(child)
        population = elite + offspring

        _score_all([c.trace for c in population])
        # Track best overall
        cand_best = max(population, key=lambda c: _score(c, original, _fitness)[0])
        cand_score, cand_fit, cand_dist = _score(cand_best, original, _fitness)
        if cand_score > best_score:
            best, best_score, best_fit, best_dist = cand_best, cand_score, cand_fit, cand_dist

        # Early stop when we're fully conformant
        if best_fit >= 0.999:
            break

    return {
        "case_id": str(case_id),
        "original_trace": original,
        "counterfactual_trace": best.trace,
        "edits": best.edits[-30:],
        "initial_fitness": round(initial_fitness, 4),
        "final_fitness": round(best_fit, 4),
        "edit_distance": int(best_dist),
        "constraints_used": sorted([f"{a} ≺ {b}" for a, b in constraints])[:30],
        "reference_model": reference_info,
        "generations_run": max_generations,
        "method": "temporally_constrained_ga",
        "inspired_by": "Buliga, Di Francescomarino, Ghidini, Montali, Ronzani — AAAI 2025",
    }
