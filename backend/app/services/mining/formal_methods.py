"""Declarative / formal process models: DCR rules, LTL-f checking, log skeleton, DECLARE."""

import logging
from typing import Optional

import numpy as np
import pandas as pd

from app.services.ingestion import (
    CASE_COL,
    ACTIVITY_COL,
    TIMESTAMP_COL,
    RESOURCE_COL,
    COST_COL,
)

logger = logging.getLogger(__name__)


def _variant_items(df: pd.DataFrame) -> list[tuple[list[str], int]]:
    """Distinct traces with their case counts, in timestamp order.

    Every declarative counter in this module counts cases, so scanning the
    distinct variants weighted by their frequency gives the same numbers as
    scanning every case, with memory bounded by the number of variants
    (BPIC 2019 has 250k cases but about 12k variants).
    """
    from app.services.variant_analysis import VariantAnalysisService

    variants = VariantAnalysisService().analyze_variants(df).get("variants", [])
    return [
        ([str(a) for a in v["activities"]], int(v["frequency"]))
        for v in variants
        if v.get("activities")
    ]


def _positions(seq: list[str]) -> dict[str, list[int]]:
    """Activity -> ascending list of its positions in the trace."""
    pos: dict[str, list[int]] = {}
    for i, a in enumerate(seq):
        pos.setdefault(a, []).append(i)
    return pos


_DCR_RULE_CAP = 100

# Past this many activities the n x n count tables of the native counter
# (ten of them) are not worth their memory; the loops below take over.
_NATIVE_COUNT_MAX_ACTIVITIES = 400


def _pair_counts(variant_items: list[tuple[list[str], int]]):
    """Declare case counts of the variants from Rust: ``(activities,
    counts)`` with the activities sorted and ``counts`` as documented at
    ``flowminer_accel.declare_counts``, pair tables reshaped to (A, B).
    None when there are too many activities for tables."""
    import flowminer_accel as _rs

    activities = sorted({a for seq, _ in variant_items for a in seq})
    n = len(activities)
    if not variant_items or n > _NATIVE_COUNT_MAX_ACTIVITIES:
        return None
    code = {a: i for i, a in enumerate(activities)}
    lengths = np.fromiter((len(seq) for seq, _ in variant_items), dtype=np.int64, count=len(variant_items))
    offsets = np.zeros(len(variant_items) + 1, dtype=np.int64)
    np.cumsum(lengths, out=offsets[1:])
    acts = np.fromiter((code[a] for seq, _ in variant_items for a in seq), dtype=np.int32, count=int(offsets[-1]))
    freqs = np.fromiter((f for _, f in variant_items), dtype=np.int64, count=len(variant_items))
    counts = dict(_rs.declare_counts(offsets, acts, freqs, n))
    for key, table in counts.items():
        if key not in ("cases", "exactly_one", "init", "end"):
            counts[key] = table.reshape(n, n)
    return activities, counts


def _pair_dict(activities: list[str], table: np.ndarray) -> dict[tuple[str, str], int]:
    """The non-zero cells of an (A, B) table as ``{(a, b): count}``, A then
    B in sorted order."""
    rows, cols = np.nonzero(table)
    return {(activities[i], activities[j]): int(table[i, j]) for i, j in zip(rows.tolist(), cols.tolist())}


def discover_dcr_rules(df: pd.DataFrame) -> dict:
    """Discover a minimal DCR graph (conditions + responses) from the log.

    - Condition(A, B): in every case that contains B, every B has an A
      somewhere before it (the first A comes before the first B).
      "B requires A."
    - Response(A, B): in every case that contains A, every A has a B
      somewhere after it (the last A comes before the last B).
      "A obliges B."

    Both are counted once per case and compared with the number of cases
    that contain the activity, so repeated activities can neither invent a
    rule nor hide one.
    """
    variant_items = _variant_items(df)
    trace_count = sum(f for _, f in variant_items)
    cases_with: dict[str, int] = {}
    condition_cases: dict[tuple[str, str], int] = {}  # (A, B): every B preceded by A
    response_cases: dict[tuple[str, str], int] = {}   # (A, B): every A followed by B

    native = _pair_counts(variant_items)
    if native is not None:
        # "First A before first B" is Declare's Precedence and "last A
        # before last B" its Response: the same counts, from Rust.
        activities, counts = native
        cases_with = {a: int(n) for a, n in zip(activities, counts["cases"].tolist())}
        condition_cases = _pair_dict(activities, counts["Precedence"])
        response_cases = _pair_dict(activities, counts["Response"])
        variant_items = []
    for seq, freq in variant_items:
        pos = _positions(seq)
        for a, pa in pos.items():
            cases_with[a] = cases_with.get(a, 0) + freq
        for a, pa in pos.items():
            for b, pb in pos.items():
                if a == b:
                    continue
                if pa[0] < pb[0]:
                    condition_cases[(a, b)] = condition_cases.get((a, b), 0) + freq
                if pa[-1] < pb[-1]:
                    response_cases[(a, b)] = response_cases.get((a, b), 0) + freq

    conditions = [
        {"trigger": b, "condition": a, "trace_support": n}
        for (a, b), n in condition_cases.items()
        if n == cases_with[b]
    ]
    responses = [
        {"trigger": a, "response": b, "trace_support": n}
        for (a, b), n in response_cases.items()
        if n == cases_with[a]
    ]
    conditions.sort(key=lambda r: (-r["trace_support"], r["trigger"], r["condition"]))
    responses.sort(key=lambda r: (-r["trace_support"], r["trigger"], r["response"]))

    return {
        "total_cases": trace_count,
        "conditions": conditions[:_DCR_RULE_CAP],
        "responses": responses[:_DCR_RULE_CAP],
        "total_conditions": len(conditions),
        "total_responses": len(responses),
    }


_LTL_BINARY = ("BEFORE", "AFTER", "ALWAYS_WITH", "NEVER_WITH")
_LTL_UNARY = ("AT_LEAST_ONCE", "EXACTLY_ONCE")
_LTL_OPERATORS = frozenset(("AND", "OR", "NOT") + _LTL_BINARY + _LTL_UNARY)


