"""
Conformance checking service: token-based replay, alignments, footprints
and stochastic (playout-based) conformance, on FlowMiner's own core
(``app.services.pm``).
"""

import logging
from collections import defaultdict

import numpy as np
import pandas as pd

from app.services.pm import conformance as pmc
from app.services.pm import encoding
from app.services.pm.discovery import discover_petri_net_inductive, discover_process_tree_inductive
from app.services.pm.objects import Marking, PetriNet, add_arc_from_to
from app.services.rust_accel import analyze_variants as _rs_variants

logger = logging.getLogger(__name__)

CASE_COL = "case:concept:name"
ACTIVITY_COL = "concept:name"
TIMESTAMP_COL = "time:timestamp"

# Methods cheap enough to run while a request waits. Token replay is bounded
# (about a second on BPIC 2019 with precision and generalization), footprints
# is structural and JSD samples a fixed number of model traces.
INLINE_METHODS = frozenset({"token_replay", "footprints", "jsd"})

# Alignment is exact, but its cost grows with the number of distinct
# variants and with how far they are from the model. The Rust aligner
# releases the GIL and aligns variants on several threads, yet a hard log
# can still take minutes, so a request only aligns a log that is small
# enough (INLINE_ALIGNMENT_*) and stops after INLINE_ALIGNMENT_TIME_S;
# anything bigger runs as a background job (app.workers.conformance_tasks)
# with ALIGNMENT_TIME_S (U-001, A-023).
#
# "decomposed" is accepted as a name for alignment: there is no decomposed
# aligner, and the old code silently returned token replay for it (A-110).
ALIGNMENT_METHODS = frozenset({"alignment", "decomposed"})

# The two stochastic methods sample the model's language with a random
# playout. Unseeded, the same log and model scored differently on every call
# (0.0769, then 0.0785 on the sepsis log). One fixed seed makes a score
# something you can compare from one run to the next.
_PLAYOUT_SEED = 20240229

INLINE_ALIGNMENT_MAX_EVENTS = 20_000
INLINE_ALIGNMENT_MAX_VARIANTS = 50
INLINE_ALIGNMENT_TIME_S = 5

# Background job budget, and the size above which alignment isn't offered at
# all: BPIC 2019 (1.6M events) runs out of memory.
ALIGNMENT_TIME_S = 600
ALIGNMENT_MAX_EVENTS = 150_000


def alignment_method_for(event_count: int) -> str | None:
    """The method a background job runs for a log of this size, or None when
    the log is too large to align."""
    return None if event_count >= ALIGNMENT_MAX_EVENTS else "alignment"


def fits_inline_alignment(df: pd.DataFrame) -> bool:
    """True when a request may align this log itself: few enough events and
    distinct variants to finish in a few seconds."""
    if df.empty or len(df) > INLINE_ALIGNMENT_MAX_EVENTS:
        return False
    counter, ok = ConformanceService._build_log_variant_counter(df)
    return ok and len(counter) <= INLINE_ALIGNMENT_MAX_VARIANTS


