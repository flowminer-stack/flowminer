//! Correlation miner: a directly-follows graph from activity names and
//! timestamps alone, without case ids.
//!
//! Pourmirza, Dijkman and Grefen, "Correlation miner: mining business
//! process models and event correlations without case identifiers"
//! (IJCIS 26(2), 2017). For each ordered pair of activities (A, B):
//!
//! - PS(A, B) is the share of event pairs (a, b), a of A and b of B, where
//!   a happened strictly before b.
//! - D(A, B) is the mean time from an A event to the B event it is matched
//!   with. Events are matched greedily, once front to back (each a takes the
//!   first unused b after it) and once back to front (each a, from the
//!   last, takes the last unused b after it); D is the smaller mean.
//! - The cost of A -> B is D / (PS * min(|A|, |B|)), and 1e11 when PS is 0
//!   or A = B.
//!
//! The DFG is the cheapest transportation plan in which every event of A
//! has one successor and every event of B one predecessor:
//! minimise sum c(A, B) x(A, B) subject to sum_B x(A, B) = |A| and
//! sum_A x(A, B) = |B|, x >= 0. The constraint matrix is totally
//! unimodular, so the min-cost-flow solution here is integral and exact.

use numpy::PyReadonlyArray1;
use pyo3::prelude::*;
use pyo3::types::PyDict;

const BIG: f64 = 1e11;

/// Pairs (a, b) with a < b, for sorted a and b.
fn precede_count(a: &[i64], b: &[i64]) -> u64 {
    let mut j = 0usize;
    let mut total = 0u64;
    for &x in a {
        while j < b.len() && b[j] <= x {
            j += 1;
        }
        total += (b.len() - j) as u64;
    }
    total
}

/// Mean of b - a over greedy matches, in nanoseconds; None if nothing matches.
fn match_fifo(a: &[i64], b: &[i64]) -> Option<f64> {
    let (mut i, mut j) = (0usize, 0usize);
    let (mut sum, mut n) = (0i128, 0u64);
    while i < a.len() && j < b.len() {
        if b[j] > a[i] {
            sum += (b[j] - a[i]) as i128;
            n += 1;
            i += 1;
        }
        j += 1;
    }
    (n > 0).then(|| sum as f64 / n as f64)
}

fn match_lifo(a: &[i64], b: &[i64]) -> Option<f64> {
    let (mut i, mut j) = (a.len(), b.len());
    let (mut sum, mut n) = (0i128, 0u64);
    while i > 0 && j > 0 {
        if b[j - 1] > a[i - 1] {
            sum += (b[j - 1] - a[i - 1]) as i128;
            n += 1;
            j -= 1;
        }
        i -= 1;
    }
    (n > 0).then(|| sum as f64 / n as f64)
}

/// Min-cost transportation: supply s, demand d (equal totals), dense cost
/// c (k x k, row-major). Successive shortest paths with Dijkstra on reduced
/// costs; every middle arc is uncapacitated.
fn transport(s: &[u64], d: &[u64], c: &[f64]) -> Vec<u64> {
    let k = s.len();
    let mut flow = vec![0u64; k * k];
    let mut rs: Vec<u64> = s.to_vec();
    let mut rd: Vec<u64> = d.to_vec();
    // Potentials: rows 0..k, cols k..2k.
    let mut pot = vec![0.0f64; 2 * k];
    let eps = 1e-9;
    loop {
        if rs.iter().all(|&x| x == 0) {
            break;
        }
        // Dijkstra from a virtual source linked to every row with supply.
        let n = 2 * k;
        let mut dist = vec![f64::INFINITY; n];
        let mut prev = vec![usize::MAX; n];
        let mut done = vec![false; n];
        for i in 0..k {
            if rs[i] > 0 {
                dist[i] = 0.0;
            }
        }
        loop {
            let mut u = usize::MAX;
            let mut best = f64::INFINITY;
            for v in 0..n {
                if !done[v] && dist[v] < best {
                    best = dist[v];
                    u = v;
                }
            }
            if u == usize::MAX {
                break;
            }
            done[u] = true;
            if u < k {
                for j in 0..k {
                    let v = k + j;
                    if done[v] {
                        continue;
                    }
                    let rc = (c[u * k + j] + pot[u] - pot[v]).max(0.0);
                    let nd = dist[u] + rc;
                    if nd < dist[v] - eps * (1.0 + nd.abs()) {
                        dist[v] = nd;
                        prev[v] = u;
                    }
                }
            } else {
                let j = u - k;
                for i in 0..k {
                    if done[i] || flow[i * k + j] == 0 {
                        continue;
                    }
                    let rc = (-c[i * k + j] + pot[u] - pot[i]).max(0.0);
                    let nd = dist[u] + rc;
                    if nd < dist[i] - eps * (1.0 + nd.abs()) {
                        dist[i] = nd;
                        prev[i] = u;
                    }
                }
            }
        }
        // The cheapest column with demand left.
        let mut t = usize::MAX;
        let mut best = f64::INFINITY;
        for j in 0..k {
            if rd[j] > 0 && dist[k + j] < best {
                best = dist[k + j];
                t = k + j;
            }
        }
        if t == usize::MAX {
            break; // unreachable with equal totals
        }
        for v in 0..n {
            if dist[v].is_finite() {
                pot[v] += dist[v];
            }
        }
        // Walk back to find the start row and the bottleneck.
        let mut amount = rd[t - k];
        let mut v = t;
        loop {
            let u = prev[v];
            if u == usize::MAX {
                break;
            }
            if u >= k {
                // column u -> row v along a reverse arc
                amount = amount.min(flow[v * k + (u - k)]);
            }
            v = u;
        }
        amount = amount.min(rs[v]);
        let start = v;
        let mut v = t;
        loop {
            let u = prev[v];
            if u == usize::MAX {
                break;
            }
            if u < k {
                flow[u * k + (v - k)] += amount;
            } else {
                flow[v * k + (u - k)] -= amount;
            }
            v = u;
        }
        rs[start] -= amount;
        rd[t - k] -= amount;
    }
    flow
}

