//! Token-based replay, after Berti and van der Aalst, "Reviving Token-based
//! Replay: Increasing Speed While Improving Diagnostics" (ATAED 2019).
//!
//! An event whose transition is not enabled first tries to get there
//! through silent transitions: from every marked place to every place the
//! transition misses tokens in, take the shortest path made of silent
//! transitions, try the paths shortest first and fire what they make
//! possible. Anything still missing is added as missing tokens. After the
//! trace, the same idea moves tokens toward the final marking.
//!
//! The details below (order of the paths, when to stop, the second pass
//! that recursively enables a silent transition) were settled by comparing
//! results with pm4py 2.7.22.4 on the parity logs, see
//! tests/pm_parity/test_conformance.py.
//!
//! Precision is ETConformance (Munoz-Gama and Carmona) over the prefixes
//! of the log, generalization the token-replay measure of Buijs et al.

use std::collections::VecDeque;

use rayon::prelude::*;

use numpy::{PyArray1, PyReadonlyArray1};
use pyo3::prelude::*;
use pyo3::types::PyDict;
use rustc_hash::FxHashMap;

use super::common::{map_activities, read_log, CNet, Marking};

const MAX_DEPTH: usize = 50;
const FINAL_ROUNDS: usize = 20;
/// Bound on markings explored when looking for visible transitions that
/// silent transitions can enable (a silent loop that makes tokens would
/// otherwise never end).
const MAX_SILENT_MARKINGS: usize = 20_000;

pub struct Replayer<'a> {
    pub cn: &'a CNet,
    /// Shortest path of silent transitions from place p1 to place p2.
    sp: Vec<FxHashMap<usize, Vec<usize>>>,
    /// The transition replayed for each label: the first one by name.
    trans_of_label: Vec<usize>,
}

/// Silent transitions already tried while enabling one transition, as
/// generation stamps so a new round costs nothing.
pub struct Visit {
    seen: Vec<u32>,
    stamp: u32,
}

impl Visit {
    pub fn new(n: usize) -> Self {
        Visit { seen: vec![0; n], stamp: 0 }
    }

    fn reset(&mut self) {
        self.stamp = self.stamp.wrapping_add(1);
        if self.stamp == 0 {
            self.seen.iter_mut().for_each(|v| *v = 0);
            self.stamp = 1;
        }
    }

    #[inline]
    fn has(&self, t: usize) -> bool {
        self.seen[t] == self.stamp
    }

    #[inline]
    fn add(&mut self, t: usize) {
        self.seen[t] = self.stamp;
    }
}

#[derive(Default, Clone)]
pub struct Run {
    pub m: Marking,
    pub consumed: u64,
    pub produced: u64,
    pub missing: u64,
    pub activated: Vec<usize>,
}

impl Run {
    fn fire(&mut self, cn: &CNet, t: usize) {
        for &(p, w) in &cn.pre[t] {
            self.m[p] -= w;
            self.consumed += w as u64;
        }
        for &(p, w) in &cn.post[t] {
            self.m[p] += w;
            self.produced += w as u64;
        }
        self.activated.push(t);
    }
}

pub struct TraceResult {
    pub is_fit: bool,
    pub missing: u64,
    pub consumed: u64,
    pub remaining: u64,
    pub produced: u64,
    pub activated: Vec<usize>,
    pub problems: Vec<usize>,
    pub reached: Marking,
}

impl TraceResult {
    pub fn fitness(&self) -> f64 {
        trace_fitness(self.missing, self.consumed, self.remaining, self.produced)
    }
}

pub fn trace_fitness(missing: u64, consumed: u64, remaining: u64, produced: u64) -> f64 {
    if consumed > 0 && produced > 0 {
        0.5 * (1.0 - missing as f64 / consumed as f64) + 0.5 * (1.0 - remaining as f64 / produced as f64)
    } else {
        1.0
    }
}

