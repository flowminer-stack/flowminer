//! Optimal alignments (Adriansyah, "Aligning observed and modeled
//! behavior", 2014) by shortest-path search over the synchronous product of
//! the net and the trace.
//!
//! Costs are pm4py's standard ones: a log or model move costs 10000, a
//! silent model move 1, a synchronous move 0. A state is (marking, trace
//! position, whether the last move was a log move). Log and model moves
//! commute, so a model move straight after a log move is never needed: any
//! alignment can put model moves first in a run of non-synchronous moves
//! at the same cost. Cutting those edges keeps the optimum and shrinks the
//! search a lot.
//!
//! The search is A* with an admissible, consistent heuristic: every
//! remaining event whose activity no transition carries must be a log
//! move. Variants are aligned once each, on several threads.

use std::cmp::Reverse;
use std::collections::BinaryHeap;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use numpy::{PyArray1, PyReadonlyArray1};
use pyo3::prelude::*;
use pyo3::types::PyDict;
use std::hash::{Hash, Hasher};

use rustc_hash::{FxHashMap, FxHasher};

use super::common::{map_activities, read_log, CNet};
use super::lp::{self, Lp, LpResult};

pub const MOVE: u32 = 10_000;
const TAU: u32 = 1;
/// State budget of the first, LP-free attempt.
const CHEAP_STATES: usize = 50_000;

#[derive(Clone, Copy)]
enum Move {
    Start,
    Log,
    Model(u32),
    Sync(u32),
}

const NONE: u32 = u32::MAX;

struct Node {
    g: u32,
    /// Lower bound on the remaining cost.
    h: u32,
    parent: u32,
    mv: Move,
    mid: u32,
    pos: u32,
    after_log: bool,
    closed: bool,
    /// `h` is the LP optimum for this state (or the LP gave up).
    exact: bool,
    /// Index of this node's LP solution in the solution store, once known.
    sol: u32,
    /// For an exact `h` taken from the parent: the LP variable the move
    /// used up (NONE for a move outside the LP).
    derive_var: u32,
    /// The node whose solution `derive_var` applies to.
    derive_from: u32,
}

pub struct AlignResult {
    /// (log activity code or None, transition or None) per move.
    pub moves: Vec<(Option<u32>, Option<usize>)>,
    pub cost: u32,
    pub visited: u64,
    pub queued: u64,
}

pub enum Outcome {
    Done(AlignResult),
    /// Out of time or memory, or the final marking is unreachable.
    GaveUp,
}

/// Markings stored once in a flat arena, found by hash.
struct Markings {
    width: usize,
    data: Vec<u32>,
    first: FxHashMap<u64, u32>,
    chain: Vec<u32>,
}

impl Markings {
    fn new(width: usize) -> Self {
        Markings { width, data: Vec::new(), first: FxHashMap::default(), chain: Vec::new() }
    }

    fn get(&self, i: u32) -> &[u32] {
        &self.data[i as usize * self.width..(i as usize + 1) * self.width]
    }

    fn intern(&mut self, m: &[u32]) -> u32 {
        let mut h = FxHasher::default();
        m.hash(&mut h);
        let key = h.finish();
        let mut cur = self.first.get(&key).copied().unwrap_or(NONE);
        let head = cur;
        while cur != NONE {
            if self.get(cur) == m {
                return cur;
            }
            cur = self.chain[cur as usize];
        }
        let id = self.chain.len() as u32;
        self.data.extend_from_slice(m);
        self.chain.push(head);
        self.first.insert(key, id);
        id
    }

    fn len(&self) -> usize {
        self.chain.len()
    }
}

pub struct Aligner<'a> {
    cn: &'a CNet,
    /// Transitions with each model label.
    by_label: Vec<Vec<usize>>,
    /// Transitions that consume from each place.
    consumers: Vec<Vec<usize>>,
    /// Transitions with no input place, always enabled.
    sources: Vec<usize>,
    /// Index of each visible transition among the visible ones.
    vis_index: Vec<u32>,
    n_vis: usize,
    lp_a: Vec<f64>,
    lp_c: Vec<f64>,
    pub max_states: usize,
    pub max_bytes: usize,
}

