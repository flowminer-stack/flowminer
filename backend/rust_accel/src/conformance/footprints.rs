//! Footprints (van der Aalst, Process Mining, ch. 8): the directly-follows
//! relation of the log and of the model, and conformance between them.
//!
//! The model's relation comes from its reachability graph: b directly
//! follows a when some state is entered by a and, after silent steps
//! only, can fire b.

use std::collections::VecDeque;

use numpy::{PyArray1, PyReadonlyArray1};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList, PySet};
use rustc_hash::{FxHashMap, FxHashSet};

use super::common::{read_log, CNet};
use crate::discovery::tree_net::tree_from_py;
use crate::inductive::{Op, Tree};

pub struct NetFootprints {
    /// (label, label) pairs, model label indices.
    pub df: FxHashSet<(usize, usize)>,
    pub start: FxHashSet<usize>,
    pub activities: FxHashSet<usize>,
}

pub fn net_footprints(cn: &CNet, max_states: usize) -> Result<NetFootprints, String> {
    let mut index: FxHashMap<Vec<u32>, usize> = FxHashMap::default();
    let mut states: Vec<Vec<u32>> = vec![cn.im.clone()];
    index.insert(cn.im.clone(), 0);
    let mut edges: Vec<Vec<(usize, usize)>> = Vec::new(); // (transition, target)
    let mut queue = VecDeque::from([0usize]);
    while let Some(s) = queue.pop_front() {
        let mut out = Vec::new();
        for t in 0..cn.n_trans() {
            if !cn.enabled(t, &states[s]) {
                continue;
            }
            let mut m2 = states[s].clone();
            cn.fire(t, &mut m2);
            let target = match index.get(&m2) {
                Some(&i) => i,
                None => {
                    if states.len() >= max_states {
                        return Err(format!(
                            "the model has more than {max_states} reachable markings (it may be unbounded)"
                        ));
                    }
                    states.push(m2.clone());
                    index.insert(m2, states.len() - 1);
                    queue.push_back(states.len() - 1);
                    states.len() - 1
                }
            };
            out.push((t, target));
        }
        if edges.len() <= s {
            edges.resize(s + 1, Vec::new());
        }
        edges[s] = out;
    }
    edges.resize(states.len(), Vec::new());

    // Visible labels that can come next from each state, silent steps allowed.
    let mut next: Vec<Option<FxHashSet<usize>>> = vec![None; states.len()];
    let mut next_visible = |s0: usize, next: &mut Vec<Option<FxHashSet<usize>>>| -> FxHashSet<usize> {
        if let Some(n) = &next[s0] {
            return n.clone();
        }
        let mut seen = FxHashSet::default();
        let mut labels = FxHashSet::default();
        let mut stack = vec![s0];
        seen.insert(s0);
        while let Some(s) = stack.pop() {
            for &(t, s2) in &edges[s] {
                match cn.label[t] {
                    Some(l) => {
                        labels.insert(l);
                    }
                    None => {
                        if seen.insert(s2) {
                            stack.push(s2);
                        }
                    }
                }
            }
        }
        next[s0] = Some(labels.clone());
        labels
    };

    let mut df = FxHashSet::default();
    let mut activities = FxHashSet::default();
    for s in 0..states.len() {
        for &(t, s2) in &edges[s].clone() {
            if let Some(a) = cn.label[t] {
                activities.insert(a);
                for b in next_visible(s2, &mut next) {
                    df.insert((a, b));
                }
            }
        }
    }
    let start = next_visible(0, &mut next);
    Ok(NetFootprints { df, start, activities })
}

fn pair_set<'py>(py: Python<'py>, pairs: impl Iterator<Item = (String, String)>) -> PyResult<Bound<'py, PySet>> {
    let s = PySet::empty(py)?;
    for p in pairs {
        s.add(p)?;
    }
    Ok(s)
}

fn str_set<'py>(py: Python<'py>, items: impl Iterator<Item = String>) -> PyResult<Bound<'py, PySet>> {
    let s = PySet::empty(py)?;
    for p in items {
        s.add(p)?;
    }
    Ok(s)
}