impl<'a> Replayer<'a> {
    pub fn new(cn: &'a CNet) -> Self {
        let n_t = cn.n_trans();
        let mut silent_out: Vec<Vec<usize>> = vec![Vec::new(); cn.n_places];
        for t in 0..n_t {
            if cn.label[t].is_none() {
                for &(p, _) in &cn.pre[t] {
                    silent_out[p].push(t);
                }
            }
        }
        let mut sp = Vec::with_capacity(cn.n_places);
        for p1 in 0..cn.n_places {
            let mut paths: FxHashMap<usize, Vec<usize>> = FxHashMap::default();
            paths.insert(p1, Vec::new());
            let mut queue = VecDeque::from([p1]);
            while let Some(p) = queue.pop_front() {
                for &t in &silent_out[p] {
                    for &(p2, _) in &cn.post[t] {
                        if !paths.contains_key(&p2) {
                            let mut path = paths[&p].clone();
                            path.push(t);
                            paths.insert(p2, path);
                            queue.push_back(p2);
                        }
                    }
                }
            }
            paths.remove(&p1);
            sp.push(paths);
        }
        let mut trans_of_label = vec![usize::MAX; cn.labels.len()];
        for t in 0..n_t {
            if let Some(l) = cn.label[t] {
                if trans_of_label[l] == usize::MAX {
                    trans_of_label[l] = t;
                }
            }
        }
        Replayer { cn, sp, trans_of_label }
    }

    pub fn start(&self) -> Run {
        Run {
            m: self.cn.im.clone(),
            produced: self.cn.im.iter().map(|&n| n as u64).sum(),
            ..Default::default()
        }
    }

    /// Shortest silent paths from each marked place to each of `targets`,
    /// shortest first; ties keep (marked place, target) order.
    fn candidates(&self, m: &[u32], targets: &[usize]) -> Vec<&[usize]> {
        let sp = &self.sp;
        let mut out: Vec<&[usize]> = Vec::new();
        for (p1, &n) in m.iter().enumerate() {
            if n == 0 {
                continue;
            }
            for p2 in targets {
                if let Some(path) = sp[p1].get(p2) {
                    out.push(path.as_slice());
                }
            }
        }
        out.sort_by_key(|p| p.len());
        out
    }

    fn missing_places(&self, t: usize, m: &[u32]) -> Vec<usize> {
        self.cn.pre[t].iter().filter(|&&(p, w)| m[p] < w).map(|&(p, _)| p).collect()
    }

    /// Try to enable `t` by firing silent transitions.
    fn enable_through_silent(&self, t: usize, run: &mut Run, vis: &mut Visit, depth: usize) {
        let cn = self.cn;
        if depth > MAX_DEPTH || vis.has(t) {
            return;
        }
        vis.add(t);
        let missing = self.missing_places(t, &run.m);
        let paths = self.candidates(&run.m, &missing);
        if paths.is_empty() {
            return;
        }
        // Fire what the paths make possible, shortest path first.
        for path in &paths {
            for &t3 in path.iter() {
                if t3 != t && !vis.has(t3) && cn.enabled(t3, &run.m) {
                    run.fire(cn, t3);
                    vis.add(t3);
                }
            }
            if cn.enabled(t, &run.m) {
                return;
            }
        }
        // Then enable the silent transitions on the paths that are still
        // blocked, recursively.
        let missing = self.missing_places(t, &run.m);
        let paths = self.candidates(&run.m, &missing);
        for path in &paths {
            for &t3 in path.iter() {
                if t3 != t && !vis.has(t3) && !cn.enabled(t3, &run.m) {
                    self.enable_through_silent(t3, run, vis, depth + 1);
                    if cn.enabled(t3, &run.m) {
                        run.fire(cn, t3);
                        vis.add(t3);
                    }
                }
            }
            if cn.enabled(t, &run.m) {
                return;
            }
        }
    }

    /// Replay one event of model label `l`. Returns the transition and
    /// whether it was enabled (possibly after silent moves); when it was
    /// not, the missing tokens are added before it fires.
    pub fn step(&self, run: &mut Run, vis: &mut Visit, l: usize) -> (usize, bool) {
        let cn = self.cn;
        let t = self.trans_of_label[l];
        if !cn.enabled(t, &run.m) {
            vis.reset();
            self.enable_through_silent(t, run, vis, 0);
        }
        let ok = cn.enabled(t, &run.m);
        if !ok {
            for &(p, w) in &cn.pre[t] {
                if run.m[p] < w {
                    run.missing += (w - run.m[p]) as u64;
                    run.m[p] = w;
                }
            }
        }
        run.fire(cn, t);
        (t, ok)
    }

