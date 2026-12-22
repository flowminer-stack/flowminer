//! Inductive Miner (IM variant, log-based) — a faithful Rust port of pm4py
//! 2.7.22.4's `discover_process_tree_inductive` (default IM / UVCL path).
//!
//! Operates on the UVCL (a multiset of trace variants) exactly like pm4py.
//! Cut *detection* is purely structural (edge / start / end membership — edge
//! frequencies are irrelevant for IM, only IMf filters on them); projections
//! preserve variant frequencies. Returns a process tree which the Python side
//! turns into a pm4py ProcessTree for `structurally_language_equal` comparison.
//! The cut detection itself is in `discovery/cuts.rs`.
//!
//! NOT wired into the discovery service — this is a standalone, verified port.

use numpy::PyReadonlyArray1;
use pyo3::prelude::*;
use pyo3::types::{PyList, PyString, PyTuple};
use rayon::prelude::*;
use rustc_hash::{FxHashMap, FxHashSet};

pub(crate) use crate::discovery::cuts::{concurrency_cut, loop_cut, strict_sequence_cut, xor_cut};
use crate::discovery::cuts::{dense_has_cut, Bits, Dense};

pub(crate) type Variant = Vec<u32>;
pub(crate) type Uvcl = FxHashMap<Variant, u64>;

#[derive(Clone, Copy)]
pub(crate) enum Op {
    Seq,
    Xor,
    Par,
    Loop,
}

pub(crate) enum Tree {
    Leaf(Option<u32>), // Some(activity id) or None (tau)
    Node(Op, Vec<Tree>),
}

pub(crate) struct Dfg {
    pub(crate) edges: FxHashSet<(u32, u32)>,
    pub(crate) start: FxHashSet<u32>,
    pub(crate) end: FxHashSet<u32>,
    pub(crate) vertices: Vec<u32>, // sorted, unique
}

pub(crate) fn build_dfg(uvcl: &Uvcl) -> Dfg {
    let mut edges = FxHashSet::default();
    let mut start = FxHashSet::default();
    let mut end = FxHashSet::default();
    let mut vset = FxHashSet::default();
    for t in uvcl.keys() {
        if t.is_empty() {
            continue;
        }
        start.insert(t[0]);
        end.insert(*t.last().unwrap());
        for w in t.windows(2) {
            edges.insert((w[0], w[1]));
        }
        for &a in t {
            vset.insert(a);
        }
    }
    let mut vertices: Vec<u32> = vset.into_iter().collect();
    vertices.sort_unstable();
    Dfg { edges, start, end, vertices }
}

/// Activity id -> index of the group holding it (`NONE` if none). The
/// groups of a cut are disjoint.
struct GroupOf(Vec<u32>);

const NONE: u32 = u32::MAX;

impl GroupOf {
    fn new(groups: &[FxHashSet<u32>]) -> Self {
        let top = groups.iter().flatten().copied().max().map_or(0, |m| m as usize + 1);
        let mut v = vec![NONE; top];
        for (i, g) in groups.iter().enumerate() {
            for &a in g {
                v[a as usize] = i as u32;
            }
        }
        GroupOf(v)
    }
    #[inline]
    fn of(&self, a: u32) -> u32 {
        self.0.get(a as usize).copied().unwrap_or(NONE)
    }
}

// ── XOR cut ──────────────────────────────────────────────────────────

pub(crate) fn xor_project(uvcl: &Uvcl, groups: &[FxHashSet<u32>]) -> Vec<Uvcl> {
    let gof = GroupOf::new(groups);
    let mut logs: Vec<Uvcl> = vec![FxHashMap::default(); groups.len()];
    let mut counts = vec![0usize; groups.len()];
    for (t, &c) in uvcl {
        // group with the most of t's activities (count desc, index asc on ties)
        counts.iter_mut().for_each(|x| *x = 0);
        for &e in t {
            let g = gof.of(e);
            if g != NONE {
                counts[g as usize] += 1;
            }
        }
        let mut best = 0usize;
        for (gi, &cnt) in counts.iter().enumerate() {
            if cnt > counts[best] {
                best = gi;
            }
        }
        let nt: Variant = t.iter().copied().filter(|&e| gof.of(e) == best as u32).collect();
        *logs[best].entry(nt).or_insert(0) += c;
    }
    logs
}

