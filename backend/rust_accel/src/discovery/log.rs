//! Event log as traces of activity codes, the input of the miners here,
//! and the two steps every log goes through first: turning the case and
//! activity columns into integer codes, and putting the events in case and
//! time order.

use std::cmp::Ordering;
use std::hash::{BuildHasherDefault, Hash, Hasher};

use numpy::{PyArray1, PyArrayMethods, PyReadonlyArray1};
use pyo3::prelude::*;
use rustc_hash::FxHasher;

/// One trace per case, in case-code order; events ordered by timestamp,
/// then by row (a stable sort, like pandas' mergesort).
pub(crate) struct Log {
    pub(crate) traces: Vec<Vec<u32>>,
    pub(crate) labels: Vec<String>,
}

/// Row indices ordered by (case code, timestamp, row).
///
/// Logs usually arrive in that order already, or in time order with the
/// cases interleaved, so this avoids a comparison sort of every event: one
/// pass sees whether the rows are in order; if not, a counting sort groups
/// them by case (keeping row order) and only a case whose timestamps then
/// go backwards is sorted. The order is fully determined by the three
/// keys, so every route gives the same answer.
pub(crate) fn order(cases: &[i32], ts: &[i64]) -> Vec<u32> {
    let n = cases.len();
    let mut out: Vec<u32> = (0..n as u32).collect();
    if n < 2 {
        return out;
    }
    let mut sorted = true;
    let (mut lo, mut hi) = (cases[0], cases[0]);
    for i in 1..n {
        let (c0, c1) = (cases[i - 1], cases[i]);
        if c1 < c0 || (c1 == c0 && ts[i] < ts[i - 1]) {
            sorted = false;
        }
        lo = lo.min(c1);
        hi = hi.max(c1);
    }
    if sorted {
        return out;
    }
    let span = hi as i64 - lo as i64 + 1;
    if span > 4 * n as i64 + 1024 {
        // Codes far sparser than the rows: not worth a table.
        out.sort_unstable_by(|&a, &b| {
            let (a, b) = (a as usize, b as usize);
            cases[a].cmp(&cases[b]).then_with(|| ts[a].cmp(&ts[b])).then_with(|| a.cmp(&b))
        });
        return out;
    }
    let span = span as usize;
    let mut start = vec![0u32; span + 1];
    for &c in cases {
        start[(c as i64 - lo as i64) as usize + 1] += 1;
    }
    for k in 0..span {
        start[k + 1] += start[k];
    }
    let mut next = start.clone();
    for (i, &c) in cases.iter().enumerate() {
        let slot = &mut next[(c as i64 - lo as i64) as usize];
        out[*slot as usize] = i as u32;
        *slot += 1;
    }
    for k in 0..span {
        let seg = &mut out[start[k] as usize..start[k + 1] as usize];
        if seg.windows(2).any(|w| ts[w[1] as usize] < ts[w[0] as usize]) {
            seg.sort_unstable_by_key(|&i| (ts[i as usize], i));
        }
    }
    out
}

pub(crate) fn traces(cases: &[i32], acts: &[i32], ts: &[i64], labels: Vec<String>) -> Log {
    let order = order(cases, ts);
    let mut out: Vec<Vec<u32>> = Vec::new();
    let mut prev: Option<i32> = None;
    for &i in &order {
        let i = i as usize;
        if prev != Some(cases[i]) {
            out.push(Vec::new());
            prev = Some(cases[i]);
        }
        out.last_mut().unwrap().push(acts[i] as u32);
    }
    Log { traces: out, labels }
}

// ── string columns to codes ──────────────────────────────────────────

/// The characters of a Python str, read in place: `kind` bytes per
/// character (1, 2 or 4), as CPython stores them. CPython keeps every str
/// in the narrowest kind that fits, so two strs are equal exactly when
/// kind and bytes are.
#[derive(Clone, Copy)]
pub(crate) struct Text {
    ptr: *const u8,
    bytes: usize,
    kind: u8,
}

impl Text {
    #[inline]
    fn data(&self) -> &[u8] {
        // The array holds a reference to the str for as long as we run.
        unsafe { std::slice::from_raw_parts(self.ptr, self.bytes) }
    }

    /// The bytes when every character is below 256 (ASCII or Latin-1).
    #[inline]
    pub(crate) fn narrow(&self) -> Option<&[u8]> {
        (self.kind == 1).then(|| self.data())
    }

