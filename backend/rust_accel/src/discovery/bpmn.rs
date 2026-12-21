//! BPMN: Petri net to BPMN graph, BPMN graph to Petri net, and a layered
//! layout for the diagram (BPMN DI) part of an export.
//!
//! A BPMN graph crosses the Python boundary as `kinds` (one of "start",
//! "end", "task", "xor", "and", "or", "event"), `names` and `flows`
//! (pairs of node indices). XML reading and writing is in
//! app/services/pm/bpmn.py.

use super::tree_net::Builder;
use crate::net::Net;
use pyo3::prelude::*;
use pyo3::types::PyDict;
use std::collections::VecDeque;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub(crate) enum Kind {
    Start,
    End,
    Task,
    Xor,
    And,
    Or,
    Event,
}

impl Kind {
    fn parse(s: &str) -> PyResult<Kind> {
        Ok(match s {
            "start" => Kind::Start,
            "end" => Kind::End,
            "task" => Kind::Task,
            "xor" => Kind::Xor,
            "and" => Kind::And,
            "or" => Kind::Or,
            "event" => Kind::Event,
            other => {
                return Err(pyo3::exceptions::PyValueError::new_err(format!("unknown BPMN node kind {other:?}")))
            }
        })
    }
    fn as_str(self) -> &'static str {
        match self {
            Kind::Start => "start",
            Kind::End => "end",
            Kind::Task => "task",
            Kind::Xor => "xor",
            Kind::And => "and",
            Kind::Or => "or",
            Kind::Event => "event",
        }
    }
}

// ── Petri net to BPMN ────────────────────────────────────────────────

/// Every place becomes an exclusive gateway and every silent transition a
/// parallel gateway; a visible transition becomes a task, with a parallel
/// gateway in front when it reads several places and one behind when it
/// writes several. The initial place starts at a start event, the final
/// place ends at an end event. Gateways left with one way in and one way
/// out are then dropped. This gives the same graph as pm4py's
/// `convert_to_bpmn` (checked in tests/pm_parity/test_bpmn.py).
pub(crate) fn net_to_bpmn(net: &Net) -> (Vec<Kind>, Vec<String>, Vec<(usize, usize)>) {
    let mut kinds: Vec<Kind> = Vec::new();
    let mut names: Vec<String> = Vec::new();
    let mut flows: Vec<(usize, usize)> = Vec::new();
    let add = |kinds: &mut Vec<Kind>, names: &mut Vec<String>, k: Kind, n: String| {
        kinds.push(k);
        names.push(n);
        kinds.len() - 1
    };
    let gw: Vec<usize> = (0..net.places.len()).map(|_| add(&mut kinds, &mut names, Kind::Xor, String::new())).collect();
    for &(p, _) in &net.initial_marking {
        let s = add(&mut kinds, &mut names, Kind::Start, "start".into());
        flows.push((s, gw[p]));
    }
    for &(p, _) in &net.final_marking {
        let e = add(&mut kinds, &mut names, Kind::End, "end".into());
        flows.push((gw[p], e));
    }
    for t in &net.transitions {
        match &t.label {
            None => {
                let g = add(&mut kinds, &mut names, Kind::And, String::new());
                for &(p, _) in &t.inputs {
                    flows.push((gw[p], g));
                }
                for &(p, _) in &t.outputs {
                    flows.push((g, gw[p]));
                }
            }
            Some(l) => {
                let task = add(&mut kinds, &mut names, Kind::Task, l.clone());
                if t.inputs.len() > 1 {
                    let j = add(&mut kinds, &mut names, Kind::And, String::new());
                    for &(p, _) in &t.inputs {
                        flows.push((gw[p], j));
                    }
                    flows.push((j, task));
                } else {
                    for &(p, _) in &t.inputs {
                        flows.push((gw[p], task));
                    }
                }
                if t.outputs.len() > 1 {
                    let s = add(&mut kinds, &mut names, Kind::And, String::new());
                    flows.push((task, s));
                    for &(p, _) in &t.outputs {
                        flows.push((s, gw[p]));
                    }
                } else {
                    for &(p, _) in &t.outputs {
                        flows.push((task, gw[p]));
                    }
                }
            }
        }
    }
    simplify(kinds, names, flows)
}

