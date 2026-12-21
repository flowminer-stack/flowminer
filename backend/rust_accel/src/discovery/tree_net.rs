//! Process tree to Petri net.
//!
//! The standard block-structured translation: every node fills the gap
//! between an entry place and an exit place. Choice branches share both
//! places, a parallel block gets a silent split and join, and a loop a silent
//! entry, return and exit step.
//! After building, silent steps that only pass a token through one private
//! place are folded into their neighbour, which gives the same net shape as
//! pm4py's `convert_to_petri_net` (compared with `net_signature` in
//! tests/pm_parity/test_discovery.py).

use crate::inductive::{Op, Tree};
use crate::net::Net;
use pyo3::prelude::*;
use pyo3::types::{PyList, PyString, PyTuple};

/// Parse the nested tree form (`str` activity, `None` tau,
/// `(symbol, [children])` operator) into a `Tree`, collecting labels.
pub(crate) fn tree_from_py(obj: &Bound<'_, PyAny>, labels: &mut Vec<String>) -> PyResult<Tree> {
    if obj.is_none() {
        return Ok(Tree::Leaf(None));
    }
    if let Ok(s) = obj.downcast::<PyString>() {
        let s = s.to_string();
        let id = match labels.iter().position(|l| *l == s) {
            Some(i) => i,
            None => {
                labels.push(s);
                labels.len() - 1
            }
        };
        return Ok(Tree::Leaf(Some(id as u32)));
    }
    let tup = obj.downcast::<PyTuple>()?;
    let sym: String = tup.get_item(0)?.extract()?;
    let op = match sym.as_str() {
        "->" => Op::Seq,
        "X" => Op::Xor,
        "+" => Op::Par,
        "*" => Op::Loop,
        other => {
            return Err(pyo3::exceptions::PyValueError::new_err(format!(
                "unsupported process tree operator {other:?}"
            )))
        }
    };
    let kids = tup.get_item(1)?;
    let kids = kids.downcast::<PyList>()?;
    let mut children = Vec::with_capacity(kids.len());
    for k in kids.iter() {
        children.push(tree_from_py(&k, labels)?);
    }
    Ok(Tree::Node(op, children))
}

#[derive(Default)]
pub(crate) struct Builder {
    places: Vec<String>,
    place_alive: Vec<bool>,
    prod: Vec<Vec<usize>>, // place -> transitions producing into it
    cons: Vec<Vec<usize>>, // place -> transitions consuming from it
    t_name: Vec<String>,
    t_label: Vec<Option<String>>,
    t_in: Vec<Vec<usize>>,
    t_out: Vec<Vec<usize>>,
    t_alive: Vec<bool>,
    counter: usize,
}

impl Builder {
    fn next(&mut self) -> usize {
        self.counter += 1;
        self.counter
    }
    pub(crate) fn place(&mut self, name: Option<&str>) -> usize {
        let n = self.next();
        self.places.push(match name {
            Some(s) => s.to_string(),
            None => format!("p_{n}"),
        });
        self.place_alive.push(true);
        self.prod.push(Vec::new());
        self.cons.push(Vec::new());
        self.places.len() - 1
    }
    pub(crate) fn trans_named(&mut self, name: String, label: Option<String>) -> usize {
        self.t_name.push(name);
        self.t_label.push(label);
        self.t_in.push(Vec::new());
        self.t_out.push(Vec::new());
        self.t_alive.push(true);
        self.t_name.len() - 1
    }
    fn trans(&mut self, prefix: &str, label: Option<String>) -> usize {
        let n = self.next();
        self.t_name.push(format!("{prefix}_{n}"));
        self.t_label.push(label);
        self.t_in.push(Vec::new());
        self.t_out.push(Vec::new());
        self.t_alive.push(true);
        self.t_name.len() - 1
    }
    pub(crate) fn pt(&mut self, p: usize, t: usize) {
        if !self.t_in[t].contains(&p) {
            self.t_in[t].push(p);
            self.cons[p].push(t);
        }
    }
    pub(crate) fn tp(&mut self, t: usize, p: usize) {
        if !self.t_out[t].contains(&p) {
            self.t_out[t].push(p);
            self.prod[p].push(t);
        }
    }