    fn covers_final(&self, m: &[u32]) -> bool {
        self.cn.fm.iter().zip(m).all(|(&f, &n)| n >= f)
    }

    /// Move tokens toward the final marking through silent transitions.
    fn reach_final(&self, run: &mut Run, vis: &mut Visit) {
        let cn = self.cn;
        if self.covers_final(&run.m) {
            return;
        }
        vis.reset();
        for _ in 0..FINAL_ROUNDS {
            let missing: Vec<usize> = (0..cn.n_places).filter(|&p| cn.fm[p] > run.m[p]).collect();
            let paths = self.candidates(&run.m, &missing);
            let mut progressed = false;
            for path in &paths {
                for &t3 in path.iter() {
                    if !vis.has(t3) && cn.enabled(t3, &run.m) {
                        run.fire(cn, t3);
                        vis.add(t3);
                        progressed = true;
                    }
                }
                if self.covers_final(&run.m) {
                    return;
                }
            }
            if !progressed {
                break;
            }
        }
    }

    /// Replay a whole trace, given as model labels (`None` for activities
    /// the model doesn't have, which are skipped).
    pub fn replay(&self, trace: &[Option<usize>], vis: &mut Visit) -> TraceResult {
        let cn = self.cn;
        let mut run = self.start();
        let mut problems = Vec::new();
        for &a in trace {
            let Some(l) = a else { continue };
            let (t, ok) = self.step(&mut run, vis, l);
            if !ok {
                problems.push(t);
            }
        }
        self.reach_final(&mut run, vis);
        let mut remaining = 0u64;
        let mut missing = run.missing;
        for p in 0..cn.n_places {
            if run.m[p] > cn.fm[p] {
                remaining += (run.m[p] - cn.fm[p]) as u64;
            } else {
                missing += (cn.fm[p] - run.m[p]) as u64;
            }
        }
        let consumed = run.consumed + cn.fm.iter().map(|&n| n as u64).sum::<u64>();
        TraceResult {
            is_fit: problems.is_empty() && missing == 0 && remaining == 0,
            missing,
            consumed,
            remaining,
            produced: run.produced,
            activated: run.activated,
            problems,
            reached: run.m,
        }
    }
}

/// Finds the labels of the visible transitions enabled in a marking or in
/// a marking reachable from it by silent transitions alone.
///
/// The search is breadth first over the silent transitions in index order
/// and stops adding markings after `MAX_SILENT_MARKINGS`, so on a net whose
/// silent closure is larger than that the answer depends on the order;
/// the order here is fixed. The search ends as soon as every label is
/// found, which on nets with many silent choices is after a few markings.
pub struct SilentClosure<'a> {
    cn: &'a CNet,
    silent: Vec<usize>,
    /// (transition, label) of the visible transitions.
    visible: Vec<(usize, usize)>,
    /// One random multiplier per place: a marking hashes to the sum of
    /// tokens times multiplier, so firing a transition updates the hash
    /// from the places it touches.
    keys: Vec<u64>,
}

/// Work memory of one search, reused between searches.
pub struct ClosureScratch {
    /// The markings found, `n_places` each, in the order found.
    arena: Vec<u32>,
    hashes: Vec<u64>,
    /// Open-addressing table of marking indices, valid where `stamp` is
    /// the current generation.
    slots: Vec<u32>,
    stamp: Vec<u32>,
    generation: u32,
    todo: Vec<(usize, usize)>,
    found: Vec<bool>,
}

const CLOSURE_SLOTS: usize = 1 << 16; // over three times MAX_SILENT_MARKINGS

impl ClosureScratch {
    pub fn new() -> Self {
        ClosureScratch {
            arena: Vec::new(),
            hashes: Vec::new(),
            slots: vec![0; CLOSURE_SLOTS],
            stamp: vec![0; CLOSURE_SLOTS],
            generation: 0,
            todo: Vec::new(),
            found: Vec::new(),
        }
    }
}

