//! Organisational mining: roles.
//!
//! Roles follow Burattin, Sperduti and Veluscek, "Business models
//! enhancement through discovery of roles" (CIDM 2013): each activity
//! starts as its own role, described by how often each resource performs
//! it. Two roles are similar when their resource distributions overlap:
//! the weighted Jaccard index sum(min(p, q)) / sum(max(p, q)) of the
//! normalised count vectors. The most similar pair is merged (counts
//! added) while that index is at least the threshold.

use numpy::PyReadonlyArray1;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};

fn similarity(a: &[f64], b: &[f64]) -> f64 {
    let sa: f64 = a.iter().sum();
    let sb: f64 = b.iter().sum();
    if sa <= 0.0 || sb <= 0.0 {
        return 0.0;
    }
    let (mut mn, mut mx) = (0.0, 0.0);
    for (x, y) in a.iter().zip(b) {
        let p = x / sa;
        let q = y / sb;
        mn += p.min(q);
        mx += p.max(q);
    }
    if mx > 0.0 { mn / mx } else { 0.0 }
}

pub fn roles(n_act: usize, n_res: usize, act: &[i32], res: &[i32], threshold: f64) -> Vec<(Vec<usize>, Vec<f64>)> {
    let mut counts = vec![vec![0.0f64; n_res]; n_act];
    let mut seen = vec![false; n_act];
    for (&a, &r) in act.iter().zip(res) {
        if a < 0 || r < 0 {
            continue;
        }
        counts[a as usize][r as usize] += 1.0;
        seen[a as usize] = true;
    }
    let mut roles: Vec<(Vec<usize>, Vec<f64>)> =
        (0..n_act).filter(|&a| seen[a]).map(|a| (vec![a], counts[a].clone())).collect();
    let k = roles.len();
    let mut sim = vec![vec![0.0f64; k]; k];
    for i in 0..k {
        for j in i + 1..k {
            sim[i][j] = similarity(&roles[i].1, &roles[j].1);
        }
    }
    let mut alive = vec![true; k];
    loop {
        let mut best: Option<(f64, usize, usize)> = None;
        for i in 0..k {
            if !alive[i] {
                continue;
            }
            for j in i + 1..k {
                if alive[j] && sim[i][j] >= threshold && best.map_or(true, |b| sim[i][j] > b.0) {
                    best = Some((sim[i][j], i, j));
                }
            }
        }
        let Some((_, i, j)) = best else { break };
        let (acts_j, cnt_j) = std::mem::take(&mut roles[j]);
        roles[i].0.extend(acts_j);
        for (x, y) in roles[i].1.iter_mut().zip(cnt_j) {
            *x += y;
        }
        alive[j] = false;
        for o in 0..k {
            if alive[o] && o != i {
                let s = similarity(&roles[i].1, &roles[o].1);
                if o < i { sim[o][i] = s } else { sim[i][o] = s }
            }
        }
    }
    roles.into_iter().zip(alive).filter(|(_, a)| *a).map(|(r, _)| r).collect()
}

/// Organisational roles. `act_codes`/`res_codes` are per-event category
/// codes (-1 for missing). Returns a list of
/// `{"activities": [...], "resources": {name: event count}}`.
#[pyfunction]
#[pyo3(signature = (act_codes, act_labels, res_codes, res_labels, threshold=0.65))]
pub fn discover_roles<'py>(
    py: Python<'py>,
    act_codes: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
    res_codes: PyReadonlyArray1<'py, i32>,
    res_labels: Vec<String>,
    threshold: f64,
) -> PyResult<Bound<'py, PyList>> {
    let act = act_codes.as_slice()?;
    let res = res_codes.as_slice()?;
    let result = py.allow_threads(|| roles(act_labels.len(), res_labels.len(), act, res, threshold));
    let out = PyList::empty(py);
    for (acts, counts) in result {
        let d = PyDict::new(py);
        let mut names: Vec<&String> = acts.iter().map(|&a| &act_labels[a]).collect();
        names.sort();
        d.set_item("activities", names)?;
        let r = PyDict::new(py);
        for (i, c) in counts.iter().enumerate() {
            if *c > 0.0 {
                r.set_item(&res_labels[i], *c as u64)?;
            }
        }
        d.set_item("resources", r)?;
        out.append(d)?;
    }
    Ok(out)
}
