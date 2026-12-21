//! Heuristics Miner (Weijters and Ribeiro, "Flexible Heuristics Miner",
//! CIDM 2011) and its conversion to a Petri net.
//!
//! Dependency graph. Directly-follows counts are first cleaned: an edge is
//! kept when it reaches 5% of the strongest edge touching its source or of
//! the strongest edge touching its target. a => b is (|a>b| - |b>a|) /
//! (|a>b| + |b>a| + 1), a => a is |a>a| / (|a>a| + 1); a connection is kept
//! at or above the dependency threshold. Around every activity with such a
//! connection, a length-two loop a b a gets connections both ways when
//! (|aba| + |bab|) / (|aba| + |bab| + 1) reaches the loop threshold, a>b survived
//! the cleaning and neither direction is already connected.
//!
//! Splits and joins. Two outputs b, c of a are in AND when
//! (|b>c| + |c>b|) / (|a>b| + |a>c| + 1) reaches the AND threshold (inputs
//! mirror this). The bindings of an activity are the maximal cliques of that
//! relation; each becomes a silent transition when the activity has several
//! bindings. Being a start (end) activity is one more binding of its own.
//!
//! The place layout (shared places, direct arcs, silent steps) follows
//! pm4py's heuristics-net converter; the rules were derived by comparing nets
//! on bundled and generated logs (tests/pm_parity/test_discovery.py).

use super::log::{traces, Log};
use crate::net::Net;
use numpy::PyReadonlyArray1;
use pyo3::prelude::*;
use pyo3::types::PyDict;
use rustc_hash::{FxHashMap, FxHashSet};

pub(crate) struct Params {
    pub dependency: f64,
    pub and_measure: f64,
    pub loop_two: f64,
    pub noise: f64,
}

fn cliques(nodes: &[usize], pair: &dyn Fn(usize, usize) -> bool) -> Vec<Vec<usize>> {
    fn bk(
        r: &mut Vec<usize>,
        p: Vec<usize>,
        x: Vec<usize>,
        adj: &dyn Fn(usize, usize) -> bool,
        out: &mut Vec<Vec<usize>>,
    ) {
        if p.is_empty() && x.is_empty() {
            let mut c = r.clone();
            c.sort_unstable();
            out.push(c);
            return;
        }
        let mut p = p;
        let mut x = x;
        while let Some(&v) = p.first() {
            let np: Vec<usize> = p.iter().copied().filter(|&u| u != v && adj(u, v)).collect();
            let nx: Vec<usize> = x.iter().copied().filter(|&u| u != v && adj(u, v)).collect();
            r.push(v);
            bk(r, np, nx, adj, out);
            r.pop();
            p.remove(0);
            x.push(v);
        }
    }
    let mut out = Vec::new();
    if nodes.is_empty() {
        return out;
    }
    bk(&mut Vec::new(), nodes.to_vec(), Vec::new(), pair, &mut out);
    out.sort();
    out
}