    fn add(&mut self, node: &Tree, labels: &[String], p_in: usize, p_out: usize) {
        match node {
            Tree::Leaf(Some(a)) => {
                let t = self.trans("t", Some(labels[*a as usize].clone()));
                self.pt(p_in, t);
                self.tp(t, p_out);
            }
            Tree::Leaf(None) => {
                let t = self.trans("skip", None);
                self.pt(p_in, t);
                self.tp(t, p_out);
            }
            Tree::Node(Op::Seq, ch) => {
                let mut cur = p_in;
                for (i, c) in ch.iter().enumerate() {
                    let nxt = if i + 1 == ch.len() { p_out } else { self.place(None) };
                    self.add(c, labels, cur, nxt);
                    cur = nxt;
                }
                if ch.is_empty() {
                    let t = self.trans("skip", None);
                    self.pt(p_in, t);
                    self.tp(t, p_out);
                }
            }
            Tree::Node(Op::Xor, ch) => {
                for c in ch {
                    self.add(c, labels, p_in, p_out);
                }
            }
            Tree::Node(Op::Par, ch) => {
                let split = self.trans("tauSplit", None);
                self.pt(p_in, split);
                let mut ends = Vec::with_capacity(ch.len());
                for c in ch {
                    let a = self.place(None);
                    let b = self.place(None);
                    self.tp(split, a);
                    self.add(c, labels, a, b);
                    ends.push(b);
                }
                let join = self.trans("tauJoin", None);
                for b in ends {
                    self.pt(b, join);
                }
                self.tp(join, p_out);
            }
            Tree::Node(Op::Loop, ch) => {
                // do part between `s` and `m`; every redo part goes from `m`
                // to `r`, and a silent step returns from `r` to `s`.
                let s = self.place(None);
                let m = self.place(None);
                let entry = self.trans("init_loop", None);
                self.pt(p_in, entry);
                self.tp(entry, s);
                match ch.first() {
                    Some(d) => self.add(d, labels, s, m),
                    None => {
                        let t = self.trans("skip", None);
                        self.pt(s, t);
                        self.tp(t, m);
                    }
                }
                if ch.len() > 1 {
                    let r = self.place(None);
                    for c in &ch[1..] {
                        self.add(c, labels, m, r);
                    }
                    let back = self.trans("loop", None);
                    self.pt(r, back);
                    self.tp(back, s);
                }
                let exit = self.trans("skip", None);
                self.pt(m, exit);
                self.tp(exit, p_out);
            }
        }
    }

    fn kill_t(&mut self, t: usize) {
        for p in std::mem::take(&mut self.t_in[t]) {
            self.cons[p].retain(|&x| x != t);
        }
        for p in std::mem::take(&mut self.t_out[t]) {
            self.prod[p].retain(|&x| x != t);
        }
        self.t_alive[t] = false;
    }
    fn kill_p(&mut self, p: usize) {
        for t in std::mem::take(&mut self.prod[p]) {
            self.t_out[t].retain(|&x| x != p);
        }
        for t in std::mem::take(&mut self.cons[p]) {
            self.t_in[t].retain(|&x| x != p);
        }
        self.place_alive[p] = false;
    }

    /// Fold pass-through silent steps until none is left. pm4py applies
    /// the same two rules after its tree and BPMN conversions.
    pub(crate) fn reduce(&mut self) {
        loop {
            let e = self.reduce_entry();
            let x = self.reduce_exit();
            if !e && !x {
                break;
            }
        }
    }

    /// A silent step whose only input place is filled by exactly one other
    /// step and read only by this one: the producer outputs directly.
    fn reduce_entry(&mut self) -> bool {
        let mut changed = false;
        for t in 0..self.t_name.len() {
            if !self.t_alive[t] || self.t_label[t].is_some() || self.t_in[t].len() != 1 {
                continue;
            }
            let p = self.t_in[t][0];
            if self.prod[p].len() != 1 || self.cons[p].len() != 1 {
                continue;
            }
            let s = self.prod[p][0];
            if s == t {
                continue;
            }
            let outs = self.t_out[t].clone();
            self.kill_t(t);
            self.kill_p(p);
            for q in outs {
                self.tp(s, q);
            }
            changed = true;
        }
        changed
    }