impl<'a> SilentClosure<'a> {
    pub fn new(cn: &'a CNet) -> Self {
        let mut silent = Vec::new();
        let mut visible = Vec::new();
        for t in 0..cn.n_trans() {
            match cn.label[t] {
                Some(l) => visible.push((t, l)),
                None => silent.push(t),
            }
        }
        // splitmix64, a fixed sequence
        let mut x = 0x9E3779B97F4A7C15u64;
        let keys = (0..cn.n_places)
            .map(|_| {
                x = x.wrapping_add(0x9E3779B97F4A7C15);
                let mut z = x;
                z = (z ^ (z >> 30)).wrapping_mul(0xBF58476D1CE4E5B9);
                z = (z ^ (z >> 27)).wrapping_mul(0x94D049BB133111EB);
                (z ^ (z >> 31)) | 1
            })
            .collect();
        SilentClosure { cn, silent, visible, keys }
    }

    /// The labels, ascending.
    pub fn eventually_enabled(&self, m: &[u32], sc: &mut ClosureScratch) -> Vec<usize> {
        let cn = self.cn;
        let w = cn.n_places;
        sc.found.clear();
        sc.found.resize(cn.labels.len(), false);
        sc.todo.clear();
        sc.todo.extend_from_slice(&self.visible);
        sc.arena.clear();
        sc.hashes.clear();
        sc.generation = sc.generation.wrapping_add(1);
        if sc.generation == 0 {
            sc.stamp.iter_mut().for_each(|s| *s = 0);
            sc.generation = 1;
        }
        let generation = sc.generation;
        let mask = CLOSURE_SLOTS - 1;
        let slot_of = |h: u64| (h.wrapping_mul(0x9E3779B97F4A7C15) >> 48) as usize & mask;

        let h0 = m.iter().zip(&self.keys).fold(0u64, |h, (&n, &k)| h.wrapping_add((n as u64).wrapping_mul(k)));
        sc.arena.extend_from_slice(m);
        sc.hashes.push(h0);
        let s0 = slot_of(h0);
        sc.slots[s0] = 0;
        sc.stamp[s0] = generation;

        let mut count = 1usize;
        let mut at = 0usize;
        while at < count {
            let base = at * w;
            // Visible transitions whose label is still missing.
            {
                let mk = &sc.arena[base..base + w];
                let found = &mut sc.found;
                sc.todo.retain(|&(t, l)| {
                    if found[l] {
                        return false;
                    }
                    if cn.enabled(t, mk) {
                        found[l] = true;
                        return false;
                    }
                    true
                });
            }
            if sc.todo.is_empty() {
                break;
            }
            if count < MAX_SILENT_MARKINGS {
                for &t in &self.silent {
                    if count >= MAX_SILENT_MARKINGS {
                        break;
                    }
                    if !cn.enabled(t, &sc.arena[base..base + w]) {
                        continue;
                    }
                    // Write the successor after the last marking, keep it
                    // if it is new.
                    sc.arena.extend_from_within(base..base + w);
                    let mut h = sc.hashes[at];
                    let new = count * w;
                    for &(p, n) in &cn.pre[t] {
                        sc.arena[new + p] -= n;
                        h = h.wrapping_sub((n as u64).wrapping_mul(self.keys[p]));
                    }
                    for &(p, n) in &cn.post[t] {
                        sc.arena[new + p] += n;
                        h = h.wrapping_add((n as u64).wrapping_mul(self.keys[p]));
                    }
                    let mut slot = slot_of(h);
                    let mut known = false;
                    while sc.stamp[slot] == generation {
                        let other = sc.slots[slot] as usize;
                        if sc.hashes[other] == h && sc.arena[other * w..other * w + w] == sc.arena[new..new + w] {
                            known = true;
                            break;
                        }
                        slot = (slot + 1) & mask;
                    }
                    if known {
                        sc.arena.truncate(new);
                    } else {
                        sc.slots[slot] = count as u32;
                        sc.stamp[slot] = generation;
                        sc.hashes.push(h);
                        count += 1;
                    }
                }
            }
            at += 1;
        }
        sc.found.iter().enumerate().filter(|(_, &e)| e).map(|(l, _)| l).collect()
    }
}

/// Map each variant from log codes to model labels.
fn model_traces(cn: &CNet, variants: &[Vec<u32>], act_labels: &[String]) -> Vec<Vec<Option<usize>>> {
    let amap = map_activities(cn, act_labels);
    variants.iter().map(|v| v.iter().map(|&a| amap[a as usize]).collect()).collect()
}