def check_ltl(df: pd.DataFrame, formula: str) -> dict:
    """Evaluate a small LTL-f dialect against every case in the log.

    This is a lightweight evaluator for the most common compliance
    patterns, not full LTL.

    Operators (whole words, any letter case):
      - ``A BEFORE B``: the first A comes before the first B (both occur)
      - ``A AFTER B``: the first A comes after the first B (both occur)
      - ``A ALWAYS_WITH B``: if A occurs, B occurs too
      - ``A NEVER_WITH B``: A and B never occur in the same case
      - ``A AT_LEAST_ONCE``, ``A EXACTLY_ONCE``
      - ``NOT x``, ``x AND y``, ``x OR y``; AND binds tighter than OR, and
        parentheses group.
    A bare activity name means "occurs at least once". Names are matched
    exactly. A name that contains an operator word or a parenthesis needs
    quotes: ``"Pay and close" BEFORE Archive``.

    Raises ValueError for a malformed formula. Names that do not occur in
    the log are listed in ``unknown_activities``.
    """
    compiled, names = _compile_ltl(formula)

    counted = _ltl_by_variant(df, compiled)
    if counted is not None:
        total, compliant, violations = counted
    else:
        compliant = 0
        total = 0
        violations = []
        for case_id, grp in df.sort_values(TIMESTAMP_COL, kind="stable").groupby(CASE_COL, sort=False):
            acts = [str(a) for a in grp[ACTIVITY_COL].tolist()]
            total += 1
            if compiled(acts):
                compliant += 1
            elif len(violations) < 200:
                violations.append({"case_id": str(case_id), "activities": acts})

    known = set(df[ACTIVITY_COL].astype(str).unique())
    return {
        "formula": formula,
        "total_cases": total,
        "compliant_cases": compliant,
        "compliance_rate": round(compliant / total, 3) if total else 0.0,
        "sample_violations": violations,
        "unknown_activities": sorted(n for n in names if n not in known),
    }


def _ltl_by_variant(df: pd.DataFrame, compiled) -> tuple[int, int, list[dict]] | None:
    """``(cases, compliant cases, first 200 violating cases)`` with the
    formula evaluated once per distinct trace instead of once per case
    (a pandas group per case was 20 µs each, 5 s on 250,000 cases).

    The cases are those of ``df.sort_values(time, kind="stable")
    .groupby(case, sort=False)``: in order of first appearance in time
    order, events in time order. None when the columns are not ones this
    reads the same way (a categorical case column, a missing activity):
    the caller then walks the groups.
    """
    if df.empty or df[CASE_COL].dtype != object or df[ACTIVITY_COL].dtype != object:
        return None
    if df[ACTIVITY_COL].isna().any() or not pd.api.types.is_datetime64_any_dtype(df[TIMESTAMP_COL]):
        return None
    # NaT last, as sort_values puts it.
    by_time = np.argsort(df[TIMESTAMP_COL].to_numpy(dtype="datetime64[ns]"), kind="stable")
    case_codes, case_ids = pd.factorize(df[CASE_COL].to_numpy()[by_time])
    act_codes, act_values = pd.factorize(df[ACTIVITY_COL].to_numpy()[by_time])
    if len(act_values) >= 1 << 31:
        return None
    has_case = case_codes >= 0  # a group key that is missing has no group
    if not has_case.all():
        case_codes, act_codes = case_codes[has_case], act_codes[has_case]
    # Events case after case, each case's in time order.
    grouped = np.argsort(case_codes, kind="stable")
    acts = act_codes[grouped].astype(np.int32)
    ends = np.cumsum(np.bincount(case_codes, minlength=len(case_ids))).tolist()
    names = [str(a) for a in act_values.tolist()]
    raw = acts.tobytes()
    verdict: dict[bytes, bool] = {}
    compliant = 0
    violations: list[dict] = []
    start = 0
    for case, end in enumerate(ends):
        key = raw[4 * start:4 * end]
        ok = verdict.get(key)
        if ok is None:
            ok = verdict[key] = bool(compiled([names[c] for c in acts[start:end].tolist()]))
        if ok:
            compliant += 1
        elif len(violations) < 200:
            violations.append({"case_id": str(case_ids[case]), "activities": [names[c] for c in acts[start:end].tolist()]})
        start = end
    return len(ends), compliant, violations


def _tokenize_ltl(formula: str) -> list[tuple[str, str]]:
    """Split a formula into ("(", ")", "op" or "name", text) tokens.

    Operators are whole words, so "Order" is a name and not OR followed by
    "der". Consecutive bare words form one activity name, taken verbatim
    from the formula. Quoted text is always a name.
    """
    tokens: list[tuple[str, str]] = []
    words: list[tuple[int, int]] = []

    def flush():
        if words:
            tokens.append(("name", formula[words[0][0]:words[-1][1]]))
            words.clear()

    i, n = 0, len(formula)
    while i < n:
        c = formula[i]
        if c.isspace():
            i += 1
        elif c in "()":
            flush()
            tokens.append((c, c))
            i += 1
        elif c in "\"'":
            end = formula.find(c, i + 1)
            if end < 0:
                raise ValueError(f"Unclosed quote at position {i + 1}")
            flush()
            tokens.append(("name", formula[i + 1:end]))
            i = end + 1
        else:
            j = i
            while j < n and not formula[j].isspace() and formula[j] not in "()":
                j += 1
            word = formula[i:j]
            if word.upper() in _LTL_OPERATORS:
                flush()
                tokens.append(("op", word.upper()))
            else:
                words.append((i, j))
            i = j
    flush()
    return tokens


def _compile_ltl(formula: str):
    """Compile the dialect described in ``check_ltl``.

    Returns ``(predicate, names)``: a callable ``(acts: list[str]) -> bool``
    and the set of activity names the formula mentions.
    """
    tokens = _tokenize_ltl(formula)
    if not tokens:
        raise ValueError("The formula is empty")
    names: set[str] = set()
    pos = 0

    def peek(kind: str, value: str | None = None) -> bool:
        if pos >= len(tokens):
            return False
        k, v = tokens[pos]
        return k == kind and (value is None or v == value)

    def describe(i: int) -> str:
        return f"'{tokens[i][1]}'" if i < len(tokens) else "the end of the formula"

    def name_at(after: str) -> str:
        nonlocal pos
        if not peek("name"):
            raise ValueError(f"Expected an activity name after {after}, found {describe(pos)}")
        name = tokens[pos][1]
        names.add(name)
        pos += 1
        return name

    def atom():
        nonlocal pos
        if peek("op", "NOT"):
            pos += 1
            sub = atom()
            return lambda a: not sub(a)
        if peek("("):
            pos += 1
            inner = disjunction()
            if not peek(")"):
                raise ValueError(f"Expected ')', found {describe(pos)}")
            pos += 1
            return inner
        if not peek("name"):
            raise ValueError(f"Expected an activity name, '(' or NOT, found {describe(pos)}")
        lhs = name_at("the start")
        if pos < len(tokens) and tokens[pos][0] == "op" and tokens[pos][1] in _LTL_BINARY:
            op = tokens[pos][1]
            pos += 1
            rhs = name_at(op)
            if op == "BEFORE":
                return lambda a: lhs in a and rhs in a and a.index(lhs) < a.index(rhs)
            if op == "AFTER":
                return lambda a: lhs in a and rhs in a and a.index(lhs) > a.index(rhs)
            if op == "ALWAYS_WITH":
                return lambda a: lhs not in a or rhs in a
            return lambda a: not (lhs in a and rhs in a)  # NEVER_WITH
        if peek("op", "AT_LEAST_ONCE"):
            pos += 1
            return lambda a: lhs in a
        if peek("op", "EXACTLY_ONCE"):
            pos += 1
            return lambda a: a.count(lhs) == 1
        return lambda a: lhs in a

    def conjunction():
        nonlocal pos
        fn = atom()
        while peek("op", "AND"):
            pos += 1
            left, right = fn, atom()
            fn = lambda a, left=left, right=right: left(a) and right(a)
        return fn

    def disjunction():
        nonlocal pos
        fn = conjunction()
        while peek("op", "OR"):
            pos += 1
            left, right = fn, conjunction()
            fn = lambda a, left=left, right=right: left(a) or right(a)
        return fn

    predicate = disjunction()
    if pos < len(tokens):
        raise ValueError(f"Unexpected {describe(pos)} at token {pos + 1}")
    return predicate, names


