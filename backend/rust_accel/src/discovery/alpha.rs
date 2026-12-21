//! Alpha miner (van der Aalst, Weijters and Maruster, "Workflow mining:
//! discovering process models from event logs", IEEE TKDE 2004).
//!
//! From the directly-follows relation: a -> b (causal) when a>b and not b>a,
//! a # b when neither. A place connects every maximal pair (A, B) with all
//! of A causal to all of B and A, B each pairwise #. A start place feeds the
//! start activities and an end place collects the end activities.

use super::log::{traces, Log};
use crate::net::Net;
use numpy::PyReadonlyArray1;
use pyo3::prelude::*;
use pyo3::types::PyDict;
use rustc_hash::FxHashSet;

pub(crate) fn alpha(log: &Log) -> Net {
    let n = log.labels.len();
    let mut follows = vec![vec![false; n]; n];
    let mut start = vec![false; n];
    let mut end = vec![false; n];
    let mut present = vec![false; n];
    for t in &log.traces {
        if t.is_empty() {
            continue;
        }
        start[t[0] as usize] = true;
        end[*t.last().unwrap() as usize] = true;
        for &a in t {
            present[a as usize] = true;
        }
        for w in t.windows(2) {
            follows[w[0] as usize][w[1] as usize] = true;
        }
    }
    let causal = |a: usize, b: usize| follows[a][b] && !follows[b][a];
    let unrelated = |a: usize, b: usize| !follows[a][b] && !follows[b][a];
    let acts: Vec<usize> = (0..n).filter(|&a| present[a]).collect();

    // Grow pairs from single causal pairs; a pair no activity can be added
    // to on either side is maximal.
    let mut seen: FxHashSet<(Vec<usize>, Vec<usize>)> = FxHashSet::default();
    let mut stack: Vec<(Vec<usize>, Vec<usize>)> = Vec::new();
    for &a in &acts {
        for &b in &acts {
            if causal(a, b) && unrelated(a, a) && unrelated(b, b) {
                let p = (vec![a], vec![b]);
                if seen.insert(p.clone()) {
                    stack.push(p);
                }
            }
        }
    }
    let mut maximal: Vec<(Vec<usize>, Vec<usize>)> = Vec::new();
    while let Some((a_set, b_set)) = stack.pop() {
        let mut grew = false;
        for &x in &acts {
            if !a_set.contains(&x)
                && unrelated(x, x)
                && a_set.iter().all(|&a| unrelated(a, x))
                && b_set.iter().all(|&b| causal(x, b))
            {
                grew = true;
                let mut na = a_set.clone();
                na.push(x);
                na.sort_unstable();
                let p = (na, b_set.clone());
                if seen.insert(p.clone()) {
                    stack.push(p);
                }
            }
            if !b_set.contains(&x)
                && unrelated(x, x)
                && b_set.iter().all(|&b| unrelated(b, x))
                && a_set.iter().all(|&a| causal(a, x))
            {
                grew = true;
                let mut nb = b_set.clone();
                nb.push(x);
                nb.sort_unstable();
                let p = (a_set.clone(), nb);
                if seen.insert(p.clone()) {
                    stack.push(p);
                }
            }
        }
        if !grew {
            maximal.push((a_set, b_set));
        }
    }
    maximal.sort();

    let mut net = Net::default();
    let mut tidx = vec![usize::MAX; n];
    for &a in &acts {
        tidx[a] = net.add_transition(log.labels[a].clone(), Some(log.labels[a].clone()));
    }
    let set_name = |s: &[usize]| {
        let mut names: Vec<String> = s.iter().map(|&a| format!("{:?}", log.labels[a])).collect();
        names.sort();
        format!("{{{}}}", names.join(", "))
    };
    let p_start = net.add_place("start");
    for &a in &acts {
        if start[a] {
            net.arc_pt(p_start, tidx[a]);
        }
    }
    for (a_set, b_set) in &maximal {
        let p = net.add_place(format!("({}, {})", set_name(a_set), set_name(b_set)));
        for &a in a_set {
            net.arc_tp(tidx[a], p);
        }
        for &b in b_set {
            net.arc_pt(p, tidx[b]);
        }
    }
    let p_end = net.add_place("end");
    for &a in &acts {
        if end[a] {
            net.arc_tp(tidx[a], p_end);
        }
    }
    net.initial_marking = vec![(p_start, 1)];
    net.final_marking = vec![(p_end, 1)];
    net
}

#[pyfunction]
pub fn discover_petri_net_alpha<'py>(
    py: Python<'py>,
    case_codes: PyReadonlyArray1<'py, i32>,
    act_codes: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
    ts_ns: PyReadonlyArray1<'py, i64>,
) -> PyResult<Bound<'py, PyDict>> {
    let log = traces(case_codes.as_slice()?, act_codes.as_slice()?, ts_ns.as_slice()?, act_labels);
    let net = py.allow_threads(|| alpha(&log));
    net.to_py(py)
}