    pub(crate) fn chars(&self) -> impl Iterator<Item = u32> + '_ {
        let d = self.data();
        let k = self.kind as usize;
        (0..self.bytes / k).map(move |i| match k {
            1 => d[i] as u32,
            2 => u16::from_ne_bytes([d[2 * i], d[2 * i + 1]]) as u32,
            _ => u32::from_ne_bytes([d[4 * i], d[4 * i + 1], d[4 * i + 2], d[4 * i + 3]]),
        })
    }

    /// Code point order, the order Python compares str in.
    fn cmp(&self, other: &Text) -> Ordering {
        if self.kind == 1 && other.kind == 1 {
            self.data().cmp(other.data())
        } else {
            self.chars().cmp(other.chars())
        }
    }
}

impl PartialEq for Text {
    #[inline]
    fn eq(&self, o: &Text) -> bool {
        self.kind == o.kind && self.data() == o.data()
    }
}
impl Eq for Text {}
impl Hash for Text {
    #[inline]
    fn hash<H: Hasher>(&self, h: &mut H) {
        h.write(self.data());
    }
}

/// The str behind an object pointer, or None for anything that is not
/// exactly a str.
#[cfg(not(Py_3_14))]
#[inline]
pub(crate) unsafe fn text_of(o: *mut pyo3::ffi::PyObject) -> Option<Text> {
    use pyo3::ffi;
    if ffi::PyUnicode_CheckExact(o) == 0 {
        return None;
    }
    let kind = ffi::PyUnicode_KIND(o) as usize;
    if kind != 1 && kind != 2 && kind != 4 {
        return None; // a str from the old wchar API that was never made ready
    }
    let len = ffi::PyUnicode_GET_LENGTH(o) as usize;
    Some(Text { ptr: ffi::PyUnicode_DATA(o) as *const u8, bytes: len * kind, kind: kind as u8 })
}

/// pyo3 has no access to the str layout from Python 3.14 on; the caller
/// falls back to pandas.
#[cfg(Py_3_14)]
#[inline]
pub(crate) unsafe fn text_of(_o: *mut pyo3::ffi::PyObject) -> Option<Text> {
    None
}

/// Integer codes for a column of Python strs, read in place.
///
/// Returns `(codes, first)`: `codes[i]` is the code of row i as int32 and
/// `first[c]` the first row holding code c, so `values[first]` are the
/// distinct values. Codes are numbered in order of first appearance, or,
/// with `sort`, in the order Python sorts the strs (the numbering of a
/// pandas category). Returns None unless `values` is a 1-d object array
/// holding nothing but exact `str` objects: no missing values, no numbers,
/// no str subclasses. The caller then uses pandas, which knows what to do
/// with those.
///
/// A row whose str is the previous row's object, or equal to it, costs one
/// comparison, so a column sorted by case hardly touches the hash table.
#[pyfunction]
#[pyo3(signature = (values, sort=false))]
#[allow(clippy::type_complexity)]
pub fn log_factorize_str<'py>(
    py: Python<'py>,
    values: &Bound<'py, PyAny>,
    sort: bool,
) -> PyResult<Option<(Bound<'py, PyArray1<i32>>, Bound<'py, PyArray1<i64>>)>> {
    let Ok(arr) = values.downcast::<PyArray1<PyObject>>() else {
        return Ok(None);
    };
    let ro = arr.readonly();
    let view = ro.as_array();
    let n = view.len();
    if n >= i32::MAX as usize {
        return Ok(None);
    }
    let mut codes: Vec<i32> = Vec::with_capacity(n);
    let mut first: Vec<i64> = Vec::new();
    let mut uniq: Vec<Text> = Vec::new();
    let mut table: std::collections::HashMap<Text, i32, BuildHasherDefault<FxHasher>> = Default::default();
    let mut prev_ptr: *mut pyo3::ffi::PyObject = std::ptr::null_mut();
    let mut prev_code = 0i32;
    for (i, obj) in view.iter().enumerate() {
        let ptr = obj.as_ptr();
        if ptr == prev_ptr {
            codes.push(prev_code);
            continue;
        }
        let Some(text) = (unsafe { text_of(ptr) }) else {
            return Ok(None);
        };
        let code = if !uniq.is_empty() && uniq[prev_code as usize] == text {
            prev_code
        } else {
            *table.entry(text).or_insert_with(|| {
                uniq.push(text);
                first.push(i as i64);
                (uniq.len() - 1) as i32
            })
        };
        codes.push(code);
        prev_ptr = ptr;
        prev_code = code;
    }
    drop(table);
    if sort && !uniq.windows(2).all(|w| w[0].cmp(&w[1]) == Ordering::Less) {
        let mut by_value: Vec<u32> = (0..uniq.len() as u32).collect();
        by_value.sort_unstable_by(|&a, &b| uniq[a as usize].cmp(&uniq[b as usize]));
        let mut rank = vec![0i32; uniq.len()];
        for (r, &u) in by_value.iter().enumerate() {
            rank[u as usize] = r as i32;
        }
        for c in codes.iter_mut() {
            *c = rank[*c as usize];
        }
        first = by_value.iter().map(|&u| first[u as usize]).collect();
    }
    Ok(Some((PyArray1::from_vec(py, codes), PyArray1::from_vec(py, first))))
}