def _skeleton_native(df: pd.DataFrame) -> dict | None:
    """``get_log_skeleton`` with its counts from Rust, when case and
    activity are plain str columns and the activities few enough for
    tables. The rules applied to the counts are the ones spelled out in
    ``get_log_skeleton``, which is what runs otherwise."""
    import flowminer_accel as _rs

    from app.services.pm import encoding as _enc

    cc = _enc.column_codes(df, CASE_COL)
    ac = _enc.column_codes(df, ACTIVITY_COL) if cc is not None else None
    if ac is None or len(ac) > _NATIVE_COUNT_MAX_ACTIVITIES:
        return None
    # Cases in sorted order (groupby's), events in frame order within one.
    case = cc.sorted_codes
    order = np.argsort(case, kind="stable")
    acts = np.ascontiguousarray(ac.codes[order], dtype=np.int32)
    offsets = np.zeros(len(cc) + 1, dtype=np.int64)
    np.cumsum(np.bincount(case, minlength=len(cc)), out=offsets[1:])
    n = len(ac)
    names = [str(a) for a in ac.uniques.tolist()]
    c = _rs.skeleton_counts(offsets, acts, n)
    events = c["events"]
    equivalence, after, follows, both = (c[k].reshape(n, n) for k in ("equivalence", "after", "follows", "both"))
    need = events[:, None]  # the events of A, for row A
    off_diagonal = ~np.eye(n, dtype=bool)

    def pairs(mask: np.ndarray) -> list[list[str]]:
        rows, cols = np.nonzero(mask)
        return sorted([names[i], names[j]] for i, j in zip(rows.tolist(), cols.tolist()))

    constraints = {
        "equivalence": pairs((equivalence >= need) & (equivalence > 0)),
        "always_after": pairs((after >= need) & (after > 0)),
        # (A, B) is "always before" when B comes before A often enough.
        "always_before": pairs((after.T >= need) & (after.T > 0)),
        "never_together": pairs((both == 0) & off_diagonal),
        "directly_follows": pairs((follows >= need) & (follows > 0)),
    }
    n_cases = len(cc)
    seen_in_order = pd.unique(acts).tolist()  # activities in order of first appearance
    per_case = c["per_case"]
    cases = c["cases"].tolist()
    constraints["activ_freq"] = {
        names[a]: ([0] if cases[a] < n_cases else []) + [int(k) for k in per_case[a]]
        for a in seen_in_order
    }
    return {"constraints": constraints}