/// Footprints of a net: ``sequence``, ``parallel``, ``activities`` and
/// ``start_activities``, from its reachability graph. Raises ValueError
/// past ``max_states`` reachable markings.
#[pyfunction]
#[pyo3(signature = (net, max_states=200_000))]
pub fn conf_footprints_net<'py>(py: Python<'py>, net: &Bound<'py, PyDict>, max_states: usize) -> PyResult<Bound<'py, PyDict>> {
    let cn = CNet::from_py(net)?;
    let fp = py.allow_threads(|| net_footprints(&cn, max_states)).map_err(PyValueError::new_err)?;
    let l = |i: usize| cn.labels[i].clone();
    let d = PyDict::new(py);
    let par = |&(a, b): &(usize, usize)| fp.df.contains(&(b, a));
    d.set_item("sequence", pair_set(py, fp.df.iter().filter(|p| !par(p)).map(|&(a, b)| (l(a), l(b))))?)?;
    d.set_item("parallel", pair_set(py, fp.df.iter().filter(|p| par(p)).map(|&(a, b)| (l(a), l(b))))?)?;
    d.set_item("activities", str_set(py, fp.activities.iter().map(|&a| l(a)))?)?;
    d.set_item("start_activities", str_set(py, fp.start.iter().map(|&a| l(a)))?)?;
    Ok(d)
}

/// Footprints of each variant of the log: directly-follows counts,
/// start and end activity, length. Returns ``{"variant_of_case",
/// "variants": [{"dfg": {(a, b): n}, "start", "end", "length"}]}`` with
/// activity names.
#[pyfunction]
pub fn conf_footprints_log<'py>(
    py: Python<'py>,
    offsets: PyReadonlyArray1<'py, i64>,
    acts: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
) -> PyResult<Bound<'py, PyDict>> {
    let log = read_log(&offsets, &acts)?;
    let out = PyDict::new(py);
    out.set_item("variant_of_case", PyArray1::from_vec(py, log.variant_of_case.clone()))?;
    let vs = PyList::empty(py);
    for v in &log.variants {
        let d = PyDict::new(py);
        let dfg = PyDict::new(py);
        let mut counts: FxHashMap<(u32, u32), u64> = FxHashMap::default();
        for w in v.windows(2) {
            *counts.entry((w[0], w[1])).or_default() += 1;
        }
        for ((a, b), n) in counts {
            dfg.set_item((&act_labels[a as usize], &act_labels[b as usize]), n)?;
        }
        d.set_item("dfg", dfg)?;
        d.set_item("start", v.first().map(|&a| act_labels[a as usize].clone()))?;
        d.set_item("end", v.last().map(|&a| act_labels[a as usize].clone()))?;
        d.set_item("length", v.len())?;
        vs.append(d)?;
    }
    out.set_item("variants", vs)?;
    Ok(out)
}

/// Footprints conformance of each variant against the net, and the log
/// fitness.
///
/// A variant violates the model with each directly-follows pair the model
/// doesn't have, and with a start activity the model can't start with.
/// Log fitness weighs the share of directly-follows occurrences that fit
/// by the number of distinct pairs in the log, and the start and end
/// activities that fit by their number:
/// (pairs * (1 - violating occurrences / occurrences) + fitting starts +
/// ends) / (pairs + starts + ends), 1 for a log without any pair.
#[pyfunction]
#[pyo3(signature = (net, offsets, acts, act_labels, max_states=200_000))]
pub fn conf_footprints_conformance<'py>(
    py: Python<'py>,
    net: &Bound<'py, PyDict>,
    offsets: PyReadonlyArray1<'py, i64>,
    acts: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
    max_states: usize,
) -> PyResult<Bound<'py, PyDict>> {
    let cn = CNet::from_py(net)?;
    let log = read_log(&offsets, &acts)?;
    let fp = py.allow_threads(|| net_footprints(&cn, max_states)).map_err(PyValueError::new_err)?;
    let lidx = cn.label_index();
    conformance_against(py, &fp, &lidx, log, &act_labels)
}