/// LP variables: x_t (model moves, every transition), y_t (synchronous
/// moves, visible transitions), z_a (log moves, per model label).
impl<'a> Aligner<'a> {
    pub fn new(cn: &'a CNet, max_states: usize) -> Self {
        let mut by_label = vec![Vec::new(); cn.labels.len()];
        let mut consumers = vec![Vec::new(); cn.n_places];
        let mut sources = Vec::new();
        let mut vis_index = vec![NONE; cn.n_trans()];
        let mut n_vis = 0;
        for t in 0..cn.n_trans() {
            if let Some(l) = cn.label[t] {
                by_label[l].push(t);
                vis_index[t] = n_vis as u32;
                n_vis += 1;
            }
            if cn.pre[t].is_empty() {
                sources.push(t);
            }
            for &(p, _) in &cn.pre[t] {
                consumers[p].push(t);
            }
        }
        let mut aligner = Aligner {
            cn, by_label, consumers, sources, vis_index, n_vis,
            lp_a: Vec::new(), lp_c: Vec::new(), max_states, max_bytes: 512 << 20,
        };
        (aligner.lp_a, aligner.lp_c) = aligner.lp_matrix();
        aligner
    }

    fn n_vars(&self) -> usize {
        self.cn.n_trans() + self.n_vis + self.cn.labels.len()
    }

    fn var_model(&self, t: usize) -> u32 {
        t as u32
    }

    fn var_sync(&self, t: usize) -> u32 {
        (self.cn.n_trans() + self.vis_index[t] as usize) as u32
    }

    fn var_log(&self, l: usize) -> u32 {
        (self.cn.n_trans() + self.n_vis + l) as u32
    }

    fn enabled_in(&self, m: &[u32], out: &mut Vec<usize>) {
        out.clear();
        out.extend_from_slice(&self.sources);
        for (p, &n) in m.iter().enumerate() {
            if n == 0 {
                continue;
            }
            for &t in &self.consumers[p] {
                if self.cn.enabled(t, m) {
                    out.push(t);
                }
            }
        }
        out.sort_unstable();
        out.dedup();
    }

    /// Constraint matrix and costs of the marking equation of the
    /// synchronous product. They depend on the net only; a state changes
    /// the right-hand side.
    fn lp_matrix(&self) -> (Vec<f64>, Vec<f64>) {
        let cn = self.cn;
        let n_t = cn.n_trans();
        let n_l = cn.labels.len();
        let cols = self.n_vars();
        let rows = cn.n_places + n_l;
        let mut a = vec![0.0f64; rows * cols];
        let mut c = vec![0.0f64; cols];
        for t in 0..n_t {
            let vis = cn.label[t].is_some();
            c[t] = if vis { MOVE as f64 } else { TAU as f64 };
            let mut col = |p: usize, d: f64| {
                a[p * cols + t] += d;
                if vis {
                    a[p * cols + self.var_sync(t) as usize] += d;
                }
            };
            for &(p, w) in &cn.pre[t] {
                col(p, -(w as f64));
            }
            for &(p, w) in &cn.post[t] {
                col(p, w as f64);
            }
            if let Some(l) = cn.label[t] {
                a[(cn.n_places + l) * cols + self.var_sync(t) as usize] = 1.0;
            }
        }
        for l in 0..n_l {
            let z = self.var_log(l) as usize;
            a[(cn.n_places + l) * cols + z] = 1.0;
            c[z] = MOVE as f64;
        }
        (a, c)
    }

    /// The marking equation of the synchronous product, with the rest of
    /// the trace as label counts `remaining`.
    fn heuristic_lp(&self, m: &[u32], remaining: &[u32]) -> LpResult {
        let cn = self.cn;
        let n_l = cn.labels.len();
        let cols = self.n_vars();
        let rows = cn.n_places + n_l;
        let mut b = vec![0.0f64; rows];
        for p in 0..cn.n_places {
            b[p] = cn.fm[p] as f64 - m[p] as f64;
        }
        for l in 0..n_l {
            b[cn.n_places + l] = remaining[l] as f64;
        }
        lp::solve(&Lp { rows, cols, a: &self.lp_a, b, c: &self.lp_c }, 4 * (rows + cols))
    }

    /// Align `trace` (log codes, `amap` gives each code's model label).
    ///
    /// Most traces need little search, and there the LP costs more than
    /// it saves, so the first attempt uses only the cheap bound and a small
    /// state budget; a trace that needs more is searched again with the LP.
    pub fn align(&self, trace: &[u32], amap: &[Option<usize>], deadline: Instant) -> Outcome {
        match self.search(trace, amap, deadline, false, CHEAP_STATES.min(self.max_states)) {
            Outcome::GaveUp if Instant::now() < deadline => {
                self.search(trace, amap, deadline, true, self.max_states)
            }
            done => done,
        }
    }

