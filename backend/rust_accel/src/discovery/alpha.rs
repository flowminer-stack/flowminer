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

fn bits(set: &[u64]) -> impl Iterator<Item = usize> + '_ {
    set.iter().enumerate().flat_map(|(i, &w)| {
        let mut w = w;
        std::iter::from_fn(move || {
            (w != 0).then(|| {
                let b = w.trailing_zeros() as usize;
                w &= w - 1;
                i * 64 + b
            })
        })
    })
}

fn and(a: &[u64], b: &[u64]) -> Vec<u64> {
    a.iter().zip(b).map(|(x, y)| x & y).collect()
}

/// Every maximal clique once (Bron and Kerbosch 1973, with the pivot rule of
/// Tomita, Tanaka and Takahashi 2006). `open` can still join `clique`; `done`
/// could too, but its cliques are already reported. A branch that can no
/// longer hold a node of each side is dropped.
fn cliques(
    adj: &[Vec<u64>],
    sides: &[Vec<u64>; 2],
    clique: &mut Vec<usize>,
    mut open: Vec<u64>,
    mut done: Vec<u64>,
    found: &mut impl FnMut(&[usize]),
) {
    let reachable = |side: &[u64]| {
        clique.iter().any(|&u| side[u / 64] >> (u % 64) & 1 == 1) || side.iter().zip(&open).any(|(x, y)| x & y != 0)
    };
    if !sides.iter().all(|s| reachable(s)) {
        return;
    }
    let pivot = bits(&open)
        .chain(bits(&done))
        .max_by_key(|&u| adj[u].iter().zip(&open).map(|(x, y)| (x & y).count_ones()).sum::<u32>());
    let Some(pivot) = pivot else {
        found(clique);
        return;
    };
    let branch: Vec<usize> = bits(&open).filter(|&v| adj[pivot][v / 64] >> (v % 64) & 1 == 0).collect();
    for v in branch {
        clique.push(v);
        cliques(adj, sides, clique, and(&open, &adj[v]), and(&done, &adj[v]), found);
        clique.pop();
        open[v / 64] &= !(1 << (v % 64));
        done[v / 64] |= 1 << (v % 64);
    }
}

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

    // Two nodes per activity: x on the left (in A) and x on the right (in B).
    // Joining the nodes that may share a pair turns the maximal pairs into the
    // maximal cliques with both sides filled. Growing pairs one activity at a
    // time visits every subset of them instead, 2^24 for one place between two
    // choices of 12.
    let nodes: Vec<(usize, bool)> = acts
        .iter()
        .filter(|&&a| unrelated(a, a))
        .flat_map(|&a| [(a, false), (a, true)])
        .collect();
    let m = nodes.len();
    let words = m.div_ceil(64);
    let mut adj = vec![vec![0u64; words]; m];
    for u in 0..m {
        for v in 0..m {
            let ((a, a_right), (b, b_right)) = (nodes[u], nodes[v]);
            let joined = match (a_right, b_right) {
                (false, true) => causal(a, b),
                (true, false) => causal(b, a),
                _ => a != b && unrelated(a, b),
            };
            if joined {
                adj[u][v / 64] |= 1 << (v % 64);
            }
        }
    }
    let mut sides = [vec![0u64; words], vec![0u64; words]];
    for u in 0..m {
        sides[nodes[u].1 as usize][u / 64] |= 1 << (u % 64);
    }
    let all: Vec<u64> = sides[0].iter().zip(&sides[1]).map(|(x, y)| x | y).collect();
    let mut maximal: Vec<(Vec<usize>, Vec<usize>)> = Vec::new();
    cliques(&adj, &sides, &mut Vec::new(), all, vec![0u64; words], &mut |c| {
        let side = |right: bool| {
            let mut v: Vec<usize> = c.iter().map(|&u| nodes[u]).filter(|n| n.1 == right).map(|n| n.0).collect();
            v.sort_unstable();
            v
        };
        maximal.push((side(false), side(true)));
    });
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