/// Replay every variant, on all cores. Results come back in variant order.
fn replay_all(cn: &CNet, traces: &[Vec<Option<usize>>]) -> Vec<TraceResult> {
    let r = Replayer::new(cn);
    traces.par_iter().map_init(|| Visit::new(cn.n_trans()), |vis, t| r.replay(t, vis)).collect()
}

/// 1 - mean over all transitions of 1/sqrt(times fired), a transition
/// that never fired counting 1.
fn generalization_of(fired: &[u64]) -> f64 {
    if fired.is_empty() {
        return 1.0;
    }
    let s: f64 = fired.iter().map(|&n| if n > 0 { 1.0 / (n as f64).sqrt() } else { 1.0 }).sum();
    1.0 - s / fired.len() as f64
}

/// Token-based replay of every variant.
///
/// Returns flat arrays, one entry per variant unless said otherwise:
/// ``variant_of_case``, ``trace_is_fit``, ``trace_fitness``,
/// ``missing_tokens``, ``consumed_tokens``, ``remaining_tokens``,
/// ``produced_tokens``; ``activated``/``activated_offsets`` and
/// ``problems``/``problem_offsets`` (transition indices of variant v at
/// ``x[offsets[v]..offsets[v + 1]]``); ``reached`` (index into
/// ``markings``, the distinct reached markings as [(place, tokens)]).
/// ``generalization`` is the token-replay generalization of the log, which
/// falls out of the same replay. With ``activated=False`` the two
/// ``activated`` arrays, the largest part of the result, are left out.
#[pyfunction]
#[pyo3(signature = (net, offsets, acts, act_labels, activated=true))]
pub fn conf_token_replay<'py>(
    py: Python<'py>,
    net: &Bound<'py, PyDict>,
    offsets: PyReadonlyArray1<'py, i64>,
    acts: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
    activated: bool,
) -> PyResult<Bound<'py, PyDict>> {
    let cn = CNet::from_py(net)?;
    let log = read_log(&offsets, &acts)?;
    let traces = model_traces(&cn, &log.variants, &act_labels);
    let results: Vec<TraceResult> = py.allow_threads(|| replay_all(&cn, &traces));
    drop(traces);
    let n = results.len();
    let (mut fit, mut fitness) = (Vec::with_capacity(n), Vec::with_capacity(n));
    let (mut mi, mut co, mut re, mut pr) = (Vec::with_capacity(n), Vec::with_capacity(n), Vec::with_capacity(n), Vec::with_capacity(n));
    let (mut act, mut act_off, mut prob, mut prob_off) = (Vec::new(), vec![0i64], Vec::new(), vec![0i64]);
    let mut reached = Vec::with_capacity(n);
    let mut marking_ids: FxHashMap<Marking, i64> = FxHashMap::default();
    let mut markings: Vec<Vec<(usize, u32)>> = Vec::new();
    let mut fired = vec![0u64; cn.n_trans()];
    if activated {
        act.reserve(results.iter().map(|r| r.activated.len()).sum());
    }
    for (r, &count) in results.into_iter().zip(&log.counts) {
        fit.push(r.is_fit);
        fitness.push(r.fitness());
        mi.push(r.missing as i64);
        co.push(r.consumed as i64);
        re.push(r.remaining as i64);
        pr.push(r.produced as i64);
        for &t in &r.activated {
            fired[t] += count;
        }
        if activated {
            act.extend(r.activated.iter().map(|&t| t as i64));
            act_off.push(act.len() as i64);
        }
        prob.extend(r.problems.iter().map(|&t| t as i64));
        prob_off.push(prob.len() as i64);
        let next = markings.len() as i64;
        let id = match marking_ids.get(&r.reached) {
            Some(&id) => id,
            None => {
                markings.push(r.reached.iter().enumerate().filter(|(_, &k)| k > 0).map(|(p, &k)| (p, k)).collect());
                marking_ids.insert(r.reached, next);
                next
            }
        };
        reached.push(id);
    }
    let out = PyDict::new(py);
    out.set_item("variant_of_case", PyArray1::from_vec(py, log.variant_of_case))?;
    out.set_item("trace_is_fit", PyArray1::from_vec(py, fit))?;
    out.set_item("trace_fitness", PyArray1::from_vec(py, fitness))?;
    out.set_item("missing_tokens", PyArray1::from_vec(py, mi))?;
    out.set_item("consumed_tokens", PyArray1::from_vec(py, co))?;
    out.set_item("remaining_tokens", PyArray1::from_vec(py, re))?;
    out.set_item("produced_tokens", PyArray1::from_vec(py, pr))?;
    if activated {
        out.set_item("activated", PyArray1::from_vec(py, act))?;
        out.set_item("activated_offsets", PyArray1::from_vec(py, act_off))?;
    }
    out.set_item("problems", PyArray1::from_vec(py, prob))?;
    out.set_item("problem_offsets", PyArray1::from_vec(py, prob_off))?;
    out.set_item("reached", PyArray1::from_vec(py, reached))?;
    out.set_item("markings", markings)?;
    out.set_item("generalization", generalization_of(&fired))?;
    Ok(out)
}

