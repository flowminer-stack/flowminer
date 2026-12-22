//! Case counts behind the Declare and DCR miners
//! (`app/services/mining/formal_methods.py`).
//!
//! For every distinct trace, weighted by the number of cases that have it,
//! and every ordered pair of activities (A, B) that both occur in it:
//! does Response, Precedence, the alternate and the chain form of each
//! hold? The Python miners counted this with a loop over variants and a
//! double loop over activities, 8 s on the 28,000 variants of BPIC 2018.
//! The counts are whole numbers, so they are the same here.
//!
//! - Response(A, B): the last A has a B after it.
//! - Precedence(A, B): the first B has an A before it.
//! - AlternateResponse(A, B): every A has a B after it and before the
//!   next A.
//! - AlternatePrecedence(A, B): every B has an A before it and after the
//!   previous B.
//! - ChainResponse(A, B): every A is immediately followed by B.
//! - ChainPrecedence(A, B): every B is immediately preceded by A.
//! - The succession forms hold when both of their halves do.

use numpy::{PyArray1, PyReadonlyArray1};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::PyDict;
use rayon::prelude::*;

const PAIR_TABLES: usize = 10;
const NAMES: [&str; PAIR_TABLES] = [
    "both",
    "Response",
    "Precedence",
    "Succession",
    "AlternateResponse",
    "AlternatePrecedence",
    "AlternateSuccession",
    "ChainResponse",
    "ChainPrecedence",
    "ChainSuccession",
];

struct Counts {
    n: usize,
    cases: Vec<i64>,
    exactly_one: Vec<i64>,
    init: Vec<i64>,
    end: Vec<i64>,
    /// `PAIR_TABLES` tables of n x n, row A, column B.
    pairs: Vec<i64>,
}

impl Counts {
    fn new(n: usize) -> Self {
        Counts { n, cases: vec![0; n], exactly_one: vec![0; n], init: vec![0; n], end: vec![0; n], pairs: vec![0; PAIR_TABLES * n * n] }
    }

    fn add(mut self, other: Counts) -> Counts {
        for (a, b) in [
            (&mut self.cases, &other.cases),
            (&mut self.exactly_one, &other.exactly_one),
            (&mut self.init, &other.init),
            (&mut self.end, &other.end),
            (&mut self.pairs, &other.pairs),
        ] {
            for (x, y) in a.iter_mut().zip(b) {
                *x += y;
            }
        }
        self
    }
}

/// What follows (or precedes) the occurrences of an activity in a trace.
#[derive(Clone, Copy, PartialEq)]
enum Neighbour {
    Unseen,
    /// Always this one; `u32::MAX` is the end (or start) of the trace.
    Only(u32),
    Several,
}

impl Neighbour {
    fn see(&mut self, x: u32) {
        *self = match *self {
            Neighbour::Unseen => Neighbour::Only(x),
            Neighbour::Only(y) if y == x => Neighbour::Only(x),
            _ => Neighbour::Several,
        };
    }
}

/// Every A has a B after it and before the next A.
fn alternate_response(a: &[u32], b: &[u32]) -> bool {
    let mut j = 0;
    for (i, &at) in a.iter().enumerate() {
        while j < b.len() && b[j] <= at {
            j += 1;
        }
        if j >= b.len() || (i + 1 < a.len() && b[j] >= a[i + 1]) {
            return false;
        }
    }
    true
}

/// Every B has an A before it and after the previous B.
fn alternate_precedence(a: &[u32], b: &[u32]) -> bool {
    let mut j = 0;
    let mut prev_b: Option<u32> = None;
    for &at in b {
        while j < a.len() && prev_b.is_some_and(|p| a[j] <= p) {
            j += 1;
        }
        if j >= a.len() || a[j] >= at {
            return false;
        }
        prev_b = Some(at);
    }
    true
}

/// Working space for one trace, reused from trace to trace.
struct Scratch {
    count: Vec<u32>,
    start: Vec<u32>,
    fill: Vec<u32>,
    positions: Vec<u32>,
    next: Vec<Neighbour>,
    prev: Vec<Neighbour>,
    present: Vec<u32>,
}

