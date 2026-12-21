//! Random playout of a Petri net.
//!
//! From the initial marking, repeatedly pick uniformly among the enabled
//! transitions, plus "stop" when the marking is exactly the final one.
//! A run ends on stop, when nothing is enabled, or after
//! `max_trace_length` visible steps. Runs that end elsewhere than the
//! final marking are kept, as pm4py's basic playout keeps them.

use std::time::{SystemTime, UNIX_EPOCH};

use pyo3::prelude::*;
use pyo3::types::PyDict;

use super::common::CNet;

/// SplitMix64: small, fast and good enough for sampling.
struct Rng(u64);

impl Rng {
    fn next(&mut self) -> u64 {
        self.0 = self.0.wrapping_add(0x9E37_79B9_7F4A_7C15);
        let mut z = self.0;
        z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        z ^ (z >> 31)
    }

    fn below(&mut self, n: usize) -> usize {
        ((self.next() as u128 * n as u128) >> 64) as usize
    }
}

/// `n_traces` runs of the net as lists of labels. `seed=None` seeds from
/// the clock. Silent steps are capped at 100 per visible step allowed, so
/// a silent cycle can't run forever.
#[pyfunction]
#[pyo3(signature = (net, n_traces, max_trace_length, seed=None))]
pub fn conf_playout(
    py: Python<'_>,
    net: &Bound<'_, PyDict>,
    n_traces: usize,
    max_trace_length: usize,
    seed: Option<u64>,
) -> PyResult<Vec<Vec<String>>> {
    let cn = CNet::from_py(net)?;
    let seed = seed.unwrap_or_else(|| {
        SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_nanos() as u64).unwrap_or(0)
    });
    let traces = py.allow_threads(|| {
        let mut rng = Rng(seed);
        let max_steps = 100 * (max_trace_length + 1);
        let mut enabled = Vec::new();
        let mut out = Vec::with_capacity(n_traces);
        for _ in 0..n_traces {
            let mut m = cn.im.clone();
            let mut trace: Vec<usize> = Vec::new();
            for _ in 0..max_steps {
                if trace.len() >= max_trace_length {
                    break;
                }
                enabled.clear();
                enabled.extend((0..cn.n_trans()).filter(|&t| cn.enabled(t, &m)));
                let can_stop = m == cn.fm;
                let n = enabled.len() + can_stop as usize;
                if n == 0 {
                    break;
                }
                let k = rng.below(n);
                if k == enabled.len() {
                    break;
                }
                let t = enabled[k];
                cn.fire(t, &mut m);
                if let Some(l) = cn.label[t] {
                    trace.push(l);
                }
            }
            out.push(trace);
        }
        out
    });
    Ok(traces.into_iter().map(|t| t.into_iter().map(|l| cn.labels[l].clone()).collect()).collect())
}
