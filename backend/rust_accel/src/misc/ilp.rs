//! ILP miner: places from language-based regions.
//!
//! van der Werf, van Dongen, Hurkens and Serebrenik, "Process discovery
//! using integer linear programming" (Fundamenta Informaticae 94, 2009),
//! with the workflow-net variant of van Zelst, van Dongen, van der Aalst
//! and Verbeek, "Discovering workflow nets using integer linear
//! programming" (Computing 100, 2018).
//!
//! Every trace is wrapped in an artificial start ▶ and end ■. A place is a
//! pair of 0/1 vectors x (transitions that produce into it) and y
//! (transitions that consume from it), with no initial token. It must
//! - never go negative: for every prefix s.t of the log,
//!   x . parikh(s) - y . parikh(s.t) >= 0;
//! - be empty after every complete trace: (x - y) . parikh(trace) = 0.
//! Among those, the miner takes the place that keeps the fewest tokens over
//! the log: minimise sum over all prefixes p (with multiplicity) of
//! (x - y) . parikh(p).
//!
//! One place is searched per causal pair (a, b) of the extended log
//! (a directly followed by b somewhere, never b by a, a != b), with
//! x_a = y_b = 1. Equal places are kept once.
//!
//! The net gets a source place before ▶ and a sink place after ■, both
//! silent. ▶ is then dropped when it has a single output place that only
//! ▶ feeds and that feeds a single transition (that place becomes the
//! source); ■ likewise on the other side.
//!
//! The prefix constraints are added lazily: solve with the ones violated
//! so far, add the violated ones, repeat until none is.
//!
//! An integer program has no useful bound on its time (a single trace over
//! 182 activities kept every core busy for minutes), so the search has a
//! budget. A pair that runs out keeps the best valid place found for it, or
//! gives none; every place in the net is valid either way, the net just
//! allows more. The caller is told how many pairs were left without one.

use std::collections::{HashMap, HashSet};
use std::time::{Duration, Instant};

use microlp::{ComparisonOp, OptimizationDirection, Problem, Variable};
use numpy::PyReadonlyArray1;
use pyo3::prelude::*;
use pyo3::types::PyDict;
use rayon::prelude::*;

use crate::discovery::log::traces;
use crate::net::{Net, Transition};

/// One prefix constraint: t, the transition after the prefix s. The parikh
/// vector of s is the row's line in the model's count table.
struct Row {
    last: usize,
}

struct Model {
    n: usize, // extended alphabet: 0 = ▶, 1..=k activities, k+1 = ■
    rows: Vec<Row>,
    counts: Counts,
    finals: Vec<Vec<u32>>,
    obj: Vec<f64>,
    causal: Vec<(usize, usize)>,
}

fn build(traces_: &[Vec<u32>], k: usize) -> Model {
    let n = k + 2;
    let start = 0usize;
    let end = k + 1;
    let mut variants: HashMap<&[u32], u64> = HashMap::new();
    for t in traces_ {
        *variants.entry(t.as_slice()).or_insert(0) += 1;
    }
    let mut vs: Vec<(&[u32], u64)> = variants.into_iter().collect();
    vs.sort_unstable();

    let mut df = vec![false; n * n];
    // Rows are kept once: their counts go into one flat table as they are
    // found, in bytes until a count passes 255, and a row is recognised by
    // probing an open-addressing table of row numbers with its hash. (A
    // Vec per row, twice, was 300 MB on a log with 750,000 distinct
    // prefixes; a u32 table narrowed at the end still peaked at 260 MB.)
    let mut counts = Counts::U8(Vec::new());
    let mut slots: Vec<u32> = vec![u32::MAX; 1024];
    let mut rows: Vec<Row> = Vec::new();
    let mut seen_final: HashSet<Vec<u32>> = HashSet::new();
    let mut finals = Vec::new();
    let mut obj = vec![0.0f64; n];
    let hash_of = |p: &[u32], t: usize| -> u64 {
        use std::hash::{Hash, Hasher};
        let mut hasher = rustc_hash::FxHasher::default();
        p.hash(&mut hasher);
        t.hash(&mut hasher);
        hasher.finish()
    };
    for (v, count) in vs {
        let ext: Vec<usize> = std::iter::once(start)
            .chain(v.iter().map(|&a| a as usize + 1))
            .chain(std::iter::once(end))
            .collect();
        for w in ext.windows(2) {
            df[w[0] * n + w[1]] = true;
        }
        let mut p = vec![0u32; n];
        for &t in &ext {
            if (rows.len() + 1) * 2 > slots.len() {
                // Grow and re-insert every row under its hash.
                let mut bigger = vec![u32::MAX; slots.len() * 4];
                let mask = bigger.len() - 1;
                let mut q = vec![0u32; n];
                for (r, row) in rows.iter().enumerate() {
                    counts.read(n, r, &mut q);
                    let mut i = hash_of(&q, row.last) as usize & mask;
                    while bigger[i] != u32::MAX {
                        i = (i + 1) & mask;
                    }
                    bigger[i] = r as u32;
                }
                slots = bigger;
            }
            let mask = slots.len() - 1;
            let mut i = hash_of(&p, t) as usize & mask;
            loop {
                let r = slots[i];
                if r == u32::MAX {
                    slots[i] = rows.len() as u32;
                    rows.push(Row { last: t });
                    counts.push(&p);
                    break;
                }
                if rows[r as usize].last == t && counts.row_is(n, r as usize, &p) {
                    break;
                }
                i = (i + 1) & mask;
            }
            p[t] += 1;
            for (o, &c) in obj.iter_mut().zip(&p) {
                *o += count as f64 * c as f64;
            }
        }
        if seen_final.insert(p.clone()) {
            finals.push(p);
        }
    }
    let mut causal = Vec::new();
    for a in 0..n {
        for b in 0..n {
            if a != b && df[a * n + b] && !df[b * n + a] {
                causal.push((a, b));
            }
        }
    }
    counts.shrink();
    Model { n, rows, counts, finals, obj, causal }
}