fn one_trace(seq: &[i32], freq: i64, c: &mut Counts, s: &mut Scratch) {
    let n = c.n;
    s.present.clear();
    for &a in seq {
        let a = a as usize;
        if s.count[a] == 0 {
            s.present.push(a as u32);
            s.next[a] = Neighbour::Unseen;
            s.prev[a] = Neighbour::Unseen;
        }
        s.count[a] += 1;
    }
    // Positions of each activity, one after another.
    let mut at = 0u32;
    for &a in &s.present {
        s.start[a as usize] = at;
        s.fill[a as usize] = at;
        at += s.count[a as usize];
    }
    s.positions.clear();
    s.positions.resize(seq.len(), 0);
    for (i, &a) in seq.iter().enumerate() {
        let a = a as usize;
        s.positions[s.fill[a] as usize] = i as u32;
        s.fill[a] += 1;
        s.next[a].see(seq.get(i + 1).map_or(u32::MAX, |&x| x as u32));
        s.prev[a].see(if i == 0 { u32::MAX } else { seq[i - 1] as u32 });
    }
    for &a in &s.present {
        c.cases[a as usize] += freq;
        if s.count[a as usize] == 1 {
            c.exactly_one[a as usize] += freq;
        }
    }
    c.init[seq[0] as usize] += freq;
    c.end[seq[seq.len() - 1] as usize] += freq;

    let nn = n * n;
    for &a in &s.present {
        let a = a as usize;
        let pa = &s.positions[s.start[a] as usize..(s.start[a] + s.count[a]) as usize];
        for &b in &s.present {
            let b = b as usize;
            if a == b {
                continue;
            }
            let pb = &s.positions[s.start[b] as usize..(s.start[b] + s.count[b]) as usize];
            let response = pa[pa.len() - 1] < pb[pb.len() - 1];
            let precedence = pa[0] < pb[0];
            let alt_response = response && alternate_response(pa, pb);
            let alt_precedence = precedence && alternate_precedence(pa, pb);
            let chain_response = s.next[a] == Neighbour::Only(b as u32);
            let chain_precedence = s.prev[b] == Neighbour::Only(a as u32);
            let cell = a * n + b;
            let holds = [
                true,
                response,
                precedence,
                response && precedence,
                alt_response,
                alt_precedence,
                alt_response && alt_precedence,
                chain_response,
                chain_precedence,
                chain_response && chain_precedence,
            ];
            for (t, ok) in holds.into_iter().enumerate() {
                if ok {
                    c.pairs[t * nn + cell] += freq;
                }
            }
        }
    }
    for &a in &s.present {
        s.count[a as usize] = 0;
    }
}

/// Declare case counts of a log given as distinct traces.
///
/// Trace v is `acts[offsets[v]..offsets[v + 1]]` (activity codes below
/// `n_act`, never empty) and stands for `freqs[v]` cases. Returns
/// `{"cases", "exactly_one", "init", "end"}` (per activity) and one
/// flattened n x n table (row A, column B) per pair template: `"both"`
/// (A and B both occur), `"Response"`, `"Precedence"`, `"Succession"`
/// and their `Alternate` and `Chain` forms.
#[pyfunction]
pub fn declare_counts<'py>(
    py: Python<'py>,
    offsets: PyReadonlyArray1<'py, i64>,
    acts: PyReadonlyArray1<'py, i32>,
    freqs: PyReadonlyArray1<'py, i64>,
    n_act: usize,
) -> PyResult<Bound<'py, PyDict>> {
    let (offsets, acts, freqs) = (offsets.as_slice()?, acts.as_slice()?, freqs.as_slice()?);
    if offsets.len() != freqs.len() + 1 || offsets.first() != Some(&0) || offsets.last() != Some(&(acts.len() as i64)) {
        return Err(PyValueError::new_err("offsets do not match the traces"));
    }
    if offsets.windows(2).any(|w| w[1] <= w[0]) {
        return Err(PyValueError::new_err("a trace is empty"));
    }
    if acts.iter().any(|&a| a < 0 || a as usize >= n_act) {
        return Err(PyValueError::new_err("activity code out of range"));
    }
    let total = py.allow_threads(|| {
        (0..freqs.len())
            .into_par_iter()
            .with_min_len(64)
            .fold(
                || {
                    let scratch = Scratch {
                        count: vec![0; n_act],
                        start: vec![0; n_act],
                        fill: vec![0; n_act],
                        positions: Vec::new(),
                        next: vec![Neighbour::Unseen; n_act],
                        prev: vec![Neighbour::Unseen; n_act],
                        present: Vec::new(),
                    };
                    (Counts::new(n_act), scratch)
                },
                |(mut counts, mut scratch), v| {
                    one_trace(&acts[offsets[v] as usize..offsets[v + 1] as usize], freqs[v], &mut counts, &mut scratch);
                    (counts, scratch)
                },
            )
            .map(|(counts, _)| counts)
            .reduce(|| Counts::new(n_act), Counts::add)
    });
    let out = PyDict::new(py);
    out.set_item("cases", PyArray1::from_vec(py, total.cases))?;
    out.set_item("exactly_one", PyArray1::from_vec(py, total.exactly_one))?;
    out.set_item("init", PyArray1::from_vec(py, total.init))?;
    out.set_item("end", PyArray1::from_vec(py, total.end))?;
    let nn = n_act * n_act;
    for (t, name) in NAMES.iter().enumerate() {
        out.set_item(name, PyArray1::from_slice(py, &total.pairs[t * nn..(t + 1) * nn]))?;
    }
    Ok(out)
}

// ── log skeleton ─────────────────────────────────────────────────────