/// Drop gateways with exactly one incoming and one outgoing flow.
fn simplify(kinds: Vec<Kind>, names: Vec<String>, flows: Vec<(usize, usize)>) -> (Vec<Kind>, Vec<String>, Vec<(usize, usize)>) {
    let n = kinds.len();
    let mut alive = vec![true; n];
    let mut fl: Vec<Option<(usize, usize)>> = flows.into_iter().map(Some).collect();
    let mut ins: Vec<Vec<usize>> = vec![Vec::new(); n];
    let mut outs: Vec<Vec<usize>> = vec![Vec::new(); n];
    for (i, f) in fl.iter().enumerate() {
        let (a, b) = f.unwrap();
        outs[a].push(i);
        ins[b].push(i);
    }
    let mut changed = true;
    while changed {
        changed = false;
        for v in 0..n {
            if !alive[v] || !matches!(kinds[v], Kind::Xor | Kind::And) {
                continue;
            }
            if ins[v].len() == 1 && outs[v].len() == 1 {
                let fi = ins[v][0];
                let fo = outs[v][0];
                let (a, _) = fl[fi].unwrap();
                let (_, b) = fl[fo].unwrap();
                if a == v || b == v {
                    continue;
                }
                fl[fo] = None;
                outs[v].clear();
                ins[v].clear();
                ins[b].retain(|&x| x != fo);
                fl[fi] = Some((a, b));
                ins[b].push(fi);
                alive[v] = false;
                changed = true;
            }
        }
    }
    let mut idx = vec![usize::MAX; n];
    let mut k2 = Vec::new();
    let mut n2 = Vec::new();
    for v in 0..n {
        if alive[v] {
            idx[v] = k2.len();
            k2.push(kinds[v]);
            n2.push(names[v].clone());
        }
    }
    let f2 = fl.into_iter().flatten().map(|(a, b)| (idx[a], idx[b])).collect();
    (k2, n2, f2)
}

// ── BPMN to Petri net ────────────────────────────────────────────────

/// Each node gets an entry and an exit place joined by its own transition
/// (labelled for a task, silent otherwise), each sequence flow a place. A
/// parallel or inclusive gateway puts a token on all its outgoing flows and
/// waits for all incoming ones; any other node takes one incoming flow and
/// picks one outgoing flow. A branch of an inclusive split may be skipped up
/// to the inclusive join it reaches first. Start events hang off `source`,
/// end events feed `sink`. Pass-through silent steps are folded afterwards,
/// as in pm4py's `convert_to_petri_net` for BPMN.
pub(crate) fn bpmn_to_net(kinds: &[Kind], names: &[String], flows: &[(usize, usize)]) -> Net {
    let n = kinds.len();
    let mut b = Builder::default();
    let source = b.place(Some("source"));
    let sink = b.place(Some("sink"));
    let mut ent = Vec::with_capacity(n);
    let mut exi = Vec::with_capacity(n);
    for v in 0..n {
        let e = b.place(Some(&format!("ent_{v}")));
        let x = b.place(Some(&format!("exi_{v}")));
        let label = if kinds[v] == Kind::Task { Some(names[v].clone()) } else { None };
        let t = b.trans_named(format!("n{v}"), label);
        b.pt(e, t);
        b.tp(t, x);
        ent.push(e);
        exi.push(x);
        if kinds[v] == Kind::Start {
            let s = b.trans_named(format!("start_{v}"), None);
            b.pt(source, s);
            b.tp(s, e);
        }
        if kinds[v] == Kind::End {
            let s = b.trans_named(format!("end_{v}"), None);
            b.pt(x, s);
            b.tp(s, sink);
        }
    }
    let fp: Vec<usize> = (0..flows.len()).map(|i| b.place(Some(&format!("flow_{i}")))).collect();
    let mut outs: Vec<Vec<usize>> = vec![Vec::new(); n];
    let mut ins: Vec<Vec<usize>> = vec![Vec::new(); n];
    for (i, &(a, c)) in flows.iter().enumerate() {
        outs[a].push(i);
        ins[c].push(i);
    }
    let all = |k: Kind| matches!(k, Kind::And | Kind::Or);
    for v in 0..n {
        if all(kinds[v]) {
            if !outs[v].is_empty() {
                let t = b.trans_named(format!("split_{v}"), None);
                b.pt(exi[v], t);
                for &f in &outs[v] {
                    b.tp(t, fp[f]);
                }
            }
            if !ins[v].is_empty() {
                let t = b.trans_named(format!("join_{v}"), None);
                for &f in &ins[v] {
                    b.pt(fp[f], t);
                }
                b.tp(t, ent[v]);
            }
        } else {
            for &f in &outs[v] {
                let t = b.trans_named(format!("sfl_{f}"), None);
                b.pt(exi[v], t);
                b.tp(t, fp[f]);
            }
            for &f in &ins[v] {
                let t = b.trans_named(format!("tfl_{f}"), None);
                b.pt(fp[f], t);
                b.tp(t, ent[v]);
            }
        }
    }
    // inclusive splits: each branch may be skipped up to its join
    for v in 0..n {
        if kinds[v] != Kind::Or || outs[v].len() < 2 {
            continue;
        }
        for &f in &outs[v] {
            let target = flows[f].1;
            if kinds[target] == Kind::Or && ins[target].len() > 1 {
                continue; // the flow goes straight to the join
            }
            let mut seen = vec![false; n];
            let mut queue = VecDeque::from([target]);
            seen[target] = true;
            let mut found = None;
            'bfs: while let Some(u) = queue.pop_front() {
                for &g in &outs[u] {
                    let w = flows[g].1;
                    if kinds[w] == Kind::Or && ins[w].len() > 1 {
                        found = Some(g);
                        break 'bfs;
                    }
                    if !seen[w] {
                        seen[w] = true;
                        queue.push_back(w);
                    }
                }
            }
            if let Some(g) = found {
                let t = b.trans_named(format!("skip_{f}"), None);
                b.pt(fp[f], t);
                b.tp(t, fp[g]);
            }
        }
    }
    b.reduce();
    b.finish(source, sink)
}