pub struct CorrResult {
    pub dfg: Vec<(usize, usize, u64)>,
    pub perf: Vec<(usize, usize, f64)>,
}

pub fn correlation_miner(n_act: usize, acts: &[i32], ts: &[i64]) -> CorrResult {
    let mut groups: Vec<Vec<i64>> = vec![Vec::new(); n_act];
    for (&a, &t) in acts.iter().zip(ts) {
        if a >= 0 {
            groups[a as usize].push(t);
        }
    }
    for g in groups.iter_mut() {
        g.sort_unstable();
    }
    // Only activities that occur take part.
    let present: Vec<usize> = (0..n_act).filter(|&a| !groups[a].is_empty()).collect();
    let k = present.len();
    let counts: Vec<u64> = present.iter().map(|&a| groups[a].len() as u64).collect();
    let mut cost = vec![BIG; k * k];
    let mut dur = vec![0.0f64; k * k];
    for (i, &a) in present.iter().enumerate() {
        for (j, &b) in present.iter().enumerate() {
            if i == j {
                continue;
            }
            let (ga, gb) = (&groups[a], &groups[b]);
            let ps = precede_count(ga, gb) as f64 / (ga.len() as f64 * gb.len() as f64);
            let d = match (match_fifo(ga, gb), match_lifo(ga, gb)) {
                (Some(f), Some(l)) => f.min(l),
                (Some(f), None) => f,
                (None, Some(l)) => l,
                (None, None) => 0.0,
            } / 1e9;
            dur[i * k + j] = d;
            if ps > 0.0 {
                cost[i * k + j] = d / (ps * counts[i].min(counts[j]) as f64);
            }
        }
    }
    let flow = transport(&counts, &counts, &cost);
    let mut dfg = Vec::new();
    let mut perf = Vec::new();
    for i in 0..k {
        for j in 0..k {
            let f = flow[i * k + j];
            if f > 0 {
                dfg.push((present[i], present[j], f));
                perf.push((present[i], present[j], dur[i * k + j]));
            }
        }
    }
    CorrResult { dfg, perf }
}

/// Correlation miner. `act_codes` index `act_labels`; `ts_ns` are event
/// times. Returns `{"dfg": {(a, b): n}, "performance": {(a, b): seconds}}`.
#[pyfunction]
pub fn discover_correlation_dfg<'py>(
    py: Python<'py>,
    act_codes: PyReadonlyArray1<'py, i32>,
    act_labels: Vec<String>,
    ts_ns: PyReadonlyArray1<'py, i64>,
) -> PyResult<Bound<'py, PyDict>> {
    let acts = act_codes.as_slice()?;
    let ts = ts_ns.as_slice()?;
    if acts.len() != ts.len() {
        return Err(pyo3::exceptions::PyValueError::new_err("act_codes and ts_ns differ in length"));
    }
    let n = act_labels.len();
    let res = py.allow_threads(|| correlation_miner(n, acts, ts));
    let dfg = PyDict::new(py);
    for (a, b, f) in res.dfg {
        dfg.set_item((&act_labels[a], &act_labels[b]), f)?;
    }
    let perf = PyDict::new(py);
    for (a, b, d) in res.perf {
        perf.set_item((&act_labels[a], &act_labels[b]), d)?;
    }
    let out = PyDict::new(py);
    out.set_item("dfg", dfg)?;
    out.set_item("performance", perf)?;
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn greedy_matching() {
        assert_eq!(match_fifo(&[1, 5, 10], &[2, 3, 11]), Some(3.5));
        assert_eq!(match_lifo(&[1, 5, 10], &[2, 3, 11]), Some(1.5));
        assert_eq!(match_fifo(&[10], &[1, 2, 3]), None);
    }

    #[test]
    fn transport_is_optimal_on_a_tiny_case() {
        // Two rows, two cols; the diagonal is cheap.
        let c = vec![1.0, 10.0, 10.0, 1.0];
        assert_eq!(transport(&[3, 2], &[3, 2], &c), vec![3, 0, 0, 2]);
    }
}