struct Skeleton {
    n: usize,
    /// Events per activity.
    events: Vec<i64>,
    /// Cases per activity.
    cases: Vec<i64>,
    /// Four n x n tables: equivalence sums, "A somewhere before B" cases,
    /// directly-follows pairs, cases with both.
    pairs: Vec<i64>,
    /// The numbers of times each activity occurs in a case that has it.
    per_case: Vec<rustc_hash::FxHashSet<u32>>,
}

impl Skeleton {
    fn new(n: usize) -> Self {
        Skeleton { n, events: vec![0; n], cases: vec![0; n], pairs: vec![0; 4 * n * n], per_case: vec![Default::default(); n] }
    }

    fn add(mut self, other: Skeleton) -> Skeleton {
        for (a, b) in [(&mut self.events, &other.events), (&mut self.cases, &other.cases), (&mut self.pairs, &other.pairs)] {
            for (x, y) in a.iter_mut().zip(b) {
                *x += y;
            }
        }
        for (mine, theirs) in self.per_case.iter_mut().zip(other.per_case) {
            mine.extend(theirs);
        }
        self
    }
}

/// Counts behind the log skeleton (`get_log_skeleton`), one case at a
/// time: case c is `acts[offsets[c]..offsets[c + 1]]`.
///
/// Returns per activity `events` and `cases`, the flattened n x n tables
/// `equivalence` (sum over the cases where A and B occur equally often of
/// that number), `after` (cases where some A comes before some B; on the
/// diagonal, cases with A at least twice), `follows` (times B comes right
/// after A) and `both` (cases with A and B), and `per_case`: for each
/// activity the sorted numbers of times it occurs in the cases that have
/// it.
#[pyfunction]
pub fn skeleton_counts<'py>(
    py: Python<'py>,
    offsets: PyReadonlyArray1<'py, i64>,
    acts: PyReadonlyArray1<'py, i32>,
    n_act: usize,
) -> PyResult<Bound<'py, PyDict>> {
    let (offsets, acts) = (offsets.as_slice()?, acts.as_slice()?);
    if offsets.first() != Some(&0) || offsets.last() != Some(&(acts.len() as i64)) || offsets.windows(2).any(|w| w[1] < w[0]) {
        return Err(PyValueError::new_err("offsets do not match the traces"));
    }
    if acts.iter().any(|&a| a < 0 || a as usize >= n_act) {
        return Err(PyValueError::new_err("activity code out of range"));
    }
    let n = n_act;
    let nn = n * n;
    let total = py.allow_threads(|| {
        (0..offsets.len() - 1)
            .into_par_iter()
            .with_min_len(256)
            .fold(
                || (Skeleton::new(n), vec![0u32; n], vec![0u32; n], vec![0u32; n], Vec::<u32>::new()),
                |(mut sk, mut count, mut first, mut last, mut present), c| {
                    let seq = &acts[offsets[c] as usize..offsets[c + 1] as usize];
                    present.clear();
                    for (i, &a) in seq.iter().enumerate() {
                        let a = a as usize;
                        if count[a] == 0 {
                            present.push(a as u32);
                            first[a] = i as u32;
                        }
                        count[a] += 1;
                        last[a] = i as u32;
                    }
                    for w in seq.windows(2) {
                        sk.pairs[2 * nn + w[0] as usize * n + w[1] as usize] += 1;
                    }
                    for &a in &present {
                        let a = a as usize;
                        sk.events[a] += count[a] as i64;
                        sk.cases[a] += 1;
                        sk.per_case[a].insert(count[a]);
                        if count[a] >= 2 {
                            sk.pairs[nn + a * n + a] += 1;
                        }
                        for &b in &present {
                            let b = b as usize;
                            if a == b {
                                continue;
                            }
                            if count[a] == count[b] {
                                sk.pairs[a * n + b] += count[a] as i64;
                            }
                            if first[a] < last[b] {
                                sk.pairs[nn + a * n + b] += 1;
                            }
                            sk.pairs[3 * nn + a * n + b] += 1;
                        }
                    }
                    for &a in &present {
                        count[a as usize] = 0;
                    }
                    (sk, count, first, last, present)
                },
            )
            .map(|t| t.0)
            .reduce(|| Skeleton::new(n), Skeleton::add)
    });
    let out = PyDict::new(py);
    out.set_item("events", PyArray1::from_vec(py, total.events))?;
    out.set_item("cases", PyArray1::from_vec(py, total.cases))?;
    for (t, name) in ["equivalence", "after", "follows", "both"].iter().enumerate() {
        out.set_item(name, PyArray1::from_slice(py, &total.pairs[t * nn..(t + 1) * nn]))?;
    }
    let per_case: Vec<Vec<u32>> = total
        .per_case
        .into_iter()
        .map(|s| {
            let mut v: Vec<u32> = s.into_iter().collect();
            v.sort_unstable();
            v
        })
        .collect();
    out.set_item("per_case", per_case)?;
    Ok(out)
}