    /// Mirror of `reduce_entry`: a silent step whose only output place is
    /// read by exactly one other step: that step takes the inputs directly.
    fn reduce_exit(&mut self) -> bool {
        let mut changed = false;
        for t in 0..self.t_name.len() {
            if !self.t_alive[t] || self.t_label[t].is_some() || self.t_out[t].len() != 1 {
                continue;
            }
            let p = self.t_out[t][0];
            if self.prod[p].len() != 1 || self.cons[p].len() != 1 {
                continue;
            }
            let c = self.cons[p][0];
            if c == t {
                continue;
            }
            let ins = self.t_in[t].clone();
            self.kill_t(t);
            self.kill_p(p);
            for q in ins {
                self.pt(q, c);
            }
            changed = true;
        }
        changed
    }

    pub(crate) fn finish(self, source: usize, sink: usize) -> Net {
        let mut idx = vec![usize::MAX; self.places.len()];
        let mut net = Net::default();
        for (p, name) in self.places.iter().enumerate() {
            if self.place_alive[p] {
                idx[p] = net.add_place(name.clone());
            }
        }
        for t in 0..self.t_name.len() {
            if !self.t_alive[t] {
                continue;
            }
            let ti = net.add_transition(self.t_name[t].clone(), self.t_label[t].clone());
            for &p in &self.t_in[t] {
                net.arc_pt(idx[p], ti);
            }
            for &p in &self.t_out[t] {
                net.arc_tp(ti, idx[p]);
            }
        }
        net.initial_marking = vec![(idx[source], 1)];
        net.final_marking = vec![(idx[sink], 1)];
        net
    }
}

fn starts_with_loop(t: &Tree) -> bool {
    match t {
        Tree::Leaf(_) => false,
        Tree::Node(Op::Loop, _) => true,
        Tree::Node(_, ch) => ch.first().is_some_and(starts_with_loop),
    }
}

fn ends_with_loop(t: &Tree) -> bool {
    match t {
        Tree::Leaf(_) => false,
        Tree::Node(Op::Loop, _) => true,
        Tree::Node(_, ch) => ch.last().is_some_and(ends_with_loop),
    }
}

/// Whether the net gets a silent step between `source` and the tree, and
/// between the tree and `sink`. Always for a choice, parallel block or loop
/// at the root; for a sequence it depends on where loops sit near its ends.
/// The rule for the start is pm4py's, found by comparing outputs: it looks
/// at the first child, and when that is an operator, at the first child of
/// that and the last child of that.
fn boundary_taus(tree: &Tree) -> (bool, bool) {
    match tree {
        Tree::Leaf(_) => (false, false),
        Tree::Node(Op::Seq, ch) => {
            let start = match ch.first() {
                None | Some(Tree::Leaf(_)) => false,
                Some(Tree::Node(Op::Loop, _)) => true,
                Some(Tree::Node(_, gc)) => {
                    gc.first().is_some_and(starts_with_loop) || gc.last().is_some_and(ends_with_loop)
                }
            };
            (start, ends_with_loop(tree))
        }
        Tree::Node(_, _) => (true, true),
    }
}

pub(crate) fn tree_to_net(tree: &Tree, labels: &[String]) -> Net {
    let mut b = Builder::default();
    let source = b.place(Some("source"));
    let sink = b.place(Some("sink"));
    let (tau_in, tau_out) = boundary_taus(tree);
    let p_in = if tau_in {
        let t = b.trans("tau", None);
        let p = b.place(None);
        b.pt(source, t);
        b.tp(t, p);
        p
    } else {
        source
    };
    let p_out = if tau_out {
        let t = b.trans("tau", None);
        let p = b.place(None);
        b.pt(p, t);
        b.tp(t, sink);
        p
    } else {
        sink
    };
    b.add(tree, labels, p_in, p_out);
    b.reduce();
    b.finish(source, sink)
}

/// Convert a process tree (nested form) to a Petri net dict.
#[pyfunction]
pub fn process_tree_to_petri_net<'py>(py: Python<'py>, tree: &Bound<'py, PyAny>) -> PyResult<Bound<'py, pyo3::types::PyDict>> {
    let mut labels = Vec::new();
    let t = tree_from_py(tree, &mut labels)?;
    tree_to_net(&t, &labels).to_py(py)
}