    fn search(&self, trace: &[u32], amap: &[Option<usize>], deadline: Instant, use_lp: bool, max_states: usize) -> Outcome {
        let cn = self.cn;
        let n = trace.len();
        let n_l = cn.labels.len();
        // Remaining events no transition can match: each is a log move.
        let mut unmatched = vec![0u32; n + 1];
        for i in (0..n).rev() {
            unmatched[i] = unmatched[i + 1] + amap[trace[i] as usize].is_none() as u32;
        }
        let remaining_at = |pos: usize| {
            let mut r = vec![0u32; n_l];
            for &a in &trace[pos..] {
                if let Some(l) = amap[a as usize] {
                    r[l] += 1;
                }
            }
            r
        };
        let n_vars = self.n_vars();

        let mut marks = Markings::new(cn.n_places);
        let mut nodes: Vec<Node> = Vec::new();
        // LP solutions, n_vars values each, one after another: a node's
        // solution is its parent's with one variable used up, so there is
        // one per closed node, and a Vec apiece was an allocation per state.
        let mut sols: Vec<f32> = Vec::new();
        let mut n_sols = 0usize;
        let mut best: FxHashMap<u64, u32> = FxHashMap::default();
        let mut heap: BinaryHeap<(Reverse<u32>, u32, Reverse<u32>)> = BinaryHeap::new();
        let key = |mid: u32, pos: u32, after_log: bool| ((mid as u64) << 33) | ((pos as u64) << 1) | after_log as u64;

        let m0 = marks.intern(&cn.im);
        nodes.push(Node {
            g: 0, h: unmatched[0] * MOVE, parent: NONE, mv: Move::Start, mid: m0, pos: 0,
            after_log: false, closed: false, exact: false, sol: NONE, derive_var: NONE, derive_from: NONE,
        });
        best.insert(key(m0, 0, false), 0);
        heap.push((Reverse(nodes[0].h), 0, Reverse(0)));
        let mut visited = 0u64;
        let mut queued = 1u64;
        let mut enabled = Vec::new();
        let mut scratch: Vec<u32> = vec![0; cn.n_places];
        let mut m: Vec<u32> = vec![0; cn.n_places];
        let mut since_check = 0u32;

        while let Some((Reverse(f), _, Reverse(id))) = heap.pop() {
            let id = id as usize;
            if nodes[id].closed || f != nodes[id].g + nodes[id].h {
                continue;
            }
            since_check += 1;
            // An LP solve can take milliseconds, so check the clock on
            // every state once the LP is in use.
            if since_check >= if use_lp { 1 } else { 256 } {
                since_check = 0;
                let bytes = nodes.len() * 48
                    + best.len() * 16
                    + marks.data.len() * 4
                    + marks.len() * 20
                    + n_sols * (n_vars * 4 + 24);
                if Instant::now() >= deadline || nodes.len() > max_states || bytes > self.max_bytes {
                    return Outcome::GaveUp;
                }
            }
            let pos = nodes[id].pos as usize;
            m.copy_from_slice(marks.get(nodes[id].mid));

            // Settle the heuristic: take the parent's LP solution when the
            // move used one unit of a variable it had, else solve.
            if !nodes[id].exact && !use_lp {
                nodes[id].exact = true;
            } else if !nodes[id].exact {
                match self.heuristic_lp(&m, &remaining_at(pos)) {
                    LpResult::Infeasible => {
                        nodes[id].closed = true;
                        continue;
                    }
                    LpResult::Optimal(v, x) => {
                        let h = ((v - 1e-6).ceil().max(0.0) as u32) + unmatched[pos] * MOVE;
                        nodes[id].exact = true;
                        nodes[id].sol = n_sols as u32;
                        sols.extend(x.iter().map(|&v| v as f32));
                        n_sols += 1;
                        if h > nodes[id].h {
                            nodes[id].h = h;
                            heap.push((Reverse(nodes[id].g + h), pos as u32, Reverse(id as u32)));
                            continue;
                        }
                    }
                    LpResult::Unknown => nodes[id].exact = true,
                }
            } else if nodes[id].sol == NONE && nodes[id].derive_from != NONE {
                let parent = nodes[id].derive_from as usize;
                if nodes[parent].sol != NONE {
                    let from = nodes[parent].sol as usize * n_vars;
                    let at = sols.len();
                    sols.extend_from_within(from..from + n_vars);
                    let v = nodes[id].derive_var;
                    if v != NONE {
                        sols[at + v as usize] -= 1.0;
                    }
                    nodes[id].sol = n_sols as u32;
                    n_sols += 1;
                }
            }

            nodes[id].closed = true;
            visited += 1;
            let (g, h, mid, after_log, sol) = (nodes[id].g, nodes[id].h, nodes[id].mid, nodes[id].after_log, nodes[id].sol);
            if pos == n && m == cn.fm {
                return Outcome::Done(self.unwind(&nodes, id, trace, g, visited, queued));
            }

            let has = |var: u32| sol != NONE && sols[sol as usize * n_vars + var as usize] >= 0.999;
            let mut push = |nodes: &mut Vec<Node>, heap: &mut BinaryHeap<(Reverse<u32>, u32, Reverse<u32>)>, mid2: u32, pos2: usize, al: bool, cost: u32, mv: Move, var: Option<u32>| {
                let g2 = g + cost;
                // h - cost is always a lower bound: the child's LP solution
                // plus this move is feasible for the parent.
                let (h2, exact) = match var {
                    None => (h.saturating_sub(cost), true),
                    Some(v) if has(v) => (h.saturating_sub(cost), true),
                    Some(_) => (h.saturating_sub(cost).max(unmatched[pos2] * MOVE), false),
                };
                let k = key(mid2, pos2 as u32, al);
                if let Some(&other) = best.get(&k) {
                    let o = &mut nodes[other as usize];
                    if o.closed || o.g <= g2 {
                        return;
                    }
                    o.g = g2;
                    o.parent = id as u32;
                    o.mv = mv;
                    if exact && !o.exact && h2 >= o.h {
                        o.h = h2;
                        o.exact = true;
                        o.derive_var = var.unwrap_or(NONE);
                        o.derive_from = id as u32;
                    }
                    heap.push((Reverse(g2 + o.h), pos2 as u32, Reverse(other)));
                    queued += 1;
                    return;
                }
                let nid = nodes.len() as u32;
                nodes.push(Node {
                    g: g2, h: h2, parent: id as u32, mv, mid: mid2, pos: pos2 as u32, after_log: al,
                    closed: false, exact, sol: NONE, derive_var: if exact { var.unwrap_or(NONE) } else { NONE },
                    derive_from: if exact { id as u32 } else { NONE },
                });
                best.insert(k, nid);
                heap.push((Reverse(g2 + h2), pos2 as u32, Reverse(nid)));
                queued += 1;
            };

            let sync_label = if pos < n { amap[trace[pos] as usize] } else { None };
            if pos < n {
                let var = sync_label.map(|l| self.var_log(l));
                push(&mut nodes, &mut heap, mid, pos + 1, true, MOVE, Move::Log, var);
            }
            self.enabled_in(&m, &mut enabled);
            for &t in &enabled {
                let is_sync = sync_label.is_some() && cn.label[t] == sync_label;
                if !is_sync && after_log {
                    continue;
                }
                scratch.copy_from_slice(&m);
                cn.fire(t, &mut scratch);
                let mid2 = marks.intern(&scratch);
                if is_sync {
                    push(&mut nodes, &mut heap, mid2, pos + 1, false, 0, Move::Sync(t as u32), Some(self.var_sync(t)));
                }
                if !after_log {
                    let c = if cn.label[t].is_some() { MOVE } else { TAU };
                    push(&mut nodes, &mut heap, mid2, pos, false, c, Move::Model(t as u32), Some(self.var_model(t)));
                }
            }
        }
        // The final marking cannot be reached: pm4py returns None too.
        Outcome::GaveUp
    }