// ── Sequence cut (strict) ────────────────────────────────────────────

/// Where group `gi`'s part of the trace ends: the cut after `start` that
/// keeps the most of the group's activities before it and the fewest
/// activities of later groups (earlier groups are ignored).
fn find_split_point(t: &[u32], gi: u32, start: usize, gof: &GroupOf) -> usize {
    let mut least_cost = 0i64;
    let mut pos = start;
    let mut cost = 0i64;
    for (i, &e) in t.iter().enumerate().skip(start) {
        let g = gof.of(e);
        if g == gi {
            cost -= 1;
        } else if g == NONE || g > gi {
            cost += 1;
        }
        if cost < least_cost {
            least_cost = cost;
            pos = i + 1;
        }
    }
    pos
}

pub(crate) fn sequence_project(uvcl: &Uvcl, groups: &[FxHashSet<u32>]) -> Vec<Uvcl> {
    let gof = GroupOf::new(groups);
    let mut logs: Vec<Uvcl> = vec![FxHashMap::default(); groups.len()];
    for (t, &c) in uvcl {
        let mut split_point = 0usize;
        for (i, log) in logs.iter_mut().enumerate() {
            let gi = i as u32;
            let new_split = find_split_point(t, gi, split_point, &gof);
            let trace_i: Variant = t[split_point..new_split].iter().copied().filter(|&e| gof.of(e) == gi).collect();
            *log.entry(trace_i).or_insert(0) += c;
            split_point = new_split;
        }
    }
    logs
}

// ── Concurrency (parallel) cut ───────────────────────────────────────

pub(crate) fn concurrency_project(uvcl: &Uvcl, groups: &[FxHashSet<u32>]) -> Vec<Uvcl> {
    let gof = GroupOf::new(groups);
    let mut logs: Vec<Uvcl> = vec![FxHashMap::default(); groups.len()];
    let mut parts: Vec<Variant> = vec![Vec::new(); groups.len()];
    for (t, &c) in uvcl {
        for &e in t {
            let g = gof.of(e);
            if g != NONE {
                parts[g as usize].push(e);
            }
        }
        for (log, part) in logs.iter_mut().zip(parts.iter_mut()) {
            *log.entry(std::mem::take(part)).or_insert(0) += c;
        }
    }
    logs
}

// ── Loop cut (this pm4py build: exactly [do, merged-redo]) ───────────

pub(crate) fn loop_project(uvcl: &Uvcl, groups: &[FxHashSet<u32>]) -> Vec<Uvcl> {
    // groups[1] is the single merged redo group
    let gof = GroupOf::new(groups);
    let mut do_log: Uvcl = FxHashMap::default();
    let mut redo_log: Uvcl = FxHashMap::default();
    for (t, &card) in uvcl {
        let mut do_trace: Variant = Vec::new();
        let mut redo_trace: Variant = Vec::new();
        for &e in t {
            match gof.of(e) {
                0 => {
                    do_trace.push(e);
                    if !redo_trace.is_empty() {
                        *redo_log.entry(std::mem::take(&mut redo_trace)).or_insert(0) += card;
                    }
                }
                1 => {
                    redo_trace.push(e);
                    if !do_trace.is_empty() {
                        *do_log.entry(std::mem::take(&mut do_trace)).or_insert(0) += card;
                    }
                }
                _ => {
                    if !do_trace.is_empty() {
                        *do_log.entry(std::mem::take(&mut do_trace)).or_insert(0) += card;
                    }
                    if !redo_trace.is_empty() {
                        *redo_log.entry(std::mem::take(&mut redo_trace)).or_insert(0) += card;
                    }
                }
            }
        }
        if !redo_trace.is_empty() {
            *redo_log.entry(redo_trace).or_insert(0) += card;
        }
        *do_log.entry(do_trace).or_insert(0) += card; // keep empty do slices
    }
    vec![do_log, redo_log]
}