pub(crate) fn heuristics(log: &Log, prm: &Params) -> Net {
    let n = log.labels.len();
    let mut dfg0: FxHashMap<(usize, usize), u64> = FxHashMap::default();
    let mut aba: FxHashMap<(usize, usize), u64> = FxHashMap::default();
    let mut present = vec![false; n];
    let mut is_start = vec![false; n];
    let mut is_end = vec![false; n];
    for t in &log.traces {
        if t.is_empty() {
            continue;
        }
        is_start[t[0] as usize] = true;
        is_end[*t.last().unwrap() as usize] = true;
        for &a in t {
            present[a as usize] = true;
        }
        for w in t.windows(2) {
            *dfg0.entry((w[0] as usize, w[1] as usize)).or_insert(0) += 1;
        }
        for w in t.windows(3) {
            if w[0] == w[2] && w[0] != w[1] {
                *aba.entry((w[0] as usize, w[1] as usize)).or_insert(0) += 1;
            }
        }
    }
    // cleaning against the strongest edge touching each activity
    let mut adj_max = vec![0u64; n];
    for (&(a, b), &c) in &dfg0 {
        adj_max[a] = adj_max[a].max(c);
        adj_max[b] = adj_max[b].max(c);
    }
    let dfg: FxHashMap<(usize, usize), u64> = dfg0
        .iter()
        .filter(|(&(a, b), &c)| {
            c as f64 >= prm.noise * adj_max[a] as f64 || c as f64 >= prm.noise * adj_max[b] as f64
        })
        .map(|(&k, &v)| (k, v))
        .collect();
    let d = |a: usize, b: usize| *dfg.get(&(a, b)).unwrap_or(&0) as f64;

    // dependency connections, value kept (0 for length-two loop links)
    let mut con: FxHashMap<(usize, usize), f64> = FxHashMap::default();
    for &(a, b) in dfg.keys() {
        let v = if a == b { d(a, a) / (d(a, a) + 1.0) } else { (d(a, b) - d(b, a)) / (d(a, b) + d(b, a) + 1.0) };
        if v >= prm.dependency {
            con.insert((a, b), v);
        }
    }
    let mut in_net = vec![false; n];
    for &(a, b) in con.keys() {
        in_net[a] = true;
        in_net[b] = true;
    }
    let base: FxHashSet<(usize, usize)> = con.keys().copied().collect();
    let mut l2: Vec<(usize, usize)> = aba.keys().copied().filter(|&(x, _)| in_net[x]).collect();
    l2.sort_unstable();
    for (x, y) in l2 {
        let m = (*aba.get(&(x, y)).unwrap_or(&0) + *aba.get(&(y, x)).unwrap_or(&0)) as f64;
        let m = m / (m + 1.0);
        if m >= prm.loop_two
            && dfg.contains_key(&(x, y))
            && !base.contains(&(x, y))
            && !base.contains(&(y, x))
        {
            con.insert((x, y), 0.0);
            con.insert((y, x), 0.0);
        }
    }
    let mut node = vec![false; n];
    if con.is_empty() {
        node.clone_from(&present);
    } else {
        for &(a, b) in con.keys() {
            node[a] = true;
            node[b] = true;
        }
    }
    let acts: Vec<usize> = (0..n).filter(|&a| node[a]).collect();

    let mut keys: Vec<(usize, usize)> = con.keys().copied().collect();
    keys.sort_unstable();
    let mut outs: Vec<Vec<usize>> = vec![Vec::new(); n];
    let mut ins: Vec<Vec<usize>> = vec![Vec::new(); n];
    for &(a, b) in &keys {
        outs[a].push(b);
        ins[b].push(a);
    }
    // binding ids: activities 0..n, START = n, END = n + 1
    let (start, end) = (n, n + 1);
    let mut gout: Vec<Vec<Vec<usize>>> = vec![Vec::new(); n + 1];
    let mut gin: Vec<Vec<Vec<usize>>> = vec![Vec::new(); n];
    for &a in &acts {
        let real_out: Vec<usize> = outs[a].iter().copied().filter(|&b| con[&(a, b)] > 0.0).collect();
        let and_out = |b: usize, c: usize| {
            real_out.contains(&b)
                && real_out.contains(&c)
                && (d(b, c) + d(c, b)) / (d(a, b) + d(a, c) + 1.0) >= prm.and_measure
        };
        gout[a] = cliques(&outs[a], &and_out);
        if is_end[a] {
            gout[a].push(vec![end]);
        }
        let real_in: Vec<usize> = ins[a].iter().copied().filter(|&b| con[&(b, a)] > 0.0).collect();
        let and_in = |b: usize, c: usize| {
            real_in.contains(&b)
                && real_in.contains(&c)
                && (d(b, c) + d(c, b)) / (d(b, a) + d(c, a) + 1.0) >= prm.and_measure
        };
        gin[a] = cliques(&ins[a], &and_in);
        if is_start[a] {
            gin[a].push(vec![start]);
        }
    }
    gout[start] = acts.iter().filter(|&&a| is_start[a]).map(|&a| vec![a]).collect();

    let mut net = Net::default();
    let mut tidx = vec![usize::MAX; n];
    for &a in &acts {
        tidx[a] = net.add_transition(log.labels[a].clone(), Some(log.labels[a].clone()));
    }
    let mut places: FxHashMap<String, usize> = FxHashMap::default();
    let mut place = |net: &mut Net, name: String| -> usize {
        *places.entry(name.clone()).or_insert_with(|| net.add_place(name))
    };
    let source = place(&mut net, "source0".into());
    let sink = place(&mut net, "sink0".into());
    let mut hid = 0usize;
    let mut new_hidden = |net: &mut Net| {
        hid += 1;
        net.add_transition(format!("hid_{hid}"), None)
    };
    let lab = |a: usize| log.labels[a].as_str();
    let multi = |s: usize| s == start || gout[s].len() != 1;
    let ngroups = |s: usize, t: usize| gout[s].iter().filter(|g| g.contains(&t)).count();
    let in_groups_with = |s: usize, t: usize| gin[t].iter().filter(|g| g.contains(&s)).count();
    let single = |s: usize, t: usize| gout[s].iter().any(|g| g.len() == 1 && g[0] == t);
    // t consumes s's output place itself
    let direct = |s: usize, t: usize| {
        t != end && multi(s) && gin[t].len() == 1 && gin[t][0] == [s] && single(s, t)
    };
    let shares_out_place = |s: usize, t: usize| {
        t != end
            && gin[t].iter().any(|g| g.len() > 1 && g.contains(&s))
            && in_groups_with(s, t) == 1
            && multi(s)
            && single(s, t)
    };
    let out_place_name = |s: usize| if s == start { None } else { Some(format!("intplace_{}", lab(s))) };

    // slot(s, t): the place s puts a token in for t
    #[derive(Clone)]
    enum Slot {
        Sink,
        Named(String),
        Source,
    }
    let slot = |s: usize, t: usize| -> Slot {
        if t == end {
            return Slot::Sink;
        }
        let gi = &gin[t];
        let g = gi.iter().find(|g| g.contains(&s)).unwrap();
        if g.len() > 1 {
            if multi(s) && single(s, t) && in_groups_with(s, t) == 1 {
                return match out_place_name(s) {
                    None => Slot::Source,
                    Some(p) => Slot::Named(p),
                };
            }
            return Slot::Named(format!("splace_in_{}_{}", lab(t), lab_or(s, log)));
        }
        if ngroups(s, t) > 1 && gi.len() > 1 {
            return Slot::Named(format!("splace_in_{}_{}", lab(t), lab_or(s, log)));
        }
        Slot::Named(format!("pre_{}", lab(t)))
    };
    let mut resolve = |net: &mut Net, sl: Slot| match sl {
        Slot::Sink => sink,
        Slot::Source => source,
        Slot::Named(p) => place(net, p),
    };

    for &t in &acts {
        let gi = &gin[t];
        if gi.is_empty() {
            continue;
        }
        if gi.len() == 1 && gi[0].len() > 1 {
            for &s in &gi[0] {
                let p = resolve(&mut net, slot(s, t));
                net.arc_pt(p, tidx[t]);
            }
            continue;
        }
        if gi.len() == 1 && direct(gi[0][0], t) {
            let s = gi[0][0];
            let p = match out_place_name(s) {
                None => source,
                Some(name) => resolve(&mut net, Slot::Named(name)),
            };
            net.arc_pt(p, tidx[t]);
            continue;
        }
        let pre = resolve(&mut net, Slot::Named(format!("pre_{}", lab(t))));
        net.arc_pt(pre, tidx[t]);
        for g in gi {
            if g.len() > 1 {
                let h = new_hidden(&mut net);
                for &s in g {
                    let p = resolve(&mut net, slot(s, t));
                    net.arc_pt(p, h);
                }
                net.arc_tp(h, pre);
            } else {
                let s = g[0];
                if ngroups(s, t) > 1 && gi.len() > 1 {
                    let h = new_hidden(&mut net);
                    let p = resolve(&mut net, Slot::Named(format!("splace_in_{}_{}", lab(t), lab_or(s, log))));
                    net.arc_pt(p, h);
                    net.arc_tp(h, pre);
                }
            }
        }
    }
    let mut senders = vec![start];
    senders.extend(acts.iter().copied());
    for s in senders {
        let go = &gout[s];
        if !multi(s) {
            for &t in &go[0] {
                let p = resolve(&mut net, slot(s, t));
                net.arc_tp(tidx[s], p);
            }
            continue;
        }
        let ip = match out_place_name(s) {
            None => source,
            Some(name) => {
                let p = resolve(&mut net, Slot::Named(name));
                net.arc_tp(tidx[s], p);
                p
            }
        };
        for g in go {
            if g.len() == 1 && (direct(s, g[0]) || shares_out_place(s, g[0])) {
                continue;
            }
            let h = new_hidden(&mut net);
            net.arc_pt(ip, h);
            for &t in g {
                let p = resolve(&mut net, slot(s, t));
                net.arc_tp(h, p);
            }
        }
    }
    net.initial_marking = vec![(source, 1)];
    net.final_marking = vec![(sink, 1)];
    net
}

fn lab_or(s: usize, log: &Log) -> &str {
    log.labels.get(s).map(|x| x.as_str()).unwrap_or("start")
}

#[pyfunction]
#[pyo3(signature = (case_codes, act_codes, act_labels, ts_ns, dependency_threshold=0.5, and_threshold=0.65, loop_two_threshold=0.5))]
#[allow(clippy::too_many_arguments)]
pub fn discover_petri_net_heuristics_classic<'py>(
    py: Python<'py>,
    case_codes: PyReadonlyArray1<'py, i32>,
    act_codes: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
    ts_ns: PyReadonlyArray1<'py, i64>,
    dependency_threshold: f64,
    and_threshold: f64,
    loop_two_threshold: f64,
) -> PyResult<Bound<'py, PyDict>> {
    let log = traces(case_codes.as_slice()?, act_codes.as_slice()?, ts_ns.as_slice()?, act_labels);
    let prm = Params { dependency: dependency_threshold, and_measure: and_threshold, loop_two: loop_two_threshold, noise: 0.05 };
    let net = py.allow_threads(|| heuristics(&log, &prm));
    net.to_py(py)
}