/// ETConformance precision with token-based replay of every prefix.
///
/// Each proper prefix of a trace (the empty one included) is replayed;
/// prefixes that need missing tokens are skipped. At the marking reached,
/// the visible transitions enabled directly or after silent transitions
/// are "allowed", those whose activity never follows the prefix in the log
/// are escaping. Precision is 1 - sum(escaping) / sum(allowed), each
/// prefix weighted by the number of traces continuing after it.
#[pyfunction]
pub fn conf_precision_tbr<'py>(
    py: Python<'py>,
    net: &Bound<'py, PyDict>,
    offsets: PyReadonlyArray1<'py, i64>,
    acts: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
) -> PyResult<f64> {
    let cn = CNet::from_py(net)?;
    let log = read_log(&offsets, &acts)?;
    let amap = map_activities(&cn, &act_labels);
    Ok(py.allow_threads(|| precision(&cn, &log.variants, &log.counts, &amap)))
}

struct TrieNode {
    children: Vec<(u32, usize)>,
    /// Traces that pass through this node and continue after it.
    weight: u64,
}

const NO_MARKING: u32 = u32::MAX;

fn precision(cn: &CNet, variants: &[Vec<u32>], counts: &[u64], amap: &[Option<usize>]) -> f64 {
    let mut nodes = vec![TrieNode { children: Vec::new(), weight: 0 }];
    for (v, &c) in variants.iter().zip(counts) {
        let mut cur = 0usize;
        for &a in v {
            nodes[cur].weight += c;
            let next = match nodes[cur].children.iter().find(|(x, _)| *x == a) {
                Some(&(_, n)) => n,
                None => {
                    nodes.push(TrieNode { children: Vec::new(), weight: 0 });
                    let n = nodes.len() - 1;
                    nodes[cur].children.push((a, n));
                    n
                }
            };
            cur = next;
        }
    }

    // Replay the prefix tree once and note the marking each prefix
    // reaches. Few markings are distinct, so they are stored once. The top
    // of the tree is walked here until it has fanned out into a few
    // hundred subtrees; those are then replayed on all cores, each with
    // its own table of markings, and the tables are merged.
    let r = Replayer::new(cn);
    let mut marking_ids: FxHashMap<Marking, u32> = FxHashMap::default();
    let mut markings: Vec<Marking> = Vec::new();
    let mut marking_of = vec![NO_MARKING; nodes.len()];

    /// Replay one step from `m` over activity `a`; None when the prefix
    /// needs missing tokens (it and what follows are skipped).
    fn advance(r: &Replayer, amap: &[Option<usize>], run: &mut Run, vis: &mut Visit, m: &[u32], a: u32) -> Option<Marking> {
        run.m.clear();
        run.m.extend_from_slice(m);
        if let Some(l) = amap[a as usize] {
            let (_, ok) = r.step(run, vis, l);
            run.activated.clear();
            if !ok {
                return None;
            }
        }
        Some(run.m.clone())
    }

    let mut intern = |m: &Marking, ids: &mut FxHashMap<Marking, u32>, all: &mut Vec<Marking>| -> u32 {
        match ids.get(m) {
            Some(&id) => id,
            None => {
                let id = all.len() as u32;
                all.push(m.clone());
                ids.insert(m.clone(), id);
                id
            }
        }
    };

    const FAN_OUT: usize = 256;
    let mut vis = Visit::new(cn.n_trans());
    let mut run = Run::default();
    let mut frontier: VecDeque<(usize, Marking)> = VecDeque::from([(0usize, r.start().m)]);
    while frontier.len() < FAN_OUT {
        let Some((node, m)) = frontier.pop_front() else { break };
        if nodes[node].weight > 0 {
            marking_of[node] = intern(&m, &mut marking_ids, &mut markings);
        }
        for &(a, child) in &nodes[node].children {
            if let Some(next) = advance(&r, amap, &mut run, &mut vis, &m, a) {
                frontier.push_back((child, next));
            }
        }
    }
    let subtrees: Vec<(Vec<(u32, u32)>, Vec<Marking>)> = frontier
        .into_iter()
        .collect::<Vec<_>>()
        .into_par_iter()
        .map_init(
            || (Visit::new(cn.n_trans()), Run::default()),
            |(vis, run), (root, start)| {
                let mut ids: FxHashMap<Marking, u32> = FxHashMap::default();
                let mut all: Vec<Marking> = Vec::new();
                let mut of_node: Vec<(u32, u32)> = Vec::new();
                let mut stack: Vec<(usize, Marking)> = vec![(root, start)];
                while let Some((node, m)) = stack.pop() {
                    if nodes[node].weight > 0 {
                        let id = match ids.get(&m) {
                            Some(&id) => id,
                            None => {
                                let id = all.len() as u32;
                                all.push(m.clone());
                                ids.insert(m.clone(), id);
                                id
                            }
                        };
                        of_node.push((node as u32, id));
                    }
                    for &(a, child) in &nodes[node].children {
                        if let Some(next) = advance(&r, amap, run, vis, &m, a) {
                            stack.push((child, next));
                        }
                    }
                }
                (of_node, all)
            },
        )
        .collect();
    for (of_node, local) in subtrees {
        let map: Vec<u32> = local.iter().map(|m| intern(m, &mut marking_ids, &mut markings)).collect();
        for (node, id) in of_node {
            marking_of[node as usize] = map[id as usize];
        }
    }
    drop(marking_ids);

    // What each distinct marking allows, on all cores.
    let closure = SilentClosure::new(cn);
    let allowed: Vec<Vec<usize>> = markings
        .par_iter()
        .map_init(ClosureScratch::new, |sc, m| closure.eventually_enabled(m, sc))
        .collect();

    let mut sum_at = 0f64;
    let mut sum_ee = 0f64;
    let mut followed = vec![usize::MAX; cn.labels.len()];
    for (node, nd) in nodes.iter().enumerate() {
        let id = marking_of[node];
        if id == NO_MARKING {
            continue;
        }
        for &(a, _) in &nd.children {
            if let Some(l) = amap[a as usize] {
                followed[l] = node;
            }
        }
        let enabled = &allowed[id as usize];
        let escaping = enabled.iter().filter(|&&l| followed[l] != node).count();
        sum_at += (enabled.len() as u64 * nd.weight) as f64;
        sum_ee += (escaping as u64 * nd.weight) as f64;
    }
    if sum_at > 0.0 {
        1.0 - sum_ee / sum_at
    } else {
        1.0
    }
}