/// Footprints conformance of a process tree, without a reachability graph.
///
/// For a model the Inductive Miner discovered, the tree gives the same
/// relation as the net's reachability graph, and it stays cheap where the
/// graph explodes: a tree with wide parallel blocks can have millions of
/// reachable markings (bpic2019 IM went past 200k), which made this check
/// refuse the model. Takes the nested tree form (`str` activity, `None` tau,
/// `(symbol, [children])` operator).
#[pyfunction]
pub fn conf_footprints_conformance_tree<'py>(
    py: Python<'py>,
    tree: &Bound<'py, PyAny>,
    offsets: PyReadonlyArray1<'py, i64>,
    acts: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
) -> PyResult<Bound<'py, PyDict>> {
    let mut labels = Vec::new();
    let t = tree_from_py(tree, &mut labels)?;
    let log = read_log(&offsets, &acts)?;
    let fp = tree_footprints(&t);
    let lidx: FxHashMap<&str, usize> = labels.iter().enumerate().map(|(i, l)| (l.as_str(), i)).collect();
    conformance_against(py, &fp, &lidx, log, &act_labels)
}

/// Footprints of a process tree, the same fields as `conf_footprints_net`.
#[pyfunction]
pub fn conf_footprints_tree<'py>(py: Python<'py>, tree: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyDict>> {
    let mut labels = Vec::new();
    let t = tree_from_py(tree, &mut labels)?;
    let fp = tree_footprints(&t);
    let l = |i: usize| labels[i].clone();
    let d = PyDict::new(py);
    let par = |&(a, b): &(usize, usize)| fp.df.contains(&(b, a));
    d.set_item("sequence", pair_set(py, fp.df.iter().filter(|p| !par(p)).map(|&(a, b)| (l(a), l(b))))?)?;
    d.set_item("parallel", pair_set(py, fp.df.iter().filter(|p| par(p)).map(|&(a, b)| (l(a), l(b))))?)?;
    d.set_item("activities", str_set(py, fp.activities.iter().map(|&a| l(a)))?)?;
    d.set_item("start_activities", str_set(py, fp.start.iter().map(|&a| l(a)))?)?;
    Ok(d)
}

/// Directly-follows relation, start set and activities of a tree.
///
/// Bottom-up over the tree. For each node: the visible activities it can
/// start and end with, whether it can finish without any visible step, and
/// its directly-follows pairs. Sequence links the ends of a child to the
/// starts of every later child reachable over skippable children between
/// them. Parallel lets any activity of one branch be followed by any
/// activity of another, since a branch can pause right before any of its
/// steps. Loop (`do`, then any number of `redo do`) links the ends of `do`
/// to the starts of the redo part and back, and links a part to itself when
/// the other part can be empty.
pub fn tree_footprints(t: &Tree) -> NetFootprints {
    struct Fp {
        start: FxHashSet<usize>,
        end: FxHashSet<usize>,
        acts: FxHashSet<usize>,
        skip: bool,
    }
    fn cross(df: &mut FxHashSet<(usize, usize)>, a: &FxHashSet<usize>, b: &FxHashSet<usize>) {
        for &x in a {
            for &y in b {
                df.insert((x, y));
            }
        }
    }
    fn go(t: &Tree, df: &mut FxHashSet<(usize, usize)>) -> Fp {
        match t {
            Tree::Leaf(None) => Fp { start: FxHashSet::default(), end: FxHashSet::default(), acts: FxHashSet::default(), skip: true },
            Tree::Leaf(Some(a)) => {
                let s: FxHashSet<usize> = [*a as usize].into_iter().collect();
                Fp { start: s.clone(), end: s.clone(), acts: s, skip: false }
            }
            Tree::Node(op, kids) => {
                let ch: Vec<Fp> = kids.iter().map(|k| go(k, df)).collect();
                let mut acts = FxHashSet::default();
                for c in &ch {
                    acts.extend(c.acts.iter().copied());
                }
                match op {
                    Op::Xor => {
                        let mut start = FxHashSet::default();
                        let mut end = FxHashSet::default();
                        for c in &ch {
                            start.extend(c.start.iter().copied());
                            end.extend(c.end.iter().copied());
                        }
                        Fp { start, end, acts, skip: ch.iter().any(|c| c.skip) }
                    }
                    Op::Seq => {
                        for i in 0..ch.len() {
                            for j in i + 1..ch.len() {
                                cross(df, &ch[i].end, &ch[j].start);
                                if !ch[j].skip {
                                    break;
                                }
                            }
                        }
                        let mut start = FxHashSet::default();
                        for c in &ch {
                            start.extend(c.start.iter().copied());
                            if !c.skip {
                                break;
                            }
                        }
                        let mut end = FxHashSet::default();
                        for c in ch.iter().rev() {
                            end.extend(c.end.iter().copied());
                            if !c.skip {
                                break;
                            }
                        }
                        Fp { start, end, acts, skip: ch.iter().all(|c| c.skip) }
                    }
                    Op::Par => {
                        for i in 0..ch.len() {
                            for j in 0..ch.len() {
                                if i != j {
                                    cross(df, &ch[i].acts, &ch[j].acts);
                                }
                            }
                        }
                        let mut start = FxHashSet::default();
                        let mut end = FxHashSet::default();
                        for c in &ch {
                            start.extend(c.start.iter().copied());
                            end.extend(c.end.iter().copied());
                        }
                        Fp { start, end, acts, skip: ch.iter().all(|c| c.skip) }
                    }
                    Op::Loop => {
                        // Children after the first are alternative redo parts.
                        let body = &ch[0];
                        let mut r_start = FxHashSet::default();
                        let mut r_end = FxHashSet::default();
                        let mut r_skip = ch.len() < 2;
                        for c in &ch[1..] {
                            r_start.extend(c.start.iter().copied());
                            r_end.extend(c.end.iter().copied());
                            r_skip |= c.skip;
                        }
                        cross(df, &body.end, &r_start);
                        cross(df, &r_end, &body.start);
                        if r_skip {
                            cross(df, &body.end, &body.start);
                        }
                        if body.skip {
                            cross(df, &r_end, &r_start);
                        }
                        let mut start = body.start.clone();
                        let mut end = body.end.clone();
                        if body.skip {
                            start.extend(r_start.iter().copied());
                            end.extend(r_end.iter().copied());
                        }
                        Fp { start, end, acts, skip: body.skip }
                    }
                }
            }
        }
    }
    let mut df = FxHashSet::default();
    let root = go(t, &mut df);
    NetFootprints { df, start: root.start, activities: root.acts }
}