def get_log_skeleton(df: pd.DataFrame) -> dict:
    """
    Discover the log skeleton — six families of declarative constraints
    matching pm4py's `discover_log_skeleton` output exactly (noise=0).

    Faithful O(N·k) replacement
    ────────────────────────────
    pm4py's reference implementation calls `trace_skel.after` / `before`
    which generate every (i,j) pair in a trace — O(n²) per trace. On the
    Forklift log (3 cases × ~2579 events) that's ~20M Python tuples.

    This implementation builds the after-set for each unique trace
    variant in O(n·k) by walking left-to-right with a running "seen"
    set. Before-set is derived by swapping; combos (for
    never_together) by taking k² pairs from the activity set;
    directly-follows by a single adjacent-pair scan. All family
    accumulators use the exact same `>= all_activs[x]` threshold that
    pm4py uses, so the output set is byte-identical to pm4py's.

    Families (pm4py semantics, reproduced verbatim):
      - equivalence:     (x,y) where every trace has freq[x] == freq[y]
      - always_after:    (A,B) where every trace has exactly one A and
                         ≥1 B after it, OR no A (strict pm4py rule)
      - always_before:   symmetric
      - never_together:  (x,y) where no trace contains both
      - directly_follows: (A,B) where total count of "A→B consecutive"
                         pairs across log ≥ total events of A (i.e.
                         every A is directly followed by B)
      - activ_freq:      per-activity, set of per-trace occurrence counts
    """
    from collections import Counter

    native = _skeleton_native(df)
    if native is not None:
        return native

    # Trace variants: matches pm4py.util.pandas_utils.get_traces.
    # NB: default groupby sorts by case_id, which matches pm4py.
    traces = [
        tuple(x)
        for x in df.groupby(CASE_COL)[ACTIVITY_COL].agg(list).to_dict().values()
    ]
    logs_traces: "Counter[tuple]" = Counter(traces)
    all_activs: "Counter[str]" = Counter()
    for trace_variant, variant_freq in logs_traces.items():
        for act in trace_variant:
            all_activs[act] += variant_freq
    events_count = sum(len(t) * f for t, f in logs_traces.items())

    equiv_sum: "Counter[tuple]" = Counter()
    after_count: "Counter[tuple]" = Counter()
    before_count: "Counter[tuple]" = Counter()
    df_count: "Counter[tuple]" = Counter()
    never_dec: "Counter[tuple]" = Counter()
    activ_freq_raw: dict[str, "Counter[int]"] = {
        act: Counter() for act in all_activs
    }

    for trace_variant, variant_freq in logs_traces.items():
        n = len(trace_variant)
        freq = Counter(trace_variant)

        # equivalence per-trace: Σ over (x,y) with freq[x]==freq[y] of freq[x]
        for x, fx in freq.items():
            for y, fy in freq.items():
                if x != y and fx == fy:
                    equiv_sum[(x, y)] += fx * variant_freq

        # after-set in O(n·k): left-to-right, track "seen so far".
        # Inner loop naturally emits (a,a) the second time a is seen.
        after_set: set[tuple] = set()
        seen_left: set = set()
        for act in trace_variant:
            for prev in seen_left:
                after_set.add((prev, act))
            seen_left.add(act)
        for pair in after_set:
            after_count[pair] += variant_freq
            # before-set is just the swap; pm4py's trace_skel.before
            # yields (trace[i], trace[j]) with j<i so its set is the
            # reverse of after-set's tuples.
            before_count[(pair[1], pair[0])] += variant_freq

        # directly-follows counter (counts duplicate consecutive pairs)
        for i in range(n - 1):
            df_count[(trace_variant[i], trace_variant[i + 1])] += variant_freq

        # never_together decrement: one hit per (x,y) with x!=y both
        # present in the trace — pm4py's combos() returns a set.
        acts_in_trace = list(freq.keys())
        for x in acts_in_trace:
            for y in acts_in_trace:
                if x != y:
                    never_dec[(x, y)] += variant_freq

        # activ_freq: per-trace activity count (pad missing with 0)
        for a in all_activs:
            activ_freq_raw[a][freq.get(a, 0)] += variant_freq

    equivalence_set = {
        (x, y) for (x, y), s in equiv_sum.items() if s >= all_activs[x]
    }
    always_after_set = {
        (A, B) for (A, B), s in after_count.items() if s >= all_activs[A]
    }
    always_before_set = {
        (A, B) for (A, B), s in before_count.items() if s >= all_activs[A]
    }
    never_together_set = {
        (x, y)
        for x in all_activs
        for y in all_activs
        if x != y and (x, y) not in never_dec
    }
    directly_follows_set = {
        (A, B) for (A, B), s in df_count.items() if s >= all_activs[A]
    }

    # activ_freq: faithful port of pm4py's truncation loop at
    # noise_threshold=0. The loop rarely truncates anything because
    # the accumulator is in "trace counts" units and the threshold
    # is in "event counts" units — but we reproduce it exactly so
    # any edge case behaves identically.
    activ_freq_out: dict[str, set] = {}
    for act, cnt_counter in activ_freq_raw.items():
        sorted_items = sorted(
            cnt_counter.items(), key=lambda x: x[1], reverse=True
        )
        added = 0
        i = 0
        while i < len(sorted_items):
            added += sorted_items[i][1]
            if added >= events_count:
                sorted_items = sorted_items[: min(i + 1, len(sorted_items))]
            i += 1
        activ_freq_out[act] = set(v for (v, _) in sorted_items)

    skeleton = {
        "equivalence": equivalence_set,
        "always_after": always_after_set,
        "always_before": always_before_set,
        "never_together": never_together_set,
        "directly_follows": directly_follows_set,
        "activ_freq": activ_freq_out,
    }

    # JSON shape: every relation is a sorted list of [a, b] pairs (pm4py's
    # tuples), and activ_freq maps each activity to a sorted list of
    # per-case counts. Pairs used to be stringified tuples such as
    # "('a', 'b')", which no client could split back into two names.
    def _pairs(pairs: set) -> list[list[str]]:
        return sorted([str(a), str(b)] for a, b in pairs)

    constraints = {
        key: _pairs(skeleton[key])
        for key in ("equivalence", "always_after", "always_before",
                    "never_together", "directly_follows")
    }
    constraints["activ_freq"] = {
        str(act): sorted(int(n) for n in counts)
        for act, counts in skeleton["activ_freq"].items()
    }
    return {"constraints": constraints}


_DECLARE_NARRATIVES = {
    "Existence":           lambda a, _: f"'{a}' occurs at least once in the case.",
    "Absence":             lambda a, _: f"'{a}' never occurs in the case.",
    "ExactlyOne":          lambda a, _: f"'{a}' occurs exactly once per case.",
    "Init":                lambda a, _: f"'{a}' is always the first activity in the case.",
    "End":                 lambda a, _: f"'{a}' is always the last activity in the case.",
    "RespondedExistence":  lambda a, b: f"If '{a}' occurs, '{b}' also occurs in the same case, before or after it.",
    "Response":            lambda a, b: f"Whenever '{a}' occurs, '{b}' eventually follows in the same case.",
    "Precedence":          lambda a, b: f"'{b}' only occurs after '{a}' has occurred.",
    "Succession":          lambda a, b: f"Every '{a}' is eventually followed by '{b}', and every '{b}' comes after an '{a}'.",
    "AlternateResponse":   lambda a, b: f"Each '{a}' is followed by '{b}' before the next '{a}'.",
    "AlternatePrecedence": lambda a, b: f"Each '{b}' comes after an '{a}' that follows the previous '{b}'.",
    "AlternateSuccession": lambda a, b: f"'{a}' and '{b}' alternate: '{a}', then '{b}', then '{a}' again, and so on.",
    "ChainResponse":       lambda a, b: f"Each '{a}' is immediately followed by '{b}'.",
    "ChainPrecedence":     lambda a, b: f"Each '{b}' is immediately preceded by '{a}'.",
    "ChainSuccession":     lambda a, b: f"'{a}' and '{b}' only occur as a pair, '{a}' immediately followed by '{b}'.",
    "CoExistence":         lambda a, b: f"If '{a}' occurs, '{b}' also occurs (and vice versa).",
    "NotCoExistence":      lambda a, b: f"'{a}' and '{b}' never both appear in the same case.",
    "Choice":              lambda a, b: f"At least one of '{a}' or '{b}' occurs in every case.",
    "ExclusiveChoice":     lambda a, b: f"Exactly one of '{a}' or '{b}' occurs in every case, never both and never neither.",
}


def _alternate_response_ok(a_pos: list[int], b_pos: list[int]) -> bool:
    """Every A has a B after it and before the next A."""
    j = 0
    for i, a in enumerate(a_pos):
        next_a = a_pos[i + 1] if i + 1 < len(a_pos) else None
        while j < len(b_pos) and b_pos[j] <= a:
            j += 1
        if j >= len(b_pos) or (next_a is not None and b_pos[j] >= next_a):
            return False
    return True


def _alternate_precedence_ok(a_pos: list[int], b_pos: list[int]) -> bool:
    """Every B has an A before it and after the previous B."""
    j = 0
    prev_b = -1
    for b in b_pos:
        while j < len(a_pos) and a_pos[j] <= prev_b:
            j += 1
        if j >= len(a_pos) or a_pos[j] >= b:
            return False
        prev_b = b
    return True