/// The `before` counts of every row, one row after another, in the
/// narrowest integer that holds them. The table is read in full after
/// every solve, by every core at once, so its size in memory is what the
/// time goes on: counts almost always fit a byte.
enum Counts {
    U8(Vec<u8>),
    U32(Vec<u32>),
}

impl Counts {
    /// Appends a row, widening the table the first time a count needs it.
    fn push(&mut self, p: &[u32]) {
        if let Counts::U8(v) = self {
            if p.iter().all(|&c| c <= u8::MAX as u32) {
                v.extend(p.iter().map(|&c| c as u8));
                return;
            }
            *self = Counts::U32(v.iter().map(|&c| c as u32).collect());
        }
        if let Counts::U32(v) = self {
            v.extend_from_slice(p);
        }
    }

    fn row_is(&self, n: usize, r: usize, p: &[u32]) -> bool {
        match self {
            Counts::U8(v) => v[r * n..(r + 1) * n].iter().zip(p).all(|(&a, &b)| a as u32 == b),
            Counts::U32(v) => v[r * n..(r + 1) * n] == *p,
        }
    }

    fn read(&self, n: usize, r: usize, out: &mut [u32]) {
        match self {
            Counts::U8(v) => out.iter_mut().zip(&v[r * n..(r + 1) * n]).for_each(|(o, &c)| *o = c as u32),
            Counts::U32(v) => out.copy_from_slice(&v[r * n..(r + 1) * n]),
        }
    }

    fn shrink(&mut self) {
        match self {
            Counts::U8(v) => v.shrink_to_fit(),
            Counts::U32(v) => v.shrink_to_fit(),
        }
    }

    /// The count of transition `i` in the prefix of row `r` (n per row).
    #[inline]
    fn at(&self, n: usize, r: usize, i: usize) -> u32 {
        match self {
            Counts::U8(v) => v[r * n + i] as u32,
            Counts::U32(v) => v[r * n + i],
        }
    }
}

/// The `batch` rows with the smallest slack x . before - y . before -
/// y_last among those below zero and not added yet, most violated first
/// (ties by row number), given d = x - y. Kept in a heap of `batch` entries
/// while the table is read once: a list of every violated row was 12 MB
/// per solving thread.
fn most_violated(m: &Model, d: &[i32], y: &[bool], added: &[u64], batch: usize) -> Vec<(i64, usize)> {
    let mut heap: std::collections::BinaryHeap<(i64, usize)> = std::collections::BinaryHeap::with_capacity(batch + 1);
    let mut offer = |i: usize, s: i64| {
        if s < 0 && added[i / 64] >> (i % 64) & 1 == 0 {
            if heap.len() < batch {
                heap.push((s, i));
            } else if (s, i) < *heap.peek().unwrap() {
                heap.pop();
                heap.push((s, i));
            }
        }
    };
    match &m.counts {
        Counts::U8(flat) => {
            for (i, (before, row)) in flat.chunks_exact(m.n).zip(&m.rows).enumerate() {
                let dot: i32 = before.iter().zip(d).map(|(&c, &di)| c as i32 * di).sum();
                offer(i, dot as i64 - y[row.last] as i64);
            }
        }
        Counts::U32(flat) => {
            for (i, (before, row)) in flat.chunks_exact(m.n).zip(&m.rows).enumerate() {
                let dot: i64 = before.iter().zip(d).map(|(&c, &di)| c as i64 * di as i64).sum();
                offer(i, dot - y[row.last] as i64);
            }
        }
    }
    heap.into_sorted_vec()
}