fn conformance_against<'py>(
    py: Python<'py>,
    fp: &NetFootprints,
    lidx: &FxHashMap<&str, usize>,
    log: crate::conformance::common::Variants,
    act_labels: &[String],
) -> PyResult<Bound<'py, PyDict>> {
    let amap: Vec<Option<usize>> = act_labels.iter().map(|a| lidx.get(a.as_str()).copied()).collect();
    let fits_pair = |a: u32, b: u32| match (amap[a as usize], amap[b as usize]) {
        (Some(x), Some(y)) => fp.df.contains(&(x, y)),
        _ => false,
    };
    let fits_start = |a: u32| amap[a as usize].is_some_and(|x| fp.start.contains(&x));

    let mut occ: FxHashMap<(u32, u32), u64> = FxHashMap::default();
    let mut starts: FxHashSet<u32> = FxHashSet::default();
    let mut ends: FxHashSet<u32> = FxHashSet::default();
    let vs = PyList::empty(py);
    let mut fit_cases = 0u64;
    for (v, &c) in log.variants.iter().zip(&log.counts) {
        let mut bad: FxHashSet<(u32, u32)> = FxHashSet::default();
        for w in v.windows(2) {
            *occ.entry((w[0], w[1])).or_default() += c;
            if !fits_pair(w[0], w[1]) {
                bad.insert((w[0], w[1]));
            }
        }
        let bad_start: Vec<u32> = v.first().copied().filter(|&a| !fits_start(a)).into_iter().collect();
        if let Some(&a) = v.first() {
            starts.insert(a);
        }
        if let Some(&a) = v.last() {
            ends.insert(a);
        }
        let fit = bad.is_empty() && bad_start.is_empty();
        if fit {
            fit_cases += c;
        }
        let d = PyDict::new(py);
        let lab = |a: u32| act_labels[a as usize].clone();
        d.set_item("footprints", pair_set(py, bad.iter().map(|&(a, b)| (lab(a), lab(b))))?)?;
        d.set_item("start_activities", str_set(py, bad_start.iter().map(|&a| lab(a)))?)?;
        d.set_item("end_activities", PySet::empty(py)?)?;
        d.set_item("activities_always_happening", PySet::empty(py)?)?;
        d.set_item("min_length_fit", true)?;
        d.set_item("is_footprints_fit", fit)?;
        vs.append(d)?;
    }
    let total: u64 = occ.values().sum();
    let fitness = if total == 0 {
        1.0
    } else {
        let violating: u64 = occ.iter().filter(|(&(a, b), _)| !fits_pair(a, b)).map(|(_, &n)| n).sum();
        let pairs = occ.len() as f64;
        let s = starts.len() as f64;
        let s_fit = starts.iter().filter(|&&a| fits_start(a)).count() as f64;
        let e = ends.len() as f64;
        (pairs * (1.0 - violating as f64 / total as f64) + s_fit + e) / (pairs + s + e)
    };
    let n_cases = log.variant_of_case.len();
    let out = PyDict::new(py);
    out.set_item("variant_of_case", PyArray1::from_vec(py, log.variant_of_case))?;
    out.set_item("variants", vs)?;
    out.set_item("log_fitness", fitness)?;
    out.set_item("perc_fit_traces", if n_cases > 0 { 100.0 * fit_cases as f64 / n_cases as f64 } else { 0.0 })?;
    Ok(out)
}