// ── fall-throughs ────────────────────────────────────────────────────

pub(crate) fn alphabet_sorted(uvcl: &Uvcl) -> Vec<u32> {
    let mut s: FxHashSet<u32> = FxHashSet::default();
    for t in uvcl.keys() {
        for &a in t {
            s.insert(a);
        }
    }
    let mut v: Vec<u32> = s.into_iter().collect();
    v.sort_unstable();
    v
}

pub(crate) fn activity_once_per_trace_candidate(uvcl: &Uvcl) -> Option<u32> {
    let mut candidates: FxHashSet<u32> = alphabet_sorted(uvcl).into_iter().collect();
    for t in uvcl.keys() {
        let mut counts: FxHashMap<u32, u32> = FxHashMap::default();
        for &a in t {
            *counts.entry(a).or_insert(0) += 1;
        }
        let once: FxHashSet<u32> = counts.iter().filter(|(_, &c)| c == 1).map(|(&a, _)| a).collect();
        candidates = candidates.intersection(&once).cloned().collect();
        if candidates.is_empty() {
            return None;
        }
    }
    candidates.into_iter().min()
}

pub(crate) fn split_on_candidate(uvcl: &Uvcl, cand: u32) -> (Uvcl, Uvcl) {
    let mut l_a: Uvcl = FxHashMap::default();
    let mut l_other: Uvcl = FxHashMap::default();
    for (t, &c) in uvcl {
        let a: Variant = t.iter().cloned().filter(|&e| e == cand).collect();
        let o: Variant = t.iter().cloned().filter(|&e| e != cand).collect();
        *l_a.entry(a).or_insert(0) += c;
        *l_other.entry(o).or_insert(0) += c;
    }
    (l_a, l_other)
}

/// `dfg` is `build_dfg(uvcl)`, which the caller has already.
pub(crate) fn activity_concurrent_candidate(uvcl: &Uvcl, dfg: &Dfg) -> Option<u32> {
    // Removing every `a` from the traces keeps each edge not touching `a`
    // and joins the neighbours of each run of `a`s. One pass collects the
    // joins for all activities, so each candidate's graph is built without
    // projecting the log (same graph as `build_dfg` on the projection).
    let full = Dense::from_dfg(dfg);
    let n = full.n;
    // Position of each activity among `full.ids`, by table: this is looked
    // up for every event of the log.
    let mut pos = vec![usize::MAX; full.ids.last().map_or(0, |&m| m as usize + 1)];
    for (i, &v) in full.ids.iter().enumerate() {
        pos[v as usize] = i;
    }
    let idx = |a: u32| pos[a as usize];
    // per removed activity: joined edges, new start and new end activities
    let mut bridge: Vec<FxHashSet<(usize, usize)>> = vec![FxHashSet::default(); n];
    let mut lead: Vec<FxHashSet<usize>> = vec![FxHashSet::default(); n];
    let mut trail: Vec<FxHashSet<usize>> = vec![FxHashSet::default(); n];
    for t in uvcl.keys() {
        let mut i = 0;
        while i < t.len() {
            let a = t[i];
            let mut j = i;
            while j < t.len() && t[j] == a {
                j += 1;
            }
            let ai = idx(a);
            match (i.checked_sub(1).map(|k| idx(t[k])), t.get(j).map(|&y| idx(y))) {
                (Some(x), Some(y)) => {
                    bridge[ai].insert((x, y));
                }
                (None, Some(y)) => {
                    lead[ai].insert(y);
                }
                (Some(x), None) => {
                    trail[ai].insert(x);
                }
                (None, None) => {}
            }
            i = j;
        }
    }
    let edges = &full.edges;
    // One cut search per activity, each on the log without it: the first
    // activity that leaves a cut is the answer, found on all cores.
    (0..n)
        .into_par_iter()
        .find_first(|&a| {
            let re = |x: usize| if x < a { x } else { x - 1 };
            let ids: Vec<u32> = full.ids.iter().enumerate().filter(|&(i, _)| i != a).map(|(_, &v)| v).collect();
            let es = edges
                .iter()
                .filter(|&&(x, y)| x != a && y != a)
                .chain(bridge[a].iter())
                .map(|&(x, y)| (re(x), re(y)));
            let mut start = Bits::new(n - 1);
            for x in full.start.ones().filter(|&x| x != a).chain(lead[a].iter().copied()) {
                start.set(re(x));
            }
            let mut end = Bits::new(n - 1);
            for x in full.end.ones().filter(|&x| x != a).chain(trail[a].iter().copied()) {
                end.set(re(x));
            }
            dense_has_cut(&Dense::new(ids, es, start, end))
        })
        .map(|a| full.ids[a])
}