// ── layout ───────────────────────────────────────────────────────────

pub(crate) fn size(k: Kind) -> (f64, f64) {
    match k {
        Kind::Task => (100.0, 80.0),
        Kind::Start | Kind::End | Kind::Event => (36.0, 36.0),
        _ => (50.0, 50.0),
    }
}

/// Layered left-to-right layout: back edges found by depth-first search
/// from the start events are set aside, nodes go to the layer of their
/// longest path from a start, and a few barycentre sweeps order each layer.
/// Returns node bounds (x, y, w, h) and flow waypoints.
pub(crate) fn layout(kinds: &[Kind], flows: &[(usize, usize)]) -> (Vec<(f64, f64, f64, f64)>, Vec<Vec<(f64, f64)>>) {
    let n = kinds.len();
    let mut succ: Vec<Vec<usize>> = vec![Vec::new(); n];
    for (i, &(a, _)) in flows.iter().enumerate() {
        succ[a].push(i);
    }
    // iterative DFS for back edges
    let mut state = vec![0u8; n]; // 0 new, 1 on stack, 2 done
    let mut back = vec![false; flows.len()];
    let mut roots: Vec<usize> = (0..n).filter(|&v| kinds[v] == Kind::Start).collect();
    roots.extend(0..n);
    for r in roots {
        if state[r] != 0 {
            continue;
        }
        let mut stack: Vec<(usize, usize)> = vec![(r, 0)];
        state[r] = 1;
        while let Some(&mut (v, ref mut i)) = stack.last_mut() {
            if *i < succ[v].len() {
                let f = succ[v][*i];
                *i += 1;
                let w = flows[f].1;
                match state[w] {
                    0 => {
                        state[w] = 1;
                        stack.push((w, 0));
                    }
                    1 => back[f] = true,
                    _ => {}
                }
            } else {
                state[v] = 2;
                stack.pop();
            }
        }
    }
    // longest-path layering over forward flows (Kahn)
    let mut indeg = vec![0usize; n];
    for (i, &(_, b)) in flows.iter().enumerate() {
        if !back[i] {
            indeg[b] += 1;
        }
    }
    let mut layer = vec![0usize; n];
    let mut queue: VecDeque<usize> = (0..n).filter(|&v| indeg[v] == 0).collect();
    let mut topo = Vec::with_capacity(n);
    while let Some(v) = queue.pop_front() {
        topo.push(v);
        for &f in &succ[v] {
            if back[f] {
                continue;
            }
            let w = flows[f].1;
            layer[w] = layer[w].max(layer[v] + 1);
            indeg[w] -= 1;
            if indeg[w] == 0 {
                queue.push_back(w);
            }
        }
    }
    let n_layers = layer.iter().copied().max().map_or(0, |m| m + 1);
    let mut layers: Vec<Vec<usize>> = vec![Vec::new(); n_layers];
    for &v in &topo {
        layers[layer[v]].push(v);
    }
    let mut pos = vec![0.0f64; n];
    for l in &layers {
        for (i, &v) in l.iter().enumerate() {
            pos[v] = i as f64;
        }
    }
    let mut nbrs: Vec<Vec<usize>> = vec![Vec::new(); n];
    for (i, &(a, b)) in flows.iter().enumerate() {
        if !back[i] {
            nbrs[a].push(b);
            nbrs[b].push(a);
        }
    }
    for _ in 0..8 {
        for l in layers.iter_mut() {
            let key: Vec<(f64, usize)> = l
                .iter()
                .map(|&v| {
                    let bc = if nbrs[v].is_empty() {
                        pos[v]
                    } else {
                        nbrs[v].iter().map(|&u| pos[u]).sum::<f64>() / nbrs[v].len() as f64
                    };
                    (bc, v)
                })
                .collect();
            let mut order: Vec<(f64, usize)> = key;
            order.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap().then(a.1.cmp(&b.1)));
            *l = order.iter().map(|&(_, v)| v).collect();
            for (i, &v) in l.iter().enumerate() {
                pos[v] = i as f64;
            }
        }
    }
    let widest = layers.iter().map(|l| l.len()).max().unwrap_or(1) as f64;
    let (col, row) = (160.0, 120.0);
    let mut bounds = vec![(0.0, 0.0, 0.0, 0.0); n];
    for (li, l) in layers.iter().enumerate() {
        let offset = (widest - l.len() as f64) / 2.0;
        for (i, &v) in l.iter().enumerate() {
            let (w, h) = size(kinds[v]);
            let cx = 80.0 + li as f64 * col;
            let cy = 80.0 + (offset + i as f64) * row;
            bounds[v] = (cx - w / 2.0, cy - h / 2.0, w, h);
        }
    }
    let bottom = bounds.iter().map(|b| b.1 + b.3).fold(0.0, f64::max) + 40.0;
    let waypoints = flows
        .iter()
        .enumerate()
        .map(|(i, &(a, b))| {
            let (ax, ay, aw, ah) = bounds[a];
            let (bx, by, bw, bh) = bounds[b];
            if back[i] || bx <= ax {
                let (sx, tx) = (ax + aw / 2.0, bx + bw / 2.0);
                vec![(sx, ay + ah), (sx, bottom), (tx, bottom), (tx, by + bh)]
            } else {
                let (sx, sy) = (ax + aw, ay + ah / 2.0);
                let (tx, ty) = (bx, by + bh / 2.0);
                if (sy - ty).abs() < 1e-9 {
                    vec![(sx, sy), (tx, ty)]
                } else {
                    let mx = (sx + tx) / 2.0;
                    vec![(sx, sy), (mx, sy), (mx, ty), (tx, ty)]
                }
            }
        })
        .collect();
    (bounds, waypoints)
}

