//! Inductive Miner infrequent (IMf), after Leemans, Fahland and van der
//! Aalst, "Discovering block-structured process models from event logs
//! containing infrequent behaviour" (BPM workshops 2013).
//!
//! At each step IMf first looks for a cut on the full directly-follows
//! graph, exactly like IM. Only when none exists does it drop infrequent
//! behaviour: a directly-follows edge is removed when its count is at or
//! below `noise_threshold` times the strongest way out of its source activity
//! (an outgoing edge or the trace ending there), and a start activity when
//! its count is at or below the threshold times the most common start count.
//! End activities are kept. If the filtered graph has a cut, the log is split
//! along it; the split functions
//! already drop events that don't fit the cut. Empty traces are dropped when
//! they are rarer than the threshold. Otherwise the IM fall-throughs apply.
//!
//! The cut and split functions are shared with the IM port in `inductive.rs`.

use crate::inductive::*;
use numpy::PyReadonlyArray1;
use pyo3::prelude::*;
use rayon::prelude::*;
use rustc_hash::{FxHashMap, FxHashSet};

fn try_cuts(log: &Uvcl, dfg: &Dfg, f: f64) -> Option<Tree> {
    // The sublogs of a cut share nothing: one core each, results in order.
    let rec = |logs: Vec<Uvcl>| logs.par_iter().map(|l| imf(l, f)).collect::<Vec<_>>();
    if let Some(g) = xor_cut(dfg) {
        return Some(Tree::Node(Op::Xor, rec(xor_project(log, &g))));
    }
    if let Some(g) = strict_sequence_cut(dfg) {
        return Some(Tree::Node(Op::Seq, rec(sequence_project(log, &g))));
    }
    if let Some(g) = concurrency_cut(dfg) {
        return Some(Tree::Node(Op::Par, rec(concurrency_project(log, &g))));
    }
    if let Some(g) = loop_cut(dfg) {
        return Some(Tree::Node(Op::Loop, rec(loop_project(log, &g))));
    }
    None
}

/// The directly-follows graph without its infrequent edges, start and end
/// activities.
fn filtered_dfg(log: &Uvcl, f: f64) -> Dfg {
    let mut edges: FxHashMap<(u32, u32), u64> = FxHashMap::default();
    let mut start: FxHashMap<u32, u64> = FxHashMap::default();
    let mut end: FxHashSet<u32> = FxHashSet::default();
    // strongest way out of each activity: an outgoing edge or ending the trace
    let mut out_max: FxHashMap<u32, u64> = FxHashMap::default();
    let mut end_count: FxHashMap<u32, u64> = FxHashMap::default();
    for (t, &c) in log {
        if t.is_empty() {
            continue;
        }
        *start.entry(t[0]).or_insert(0) += c;
        *end_count.entry(*t.last().unwrap()).or_insert(0) += c;
        for w in t.windows(2) {
            *edges.entry((w[0], w[1])).or_insert(0) += c;
        }
    }
    for (&a, &c) in edges.iter().map(|((a, _), c)| (a, c)).chain(end_count.iter()) {
        let e = out_max.entry(a).or_insert(0);
        *e = (*e).max(c);
    }
    end.extend(end_count.keys().copied());
    let start_max = start.values().copied().max().unwrap_or(0);
    // pm4py keeps a count only when it is strictly above the cut-off, and
    // leaves end activities unfiltered; both checked against its output.
    let keep = |c: u64, m: u64| (c as f64) > f * (m as f64);
    let edges: FxHashSet<(u32, u32)> =
        edges.iter().filter(|(&(a, _), &c)| keep(c, out_max[&a])).map(|(&e, _)| e).collect();
    let start: FxHashSet<u32> = start.iter().filter(|(_, &c)| keep(c, start_max)).map(|(&a, _)| a).collect();
    // Every activity keeps its strongest outgoing edge or is an end
    // activity, so the vertex set is the log's alphabet.
    let vertices = alphabet_sorted(log);
    Dfg { edges, start, end, vertices }
}

/// `plain` is `build_dfg(log)`.
fn fall_through(log: &Uvcl, plain: &Dfg, f: f64) -> Tree {
    if let Some(cand) = activity_once_per_trace_candidate(log) {
        let (l_a, l_other) = split_on_candidate(log, cand);
        return Tree::Node(Op::Par, vec![imf(&l_a, f), imf(&l_other, f)]);
    }
    if let Some(cand) = activity_concurrent_candidate(log, plain) {
        let (l_a, l_other) = split_on_candidate(log, cand);
        return Tree::Node(Op::Par, vec![imf(&l_a, f), imf(&l_other, f)]);
    }
    let strict = tau_loop_project(log, plain, true);
    if total(&strict) > total(log) {
        return Tree::Node(Op::Loop, vec![imf(&strict, f), Tree::Leaf(None)]);
    }
    let loose = tau_loop_project(log, plain, false);
    if total(&loose) > total(log) {
        return Tree::Node(Op::Loop, vec![imf(&loose, f), Tree::Leaf(None)]);
    }
    let mut redo: Uvcl = FxHashMap::default();
    for a in alphabet_sorted(log) {
        redo.insert(vec![a], 1);
    }
    Tree::Node(Op::Loop, vec![Tree::Leaf(None), imf(&redo, f)])
}

pub(crate) fn imf(log: &Uvcl, f: f64) -> Tree {
    let empty: Variant = Vec::new();
    if let Some(&n_empty) = log.get(&empty) {
        let all = total(log);
        let mut rest = log.clone();
        rest.remove(&empty);
        if rest.is_empty() {
            return Tree::Leaf(None);
        }
        if n_empty as f64 > f * all as f64 {
            return Tree::Node(Op::Xor, vec![Tree::Leaf(None), imf(&rest, f)]);
        }
        return imf(&rest, f);
    }
    if log.is_empty() {
        return Tree::Leaf(None);
    }
    if log.len() == 1 {
        let t = log.keys().next().unwrap();
        if t.len() <= 1 {
            return if t.is_empty() { Tree::Leaf(None) } else { Tree::Leaf(Some(t[0])) };
        }
    }
    let plain = build_dfg(log);
    if let Some(t) = try_cuts(log, &plain, f) {
        return t;
    }
    if let Some(t) = try_cuts(log, &filtered_dfg(log, f), f) {
        return t;
    }
    fall_through(log, &plain, f)
}

/// IMf process tree, same nested output form as `discover_inductive_tree`.
#[pyfunction]
pub fn discover_inductive_tree_imf<'py>(
    py: Python<'py>,
    case_codes: PyReadonlyArray1<'py, i32>,
    act_codes: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
    ts_ns: PyReadonlyArray1<'py, i64>,
    noise_threshold: f64,
) -> PyResult<Bound<'py, PyAny>> {
    let uvcl = build_uvcl(case_codes.as_slice()?, act_codes.as_slice()?, ts_ns.as_slice()?);
    let tree = py.allow_threads(|| imf(&uvcl, noise_threshold));
    tree_to_py(py, &tree, &act_labels)
}