    fn unwind(&self, nodes: &[Node], mut id: usize, trace: &[u32], cost: u32, visited: u64, queued: u64) -> AlignResult {
        let mut moves = Vec::new();
        loop {
            let nd = &nodes[id];
            match nd.mv {
                Move::Start => break,
                Move::Log => moves.push((Some(trace[nd.pos as usize - 1]), None)),
                Move::Sync(t) => moves.push((Some(trace[nd.pos as usize - 1]), Some(t as usize))),
                Move::Model(t) => moves.push((None, Some(t as usize))),
            }
            id = nd.parent as usize;
        }
        moves.reverse();
        AlignResult { moves, cost, visited, queued }
    }

    /// Cost of the cheapest run of the model from the initial to the final
    /// marking, model moves only (pm4py's "best worst cost" part).
    pub fn model_only_cost(&self, deadline: Instant) -> Option<u32> {
        match self.align(&[], &[], deadline) {
            Outcome::Done(r) => Some(r.cost),
            Outcome::GaveUp => None,
        }
    }
}

/// Align every variant of the log.
///
/// ``max_time_trace`` bounds one variant, ``max_time_total`` the whole
/// call, both in seconds: a variant gets the smaller of its own limit and
/// what is left. A variant that runs out of time, goes over
/// ``max_states`` search states, or can't reach the final marking at all
/// comes back as None.
///
/// Returns ``{"variant_of_case", "model_cost" (int or None), "offsets",
/// "move_log", "move_trans", "cost", "visited_states", "queued_states"}``
/// as arrays: a move is (log code or -1, transition index or -1), cost -1
/// marks a variant without alignment.
#[pyfunction]
#[pyo3(signature = (net, offsets, acts, act_labels, max_time_trace, max_time_total, threads=0, max_states=2_000_000))]
#[allow(clippy::too_many_arguments)]
pub fn conf_align<'py>(
    py: Python<'py>,
    net: &Bound<'py, PyDict>,
    offsets: PyReadonlyArray1<'py, i64>,
    acts: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
    max_time_trace: f64,
    max_time_total: f64,
    threads: usize,
    max_states: usize,
) -> PyResult<Bound<'py, PyDict>> {
    let cn = CNet::from_py(net)?;
    let log = read_log(&offsets, &acts)?;
    let amap = map_activities(&cn, &act_labels);
    let start = Instant::now();
    let total = start + Duration::from_secs_f64(max_time_total.max(0.0));
    let per = Duration::from_secs_f64(max_time_trace.max(0.0));
    let threads = if threads == 0 {
        std::thread::available_parallelism().map(|n| n.get()).unwrap_or(1).min(8)
    } else {
        threads
    };

    let (results, model_cost) = py.allow_threads(|| {
        let aligner = Aligner::new(&cn, max_states);
        let model_cost = aligner.model_only_cost(Instant::now() + per.max(Duration::from_secs(1)));
        // Short variants first, so a tight budget covers as many as it can.
        let mut order: Vec<usize> = (0..log.variants.len()).collect();
        order.sort_by_key(|&v| (log.variants[v].len(), v));
        let next = AtomicUsize::new(0);
        let results: Mutex<Vec<Option<AlignResult>>> =
            Mutex::new((0..log.variants.len()).map(|_| None).collect());
        std::thread::scope(|s| {
            for _ in 0..threads.max(1) {
                s.spawn(|| loop {
                    let i = next.fetch_add(1, Ordering::Relaxed);
                    if i >= order.len() {
                        break;
                    }
                    let now = Instant::now();
                    if now >= total {
                        continue;
                    }
                    let v = order[i];
                    let deadline = (now + per).min(total);
                    if let Outcome::Done(r) = aligner.align(&log.variants[v], &amap, deadline) {
                        results.lock().unwrap()[v] = Some(r);
                    }
                });
            }
        });
        (results.into_inner().unwrap(), model_cost)
    });

    let out = PyDict::new(py);
    out.set_item("variant_of_case", PyArray1::from_vec(py, log.variant_of_case))?;
    out.set_item("model_cost", model_cost)?;
    // Flat arrays: variant v's moves are move_log/move_trans[offsets[v]..
    // offsets[v + 1]]; cost -1 marks a variant that was not aligned.
    let mut offsets: Vec<i64> = vec![0];
    let mut move_log: Vec<i64> = Vec::new();
    let mut move_trans: Vec<i64> = Vec::new();
    let mut cost: Vec<i64> = Vec::with_capacity(results.len());
    let mut visited: Vec<i64> = Vec::with_capacity(results.len());
    let mut queued: Vec<i64> = Vec::with_capacity(results.len());
    for r in &results {
        match r {
            None => {
                cost.push(-1);
                visited.push(0);
                queued.push(0);
            }
            Some(r) => {
                for &(a, t) in &r.moves {
                    move_log.push(a.map_or(-1, |x| x as i64));
                    move_trans.push(t.map_or(-1, |x| x as i64));
                }
                cost.push(r.cost as i64);
                visited.push(r.visited as i64);
                queued.push(r.queued as i64);
            }
        }
        offsets.push(move_log.len() as i64);
    }
    out.set_item("offsets", PyArray1::from_vec(py, offsets))?;
    out.set_item("move_log", PyArray1::from_vec(py, move_log))?;
    out.set_item("move_trans", PyArray1::from_vec(py, move_trans))?;
    out.set_item("cost", PyArray1::from_vec(py, cost))?;
    out.set_item("visited_states", PyArray1::from_vec(py, visited))?;
    out.set_item("queued_states", PyArray1::from_vec(py, queued))?;
    Ok(out)
}