def get_declare(df: pd.DataFrame, support_threshold: float = 0.7) -> dict:
    """
    Discover DECLARE constraints from the event log.

    One scan over the distinct variants (weighted by case count) evaluates
    every template for every activity and every ordered activity pair.
    The template semantics match pm4py's ``discover_declare`` (2.7), which
    the audit tests compare against.

    Templates:
        Existence, Absence, ExactlyOne, Init, End (one activity)
        RespondedExistence, Response, Precedence, Succession,
        AlternateResponse, AlternatePrecedence, AlternateSuccession,
        ChainResponse, ChainPrecedence, ChainSuccession (ordered pair,
        evaluated in both directions)
        CoExistence, NotCoExistence, Choice, ExclusiveChoice (unordered pair)

    Support and confidence are ratios in [0, 1]:
        support     cases where the rule applies and holds, over all cases
        confidence  the same cases over the cases where the rule applies
                    (the activation: A for Response-like templates, B for
                    Precedence-like ones, A or B for Succession-like ones)

    Args:
        support_threshold: only return rules where support >= this value
            (default 0.7, so 70% of cases must satisfy the rule).

    Returns:
        dict with rules (list of {template, activity_a, activity_b,
        support, confidence, narrative}), total_cases and support_threshold.
    """
    from collections import defaultdict as _dd

    variant_items = _variant_items(df)
    total_cases = sum(f for _, f in variant_items)
    result = {"rules": [], "total_cases": total_cases, "support_threshold": support_threshold}
    if total_cases == 0:
        return result

    all_activities: set[str] = {a for seq, _ in variant_items for a in seq}

    # Per-activity case counts
    act_cases: dict[str, int] = _dd(int)        # cases containing A
    act_exactly_one: dict[str, int] = _dd(int)  # cases with exactly one A
    act_init: dict[str, int] = _dd(int)         # cases starting with A
    act_end: dict[str, int] = _dd(int)          # cases ending with A

    # Ordered-pair case counts: cases that contain both A and B and satisfy
    # the template for (A, B). A template can only hold non-vacuously when
    # both occur, so pairs that never co-occur stay at zero.
    pair_both: dict[tuple, int] = _dd(int)
    holds: dict[str, dict[tuple, int]] = {
        t: _dd(int) for t in (
            "Response", "Precedence", "Succession",
            "AlternateResponse", "AlternatePrecedence", "AlternateSuccession",
            "ChainResponse", "ChainPrecedence", "ChainSuccession",
        )
    }

    native = _pair_counts(variant_items)
    if native is not None:
        # The same counts from Rust (see rust_accel/src/misc/declare.rs).
        acts_sorted, counts = native
        for a, n_a, n_one, n_init, n_end in zip(
            acts_sorted, counts["cases"].tolist(), counts["exactly_one"].tolist(),
            counts["init"].tolist(), counts["end"].tolist(),
        ):
            act_cases[a], act_exactly_one[a], act_init[a], act_end[a] = n_a, n_one, n_init, n_end
        pair_both.update(_pair_dict(acts_sorted, counts["both"]))
        for template in holds:
            holds[template].update(_pair_dict(acts_sorted, counts[template]))
        variant_items = []
    for seq, freq in variant_items:
        pos = _positions(seq)
        n = len(seq)
        # The activities right after / right before each activity's
        # occurrences (None for the trace end / start).
        nxt = {a: {seq[i + 1] if i + 1 < n else None for i in p} for a, p in pos.items()}
        prv = {a: {seq[i - 1] if i > 0 else None for i in p} for a, p in pos.items()}

        for a, pa in pos.items():
            act_cases[a] += freq
            if len(pa) == 1:
                act_exactly_one[a] += freq
        act_init[seq[0]] += freq
        act_end[seq[-1]] += freq

        for a, pa in pos.items():
            for b, pb in pos.items():
                if a == b:
                    continue
                ab = (a, b)
                pair_both[ab] += freq
                # Response(A,B): the last A has a B after it.
                response = pa[-1] < pb[-1]
                # Precedence(A,B): the first B has an A before it.
                precedence = pa[0] < pb[0]
                alt_response = response and _alternate_response_ok(pa, pb)
                alt_precedence = precedence and _alternate_precedence_ok(pa, pb)
                chain_response = nxt[a] == {b}
                chain_precedence = prv[b] == {a}
                for template, ok in (
                    ("Response", response),
                    ("Precedence", precedence),
                    ("Succession", response and precedence),
                    ("AlternateResponse", alt_response),
                    ("AlternatePrecedence", alt_precedence),
                    ("AlternateSuccession", alt_response and alt_precedence),
                    ("ChainResponse", chain_response),
                    ("ChainPrecedence", chain_precedence),
                    ("ChainSuccession", chain_response and chain_precedence),
                ):
                    if ok:
                        holds[template][ab] += freq

    def _narrative(template: str, a: str, b: str | None) -> str:
        fn = _DECLARE_NARRATIVES.get(template)
        if fn:
            return fn(a, b or "")
        return f"{template}: {a}" + (f", {b}" if b else "")

    rules: list[dict] = []

    def _add(template, act_a, act_b, satisfied, activated):
        support = satisfied / total_cases
        if support < support_threshold or support == 0:
            return
        rules.append({
            "template": template,
            "activity_a": act_a,
            "activity_b": act_b,
            "support": round(support, 4),
            "confidence": round(satisfied / activated, 4) if activated else 0.0,
            "narrative": _narrative(template, act_a, act_b),
        })

    activities = sorted(all_activities)

    # One activity
    for a in activities:
        n_a = act_cases[a]
        _add("Existence", a, None, n_a, total_cases)
        _add("Absence", a, None, total_cases - n_a, total_cases)
        _add("ExactlyOne", a, None, act_exactly_one[a], n_a)
        _add("Init", a, None, act_init[a], n_a)
        _add("End", a, None, act_end[a], n_a)

    # Ordered pairs, both directions
    for a in activities:
        for b in activities:
            if a == b:
                continue
            ab = (a, b)
            n_a, n_b = act_cases[a], act_cases[b]
            n_either = n_a + n_b - pair_both[ab]
            _add("RespondedExistence", a, b, pair_both[ab], n_a)
            _add("Response", a, b, holds["Response"][ab], n_a)
            _add("Precedence", a, b, holds["Precedence"][ab], n_b)
            _add("Succession", a, b, holds["Succession"][ab], n_either)
            _add("AlternateResponse", a, b, holds["AlternateResponse"][ab], n_a)
            _add("AlternatePrecedence", a, b, holds["AlternatePrecedence"][ab], n_b)
            _add("AlternateSuccession", a, b, holds["AlternateSuccession"][ab], n_either)
            _add("ChainResponse", a, b, holds["ChainResponse"][ab], n_a)
            _add("ChainPrecedence", a, b, holds["ChainPrecedence"][ab], n_b)
            _add("ChainSuccession", a, b, holds["ChainSuccession"][ab], n_either)

    # Unordered pairs
    for i, a in enumerate(activities):
        for b in activities[i + 1:]:
            n_a, n_b = act_cases[a], act_cases[b]
            n_both = pair_both[(a, b)]
            # Confidence is the weaker direction, min(n_both/n_a, n_both/n_b).
            _add("CoExistence", a, b, n_both, max(n_a, n_b))
            _add("NotCoExistence", a, b, total_cases - n_both, total_cases)
            _add("Choice", a, b, n_a + n_b - n_both, total_cases)
            _add("ExclusiveChoice", a, b, n_a + n_b - 2 * n_both, total_cases)

    result["rules"] = rules
    return result


