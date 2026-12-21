//! Shared pieces of the conformance area: a compiled net with dense
//! markings, and an event log split into distinct variants.

use numpy::PyReadonlyArray1;
use pyo3::prelude::*;
use pyo3::types::PyDict;
use rustc_hash::FxHashMap;

use crate::net::Net;

pub type Marking = Vec<u32>;

/// A Petri net prepared for replay. Transition and place indices are the
/// ones `net_to_rust` produced, which sorts both by name, so every
/// tie-break below that walks indices in order is a tie-break by name.
pub struct CNet {
    pub n_places: usize,
    pub pre: Vec<Vec<(usize, u32)>>,
    pub post: Vec<Vec<(usize, u32)>>,
    /// Index into `labels`, `None` for a silent transition.
    pub label: Vec<Option<usize>>,
    pub labels: Vec<String>,
    pub im: Marking,
    pub fm: Marking,
}

impl CNet {
    pub fn from_net(net: &Net) -> CNet {
        let n_places = net.places.len();
        let mut labels: Vec<String> = Vec::new();
        let mut lidx: FxHashMap<String, usize> = FxHashMap::default();
        let mut label = Vec::with_capacity(net.transitions.len());
        let mut pre = Vec::with_capacity(net.transitions.len());
        let mut post = Vec::with_capacity(net.transitions.len());
        for t in &net.transitions {
            label.push(t.label.as_ref().map(|l| {
                *lidx.entry(l.clone()).or_insert_with(|| {
                    labels.push(l.clone());
                    labels.len() - 1
                })
            }));
            pre.push(merge(&t.inputs));
            post.push(merge(&t.outputs));
        }
        let mut im = vec![0u32; n_places];
        for &(p, n) in &net.initial_marking {
            im[p] += n;
        }
        let mut fm = vec![0u32; n_places];
        for &(p, n) in &net.final_marking {
            fm[p] += n;
        }
        CNet { n_places, pre, post, label, labels, im, fm }
    }

    pub fn from_py(d: &Bound<'_, PyDict>) -> PyResult<CNet> {
        Ok(CNet::from_net(&Net::from_py(d)?))
    }

    pub fn n_trans(&self) -> usize {
        self.pre.len()
    }

    #[inline]
    pub fn enabled(&self, t: usize, m: &[u32]) -> bool {
        self.pre[t].iter().all(|&(p, w)| m[p] >= w)
    }

    /// Fire without checking; tokens that are not there go negative-safe
    /// (saturating), callers add missing tokens first.
    #[inline]
    pub fn fire(&self, t: usize, m: &mut [u32]) {
        for &(p, w) in &self.pre[t] {
            m[p] = m[p].saturating_sub(w);
        }
        for &(p, w) in &self.post[t] {
            m[p] += w;
        }
    }

    pub fn label_index(&self) -> FxHashMap<&str, usize> {
        self.labels.iter().enumerate().map(|(i, l)| (l.as_str(), i)).collect()
    }
}

/// Sum weights of repeated (place, weight) pairs and sort by place.
fn merge(arcs: &[(usize, u32)]) -> Vec<(usize, u32)> {
    let mut v: Vec<(usize, u32)> = Vec::with_capacity(arcs.len());
    let mut sorted = arcs.to_vec();
    sorted.sort();
    for (p, w) in sorted {
        match v.last_mut() {
            Some(last) if last.0 == p => last.1 += w,
            _ => v.push((p, w)),
        }
    }
    v
}

/// An event log as distinct variants. Activities are codes into
/// `act_labels`; `variant_of_case[i]` is the variant of the i-th case and
/// `counts[v]` the number of cases with variant v.
pub struct Variants {
    pub variants: Vec<Vec<u32>>,
    pub counts: Vec<u64>,
    pub variant_of_case: Vec<u32>,
}

/// Group the cases given as `offsets` (n_cases + 1 entries into `acts`)
/// into variants, in order of first appearance.
pub fn variants_from(offsets: &[i64], acts: &[i32]) -> Variants {
    let n_cases = offsets.len().saturating_sub(1);
    let mut index: FxHashMap<&[i32], u32> = FxHashMap::default();
    let mut variants: Vec<Vec<u32>> = Vec::new();
    let mut counts: Vec<u64> = Vec::new();
    let mut variant_of_case = Vec::with_capacity(n_cases);
    for c in 0..n_cases {
        let s = &acts[offsets[c] as usize..offsets[c + 1] as usize];
        let v = *index.entry(s).or_insert_with(|| {
            variants.push(s.iter().map(|&a| a as u32).collect());
            counts.push(0);
            (variants.len() - 1) as u32
        });
        counts[v as usize] += 1;
        variant_of_case.push(v);
    }
    Variants { variants, counts, variant_of_case }
}

pub fn read_log(
    offsets: &PyReadonlyArray1<'_, i64>,
    acts: &PyReadonlyArray1<'_, i32>,
) -> PyResult<Variants> {
    Ok(variants_from(offsets.as_slice()?, acts.as_slice()?))
}

/// For each log activity code, the model label index with that name.
pub fn map_activities(cn: &CNet, act_labels: &[String]) -> Vec<Option<usize>> {
    let idx = cn.label_index();
    act_labels.iter().map(|a| idx.get(a.as_str()).copied()).collect()
}
