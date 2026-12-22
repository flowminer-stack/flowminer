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

use std::collections::{HashMap, HashSet};

use microlp::{ComparisonOp, OptimizationDirection, Problem, Variable};
use numpy::PyReadonlyArray1;
use pyo3::prelude::*;
use pyo3::types::PyDict;
use rayon::prelude::*;

use crate::discovery::log::traces;
use crate::net::{Net, Transition};

/// One prefix constraint: parikh of s (the part before t) and t.
struct Row {
    before: Vec<u32>,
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
    let mut seen_rows: HashSet<(Vec<u32>, usize)> = HashSet::new();
    let mut rows = Vec::new();
    let mut seen_final: HashSet<Vec<u32>> = HashSet::new();
    let mut finals = Vec::new();
    let mut obj = vec![0.0f64; n];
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
            if seen_rows.insert((p.clone(), t)) {
                rows.push(Row { before: p.clone(), last: t });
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
    let small = rows.iter().all(|r| r.before.iter().all(|&c| c <= u8::MAX as u32));
    let counts = if small {
        Counts::U8(rows.iter().flat_map(|r| r.before.iter().map(|&c| c as u8)).collect())
    } else {
        Counts::U32(rows.iter().flat_map(|r| r.before.iter().copied()).collect())
    };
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

/// x . before - y . before - y_last for every row, given d = x - y.
fn slacks(m: &Model, d: &[i32], y: &[bool], out: &mut Vec<i64>) {
    out.clear();
    match &m.counts {
        Counts::U8(flat) => out.extend(flat.chunks_exact(m.n).zip(&m.rows).map(|(before, row)| {
            let dot: i32 = before.iter().zip(d).map(|(&c, &di)| c as i32 * di).sum();
            dot as i64 - y[row.last] as i64
        })),
        Counts::U32(flat) => out.extend(flat.chunks_exact(m.n).zip(&m.rows).map(|(before, row)| {
            let dot: i64 = before.iter().zip(d).map(|(&c, &di)| c as i64 * di as i64).sum();
            dot - y[row.last] as i64
        })),
    }
}

fn balance(f: &[u32], x: &[bool], y: &[bool]) -> i64 {
    f.iter().enumerate().map(|(i, &c)| c as i64 * (x[i] as i64 - y[i] as i64)).sum()
}

/// The place for causal pair (a, b), or None if there is none.
fn find_place(m: &Model, a: usize, b: usize) -> Option<(Vec<bool>, Vec<bool>)> {
    // Violated constraints added per round. Small batches give many hard
    // integer solves (microlp's branch and bound struggles on a few dozen
    // arbitrary rows). On a 20,000-case BPIC2018 sample: 64 took 76 s,
    // 256 to 1024 about 23 s, 4096 38 s.
    const BATCH: usize = 512;
    let n = m.n;
    let mut active_rows: Vec<usize> = Vec::new();
    let mut active_finals: Vec<usize> = Vec::new();
    let mut added_rows = vec![false; m.rows.len()];
    let mut added_finals = vec![false; m.finals.len()];
    let mut slack_of: Vec<i64> = Vec::new();
    loop {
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
            for (i, &c) in row.before.iter().enumerate() {
                if c != 0 {
                    t.push((xs[i], c as f64));
                    if i != row.last {
                        t.push((ys[i], -(c as f64)));
                    }
                }
            }
            t.push((ys[row.last], -(row.before[row.last] as f64 + 1.0)));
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
        let sol = pb.solve().ok()?.into_solution().ok()?;
        let x: Vec<bool> = xs.iter().map(|&v| sol.var_value(v) > 0.5).collect();
        let y: Vec<bool> = ys.iter().map(|&v| sol.var_value(v) > 0.5).collect();
        let d: Vec<i32> = x.iter().zip(&y).map(|(&xi, &yi)| xi as i32 - yi as i32).collect();
        slacks(m, &d, &y, &mut slack_of);
        let mut viol: Vec<(i64, usize)> = Vec::new();
        for (i, &s) in slack_of.iter().enumerate() {
            if s < 0 && !added_rows[i] {
                viol.push((s, i));
            }
        }
        let mut fviol: Vec<usize> = Vec::new();
        for (i, f) in m.finals.iter().enumerate() {
            if !added_finals[i] && balance(f, &x, &y) != 0 {
                fviol.push(i);
            }
        }
        if viol.is_empty() && fviol.is_empty() {
            return Some((x, y));
        }
        // The BATCH most violated rows, in order: selected, not found by
        // sorting what can be every row of the log.
        if viol.len() > BATCH {
            viol.select_nth_unstable(BATCH);
            viol.truncate(BATCH);
        }
        viol.sort_unstable();
        for &(_, i) in viol.iter().take(BATCH) {
            added_rows[i] = true;
            active_rows.push(i);
        }
        for &i in fviol.iter().take(BATCH) {
            added_finals[i] = true;
            active_finals.push(i);
        }
    }
}

pub fn ilp_miner(traces_: &[Vec<u32>], labels: &[String]) -> Net {
    let k = labels.len();
    let m = build(traces_, k);
    let (start, end) = (0usize, k + 1);
    let mut places: Vec<(Vec<bool>, Vec<bool>)> = Vec::new();
    let mut seen: HashSet<(Vec<bool>, Vec<bool>)> = HashSet::new();
    // One independent integer program per causal pair: solved on all
    // cores, kept in the order of the pairs.
    let found: Vec<Option<(Vec<bool>, Vec<bool>)>> =
        m.causal.par_iter().map(|&(a, b)| find_place(&m, a, b)).collect();
    for p in found.into_iter().flatten() {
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
    Net {
        places: names,
        transitions,
        initial_marking: im.into_iter().map(|p| (p, 1)).collect(),
        final_marking: fm.into_iter().map(|p| (p, 1)).collect(),
    }
}

/// ILP miner on an event log given as per-event codes.
#[pyfunction]
pub fn discover_petri_net_ilp<'py>(
    py: Python<'py>,
    case_codes: PyReadonlyArray1<'py, i32>,
    act_codes: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
    ts_ns: PyReadonlyArray1<'py, i64>,
) -> PyResult<Bound<'py, PyDict>> {
    let cases = case_codes.as_slice()?;
    let acts = act_codes.as_slice()?;
    let ts = ts_ns.as_slice()?;
    let net = py.allow_threads(|| {
        let log = traces(cases, acts, ts, act_labels.clone());
        ilp_miner(&log.traces, &log.labels)
    });
    net.to_py(py)
}