/// A log's events in case and time order, for the conformance functions.
///
/// `case_codes` are codes 0..n_cases (no missing ones), `ts` the sort key
/// within a case. Returns `(offsets, acts, case_of)`: the events of the
/// k-th case, in order, are `acts[offsets[k]..offsets[k + 1]]`, and
/// `case_of[k]` is its case code. Cases come in code order.
#[pyfunction]
#[allow(clippy::type_complexity)]
pub fn log_case_order<'py>(
    py: Python<'py>,
    case_codes: PyReadonlyArray1<'py, i32>,
    act_codes: PyReadonlyArray1<'py, i32>,
    ts: PyReadonlyArray1<'py, i64>,
) -> PyResult<(Bound<'py, PyArray1<i64>>, Bound<'py, PyArray1<i32>>, Bound<'py, PyArray1<i32>>)> {
    let cases = case_codes.as_slice()?;
    let acts = act_codes.as_slice()?;
    let ts = ts.as_slice()?;
    if acts.len() != cases.len() || ts.len() != cases.len() {
        return Err(pyo3::exceptions::PyValueError::new_err("columns differ in length"));
    }
    let (offsets, sorted, case_of) = py.allow_threads(|| {
        let order = order(cases, ts);
        let mut offsets: Vec<i64> = Vec::new();
        let mut case_of: Vec<i32> = Vec::new();
        let mut sorted: Vec<i32> = Vec::with_capacity(order.len());
        let mut prev: Option<i32> = None;
        for (k, &i) in order.iter().enumerate() {
            let c = cases[i as usize];
            if prev != Some(c) {
                offsets.push(k as i64);
                case_of.push(c);
                prev = Some(c);
            }
            sorted.push(acts[i as usize]);
        }
        offsets.push(order.len() as i64);
        (offsets, sorted, case_of)
    });
    Ok((PyArray1::from_vec(py, offsets), PyArray1::from_vec(py, sorted), PyArray1::from_vec(py, case_of)))
}

#[cfg(test)]
mod tests {
    use super::order;

    fn reference(cases: &[i32], ts: &[i64]) -> Vec<u32> {
        let mut o: Vec<u32> = (0..cases.len() as u32).collect();
        o.sort_by(|&a, &b| {
            let (a, b) = (a as usize, b as usize);
            cases[a].cmp(&cases[b]).then(ts[a].cmp(&ts[b])).then(a.cmp(&b))
        });
        o
    }

    #[test]
    fn order_matches_a_full_sort() {
        let mut x = 0x2545F4914F6CDD1Du64;
        let mut rnd = move |m: u64| {
            x ^= x << 13;
            x ^= x >> 7;
            x ^= x << 17;
            x % m
        };
        for round in 0..300 {
            let n = rnd(200) as usize;
            let n_cases = 1 + rnd(20);
            let sparse = round % 7 == 0;
            let mut cases: Vec<i32> = (0..n).map(|_| rnd(n_cases) as i32 * if sparse { 100_000 } else { 1 } - 3).collect();
            let mut ts: Vec<i64> = (0..n).map(|_| rnd(6) as i64 - 2).collect();
            if round % 3 == 0 {
                cases.sort();
            }
            if round % 5 == 0 {
                ts.sort();
            }
            assert_eq!(order(&cases, &ts), reference(&cases, &ts));
        }
    }
}