/// projected log when splitting at end->start (strict) or any-start boundaries.
/// `dfg` is `build_dfg(uvcl)`, which the caller has already: building it is
/// a pass over every event, and this is called twice per node.
pub(crate) fn tau_loop_project(uvcl: &Uvcl, dfg: &Dfg, strict: bool) -> Uvcl {
    let start = &dfg.start;
    let end = &dfg.end;
    let mut proj: Uvcl = FxHashMap::default();
    for (t, &c) in uvcl {
        let mut x = 0usize;
        for i in 1..t.len() {
            let split = if strict {
                start.contains(&t[i]) && end.contains(&t[i - 1])
            } else {
                start.contains(&t[i])
            };
            if split {
                *proj.entry(t[x..i].to_vec()).or_insert(0) += c;
                x = i;
            }
        }
        *proj.entry(t[x..].to_vec()).or_insert(0) += c;
    }
    proj
}

pub(crate) fn total(uvcl: &Uvcl) -> u64 {
    uvcl.values().sum()
}

// ── the recursion ────────────────────────────────────────────────────

/// The sublogs of a cut are mined on separate cores: they share nothing,
/// and the children come back in the cut's order.
fn apply(uvcl: &Uvcl) -> Tree {
    // 1. empty-trace handling (IMUVCL.apply special case)
    let empty: Variant = Vec::new();
    if uvcl.contains_key(&empty) {
        let mut rest = uvcl.clone();
        rest.remove(&empty);
        if !rest.is_empty() {
            return Tree::Node(Op::Xor, vec![Tree::Leaf(None), apply(&rest)]);
        }
        return Tree::Leaf(None);
    }
    // 2. base cases
    if uvcl.is_empty() {
        return Tree::Leaf(None);
    }
    if uvcl.len() == 1 {
        let t = uvcl.keys().next().unwrap();
        if t.len() <= 1 {
            return if t.is_empty() { Tree::Leaf(None) } else { Tree::Leaf(Some(t[0])) };
        }
    }
    // 3. cuts (XOR, StrictSequence, Concurrency, Loop)
    let dfg = build_dfg(uvcl);
    if let Some(groups) = xor_cut(&dfg) {
        return Tree::Node(Op::Xor, xor_project(uvcl, &groups).par_iter().map(apply).collect());
    }
    if let Some(groups) = strict_sequence_cut(&dfg) {
        return Tree::Node(Op::Seq, sequence_project(uvcl, &groups).par_iter().map(apply).collect());
    }
    if let Some(groups) = concurrency_cut(&dfg) {
        return Tree::Node(Op::Par, concurrency_project(uvcl, &groups).par_iter().map(apply).collect());
    }
    if let Some(groups) = loop_cut(&dfg) {
        return Tree::Node(Op::Loop, loop_project(uvcl, &groups).par_iter().map(apply).collect());
    }
    // 4. fall-throughs (EmptyTraces already handled above)
    if let Some(cand) = activity_once_per_trace_candidate(uvcl) {
        let (l_a, l_other) = split_on_candidate(uvcl, cand);
        return Tree::Node(Op::Par, vec![apply(&l_a), apply(&l_other)]);
    }
    if let Some(cand) = activity_concurrent_candidate(uvcl, &dfg) {
        let (l_a, l_other) = split_on_candidate(uvcl, cand);
        return Tree::Node(Op::Par, vec![apply(&l_a), apply(&l_other)]);
    }
    let strict_proj = tau_loop_project(uvcl, &dfg, true);
    if total(&strict_proj) > total(uvcl) {
        return Tree::Node(Op::Loop, vec![apply(&strict_proj), Tree::Leaf(None)]);
    }
    let loose_proj = tau_loop_project(uvcl, &dfg, false);
    if total(&loose_proj) > total(uvcl) {
        return Tree::Node(Op::Loop, vec![apply(&loose_proj), Tree::Leaf(None)]);
    }
    // flower model
    let mut redo: Uvcl = FxHashMap::default();
    for a in alphabet_sorted(uvcl) {
        redo.insert(vec![a], 1);
    }
    Tree::Node(Op::Loop, vec![Tree::Leaf(None), apply(&redo)])
}