# ─────────────────────────────────────────────────────────────────────────
# SLA-aware Timed-Declare conformance
# ─────────────────────────────────────────────────────────────────────────

# Unit → seconds, used to (a) convert an SLA bound to seconds and (b)
# convert a measured duration back into the bound's unit for reporting.
_UNIT_SECONDS = {
    "minutes": 60.0,
    "hours": 3600.0,
    "days": 86400.0,
}

# Sample cap for violating_case_ids so a 1M-case log can't return a list
# that dwarfs the rest of the payload.
_VIOLATION_SAMPLE = 200


def _tt_stats(values: list[float], unit: str) -> dict:
    """Build a time-to-violation stats dict (values already in *unit*)."""
    if not values:
        return {"count": 0, "mean": None, "median": None,
                "p95": None, "max": None, "unit": unit}
    arr = np.asarray(values, dtype="float64")
    return {
        "count": int(arr.size),
        "mean": round(float(arr.mean()), 3),
        "median": round(float(np.median(arr)), 3),
        "p95": round(float(np.percentile(arr, 95)), 3),
        "max": round(float(arr.max()), 3),
        "unit": unit,
    }


def _timed_narrative(c: dict, bound_value: float, unit: str) -> str:
    a = c.get("activity_a") or ""
    b = c.get("activity_b") or ""
    win = f"{bound_value:g} {unit}" + (" (business days)" if c.get("business_days") else "")
    t = c.get("type")
    if t == "response":
        return f"After '{a}', '{b}' must follow within {win}."
    if t == "precedence":
        return f"'{b}' must be preceded by '{a}' within {win}."
    if t == "existence":
        return f"'{a}' must occur within {win} of the case starting."
    if t == "absence":
        return f"'{a}' must NOT occur within {win} of the case starting."
    return f"{t}: {a}" + (f" / {b}" if b else "")


def check_timed_declare(df: pd.DataFrame, constraints: list[dict]) -> dict:
    """Evaluate time-bounded (SLA-aware) DECLARE-style constraints over a log.

    Each constraint is a dict with keys:
        type:          one of 'response', 'precedence', 'existence', 'absence'
        activity_a:    str (the trigger / target activity)
        activity_b:    str | None (required for response/precedence)
        bound_value:   float > 0 — the SLA window magnitude T
        bound_unit:    'minutes' | 'hours' | 'days'
        business_days: bool — measure T over Mon–Fri working time
        label:         str | None — optional display name

    Semantics (per case):
        response(A,B,T):   for every occurrence of A, some B must occur
                           strictly after it within T. Each A occurrence is
                           an obligation; a case violates if ANY A obligation
                           is unmet. Time-to-violation = the smallest A→(next
                           reachable B) gap that exceeds T (or, if no B at
                           all, the A→case-end elapsed).
        precedence(A,B,T): for every occurrence of B, some A must occur
                           strictly before it within T. A case violates if
                           ANY B lacks a qualifying A. TtV = the offending
                           A→B gap (or B's distance from case start when no
                           prior A).
        existence(A,_,T):  A must occur within T of the case's first event.
                           Cases with no A, or whose first A is later than T,
                           violate. TtV = elapsed-to-first-A (or whole case
                           span when A is absent).
        absence(A,_,T):    A must NOT occur within T of the case start. A
                           case with an A inside the window violates. TtV =
                           elapsed-to-first-A inside the window.

    Only cases that *activate* a constraint count toward its denominator:
      - response: cases containing ≥1 A
      - precedence: cases containing ≥1 B
      - existence / absence: all cases (the window always applies)

    Returns a dict matching TimedDeclareResponse: total_cases + a per-
    constraint result carrying violation_rate, a bounded sample of
    violating_case_ids, and time-to-violation stats.
    """
    if df.empty:
        return {"total_cases": 0, "results": []}
    coded = _timed_declare_coded(df, constraints)
    if coded is not None:
        return coded
    return _timed_declare_frames(df, constraints)