class ConformanceService:
    """Service for process conformance checking and deviation analysis."""

    def _discover_reference_model(self, df: pd.DataFrame):
        """
        Discover a reference Petri net model using the Inductive Miner
        (``app.services.pm.discovery``). It is rediscovered on every
        conformance call.

        Returns:
            (net, initial_marking, final_marking) tuple.
        """
        return discover_petri_net_inductive(df)

    def _reference_model_to_petri_net(self, reference_model: dict):
        """
        Convert a reference model dict (with transitions, places, arcs) to a
        Petri net. This handles models stored as serializable dicts.

        Expected format:
        {
            "transitions": [{"name": str, "label": str or None}, ...],
            "places": [{"name": str}, ...],
            "arcs": [{"source": str, "target": str}, ...],
            "initial_marking": [str, ...] or {place: 1, ...},
            "final_marking": [str, ...] or {place: 1, ...},
            "meta": {...},  # optional, see app.services.reference_models
        }

        Arcs have weight 1 and a marked place holds one token; imports
        refuse anything else.

        Labels are matched against the log after whitespace runs become one
        space (``reference_models.normalize_label``): modelling tools wrap
        long task names onto several lines.
        """
        from app.services.reference_models import normalize_label

        net = PetriNet("reference_model")

        place_map = {}
        for p_def in reference_model.get("places", []):
            place = PetriNet.Place(p_def["name"])
            net.places.add(place)
            place_map[p_def["name"]] = place

        transition_map = {}
        for t_def in reference_model.get("transitions", []):
            label = normalize_label(t_def.get("label"))
            transition = PetriNet.Transition(t_def["name"], label)
            net.transitions.add(transition)
            transition_map[t_def["name"]] = transition

        for a_def in reference_model.get("arcs", []):
            source_name = a_def["source"]
            target_name = a_def["target"]

            source = place_map.get(source_name) or transition_map.get(source_name)
            target = place_map.get(target_name) or transition_map.get(target_name)

            if source is not None and target is not None:
                add_arc_from_to(source, target, net)

        def marking(raw) -> Marking:
            m = Marking()
            items = raw.items() if isinstance(raw, dict) else ((p, 1) for p in (raw or []))
            for pname, tokens in items:
                if pname in place_map and int(tokens) > 0:
                    m[place_map[pname]] = 1
            return m

        initial_marking = marking(reference_model.get("initial_marking"))
        final_marking = marking(reference_model.get("final_marking"))

        return net, initial_marking, final_marking

    def check_conformance(
        self,
        df: pd.DataFrame,
        reference_model: dict = None,
        method: str = "token_replay",
        align_time_s: float = ALIGNMENT_TIME_S,
    ) -> dict:
        """
        Check conformance of the event log against a reference model.

        Args:
            df: event log DataFrame (standard column names)
            reference_model: optional serialized Petri net; discovered via
                Inductive Miner if omitted
            method: "token_replay" (default), "alignment" (or its alias
                "decomposed"), "footprints" or "jsd". Alignment can run for
                many minutes; requests pass a short ``align_time_s``.
            align_time_s: time budget for alignment, in seconds.

        Alignment-based conformance is strictly more accurate than token
        replay on logs with invisible transitions, skipped activities, or
        repeated loops — but is ~10-100x more expensive. Footprint-based
        conformance is structural-only and much cheaper but misses
        behavioural deviations.

        Returns:
            dict with fitness, precision, generalization, deviations,
            conformant_cases, total_cases, method.
        """
        if df.empty:
            return {
                "fitness": 0.0,
                "precision": None,
                "generalization": None,
                "deviations": [],
                "conformant_cases": 0,
                "total_cases": 0,
                "method": method,
            }

        if method not in {"token_replay", "alignment", "decomposed", "footprints", "jsd"}:
            logger.warning("Unknown conformance method %s, falling back to token_replay", method)
            method = "token_replay"

        # One encoding of the log for discovery, replay and the rest.
        with encoding.shared(df):
            return self._check_conformance(df, reference_model, method, align_time_s)

    def _check_conformance(self, df, reference_model, method, align_time_s) -> dict:
        try:
            if method == "footprints" and reference_model is None:
                # A discovered model is an Inductive Miner tree, and its
                # footprints come straight from the tree. Going through the
                # net's reachability graph refuses bpic2019 (over 200k
                # markings), and pm4py never finished it.
                return self._footprints_conformance(df, tree=discover_process_tree_inductive(df))

            # Get or discover the Petri net
            if reference_model is not None:
                net, im, fm = self._reference_model_to_petri_net(reference_model)
            else:
                net, im, fm = self._discover_reference_model(df)

            if method in ALIGNMENT_METHODS:
                result = self._alignment_conformance(df, net, im, fm, max_time_total=align_time_s)
                if method == "decomposed":
                    result["note"] = " ".join(filter(None, [
                        "Decomposed alignment is not available in this version, so this is full alignment.",
                        result.get("note"),
                    ]))
                return result
            if method == "footprints":
                return self._footprints_conformance(df, net, im, fm)
            if method == "jsd":
                return self._jsd_stochastic_conformance(df, net, im, fm)

            # Default path: token-replay fitness (+ precision/generalization,
            # sampled on very large logs) — see _token_replay_conformance.
            return self._token_replay_conformance(df, net, im, fm)

        except Exception as e:
            logger.error(f"Error in conformance checking: {e}", exc_info=True)
            raise

    def _token_replay_conformance(self, df, net, im, fm) -> dict:
        """Token-replay fitness/precision/generalization + deviations, all in
        Rust (``app.services.pm.conformance``). Bounded RAM and fast even on
        million-event logs, so it is the safe fallback when alignment is too
        heavy."""
        # One result per distinct variant: a per-case list is a dict per
        # case, hundreds of MB on a million cases, for the same numbers.
        replay = pmc.replay_variants(df, net, im, fm)
        fitness = replay.fitness()["average_trace_fitness"]

        # Precision runs on the whole log and generalization comes with the
        # replay: both take well under a second on BPIC 2019 (1.6M events).
        # They used to be estimated on a 120k-event sample, which on BPIC
        # 2019 read 0.274 against an exact 0.351 for precision.
        precision = None
        try:
            precision = pmc.precision_token_based_replay(pmc.encode_log(df), net, im, fm)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"Could not compute precision: {e}")
        generalization = replay.generalization

        deviations = self._deviations_from_replay(replay)
        counts = np.bincount(replay.variant_of_case, minlength=len(replay.variants)).tolist()
        conformant_cases = sum(k for v, k in zip(replay.variants, counts) if v.get("trace_is_fit", False))
        return {
            "fitness": float(fitness),
            "precision": precision,
            "generalization": generalization,
            "deviations": deviations,
            "conformant_cases": int(conformant_cases),
            "total_cases": len(replay.case_ids),
            "method": "token_replay",
        }

    def _alignment_conformance(
        self, df, net, im, fm, max_time_total: float = ALIGNMENT_TIME_S
    ) -> dict:
        """Alignment-based conformance with optimal alignments
        (``app.services.pm.conformance``, pm4py's standard costs).

        Returns the same shape as ``check_conformance`` — fitness,
        precision, deviations, etc. — but computed from optimal
        alignments rather than token replay. Alignment output gives us
        per-case cost and a readable diagnostic of which moves are
        model-only, log-only, or synchronous.

        ``max_time_total`` bounds the whole run and each variant gets at
        most ``min(30 s, max_time_total)`` of it; a case whose variant runs
        out comes back as None and is counted in ``unaligned_cases``.
        Requests pass a few seconds, the background job ten minutes. Large
        logs used to be routed to a decomposed aligner that pm4py 2.7.22.4
        doesn't have, which silently meant token replay (A-110).
        """
        _ALIGN_MAX_TIME_TRACE = min(30, max(1, max_time_total))
        _ALIGN_MAX_TIME_TOTAL = max_time_total

        aligned = pmc.conformance_diagnostics_alignments(
            df, net, im, fm,
            max_align_time_trace=_ALIGN_MAX_TIME_TRACE,
            max_align_time=_ALIGN_MAX_TIME_TOTAL,
        )
        fitness_result = pmc.fitness_from_alignments(aligned)

        deviations = []
        conformant = 0
        unaligned = 0
        for a in aligned:
            if not isinstance(a, dict):
                unaligned += 1
                continue
            # fitness == 1.0 means a perfectly conformant trace; cost alone is
            # not usable because silent moves cost 1.
            case_fitness = a.get("fitness", 0.0)
            case_id = a["case_id"]
            if case_fitness >= 1.0:
                conformant += 1
                continue
            alignment = a.get("alignment")
            if alignment:
                for log_move, model_move in alignment:
                    # Sync move = both non->>>; log-only move = model_move is '>>'
                    if model_move == ">>" and log_move != ">>":
                        deviations.append({
                            "case_id": str(case_id),
                            "deviation_type": "unexpected_activity",
                            "expected": None,
                            "actual": log_move,
                            "activity": log_move,
                        })
                    elif log_move == ">>" and model_move != ">>" and model_move is not None:
                        deviations.append({
                            "case_id": str(case_id),
                            "deviation_type": "missing_activity",
                            "expected": model_move,
                            "actual": None,
                            "activity": model_move,
                        })

        result = {
            "fitness": float(fitness_result.get("average_trace_fitness", 0.0)),
            "precision": None,  # alignment precision requires a separate call
            "generalization": None,
            "deviations": deviations[:500],  # cap to avoid huge payloads
            "conformant_cases": conformant,
            "total_cases": len(aligned),
            "method": "alignment",
        }
        if unaligned:
            result["unaligned_cases"] = unaligned
            result["note"] = (
                f"{unaligned} of {len(aligned)} cases could not be aligned within the "
                f"{_ALIGN_MAX_TIME_TOTAL:g}-second limit. Fitness covers the other cases."
            )
        return result

    @staticmethod
    def _build_log_variant_counter(df: pd.DataFrame):
        """Build a Counter{tuple(activities): frequency} of log variants.

        Prefers the Rust ``analyze_variants`` accelerator (single pass over
        the whole log instead of a per-case ``sort_values`` inside a Python
        groupby loop). ``analyze_variants`` orders events with a stable sort
        by ``[case, timestamp, row-index]``, so on tied timestamps the trace
        order is deterministic (the old per-case ``sort_values`` used pandas'
        default unstable quicksort, which could reorder tied events).

        Falls back to a pure-Python groupby using a *stable* timestamp sort
        when the Rust layer is unavailable, so the fallback is also
        deterministic and matches the accelerated path on clean logs.

        Returns ``(Counter, ok)`` where ``ok`` is False if variant building
        failed (callers preserve their existing failure return shape).
        """
        from collections import Counter

        variants = Counter()
        try:
            rs = _rs_variants(df)
        except Exception:
            rs = None

        if rs is not None:
            try:
                for v in rs:
                    acts = tuple(str(a) for a in v["activities"])
                    if acts:
                        variants[acts] += int(v["frequency"])
                return variants, True
            except Exception as e:
                logger.warning("Rust variant counter failed (%s), using pandas", e)
                variants = Counter()

        try:
            sdf = df.sort_values([CASE_COL, TIMESTAMP_COL], kind="stable")
            for _case_id, group in sdf.groupby(CASE_COL, sort=False):
                acts = tuple(group[ACTIVITY_COL].astype(str).tolist())
                if acts:
                    variants[acts] += 1
            return variants, True
        except Exception as e:
            logger.warning("Failed to build log variant distribution: %s", e)
            return Counter(), False

    def _jsd_stochastic_conformance(self, df, net, im, fm) -> dict:
        """Jensen-Shannon Distance between log and model stochastic languages.

        Implements the metric from Li, Polyvyanyy & Leemans (ICPM 2024) —
        the first true metric for stochastic conformance, enabling fair
        comparison across tools, runs, and logs. We compute variant-level
        distributions over the shared support of (log ∪ model) traces and
        take the Jensen-Shannon distance (square root of Jensen-Shannon
        divergence), which is in [0, 1].

        The model's stochastic language is approximated by playout
        sampling — exact computation is intractable for arbitrary Petri
        nets. The JS distance is symmetric, metric-grade, and bounded,
        which is what makes this paper the one worth wrapping.
        """
        import math
        from collections import Counter

        # Build the log's variant distribution from the dataframe. Uses the
        # Rust accelerator (single pass) instead of a per-case sort inside a
        # Python groupby; deterministic on tied timestamps (stable [case, ts]).
        log_variants, _ok = self._build_log_variant_counter(df)
        if not _ok:
            return {
                "fitness": 0.0,
                "precision": None,
                "generalization": None,
                "deviations": [],
                "conformant_cases": 0,
                "total_cases": 0,
                "method": "jsd",
            }

        # Sample the model's stochastic language via playout. Sample size
        # scales with log size so small logs stay fast but big logs get
        # enough coverage to be meaningful.
        sample_size = max(1000, min(10000, len(log_variants) * 50))
        try:
            sampled = pmc.playout(net, im, fm, no_traces=sample_size, max_trace_length=200, seed=_PLAYOUT_SEED)
        except Exception as e:
            # Fall back to token replay so the caller still gets a number.
            # Not alignment: JSD runs inside API requests, alignment can take
            # many minutes there.
            logger.warning("Playout failed (%s), falling back to token replay", e)
            result = self._token_replay_conformance(df, net, im, fm)
            result["method"] = "jsd_fallback_token_replay"
            return result

        model_variants: Counter = Counter(t for t in sampled if t)

        if not log_variants or not model_variants:
            return {
                "fitness": 0.0,
                "precision": None,
                "generalization": None,
                "deviations": [],
                "conformant_cases": 0,
                "total_cases": int(df[CASE_COL].nunique()),
                "method": "jsd",
            }

        # Shared support — union of traces seen in either distribution.
        # In a fixed order, so the sums below add up the same in every process.
        support = list(log_variants) + [t for t in model_variants if t not in log_variants]
        log_total = sum(log_variants.values()) or 1
        model_total = sum(model_variants.values()) or 1

        p = []  # log
        q = []  # model
        for t in support:
            p.append(log_variants.get(t, 0) / log_total)
            q.append(model_variants.get(t, 0) / model_total)

        # Jensen-Shannon divergence. Use scipy if available, otherwise
        # compute by hand — no reason to bomb on a missing import.
        try:
            from scipy.spatial.distance import jensenshannon
            jsd = float(jensenshannon(p, q, base=2))
        except Exception:
            def _kl(a, b):
                s = 0.0
                for ai, bi in zip(a, b):
                    if ai > 0 and bi > 0:
                        s += ai * math.log2(ai / bi)
                return s
            m = [(pi + qi) / 2 for pi, qi in zip(p, q)]
            jsd_divergence = 0.5 * _kl(p, m) + 0.5 * _kl(q, m)
            jsd = math.sqrt(max(0.0, jsd_divergence))

        # Conformant cases = how many log cases hit traces the model also
        # reached during playout. This is a proxy but lines up with the
        # way users interpret "conformant" in the standard report.
        conformant = sum(log_variants[v] for v in log_variants if v in model_variants)
        total_cases = int(df[CASE_COL].nunique())
        # "fitness" is the share of cases whose path the model produced, as
        # for the other methods. 1 - JSD used to be reported as fitness: it
        # read 0.246 on a log where all 6 cases conform (A-112). The distance
        # itself is returned as "jsd".
        fitness = conformant / total_cases if total_cases else 0.0

        # Deviations = variants present in the log but not in the model's
        # sampled language, ranked by how much they contributed to drift.
        deviations = []
        for variant, log_count in sorted(log_variants.items(), key=lambda x: -x[1]):
            if variant in model_variants:
                continue
            if len(deviations) >= 200:
                break
            deviations.append({
                "case_id": None,
                "deviation_type": "unsupported_variant",
                "expected": None,
                "actual": " → ".join(variant[:12]),
                "activity": None,
                "count": int(log_count),
            })

        return {
            "fitness": fitness,
            "precision": None,
            "generalization": None,
            "deviations": deviations,
            "conformant_cases": int(conformant),
            "total_cases": total_cases,
            "method": "jsd",
            "jsd": jsd,
            "note": (
                f"Fitness is the share of cases whose path the model produced in {sample_size:,} "
                f"simulated runs. jsd is the Jensen-Shannon distance between the two path "
                "distributions: 0 means the same distribution, 1 means no overlap."
            ),
        }

    def _footprints_conformance(self, df, net=None, im=None, fm=None, tree=None) -> dict:
        """Footprint-based conformance: cheapest option, structural only.

        Compares the directly-follows relations of each trace with the ones
        the model allows. Fitness is the footprints log fitness of
        ``app.services.pm.conformance.footprints_conformance``; a case
        conforms when its own footprints fit. Used to answer 500 on every
        call because it asked pm4py for a ``PETRI_NET`` variant that doesn't
        exist, and it counted conformant cases as cases minus violating
        activity pairs (A-111).
        """
        variants, variant_of_case, case_ids, fitness = pmc.footprints_conformance_variants(
            df, net, im, fm, tree=tree,
        )
        fitness = fitness["log_fitness"]

        def fits(res) -> bool:
            return bool(res.get("is_footprints_fit") and res.get("min_length_fit", True) and not (
                res.get("start_activities") or res.get("end_activities")
            ))

        ok = np.fromiter((fits(v) for v in variants), dtype=bool, count=len(variants))
        counts = np.bincount(variant_of_case, minlength=len(variants))
        conformant = int(counts[ok].sum())

        # The response carries the first 500 deviations, in case order, so
        # only the first deviating cases are looked at.
        deviations = []
        for i in np.flatnonzero(~ok[variant_of_case]).tolist() if len(variants) else ():
            if len(deviations) >= 500:
                break
            res = variants[variant_of_case[i]]
            case_id = case_ids[i]
            for a, b in sorted(res.get("footprints") or ()):
                deviations.append({
                    "case_id": case_id,
                    "deviation_type": "footprint_violation",
                    "expected": None,
                    "actual": f"{a} -> {b}",
                    "activity": None,
                })
            for act in sorted(res.get("start_activities") or ()):
                deviations.append({
                    "case_id": case_id, "deviation_type": "unexpected_start",
                    "expected": None, "actual": act, "activity": act,
                })
            for act in sorted(res.get("end_activities") or ()):
                deviations.append({
                    "case_id": case_id, "deviation_type": "unexpected_end",
                    "expected": None, "actual": act, "activity": act,
                })

        return {
            "fitness": max(0.0, min(1.0, float(fitness or 0.0))),
            "precision": None,
            "generalization": None,
            "deviations": deviations[:500],
            "conformant_cases": int(conformant),
            "total_cases": len(case_ids),
            "method": "footprints",
        }

    def _deviations_from_replay(self, replay) -> list:
        """:meth:`_extract_deviations` from per-variant replay results: the
        deviations of a variant are worked out once and repeated, with the
        case id, for each of its cases, in case order."""
        per_variant: list[list[dict] | None] = []
        for res in replay.variants:
            if res.get("trace_is_fit", True):
                per_variant.append(None)
                continue
            rows = []
            problems = res.get("transitions_with_problems", [])
            for transition in problems:
                label = transition.label if transition.label else str(transition)
                rows.append({"deviation_type": "unexpected_activity", "expected": None,
                             "actual": label, "activity": label})
            if res.get("missing_tokens", 0) > 0 and not problems:
                rows.append({"deviation_type": "missing_activity", "expected": None,
                             "actual": None, "activity": None})
            if res.get("remaining_tokens", 0) > 0 and not problems:
                rows.append({"deviation_type": "wrong_order", "expected": "process completion",
                             "actual": "premature end", "activity": None})
            per_variant.append(rows)
        deviations = []
        for case_id, v in zip(replay.case_ids, replay.variant_of_case.tolist()):
            rows = per_variant[v]
            if rows:
                cid = str(case_id)
                deviations.extend({"case_id": cid, **row} for row in rows)
        return deviations

    def _extract_deviations(
        self, df: pd.DataFrame, replayed_traces: list
    ) -> list:
        """
        Extract deviation details from token replay results.

        Returns:
            list of deviation dicts with case_id, deviation_type, expected, actual, activity.
        """
        deviations = []

        for i, trace_result in enumerate(replayed_traces):
            if trace_result.get("trace_is_fit", True):
                continue

            case_id = trace_result.get("case_id", f"case_{i}")

            # Missing tokens indicate the model expected activities that didn't happen
            missing_tokens = trace_result.get("missing_tokens", 0)
            remaining_tokens = trace_result.get("remaining_tokens", 0)
            consumed_tokens = trace_result.get("consumed_tokens", 0)
            produced_tokens = trace_result.get("produced_tokens", 0)

            # Check for activities that were enabled but not in the trace
            enabled_in_marking = trace_result.get(
                "transitions_with_problems", []
            )
            if isinstance(enabled_in_marking, list):
                for transition in enabled_in_marking:
                    t_label = (
                        transition.label
                        if hasattr(transition, "label") and transition.label
                        else str(transition)
                    )
                    deviations.append(
                        {
                            "case_id": str(case_id),
                            "deviation_type": "unexpected_activity",
                            "expected": None,
                            "actual": t_label,
                            "activity": t_label,
                        }
                    )

            # If there are missing tokens, it usually means an activity was expected
            if missing_tokens > 0 and not enabled_in_marking:
                deviations.append(
                    {
                        "case_id": str(case_id),
                        "deviation_type": "missing_activity",
                        "expected": None,
                        "actual": None,
                        "activity": None,
                    }
                )

            # If there are remaining tokens, the case ended prematurely
            if remaining_tokens > 0 and not enabled_in_marking:
                deviations.append(
                    {
                        "case_id": str(case_id),
                        "deviation_type": "wrong_order",
                        "expected": "process completion",
                        "actual": "premature end",
                        "activity": None,
                    }
                )

        return deviations

    def compute_stochastic_conformance(
        self,
        df: pd.DataFrame,
        reference_model: dict = None,
    ) -> dict:
        """Stochastic conformance via Earth Mover's Distance (EMD).

        Implements the EMD-based stochastic conformance metric from
        Polyvyanyy et al., "Earth Movers' Stochastic Conformance"
        (Information Systems 2021). The method builds a frequency-weighted
        variant distribution over the log, samples the model's stochastic
        language by playout, then computes the Wasserstein / Earth
        Mover's Distance between the two distributions. This surfaces
        *how much* a process deviates, not just whether it deviates —
        distinguishing a 0.1% deviation from a 30% deviation.

        Stochastic precision/recall framing follows:
          Leemans & Polyvyanyy, "Stochastic-aware precision and recall
          measures" (2023).

        Args:
            df: Event log DataFrame (standard column names).
            reference_model: Optional serialized Petri net dict. If None,
                the Inductive Miner discovers one from the log.

        Returns:
            dict with keys:
                emd_distance         – float in [0, 1], lower = better fit
                stochastic_fitness   – float in [0, 1], higher = better fit
                top_deviating_variants – list of up to 20 dicts sorted by
                                         |log_frequency - model_probability|
                severity_breakdown   – {"minor": int, "moderate": int, "severe": int}
                log_variants_count   – int
                model_traces_sampled – int
        """
        if df is None or df.empty:
            return {
                "emd_distance": 1.0,
                "stochastic_fitness": 0.0,
                "top_deviating_variants": [],
                "severity_breakdown": {"minor": 0, "moderate": 0, "severe": 0},
                "log_variants_count": 0,
                "model_traces_sampled": 0,
            }

        with encoding.shared(df):
            return self._stochastic_conformance(df, reference_model)

    def _stochastic_conformance(self, df: pd.DataFrame, reference_model: dict = None) -> dict:
        # ------------------------------------------------------------------
        # Step 1 — Discover or accept a reference Petri net.
        # ------------------------------------------------------------------
        try:
            if reference_model is not None:
                net, im, fm = self._reference_model_to_petri_net(reference_model)
            else:
                net, im, fm = self._discover_reference_model(df)
        except Exception as e:
            logger.error("Stochastic conformance: model discovery failed: %s", e, exc_info=True)
            return {
                "emd_distance": 1.0,
                "stochastic_fitness": 0.0,
                "top_deviating_variants": [],
                "severity_breakdown": {"minor": 0, "moderate": 0, "severe": 0},
                "log_variants_count": 0,
                "model_traces_sampled": 0,
            }

        # ------------------------------------------------------------------
        # Step 2 — Build the log variant distribution.
        # Each unique activity sequence → relative frequency (sums to 1).
        # ------------------------------------------------------------------
        from collections import Counter

        # Build via the Rust accelerator (single pass) instead of a per-case
        # sort inside a Python groupby loop; deterministic on tied timestamps.
        log_variant_counts, _ok = self._build_log_variant_counter(df)
        if not _ok:
            logger.warning("Stochastic conformance: failed to build log distribution")
            return {
                "emd_distance": 1.0,
                "stochastic_fitness": 0.0,
                "top_deviating_variants": [],
                "severity_breakdown": {"minor": 0, "moderate": 0, "severe": 0},
                "log_variants_count": 0,
                "model_traces_sampled": 0,
            }

        log_total = sum(log_variant_counts.values()) or 1
        log_dist: dict[tuple, float] = {
            v: c / log_total for v, c in log_variant_counts.items()
        }

        # ------------------------------------------------------------------
        # Step 3 — Sample the model's stochastic language via playout:
        # uniform choice among enabled transitions (the net carries no
        # weights). 1 000 traces are enough for a stable EMD on most logs.
        # ------------------------------------------------------------------
        MODEL_SAMPLE_SIZE = 1_000
        model_variant_counts: Counter = Counter()
        model_traces_sampled = 0
        try:
            sampled = pmc.playout(net, im, fm, no_traces=MODEL_SAMPLE_SIZE, max_trace_length=200, seed=_PLAYOUT_SEED)
            model_variant_counts.update(t for t in sampled if t)
            model_traces_sampled = sum(model_variant_counts.values())
        except Exception as e:
            logger.warning(
                "Stochastic conformance: playout failed (%s); model distribution will be empty", e
            )

        model_total = sum(model_variant_counts.values()) or 1
        model_dist: dict[tuple, float] = {
            v: c / model_total for v, c in model_variant_counts.items()
        }

        # ------------------------------------------------------------------
        # Step 4 — EMD between the log and model distributions, with the
        # normalised Levenshtein distance between traces as ground cost
        # (app.services.mining.stochastic_emd). It used to be a 1-D
        # Wasserstein distance over alphabetically ranked variants, so
        # renaming an activity changed the score.
        # ------------------------------------------------------------------
        from app.services.mining.stochastic_emd import variant_emd

        all_variants = list(log_dist) + [v for v in model_dist if v not in log_dist]
        try:
            emd_distance = variant_emd(log_dist, model_dist)
        except Exception as _emd_err:
            logger.warning("Stochastic EMD failed (%s); returning worst-case EMD=1.0", _emd_err)
            emd_distance = 1.0

        stochastic_fitness = 1.0 - emd_distance

        # ------------------------------------------------------------------
        # Step 5 — Compute per-variant deviations and aggregate stats.
        # ------------------------------------------------------------------
        deviating_variants = []
        severity = {"minor": 0, "moderate": 0, "severe": 0}

        for variant in all_variants:
            log_freq = log_dist.get(variant, 0.0)
            model_prob = model_dist.get(variant, 0.0)
            delta = abs(log_freq - model_prob)

            # Severity buckets (Polyvyanyy et al., IS 2021 terminology):
            #   minor    |Δ| < 0.05  — negligible frequency mismatch
            #   moderate |Δ| in [0.05, 0.15)
            #   severe   |Δ| ≥ 0.15  — material frequency deviation
            if delta < 0.05:
                severity["minor"] += 1
            elif delta < 0.15:
                severity["moderate"] += 1
            else:
                severity["severe"] += 1

            deviating_variants.append({
                "variant": list(variant),
                "log_frequency": round(log_freq, 6),
                "model_probability": round(model_prob, 6),
                "contribution": round(delta, 6),
            })

        # Sort by absolute contribution desc, top 20.
        deviating_variants.sort(key=lambda x: (-x["contribution"], [str(a) for a in x["variant"]]))
        top_deviating = deviating_variants[:20]

        return {
            "emd_distance": round(emd_distance, 6),
            "stochastic_fitness": round(stochastic_fitness, 6),
            "top_deviating_variants": top_deviating,
            "severity_breakdown": severity,
            "log_variants_count": len(log_dist),
            "model_traces_sampled": model_traces_sampled,
        }

    def find_deviations(
        self, df: pd.DataFrame, reference_model: dict
    ) -> list:
        """
        Find cases that deviate from the reference model.

        Returns:
            list of deviation dicts with case_id, deviation_type, expected, actual.
        """
        if df.empty:
            return []

        try:
            net, im, fm = self._reference_model_to_petri_net(reference_model)

            # Get the expected process flow from the Petri net
            # Extract valid transition sequences
            valid_activities = set()
            for t in net.transitions:
                if t.label:
                    valid_activities.add(t.label)

            replayed_traces = pmc.token_based_replay(df, net, im, fm)

            deviations = []
            for trace_result in replayed_traces:
                if trace_result.get("trace_is_fit", True):
                    continue

                case_id = trace_result["case_id"]

                # Get the actual activity sequence for this case
                case_events = df[df[CASE_COL] == case_id].sort_values(TIMESTAMP_COL)
                actual_activities = case_events[ACTIVITY_COL].tolist()

                # Check for activities not in the model
                for activity in actual_activities:
                    if activity not in valid_activities:
                        deviations.append(
                            {
                                "case_id": str(case_id),
                                "deviation_type": "unexpected_activity",
                                "expected": None,
                                "actual": str(activity),
                                "activity": str(activity),
                            }
                        )

                # Mark remaining token issues
                missing_tokens = trace_result.get("missing_tokens", 0)
                remaining_tokens = trace_result.get("remaining_tokens", 0)

                if missing_tokens > 0:
                    deviations.append(
                        {
                            "case_id": str(case_id),
                            "deviation_type": "missing_activity",
                            "expected": "activity required by model",
                            "actual": "activity not found in trace",
                            "activity": None,
                        }
                    )

                if remaining_tokens > 0:
                    deviations.append(
                        {
                            "case_id": str(case_id),
                            "deviation_type": "wrong_order",
                            "expected": "process to reach end",
                            "actual": "process ended early or out of order",
                            "activity": None,
                        }
                    )

            return deviations

        except Exception as e:
            logger.error(f"Error finding deviations: {e}", exc_info=True)
            raise