// ── Python interface ─────────────────────────────────────────────────

fn graph_to_py<'py>(py: Python<'py>, kinds: &[Kind], names: &[String], flows: &[(usize, usize)]) -> PyResult<Bound<'py, PyDict>> {
    let d = PyDict::new(py);
    d.set_item("kinds", kinds.iter().map(|k| k.as_str()).collect::<Vec<_>>())?;
    d.set_item("names", names.to_vec())?;
    d.set_item("flows", flows.to_vec())?;
    Ok(d)
}

/// Petri net dict (as `net_to_rust`) to a BPMN graph dict.
#[pyfunction]
pub fn petri_net_to_bpmn<'py>(py: Python<'py>, net: &Bound<'py, PyDict>) -> PyResult<Bound<'py, PyDict>> {
    let net = Net::from_py(net)?;
    let (k, n, f) = py.allow_threads(|| net_to_bpmn(&net));
    graph_to_py(py, &k, &n, &f)
}

fn parse_kinds(kinds: Vec<String>) -> PyResult<Vec<Kind>> {
    kinds.iter().map(|s| Kind::parse(s)).collect()
}

fn check_flows(n: usize, flows: &[(usize, usize)]) -> PyResult<()> {
    if flows.iter().any(|&(a, b)| a >= n || b >= n) {
        return Err(pyo3::exceptions::PyValueError::new_err("a sequence flow refers to a node that does not exist"));
    }
    Ok(())
}

/// BPMN graph to a Petri net dict.
#[pyfunction]
pub fn bpmn_to_petri_net<'py>(
    py: Python<'py>,
    kinds: Vec<String>,
    names: Vec<String>,
    flows: Vec<(usize, usize)>,
) -> PyResult<Bound<'py, PyDict>> {
    let kinds = parse_kinds(kinds)?;
    if names.len() != kinds.len() {
        return Err(pyo3::exceptions::PyValueError::new_err("kinds and names differ in length"));
    }
    check_flows(kinds.len(), &flows)?;
    let net = py.allow_threads(|| bpmn_to_net(&kinds, &names, &flows));
    net.to_py(py)
}

/// Node bounds and flow waypoints for a BPMN graph.
#[pyfunction]
pub fn layout_bpmn(
    py: Python<'_>,
    kinds: Vec<String>,
    flows: Vec<(usize, usize)>,
) -> PyResult<(Vec<(f64, f64, f64, f64)>, Vec<Vec<(f64, f64)>>)> {
    let kinds = parse_kinds(kinds)?;
    check_flows(kinds.len(), &flows)?;
    Ok(py.allow_threads(|| layout(&kinds, &flows)))
}