/// Token-replay generalization: 1 - mean over all transitions of
/// 1/sqrt(times fired), a transition that never fired counting 1.
#[pyfunction]
pub fn conf_generalization_tbr<'py>(
    py: Python<'py>,
    net: &Bound<'py, PyDict>,
    offsets: PyReadonlyArray1<'py, i64>,
    acts: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
) -> PyResult<f64> {
    let cn = CNet::from_py(net)?;
    let log = read_log(&offsets, &acts)?;
    let traces = model_traces(&cn, &log.variants, &act_labels);
    Ok(py.allow_threads(|| {
        let n_t = cn.n_trans();
        let r = Replayer::new(&cn);
        let fired = traces
            .par_iter()
            .zip(log.counts.par_iter())
            .fold(
                || (vec![0u64; n_t], Visit::new(n_t)),
                |(mut fired, mut vis), (t, &c)| {
                    for x in r.replay(t, &mut vis).activated {
                        fired[x] += c;
                    }
                    (fired, vis)
                },
            )
            .map(|(fired, _)| fired)
            .reduce(
                || vec![0u64; n_t],
                |mut a, b| {
                    a.iter_mut().zip(&b).for_each(|(x, y)| *x += y);
                    a
                },
            );
        generalization_of(&fired)
    }))
}