fn balance(f: &[u32], x: &[bool], y: &[bool]) -> i64 {
    f.iter().enumerate().map(|(i, &c)| c as i64 * (x[i] as i64 - y[i] as i64)).sum()
}

/// The longest one causal pair may take, so that a few hard ones don't use
/// up the whole budget.
const PAIR_BUDGET: Duration = Duration::from_secs(10);

type Place = (Vec<bool>, Vec<bool>);

/// The place for causal pair (a, b), or None if there is none. Err when the
/// time ran out first.
fn find_place(m: &Model, a: usize, b: usize, deadline: Instant) -> Result<Option<Place>, ()> {
    let deadline = deadline.min(Instant::now() + PAIR_BUDGET);
    // Violated constraints added per round. Small batches give many hard
    // integer solves (microlp's branch and bound struggles on a few dozen
    // arbitrary rows). On a 20,000-case BPIC2018 sample: 64 took 76 s,
    // 256 to 1024 about 23 s, 4096 38 s.
    const BATCH: usize = 512;
    let n = m.n;
    let mut active_rows: Vec<usize> = Vec::new();
    let mut active_finals: Vec<usize> = Vec::new();
    let mut added_rows = vec![0u64; m.rows.len() / 64 + 1];
    let mut added_finals = vec![false; m.finals.len()];
    loop {
        let left = deadline.saturating_duration_since(Instant::now());
        if left.is_zero() {
            return Err(());
        }
        let mut pb = Problem::new(OptimizationDirection::Minimize);
        let xs: Vec<Variable> = (0..n)
            .map(|i| pb.add_integer_var(m.obj[i], (if i == a { 1.0 } else { 0.0 }, 1.0)))
            .collect();
        let ys: Vec<Variable> = (0..n)
            .map(|i| pb.add_integer_var(-m.obj[i], (if i == b { 1.0 } else { 0.0 }, 1.0)))
            .collect();
        for &r in &active_rows {
            let row = &m.rows[r];
            let mut t: Vec<(Variable, f64)> = Vec::new();
            for (i, c) in (0..n).map(|i| (i, m.counts.at(n, r, i))) {
                if c != 0 {
                    t.push((xs[i], c as f64));
                    if i != row.last {
                        t.push((ys[i], -(c as f64)));
                    }
                }
            }
            t.push((ys[row.last], -(m.counts.at(n, r, row.last) as f64 + 1.0)));
            pb.add_constraint(t, ComparisonOp::Ge, 0.0);
        }
        for &f in &active_finals {
            let mut t: Vec<(Variable, f64)> = Vec::new();
            for (i, &c) in m.finals[f].iter().enumerate() {
                if c != 0 {
                    t.push((xs[i], c as f64));
                    t.push((ys[i], -(c as f64)));
                }
            }
            pb.add_constraint(t, ComparisonOp::Eq, 0.0);
        }
        pb.set_time_limit(left);
        let Ok(outcome) = pb.solve() else { return Ok(None) };
        let Ok(sol) = outcome.into_solution() else { return Err(()) };
        let x: Vec<bool> = xs.iter().map(|&v| sol.var_value(v) > 0.5).collect();
        let y: Vec<bool> = ys.iter().map(|&v| sol.var_value(v) > 0.5).collect();
        let d: Vec<i32> = x.iter().zip(&y).map(|(&xi, &yi)| xi as i32 - yi as i32).collect();
        let viol = most_violated(m, &d, &y, &added_rows, BATCH);
        let mut fviol: Vec<usize> = Vec::new();
        for (i, f) in m.finals.iter().enumerate() {
            if !added_finals[i] && balance(f, &x, &y) != 0 {
                fviol.push(i);
            }
        }
        if viol.is_empty() && fviol.is_empty() {
            return Ok(Some((x, y)));
        }
        for &(_, i) in &viol {
            added_rows[i / 64] |= 1 << (i % 64);
            active_rows.push(i);
        }
        for &i in fviol.iter().take(BATCH) {
            added_finals[i] = true;
            active_finals.push(i);
        }
    }
}