def _timed_declare_frames(df: pd.DataFrame, constraints: list[dict]) -> dict:
    """``check_timed_declare`` with a Python list per case. The route for
    logs ``_timed_declare_coded`` declines, and what its tests compare with."""
    # Sort once; group preserves order within each case.
    sdf = df.sort_values([CASE_COL, TIMESTAMP_COL])
    total_cases = int(sdf[CASE_COL].nunique())

    # Pre-materialize per-case ordered (activity, timestamp) sequences once so
    # every constraint reuses them instead of re-grouping the frame N times.
    # ts stored as numpy datetime64 for cheap business/wall-clock math.
    case_seqs: dict = {}
    for case_id, grp in sdf.groupby(CASE_COL, sort=False):
        acts = grp[ACTIVITY_COL].astype(str).tolist()
        ts = grp[TIMESTAMP_COL]
        case_seqs[str(case_id)] = (acts, ts)

    results: list[dict] = []

    for c in constraints:
        ctype = str(c.get("type", "")).lower()
        a = str(c.get("activity_a", ""))
        b = c.get("activity_b")
        b = str(b) if b is not None else None
        bound_value = float(c.get("bound_value", 0) or 0)
        unit = str(c.get("bound_unit", "hours")).lower()
        if unit not in _UNIT_SECONDS:
            unit = "hours"
        business_days = bool(c.get("business_days", False))
        bound_seconds = bound_value * _UNIT_SECONDS[unit]

        evaluated = 0
        violating = 0
        violating_ids: list[str] = []
        ttv_values: list[float] = []  # in the constraint's unit

        for case_id, (acts, ts) in case_seqs.items():
            # Build aligned arrays for this case.
            ts_list = list(ts)
            n = len(acts)

            if ctype in ("response", "precedence") and b is None:
                # Binary constraint missing its B — cannot evaluate; skip.
                continue

            if ctype == "response":
                a_idx = [i for i, x in enumerate(acts) if x == a]
                if not a_idx:
                    continue  # not activated
                evaluated += 1
                b_idx = [i for i, x in enumerate(acts) if x == b]
                worst_gap = None  # seconds, only set on violation
                case_violates = False
                # last B timestamp for the "no later B" check
                for ai in a_idx:
                    a_ts = ts_list[ai]
                    # earliest B strictly after this A
                    next_b = None
                    for bi in b_idx:
                        if bi > ai:
                            next_b = ts_list[bi]
                            break
                    if next_b is None:
                        # No B follows: obligation unmet. Gap = A→case end.
                        gap = _pair_elapsed(a_ts, ts_list[-1], business_days)
                        case_violates = True
                        if worst_gap is None or gap > worst_gap:
                            worst_gap = gap
                    else:
                        gap = _pair_elapsed(a_ts, next_b, business_days)
                        if gap > bound_seconds:
                            case_violates = True
                            if worst_gap is None or gap > worst_gap:
                                worst_gap = gap
                if case_violates:
                    violating += 1
                    if len(violating_ids) < _VIOLATION_SAMPLE:
                        violating_ids.append(case_id)
                    if worst_gap is not None:
                        ttv_values.append(worst_gap / _UNIT_SECONDS[unit])

            elif ctype == "precedence":
                b_idx = [i for i, x in enumerate(acts) if x == b]
                if not b_idx:
                    continue  # not activated
                evaluated += 1
                a_idx = [i for i, x in enumerate(acts) if x == a]
                worst_gap = None
                case_violates = False
                for bi in b_idx:
                    b_ts = ts_list[bi]
                    # latest A strictly before this B
                    prev_a = None
                    for ai in reversed(a_idx):
                        if ai < bi:
                            prev_a = ts_list[ai]
                            break
                    if prev_a is None:
                        # No prior A: gap = case start → B.
                        gap = _pair_elapsed(ts_list[0], b_ts, business_days)
                        case_violates = True
                        if worst_gap is None or gap > worst_gap:
                            worst_gap = gap
                    else:
                        gap = _pair_elapsed(prev_a, b_ts, business_days)
                        if gap > bound_seconds:
                            case_violates = True
                            if worst_gap is None or gap > worst_gap:
                                worst_gap = gap
                if case_violates:
                    violating += 1
                    if len(violating_ids) < _VIOLATION_SAMPLE:
                        violating_ids.append(case_id)
                    if worst_gap is not None:
                        ttv_values.append(worst_gap / _UNIT_SECONDS[unit])

            elif ctype in ("existence", "absence"):
                evaluated += 1  # window always applies to every case
                case_start = ts_list[0]
                first_a_ts = None
                for i, x in enumerate(acts):
                    if x == a:
                        first_a_ts = ts_list[i]
                        break
                if ctype == "existence":
                    if first_a_ts is None:
                        # A absent → violation; gap = whole case span.
                        gap = _pair_elapsed(case_start, ts_list[-1], business_days)
                        violating += 1
                        if len(violating_ids) < _VIOLATION_SAMPLE:
                            violating_ids.append(case_id)
                        ttv_values.append(gap / _UNIT_SECONDS[unit])
                    else:
                        gap = _pair_elapsed(case_start, first_a_ts, business_days)
                        if gap > bound_seconds:
                            violating += 1
                            if len(violating_ids) < _VIOLATION_SAMPLE:
                                violating_ids.append(case_id)
                            ttv_values.append(gap / _UNIT_SECONDS[unit])
                else:  # absence
                    if first_a_ts is not None:
                        gap = _pair_elapsed(case_start, first_a_ts, business_days)
                        if gap <= bound_seconds:
                            # A occurred inside the forbidden window → violation
                            violating += 1
                            if len(violating_ids) < _VIOLATION_SAMPLE:
                                violating_ids.append(case_id)
                            ttv_values.append(gap / _UNIT_SECONDS[unit])
            else:
                # Unknown type: emit an empty (non-evaluated) result so the
                # caller still sees the constraint echoed back.
                continue

        violation_rate = round(violating / evaluated, 4) if evaluated else 0.0
        results.append({
            "type": ctype,
            "activity_a": a,
            "activity_b": b,
            "bound_value": bound_value,
            "bound_unit": unit,
            "business_days": business_days,
            "label": c.get("label"),
            "narrative": _timed_narrative(c, bound_value, unit),
            "evaluated_cases": evaluated,
            "satisfied_cases": evaluated - violating,
            "violating_cases": violating,
            "violation_rate": violation_rate,
            "violating_case_ids": violating_ids,
            "time_to_violation": _tt_stats(ttv_values, unit),
        })

    return {"total_cases": total_cases, "results": results}