// ── Python interface ─────────────────────────────────────────────────

/// One more case with the trace in `cur`, which is emptied and kept for
/// the next case: a log has far more cases than variants, and only a new
/// variant needs a Vec of its own.
fn count(uvcl: &mut Uvcl, cur: &mut Variant) {
    match uvcl.get_mut(cur.as_slice()) {
        Some(n) => *n += 1,
        None => {
            uvcl.insert(cur.clone(), 1);
        }
    }
    cur.clear();
}

pub(crate) fn build_uvcl(cases: &[i32], acts: &[i32], ts: &[i64]) -> Uvcl {
    let n = cases.len();
    let order = crate::discovery::log::order(cases, ts);
    let mut uvcl: Uvcl = FxHashMap::default();
    let mut cur: Variant = Vec::new();
    let mut prev_case: i32 = if n > 0 { cases[order[0] as usize] } else { 0 };
    for &idx in &order {
        let idx = idx as usize;
        if cases[idx] != prev_case {
            count(&mut uvcl, &mut cur);
            prev_case = cases[idx];
        }
        cur.push(acts[idx] as u32);
    }
    if n > 0 {
        count(&mut uvcl, &mut cur);
    }
    uvcl
}

pub(crate) fn tree_to_py<'py>(py: Python<'py>, tree: &Tree, labels: &[String]) -> PyResult<Bound<'py, PyAny>> {
    match tree {
        Tree::Leaf(None) => Ok(py.None().into_bound(py)),
        Tree::Leaf(Some(a)) => Ok(PyString::new(py, &labels[*a as usize]).into_any()),
        Tree::Node(op, children) => {
            let sym = match op {
                Op::Seq => "->",
                Op::Xor => "X",
                Op::Par => "+",
                Op::Loop => "*",
            };
            let ch = PyList::empty(py);
            for c in children {
                ch.append(tree_to_py(py, c, labels)?)?;
            }
            let tup = PyTuple::new(py, &[PyString::new(py, sym).into_any(), ch.into_any()])?;
            Ok(tup.into_any())
        }
    }
}

/// Discover an Inductive-Miner process tree (pm4py IM/UVCL semantics).
///
/// Returns the tree as nested Python objects: an activity leaf is its label
/// (str), a tau leaf is None, an operator node is a tuple (symbol, [children])
/// with symbol in {"->", "X", "+", "*"}.
#[pyfunction]
pub fn discover_inductive_tree<'py>(
    py: Python<'py>,
    case_codes: PyReadonlyArray1<'py, i32>,
    act_codes: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
    ts_ns: PyReadonlyArray1<'py, i64>,
) -> PyResult<Bound<'py, PyAny>> {
    let cases = case_codes.as_slice()?;
    let acts = act_codes.as_slice()?;
    let ts = ts_ns.as_slice()?;
    let uvcl = build_uvcl(cases, acts, ts);
    let tree = py.allow_threads(|| apply(&uvcl));
    tree_to_py(py, &tree, &act_labels)
}