/// The net, and how many causal pairs ran out of time without a place.
pub fn ilp_miner(traces_: &[Vec<u32>], labels: &[String], budget: Duration) -> (Net, usize) {
    let deadline = Instant::now() + budget;
    let k = labels.len();
    let m = build(traces_, k);

    let (start, end) = (0usize, k + 1);
    let mut places: Vec<(Vec<bool>, Vec<bool>)> = Vec::new();
    let mut seen: HashSet<(Vec<bool>, Vec<bool>)> = HashSet::new();
    // One independent integer program per causal pair: solved on all
    // cores, kept in the order of the pairs.
    let found: Vec<Result<Option<Place>, ()>> =
        m.causal.par_iter().map(|&(a, b)| find_place(&m, a, b, deadline)).collect();
    let unfinished = found.iter().filter(|p| p.is_err()).count();
    for p in found.into_iter().flatten().flatten() {
        if seen.insert(p.clone()) {
            places.push(p);
        }
    }
    // Places: discovered ones, then source and sink.
    let n = m.n;
    let mut pre: Vec<Vec<usize>> = places.iter().map(|(x, _)| (0..n).filter(|&i| x[i]).collect()).collect();
    let mut post: Vec<Vec<usize>> = places.iter().map(|(_, y)| (0..n).filter(|&i| y[i]).collect()).collect();
    let mut names: Vec<String> = (0..places.len()).map(|i| (i + 1).to_string()).collect();
    let mut keep_start = true;
    let mut keep_end = true;
    let mut im: Vec<usize> = Vec::new();
    let mut fm: Vec<usize> = Vec::new();

    let start_out: Vec<usize> = (0..pre.len()).filter(|&p| pre[p].contains(&start)).collect();
    if start_out.len() == 1 && pre[start_out[0]] == [start] && post[start_out[0]].len() == 1 {
        let p = start_out[0];
        pre[p].clear();
        names[p] = "source".into();
        im.push(p);
        keep_start = false;
    }
    let end_in: Vec<usize> = (0..post.len()).filter(|&p| post[p].contains(&end)).collect();
    if end_in.len() == 1 && post[end_in[0]] == [end] && pre[end_in[0]].len() == 1 {
        let p = end_in[0];
        post[p].clear();
        names[p] = "sink".into();
        fm.push(p);
        keep_end = false;
    }
    if keep_start {
        names.push("source".into());
        pre.push(vec![]);
        post.push(vec![start]);
        im.push(names.len() - 1);
    }
    if keep_end {
        names.push("sink".into());
        pre.push(vec![end]);
        post.push(vec![]);
        fm.push(names.len() - 1);
    }
    let mut transitions = Vec::new();
    let mut tmap = vec![usize::MAX; n];
    for t in 0..n {
        let (name, label) = if t == start {
            if !keep_start {
                continue;
            }
            ("▶".to_string(), None)
        } else if t == end {
            if !keep_end {
                continue;
            }
            ("■".to_string(), None)
        } else {
            (labels[t - 1].clone(), Some(labels[t - 1].clone()))
        };
        tmap[t] = transitions.len();
        transitions.push(Transition { name, label, inputs: vec![], outputs: vec![] });
    }
    for p in 0..names.len() {
        for &t in &pre[p] {
            transitions[tmap[t]].outputs.push((p, 1));
        }
        for &t in &post[p] {
            transitions[tmap[t]].inputs.push((p, 1));
        }
    }
    let net = Net {
        places: names,
        transitions,
        initial_marking: im.into_iter().map(|p| (p, 1)).collect(),
        final_marking: fm.into_iter().map(|p| (p, 1)).collect(),
    };
    (net, unfinished)
}

/// ILP miner on an event log given as per-event codes.
#[pyfunction]
#[pyo3(signature = (case_codes, act_codes, act_labels, ts_ns, budget_seconds = 45.0))]
pub fn discover_petri_net_ilp<'py>(
    py: Python<'py>,
    case_codes: PyReadonlyArray1<'py, i32>,
    act_codes: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
    ts_ns: PyReadonlyArray1<'py, i64>,
    budget_seconds: f64,
) -> PyResult<Bound<'py, PyDict>> {
    let cases = case_codes.as_slice()?;
    let acts = act_codes.as_slice()?;
    let ts = ts_ns.as_slice()?;
    let budget = Duration::try_from_secs_f64(budget_seconds).unwrap_or(Duration::ZERO);
    let (net, unfinished) = py.allow_threads(|| {
        let log = traces(cases, acts, ts, act_labels.clone());
        ilp_miner(&log.traces, &log.labels, budget)
    });
    let out = net.to_py(py)?;
    out.set_item("pairs_unfinished", unfinished)?;
    Ok(out)
}