def _elapsed_many(start_ns: np.ndarray, end_ns: np.ndarray, business_days: bool) -> np.ndarray:
    """``_pair_elapsed`` for arrays of nanosecond timestamps, with the same
    float operations in the same order, so the seconds are the same floats."""
    # Timedelta.total_seconds() drops what is below a microsecond.
    raw = ((end_ns - start_ns) // 1000) / 1e6
    if not business_days:
        return np.where(raw <= 0, 0.0, raw)
    day = 86400.0

    def weekend_seconds_before(t):
        d = t // day
        dow = (d + 3.0) % 7.0
        dm = d - 4.0
        full_weeks = dm // 7.0
        rem_days = dm - full_weeks * 7.0
        leading_weekend = np.maximum(0.0, np.minimum(2.0, rem_days - 5.0))
        whole = (full_weeks * 2.0 + leading_weekend) * day
        intraday = t - d * day
        return whole + np.where(dow >= 5.0, 1.0, 0.0) * intraday

    s = start_ns / 1e9
    e = end_ns / 1e9
    business = (e - s) - (weekend_seconds_before(e) - weekend_seconds_before(s))
    return np.where(raw <= 0, 0.0, np.maximum(0.0, business))


def _timed_declare_coded(df: pd.DataFrame, constraints: list[dict]) -> dict | None:
    """``check_timed_declare`` on arrays: no list per case, no loop over the
    cases. None when the log is not plain enough (case ids and activities
    must be ``str`` without gaps, timestamps nanosecond datetimes without
    gaps); the caller then takes the route with a list per case."""
    import flowminer_accel as _rs

    from app.services.pm import encoding as _enc

    ts = df[TIMESTAMP_COL]
    if not pd.api.types.is_datetime64_any_dtype(ts) or ts.dt.unit != "ns" or ts.isna().any():
        return None
    cc = _enc.column_codes(df, CASE_COL)
    ac = _enc.column_codes(df, ACTIVITY_COL) if cc is not None else None
    if ac is None:
        return None

    # Rows by case (in sorted order of the ids), then time, then file order:
    # the order sort_values([case, time]) gives.
    t = np.ascontiguousarray(ts.to_numpy(dtype="datetime64[ns]").view("int64"))
    order = _rs.log_order(cc.sorted_codes.astype(np.int32, copy=False), t)
    t = t[order]
    case = cc.sorted_codes[order]
    act = ac.codes[order]
    n = len(t)
    lead = np.ones(n, dtype=bool)
    lead[1:] = case[1:] != case[:-1]
    starts = np.flatnonzero(lead)
    n_cases = len(starts)
    case_of = np.cumsum(lead) - 1
    first_row = starts[case_of]
    last_of_case = np.append(starts[1:], n) - 1
    last_row = last_of_case[case_of]
    case_ids = cc.sorted_uniques
    code_of = {name: code for code, name in enumerate(ac.uniques.tolist())}
    rows_all = np.arange(n)

    def per_case(cases: np.ndarray, violates: np.ndarray, gap: np.ndarray):
        """Obligations in row order, each in case ``cases``: how many cases
        have one, which of them have a violated one, and their largest
        violated gap."""
        if not len(cases):
            return 0, np.empty(0, dtype=np.int64), np.empty(0)
        new = np.ones(len(cases), dtype=bool)
        new[1:] = cases[1:] != cases[:-1]
        evaluated = int(new.sum())
        cases, gap = cases[violates], gap[violates]
        if not len(cases):
            return evaluated, np.empty(0, dtype=np.int64), np.empty(0)
        new = np.ones(len(cases), dtype=bool)
        new[1:] = cases[1:] != cases[:-1]
        at = np.flatnonzero(new)
        return evaluated, cases[at], np.maximum.reduceat(gap, at)

    results: list[dict] = []
    for c in constraints:
        ctype = str(c.get("type", "")).lower()
        a = str(c.get("activity_a", ""))
        b = c.get("activity_b")
        b = str(b) if b is not None else None
        bound_value = float(c.get("bound_value", 0) or 0)
        unit = str(c.get("bound_unit", "hours")).lower()
        if unit not in _UNIT_SECONDS:
            unit = "hours"
        business_days = bool(c.get("business_days", False))
        bound_seconds = bound_value * _UNIT_SECONDS[unit]
        ca = code_of.get(a, -1)
        cb = code_of.get(b, -1) if b is not None else -1

        evaluated = 0
        bad_cases = np.empty(0, dtype=np.int64)
        worst = np.empty(0)
        if ctype == "response" and b is not None:
            rows = np.flatnonzero(act == ca)
            # The first B after each row, or n when none is left in the log.
            later = np.minimum.accumulate(np.where(act == cb, rows_all, n)[::-1])[::-1]
            nxt = np.append(later[1:], n)[rows]
            found = nxt <= last_row[rows]
            gap = _elapsed_many(t[rows], t[np.where(found, nxt, last_row[rows])], business_days)
            evaluated, bad_cases, worst = per_case(case_of[rows], ~found | (gap > bound_seconds), gap)
        elif ctype == "precedence" and b is not None:
            rows = np.flatnonzero(act == cb)
            # The last A before each row, or -1.
            earlier = np.maximum.accumulate(np.where(act == ca, rows_all, -1))
            prv = np.insert(earlier[:-1], 0, -1)[rows]
            found = prv >= first_row[rows]
            gap = _elapsed_many(t[np.where(found, prv, first_row[rows])], t[rows], business_days)
            evaluated, bad_cases, worst = per_case(case_of[rows], ~found | (gap > bound_seconds), gap)
        elif ctype in ("existence", "absence"):
            evaluated = n_cases
            # The first A of each case, or -1.
            rows = np.flatnonzero(act == ca)
            first_a = np.full(n_cases, -1, dtype=np.int64)
            first_a[case_of[rows[::-1]]] = rows[::-1]
            has = first_a >= 0
            gap = _elapsed_many(t[starts], t[np.where(has, first_a, last_of_case)], business_days)
            violates = (~has | (gap > bound_seconds)) if ctype == "existence" else (has & (gap <= bound_seconds))
            bad_cases = np.flatnonzero(violates)
            worst = gap[violates]

        violating = int(len(bad_cases))
        results.append({
            "type": ctype,
            "activity_a": a,
            "activity_b": b,
            "bound_value": bound_value,
            "bound_unit": unit,
            "business_days": business_days,
            "label": c.get("label"),
            "narrative": _timed_narrative(c, bound_value, unit),
            "evaluated_cases": evaluated,
            "satisfied_cases": evaluated - violating,
            "violating_cases": violating,
            "violation_rate": round(violating / evaluated, 4) if evaluated else 0.0,
            "violating_case_ids": [str(x) for x in case_ids[bad_cases[:_VIOLATION_SAMPLE]].tolist()],
            "time_to_violation": _tt_stats((worst / _UNIT_SECONDS[unit]).tolist(), unit),
        })

    return {"total_cases": n_cases, "results": results}


def _pair_elapsed(start, end, business_days: bool) -> float:
    """Elapsed seconds between two scalar pandas Timestamps, wall-clock or
    Mon–Fri business time. Negative spans clamp to 0."""
    if start is None or end is None:
        return 0.0
    try:
        raw = (end - start).total_seconds()
    except Exception:
        return 0.0
    if raw <= 0:
        return 0.0
    if not business_days:
        return raw
    return _business_seconds_scalar(start, end)


def _business_seconds_scalar(start, end) -> float:
    """Mon–Fri working-time seconds between two scalar Timestamps.

    Scalar twin of ``_business_seconds_between`` (the vectorized version is
    kept for any future bulk path). Counts the full 24h of each weekday and
    zero for Sat/Sun, so a 1-business-day SLA = 24 weekday-hours.
    """
    day = 86400.0
    s = start.value / 1e9  # ns → s since epoch (UTC instant)
    e = end.value / 1e9

    def weekend_seconds_before(t: float) -> float:
        d = t // day
        dow = (d + 3.0) % 7.0           # epoch (1970-01-01) is Thursday
        dm = d - 4.0                    # shift so each 7-day block starts Monday
        full_weeks = dm // 7.0
        rem_days = dm - full_weeks * 7.0
        leading_weekend = max(0.0, min(2.0, rem_days - 5.0))
        whole = (full_weeks * 2.0 + leading_weekend) * day
        intraday = t - d * day
        today_is_weekend = 1.0 if dow >= 5.0 else 0.0
        return whole + today_is_weekend * intraday

    raw = e - s
    business = raw - (weekend_seconds_before(e) - weekend_seconds_before(s))
    return max(0.0, business)