/// Pairs of transitions that some reachable marking enables together with
/// enough tokens for both, by breadth-first search of the reachable
/// markings. Returns None when the net has more than `max_markings` of
/// them (or is unbounded).
///
/// `pre` and `post` list, per transition, the places it takes from and
/// puts into, a place once per arc; `initial` is (place, tokens).
#[pyfunction]
pub fn conf_concurrent_transitions(
    py: Python<'_>,
    n_places: usize,
    pre: Vec<Vec<usize>>,
    post: Vec<Vec<usize>>,
    initial: Vec<(usize, u32)>,
    max_markings: usize,
) -> PyResult<Option<Vec<(usize, usize)>>> {
    if pre.len() != post.len() || pre.iter().chain(&post).flatten().any(|&p| p >= n_places) || initial.iter().any(|&(p, _)| p >= n_places) {
        return Err(PyValueError::new_err("place index out of range"));
    }
    Ok(py.allow_threads(|| {
        let n_t = pre.len();
        let weigh = |arcs: &Vec<usize>| {
            let mut v: Vec<(usize, u32)> = Vec::new();
            let mut sorted = arcs.clone();
            sorted.sort_unstable();
            for p in sorted {
                match v.last_mut() {
                    Some(last) if last.0 == p => last.1 += 1,
                    _ => v.push((p, 1)),
                }
            }
            v
        };
        let pre: Vec<Vec<(usize, u32)>> = pre.iter().map(weigh).collect();
        let post: Vec<Vec<(usize, u32)>> = post.iter().map(weigh).collect();
        let mut start = vec![0u32; n_places];
        for &(p, n) in &initial {
            start[p] += n;
        }
        let mut seen: FxHashSet<Vec<u32>> = FxHashSet::default();
        seen.insert(start.clone());
        let mut queue = VecDeque::from([start]);
        let mut conc = vec![false; n_t * n_t];
        let mut enabled: Vec<usize> = Vec::new();
        let mut need = vec![0u32; n_places];
        while let Some(m) = queue.pop_front() {
            enabled.clear();
            enabled.extend((0..n_t).filter(|&t| pre[t].iter().all(|&(p, w)| m[p] >= w)));
            for (i, &t) in enabled.iter().enumerate() {
                for &u in &enabled[i + 1..] {
                    if conc[t * n_t + u] {
                        continue;
                    }
                    for &(p, w) in pre[t].iter().chain(&pre[u]) {
                        need[p] += w;
                    }
                    let both = pre[t].iter().chain(&pre[u]).all(|&(p, _)| m[p] >= need[p]);
                    for &(p, _) in pre[t].iter().chain(&pre[u]) {
                        need[p] = 0;
                    }
                    if both {
                        conc[t * n_t + u] = true;
                        conc[u * n_t + t] = true;
                    }
                }
            }
            for &t in &enabled {
                let mut next = m.clone();
                for &(p, w) in &pre[t] {
                    next[p] -= w;
                }
                for &(p, w) in &post[t] {
                    next[p] += w;
                }
                if !seen.contains(&next) {
                    if seen.len() >= max_markings {
                        return None;
                    }
                    seen.insert(next.clone());
                    queue.push_back(next);
                }
            }
        }
        let mut pairs = Vec::new();
        for t in 0..n_t {
            for u in t + 1..n_t {
                if conc[t * n_t + u] {
                    pairs.push((t, u));
                }
            }
        }
        Some(pairs)
    }))
}
