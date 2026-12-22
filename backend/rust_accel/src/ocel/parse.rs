//! OCEL readers: OCEL 2.0 JSON and XML, and the older OCEL 1.0 JSON
//! (jsonocel) and XML (xmlocel) layouts.
//!
//! Written from the OCEL 2.0 specification (ocel-standard.org) and the
//! OCEL 1.0 format description. The parsers only flatten the file into
//! columns; the Python side (`app/services/pm/ocel.py`) turns those into the
//! pandas frames and applies attribute types.
//!
//! XML is read with quick-xml, which does not process DTDs or external
//! entities, so a file can't pull in other files or expand entities.

use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList, PyString};
use serde::de::{Deserializer, MapAccess, Visitor};
use serde::Deserialize;
use serde_json::Value;
use std::fmt;

/// One attribute value, before the Python side applies declared types.
pub enum Val {
    Null,
    Bool(bool),
    Int(i64),
    Float(f64),
    Str(String),
}

impl Val {
    fn from_json(v: Value) -> Val {
        match v {
            Value::Null => Val::Null,
            Value::Bool(b) => Val::Bool(b),
            Value::Number(n) => {
                if let Some(i) = n.as_i64() {
                    Val::Int(i)
                } else {
                    Val::Float(n.as_f64().unwrap_or(f64::NAN))
                }
            }
            Value::String(s) => Val::Str(s),
            other => Val::Str(other.to_string()),
        }
    }

    fn to_py(&self, py: Python<'_>) -> PyObject {
        match self {
            Val::Null => py.None(),
            Val::Bool(b) => b.into_pyobject(py).unwrap().to_owned().into_any().unbind(),
            Val::Int(i) => i.into_pyobject(py).unwrap().into_any().unbind(),
            Val::Float(f) => f.into_pyobject(py).unwrap().into_any().unbind(),
            Val::Str(s) => s.into_pyobject(py).unwrap().into_any().unbind(),
        }
    }
}

// ── interned strings ─────────────────────────────────────────────────
//
// Attribute names, types, qualifiers, object ids in relations and many
// values repeat across hundreds of thousands of rows. A String per row was
// most of the parsers' time (allocating, then hashing and freeing each one
// when the Python strs were made) and most of their memory. Every string
// column instead holds indices into one table of distinct strings, filled
// while the file is read: a repeated string costs a hash lookup and no
// allocation, and becomes one Python str shared by all its rows.

#[derive(Default)]
struct Symbols {
    strs: Vec<Box<str>>,
    /// Keys point into `strs`: a Box's text stays put when the Vec grows,
    /// and the map is dropped with (or emptied before) the Vec.
    ids: rustc_hash::FxHashMap<&'static str, u32>,
}

impl Symbols {
    fn id(&mut self, s: &str) -> u32 {
        if let Some(&id) = self.ids.get(s) {
            return id;
        }
        let id = self.strs.len() as u32;
        let b: Box<str> = s.into();
        let key: &'static str = unsafe { &*(&*b as *const str) };
        self.strs.push(b);
        self.ids.insert(key, id);
        id
    }

    /// `id` of a string the caller owns: a new one is kept as it is.
    fn id_box(&mut self, b: Box<str>) -> u32 {
        if let Some(&id) = self.ids.get(&*b) {
            return id;
        }
        let id = self.strs.len() as u32;
        let key: &'static str = unsafe { &*(&*b as *const str) };
        self.strs.push(b);
        self.ids.insert(key, id);
        id
    }

    fn take(&mut self) -> Vec<Box<str>> {
        self.ids = Default::default();
        std::mem::take(&mut self.strs)
    }
}

/// The table of a log whose pieces are parsed on several cores. Each core
/// parses a piece with a table of its own and then looks the piece's
/// distinct strings up here, so the one thread that puts the pieces in
/// order has no strings to hash. The table is split by hash into parts
/// with a lock each. Ids are handed out from one counter, so strings met
/// around the same time (the same stretch of the file) have ids close to
/// each other, and reading a column touches the table roughly in order.
struct SharedSymbols {
    parts: Vec<std::sync::Mutex<SharedPart>>,
    next: std::sync::atomic::AtomicU32,
}

#[derive(Default)]
struct SharedPart {
    strs: Vec<(u32, Box<str>)>,
    /// Keys point into `strs`, as in `Symbols`.
    ids: rustc_hash::FxHashMap<&'static str, u32>,
}

impl SharedSymbols {
    const PARTS: usize = 64;

    fn new() -> Self {
        SharedSymbols { parts: (0..Self::PARTS).map(|_| Default::default()).collect(), next: Default::default() }
    }

    fn part_of(s: &str) -> usize {
        use std::hash::{Hash, Hasher};
        let mut h = rustc_hash::FxHasher::default();
        s.hash(&mut h);
        // Bits the parts' own hash maps do not look at first.
        (h.finish() >> 40) as usize % Self::PARTS
    }

    /// The id of a string the caller owns: a new one is kept as it is.
    fn id_box(&self, b: Box<str>) -> u32 {
        let mut part = self.parts[Self::part_of(&b)].lock().unwrap();
        if let Some(&id) = part.ids.get(&*b) {
            return id;
        }
        let id = self.next.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        let key: &'static str = unsafe { &*(&*b as *const str) };
        part.strs.push((id, b));
        part.ids.insert(key, id);
        id
    }

    fn id(&self, s: &str) -> u32 {
        if let Some(&id) = self.parts[Self::part_of(s)].lock().unwrap().ids.get(s) {
            return id;
        }
        self.id_box(s.into())
    }

    /// The strings by id.
    fn finish(self) -> Vec<Box<str>> {
        let n = self.next.into_inner() as usize;
        let mut placed: Vec<Option<Box<str>>> = (0..n).map(|_| None).collect();
        for part in self.parts {
            let mut part = part.into_inner().unwrap();
            part.ids = Default::default();
            for (id, s) in part.strs {
                placed[id as usize] = Some(s);
            }
        }
        placed.into_iter().map(|s| s.expect("every id has its string")).collect()
    }
}

/// The distinct strings of a parsed file, by symbol id.
pub enum Strs {
    /// As the symbol table made them, one allocation each.
    Boxes(Vec<Box<str>>),
    /// One after another in a single buffer; string i ends at `ends[i]`.
    Packed { text: Vec<u8>, ends: Vec<usize> },
}

impl Default for Strs {
    fn default() -> Self {
        Strs::Boxes(Vec::new())
    }
}

impl Strs {
    fn len(&self) -> usize {
        match self {
            Strs::Boxes(v) => v.len(),
            Strs::Packed { ends, .. } => ends.len(),
        }
    }

    fn is_empty(&self) -> bool {
        self.len() == 0
    }

    fn get(&self, i: usize) -> &str {
        match self {
            Strs::Boxes(v) => &v[i],
            Strs::Packed { text, ends } => {
                let start = if i == 0 { 0 } else { ends[i - 1] };
                // Whole strings were copied in, so each range is UTF-8.
                unsafe { std::str::from_utf8_unchecked(&text[start..ends[i]]) }
            }
        }
    }

    /// The strings of `boxes` in one buffer, copied on all cores. The
    /// boxes come from every core's allocator, scattered over memory;
    /// read one after another from one buffer, making the Python strs
    /// takes half the time.
    fn pack(boxes: Vec<Box<str>>) -> Strs {
        use rayon::prelude::*;
        let mut ends = Vec::with_capacity(boxes.len());
        let mut total = 0usize;
        for b in &boxes {
            total += b.len();
            ends.push(total);
        }
        let mut text = vec![0u8; total];
        const RUN: usize = 1 << 14;
        let mut rest: &mut [u8] = &mut text;
        let mut runs: Vec<(&[Box<str>], &mut [u8])> = Vec::new();
        for (k, run) in boxes.chunks(RUN).enumerate() {
            let start = if k == 0 { 0 } else { ends[k * RUN - 1] };
            let (head, tail) = rest.split_at_mut(ends[k * RUN + run.len() - 1] - start);
            runs.push((run, head));
            rest = tail;
        }
        runs.into_par_iter().for_each(|(run, mut out)| {
            for b in run {
                let (head, tail) = out.split_at_mut(b.len());
                head.copy_from_slice(b.as_bytes());
                out = tail;
            }
        });
        boxes.into_par_iter().with_min_len(RUN).for_each(drop);
        Strs::Packed { text, ends }
    }
}

thread_local! {
    /// The table of the parse running on this thread.
    static SYMBOLS: std::cell::RefCell<Symbols> = std::cell::RefCell::new(Symbols::default());
}

fn sym(s: &str) -> u32 {
    SYMBOLS.with(|t| t.borrow_mut().id(s))
}

/// A string column as symbol ids.
#[derive(Default)]
pub struct SymCol(Vec<u32>);

impl SymCol {
    fn push(&mut self, s: impl AsRef<str>) {
        self.0.push(sym(s.as_ref()));
    }
    fn push_sym(&mut self, s: Sym) {
        self.0.push(s.0);
    }
    fn set(&mut self, i: usize, s: &str) {
        self.0[i] = sym(s);
    }
    fn len(&self) -> usize {
        self.0.len()
    }
    fn is_empty(&self) -> bool {
        self.0.is_empty()
    }
}

/// An attribute value with its text, if it is text, as a symbol.
#[derive(Clone, Copy)]
pub enum Cell {
    Null,
    Bool(bool),
    Int(i64),
    Float(f64),
    Text(u32),
}

#[derive(Default)]
pub struct ValCol(Vec<Cell>);

impl ValCol {
    fn push(&mut self, v: Val) {
        self.0.push(match v {
            Val::Null => Cell::Null,
            Val::Bool(b) => Cell::Bool(b),
            Val::Int(i) => Cell::Int(i),
            Val::Float(f) => Cell::Float(f),
            Val::Str(s) => Cell::Text(sym(&s)),
        });
    }
    fn push_cell(&mut self, c: Cell) {
        self.0.push(c);
    }
}

const NO_SYM: u32 = u32::MAX;

/// Optional strings; a missing one is `NO_SYM`.
#[derive(Default)]
pub struct OptSymCol(Vec<u32>);

impl OptSymCol {
    fn push(&mut self, s: Option<String>) {
        self.0.push(s.map_or(NO_SYM, |s| sym(&s)));
    }
    fn push_sym(&mut self, s: Option<Sym>) {
        self.0.push(s.map_or(NO_SYM, |s| s.0));
    }
}

/// The file flattened into columns. Event and object attribute values are
/// long tables (owner index, name, value); relations point at events by
/// position and at objects by id.
#[derive(Default)]
pub struct Raw {
    pub ev_id: SymCol,
    pub ev_type: SymCol,
    pub ev_time: SymCol,
    pub ev_attr_idx: Vec<i64>,
    pub ev_attr_name: SymCol,
    pub ev_attr_val: ValCol,
    pub ob_id: SymCol,
    pub ob_type: SymCol,
    pub ob_attr_idx: Vec<i64>,
    pub ob_attr_name: SymCol,
    pub ob_attr_val: ValCol,
    pub ob_attr_time: OptSymCol,
    /// True for values that are explicitly changes (never the initial value).
    pub ob_attr_change: Vec<bool>,
    pub rel_ev: Vec<i64>,
    pub rel_oid: SymCol,
    pub rel_q: SymCol,
    pub o2o_src: Vec<i64>,
    pub o2o_tgt: SymCol,
    pub o2o_q: SymCol,
    /// (scope, attribute name, declared type); scope is "event" or "object".
    pub attr_types: Vec<(String, String, String)>,
    pub version: &'static str,
    pub globals: Option<Value>,
    /// The distinct strings the symbol ids of the columns stand for.
    pub strs: Strs,
}

impl Raw {
    /// Append the rows of `piece`, whose event and object numbers start
    /// at zero.
    fn append(&mut self, mut piece: Raw) {
        let ev0 = self.ev_id.len() as i64;
        let ob0 = self.ob_id.len() as i64;
        self.ev_id.0.append(&mut piece.ev_id.0);
        self.ev_type.0.append(&mut piece.ev_type.0);
        self.ev_time.0.append(&mut piece.ev_time.0);
        self.ev_attr_idx.extend(piece.ev_attr_idx.iter().map(|i| i + ev0));
        self.ev_attr_name.0.append(&mut piece.ev_attr_name.0);
        self.ev_attr_val.0.append(&mut piece.ev_attr_val.0);
        self.ob_id.0.append(&mut piece.ob_id.0);
        self.ob_type.0.append(&mut piece.ob_type.0);
        self.ob_attr_idx.extend(piece.ob_attr_idx.iter().map(|i| i + ob0));
        self.ob_attr_name.0.append(&mut piece.ob_attr_name.0);
        self.ob_attr_val.0.append(&mut piece.ob_attr_val.0);
        self.ob_attr_time.0.append(&mut piece.ob_attr_time.0);
        self.ob_attr_change.append(&mut piece.ob_attr_change);
        self.rel_ev.extend(piece.rel_ev.iter().map(|i| i + ev0));
        self.rel_oid.0.append(&mut piece.rel_oid.0);
        self.rel_q.0.append(&mut piece.rel_q.0);
        self.o2o_src.extend(piece.o2o_src.iter().map(|i| i + ob0));
        self.o2o_tgt.0.append(&mut piece.o2o_tgt.0);
        self.o2o_q.0.append(&mut piece.o2o_q.0);
    }
}

/// `YYYY-MM-DDTHH:MM:SS`, optionally `.` and 1 to 9 digits, optionally `Z`
/// or `+HH:MM` / `-HH:MM`, as ns since the epoch in UTC (no offset reads
/// as UTC). None for anything else, including dates outside 1678 to 2261,
/// which is where a 64-bit ns timestamp ends: pandas has its own answers
/// for the odd forms, and they are left to it. The flag says whether the
/// text carries an offset.
fn plain_iso_ns(s: &str) -> Option<(i64, bool)> {
    let b = s.as_bytes();
    let num = |at: usize, len: usize| -> Option<i64> {
        let d = b.get(at..at + len)?;
        d.iter().try_fold(0i64, |v, &c| c.is_ascii_digit().then(|| v * 10 + (c - b'0') as i64))
    };
    if b.len() < 19 || b[4] != b'-' || b[7] != b'-' || b[10] != b'T' || b[13] != b':' || b[16] != b':' {
        return None;
    }
    let (y, mo, d, h, mi, sec) = (num(0, 4)?, num(5, 2)?, num(8, 2)?, num(11, 2)?, num(14, 2)?, num(17, 2)?);
    let leap = (y % 4 == 0 && y % 100 != 0) || y % 400 == 0;
    let days_in = [31, if leap { 29 } else { 28 }, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31];
    if !(1678..=2261).contains(&y) || !(1..=12).contains(&mo) || d < 1 || d > days_in[mo as usize - 1] || h > 23 || mi > 59 || sec > 59 {
        return None;
    }
    let mut i = 19;
    let mut frac = 0i64;
    if b.get(i) == Some(&b'.') {
        let start = i + 1;
        let mut end = start;
        while end < b.len() && b[end].is_ascii_digit() {
            end += 1;
        }
        let digits = end - start;
        if digits == 0 || digits > 9 {
            return None;
        }
        frac = num(start, digits)? * 10i64.pow(9 - digits as u32);
        i = end;
    }
    let mut offset = 0i64;
    let aware = i < b.len();
    match b.get(i) {
        None => {}
        Some(b'Z') if i + 1 == b.len() => {}
        Some(sign @ (b'+' | b'-')) if i + 6 == b.len() && b[i + 3] == b':' => {
            let (oh, om) = (num(i + 1, 2)?, num(i + 4, 2)?);
            if oh > 23 || om > 59 {
                return None;
            }
            offset = (oh * 3600 + om * 60) * if *sign == b'-' { -1 } else { 1 };
        }
        _ => return None,
    }
    // Days since the epoch (Howard Hinnant's days_from_civil).
    let yy = if mo <= 2 { y - 1 } else { y };
    let era = yy.div_euclid(400);
    let yoe = yy - era * 400;
    let mp = (mo + 9) % 12;
    let doy = (153 * mp + 2) / 5 + d - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    let days = era * 146097 + doe - 719468;
    Some(((days * 86400 + h * 3600 + mi * 60 + sec - offset) * 1_000_000_000 + frac, aware))
}

fn object_array<'py>(py: Python<'py>, items: Vec<PyObject>) -> Bound<'py, PyAny> {
    numpy::PyArray1::from_owned_object_array(py, numpy::ndarray::Array1::from_vec(items)).into_any()
}

/// One Python str per distinct string, made the first time a row needs it.
struct PyStrings<'py> {
    py: Python<'py>,
    strs: Strs,
    made: Vec<Option<PyObject>>,
}

impl<'py> PyStrings<'py> {
    fn get(&mut self, id: u32) -> PyObject {
        let py = self.py;
        let strs = &self.strs;
        self.made[id as usize]
            .get_or_insert_with(|| PyString::new(py, strs.get(id as usize)).into_any().unbind())
            .clone_ref(py)
    }

    /// A column as an object array, which pandas takes as it is (a list
    /// would be copied into one).
    fn column(&mut self, col: SymCol) -> Bound<'py, PyAny> {
        let items: Vec<PyObject> = col.0.into_iter().map(|id| self.get(id)).collect();
        object_array(self.py, items)
    }

    /// A column as codes in order of first appearance, and the strs the
    /// codes stand for.
    fn coded(&mut self, col: SymCol) -> (Vec<i64>, Bound<'py, PyList>) {
        let mut code_of: rustc_hash::FxHashMap<u32, i64> = Default::default();
        let names = PyList::empty(self.py);
        let mut last = (NO_SYM, 0i64);
        let codes = col
            .0
            .into_iter()
            .map(|id| {
                if id != last.0 {
                    let next = code_of.len() as i64;
                    let code = *code_of.entry(id).or_insert(next);
                    if code == next {
                        names.append(self.get(id)).expect("appending to a list");
                    }
                    last = (id, code);
                }
                last.1
            })
            .collect();
        (codes, names)
    }

    fn optional(&mut self, col: OptSymCol) -> Bound<'py, PyAny> {
        let py = self.py;
        let items: Vec<PyObject> =
            col.0.into_iter().map(|id| if id == NO_SYM { py.None() } else { self.get(id) }).collect();
        object_array(py, items)
    }

    fn values(&mut self, col: ValCol) -> Bound<'py, PyAny> {
        let py = self.py;
        let items: Vec<PyObject> = col
            .0
            .into_iter()
            .map(|c| match c {
                Cell::Text(id) => self.get(id),
                Cell::Null => Val::Null.to_py(py),
                Cell::Bool(b) => Val::Bool(b).to_py(py),
                Cell::Int(i) => Val::Int(i).to_py(py),
                Cell::Float(f) => Val::Float(f).to_py(py),
            })
            .collect();
        object_array(py, items)
    }
}

impl Raw {
    pub fn into_py(self, py: Python<'_>) -> PyResult<Bound<'_, PyDict>> {
        use numpy::IntoPyArray;
        let d = PyDict::new(py);
        let n = self.strs.len();
        // Ids are symbols here, so what the Python side used to find by
        // comparing id strings is a table lookup: the last row of every
        // event and object id (a repeated id replaces the earlier entry)
        // and the object row each relation points at (-1: no such object).
        let last_rows = |ids: &[u32]| {
            let mut last = vec![u32::MAX; n];
            for (row, &id) in ids.iter().enumerate() {
                last[id as usize] = row as u32;
            }
            last
        };
        // The three tables below are independent of each other and of the
        // event times: each on its own core.
        let events = || {
            let ev_last = last_rows(&self.ev_id.0);
            self.ev_id.0.iter().enumerate().map(|(r, &id)| ev_last[id as usize] == r as u32).collect::<Vec<bool>>()
        };
        let objects = || {
            let ob_last = last_rows(&self.ob_id.0);
            let ob_keep: Vec<bool> =
                self.ob_id.0.iter().enumerate().map(|(r, &id)| ob_last[id as usize] == r as u32).collect();
            let rel_ob: Vec<i64> = self
                .rel_oid
                .0
                .iter()
                .map(|&id| if ob_last[id as usize] == u32::MAX { -1 } else { ob_last[id as usize] as i64 })
                .collect();
            (ob_keep, rel_ob)
        };
        // Event times as ns since the epoch when every one is plain ISO
        // 8601 (`2021-03-04T05:06:07[.123][Z|+01:00]`); the Python side
        // then skips its own parse of millions of strings.
        let times = || -> Option<Vec<i64>> {
            let mut of_sym: Vec<Option<i64>> = vec![None; n];
            let mut out = Vec::with_capacity(self.ev_time.0.len());
            // pandas reads a time without an offset as UTC, except in a
            // column that also holds times with one, where it gives it
            // theirs. Such a column is left to pandas.
            let (mut with_offset, mut without) = (false, false);
            let mut ok = true;
            for &id in &self.ev_time.0 {
                let ns = match of_sym[id as usize] {
                    Some(ns) => ns,
                    None => match plain_iso_ns(self.strs.get(id as usize)) {
                        Some((ns, aware)) => {
                            with_offset |= aware;
                            without |= !aware;
                            of_sym[id as usize] = Some(ns);
                            ns
                        }
                        None => {
                            ok = false;
                            break;
                        }
                    },
                };
                out.push(ns);
            }
            (ok && !(with_offset && without)).then_some(out)
        };
        let ((ev_keep, (ob_keep, rel_ob)), ev_time_ns) = rayon::join(|| rayon::join(events, objects), times);
        // The relations that count: of a kept event, to a known object, the
        // last one of each (event, object) pair. Relations are stored event
        // by event, so a repeated pair is found within one event's run.
        let rel_rows: Option<Vec<i64>> = if self.rel_ev.windows(2).all(|w| w[0] <= w[1]) {
            let mut keep = vec![false; rel_ob.len()];
            let mut seen_at = vec![i64::MIN; self.ob_id.len()];
            let mut end = rel_ob.len();
            while end > 0 {
                let ev = self.rel_ev[end - 1];
                let mut start = end;
                while start > 0 && self.rel_ev[start - 1] == ev {
                    start -= 1;
                }
                if ev_keep[ev as usize] {
                    // Backwards, so the last relation to an object wins.
                    for k in (start..end).rev() {
                        let ob = rel_ob[k];
                        if ob >= 0 && seen_at[ob as usize] != ev {
                            seen_at[ob as usize] = ev;
                            keep[k] = true;
                        }
                    }
                }
                end = start;
            }
            Some(keep.iter().enumerate().filter(|(_, &k)| k).map(|(i, _)| i as i64).collect())
        } else {
            None
        };
        d.set_item("rel_rows", rel_rows.map(|v| v.into_pyarray(py)))?;
        // With the times as numbers nobody reads their text: the strs are
        // not made (two million of them on the Age of Empires log).
        let time_text = ev_time_ns.is_none();
        d.set_item("ev_time_ns", ev_time_ns.map(|v| v.into_pyarray(py)))?;
        d.set_item("ev_keep", ev_keep.into_pyarray(py))?;
        d.set_item("ob_keep", ob_keep.into_pyarray(py))?;
        d.set_item("rel_ob", rel_ob.into_pyarray(py))?;
        let mut s = PyStrings { py, strs: self.strs, made: (0..n).map(|_| None).collect() };
        d.set_item("ev_id", s.column(self.ev_id))?;
        d.set_item("ev_type", s.column(self.ev_type))?;
        d.set_item("ev_time", time_text.then(|| s.column(self.ev_time)))?;
        d.set_item("ev_attr_idx", self.ev_attr_idx.into_pyarray(py))?;
        // Attribute names as codes into a short list, in order of first
        // appearance: what the Python side would otherwise work out by
        // hashing one str per attribute value.
        let (codes, names) = s.coded(self.ev_attr_name);
        d.set_item("ev_attr_name", codes.into_pyarray(py))?;
        d.set_item("ev_attr_names", names)?;
        d.set_item("ev_attr_val", s.values(self.ev_attr_val))?;
        d.set_item("ob_id", s.column(self.ob_id))?;
        d.set_item("ob_type", s.column(self.ob_type))?;
        d.set_item("ob_attr_idx", self.ob_attr_idx.into_pyarray(py))?;
        let (codes, names) = s.coded(self.ob_attr_name);
        d.set_item("ob_attr_name", codes.into_pyarray(py))?;
        d.set_item("ob_attr_names", names)?;
        d.set_item("ob_attr_val", s.values(self.ob_attr_val))?;
        d.set_item("ob_attr_time", s.optional(self.ob_attr_time))?;
        d.set_item("ob_attr_change", self.ob_attr_change.into_pyarray(py))?;
        d.set_item("rel_ev", self.rel_ev.into_pyarray(py))?;
        d.set_item("rel_oid", s.column(self.rel_oid))?;
        d.set_item("rel_q", s.column(self.rel_q))?;
        d.set_item("o2o_src", self.o2o_src.into_pyarray(py))?;
        d.set_item("o2o_tgt", s.column(self.o2o_tgt))?;
        d.set_item("o2o_q", s.column(self.o2o_q))?;
        d.set_item("attr_types", self.attr_types)?;
        d.set_item("version", self.version)?;
        let g = PyDict::new(py);
        if let Some(Value::Object(m)) = &self.globals {
            for (k, v) in m {
                g.set_item(k, json_to_py(py, v)?)?;
            }
        }
        d.set_item("globals", g)?;
        Ok(d)
    }
}

fn json_to_py(py: Python<'_>, v: &Value) -> PyResult<PyObject> {
    Ok(match v {
        Value::Array(xs) => {
            let l = PyList::empty(py);
            for x in xs {
                l.append(json_to_py(py, x)?)?;
            }
            l.into_any().unbind()
        }
        Value::Object(m) => {
            let d = PyDict::new(py);
            for (k, x) in m {
                d.set_item(k, json_to_py(py, x)?)?;
            }
            d.into_any().unbind()
        }
        other => Val::from_json(other.clone()).to_py(py),
    })
}

// ── JSON ────────────────────────────────────────────────────────────

/// A JSON object read as an ordered list of (key, value): OCEL 1.0 keys
/// events and objects by id, and file order matters.
struct Ordered<T>(Vec<(String, T)>);

impl<'de, T: Deserialize<'de>> Deserialize<'de> for Ordered<T> {
    fn deserialize<D: Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        struct V<T>(std::marker::PhantomData<T>);
        impl<'de, T: Deserialize<'de>> Visitor<'de> for V<T> {
            type Value = Ordered<T>;
            fn expecting(&self, f: &mut fmt::Formatter) -> fmt::Result {
                f.write_str("a JSON object")
            }
            fn visit_map<A: MapAccess<'de>>(self, mut m: A) -> Result<Self::Value, A::Error> {
                let mut out = Vec::new();
                while let Some((k, v)) = m.next_entry::<String, T>()? {
                    out.push((k, v));
                }
                Ok(Ordered(out))
            }
        }
        d.deserialize_map(V(std::marker::PhantomData))
    }
}

/// A string of the file as a symbol: what `de_id` reads (a string, or a
/// number or other value as its JSON text, null as ""), interned without
/// making a String when it is a plain string.
#[derive(Clone, Copy)]
pub struct Sym(u32);

struct SymVisitor;

impl<'de> Visitor<'de> for SymVisitor {
    type Value = Sym;
    fn expecting(&self, f: &mut fmt::Formatter) -> fmt::Result {
        f.write_str("a JSON value")
    }
    fn visit_str<E: serde::de::Error>(self, v: &str) -> Result<Sym, E> {
        Ok(Sym(sym(v)))
    }
    fn visit_unit<E: serde::de::Error>(self) -> Result<Sym, E> {
        Ok(Sym(sym("")))
    }
    fn visit_bool<E: serde::de::Error>(self, v: bool) -> Result<Sym, E> {
        Ok(Sym(sym(&Value::from(v).to_string())))
    }
    fn visit_i64<E: serde::de::Error>(self, v: i64) -> Result<Sym, E> {
        Ok(Sym(sym(&Value::from(v).to_string())))
    }
    fn visit_u64<E: serde::de::Error>(self, v: u64) -> Result<Sym, E> {
        Ok(Sym(sym(&Value::from(v).to_string())))
    }
    fn visit_f64<E: serde::de::Error>(self, v: f64) -> Result<Sym, E> {
        Ok(Sym(sym(&Value::from(v).to_string())))
    }
    fn visit_seq<A: serde::de::SeqAccess<'de>>(self, a: A) -> Result<Sym, A::Error> {
        let v = Value::deserialize(serde::de::value::SeqAccessDeserializer::new(a))?;
        Ok(Sym(sym(&v.to_string())))
    }
    fn visit_map<A: MapAccess<'de>>(self, a: A) -> Result<Sym, A::Error> {
        let v = Value::deserialize(serde::de::value::MapAccessDeserializer::new(a))?;
        Ok(Sym(sym(&v.to_string())))
    }
}

impl<'de> Deserialize<'de> for Sym {
    fn deserialize<D: Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        d.deserialize_any(SymVisitor)
    }
}

/// A string that must be a string (or null, read as missing).
struct StrictSym(Option<Sym>);

impl<'de> Deserialize<'de> for StrictSym {
    fn deserialize<D: Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        struct V;
        impl<'de> Visitor<'de> for V {
            type Value = StrictSym;
            fn expecting(&self, f: &mut fmt::Formatter) -> fmt::Result {
                f.write_str("a string")
            }
            fn visit_str<E: serde::de::Error>(self, v: &str) -> Result<StrictSym, E> {
                Ok(StrictSym(Some(Sym(sym(v)))))
            }
            fn visit_unit<E: serde::de::Error>(self) -> Result<StrictSym, E> {
                Ok(StrictSym(None))
            }
            fn visit_none<E: serde::de::Error>(self) -> Result<StrictSym, E> {
                Ok(StrictSym(None))
            }
            fn visit_some<D2: Deserializer<'de>>(self, d: D2) -> Result<StrictSym, D2::Error> {
                d.deserialize_str(V)
            }
        }
        d.deserialize_option(V)
    }
}

/// An attribute value as `Val::from_json` reads it, text interned.
struct CellDe(Cell);

impl Default for CellDe {
    fn default() -> Self {
        CellDe(Cell::Null)
    }
}

impl<'de> Deserialize<'de> for CellDe {
    fn deserialize<D: Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        struct V;
        impl<'de> Visitor<'de> for V {
            type Value = CellDe;
            fn expecting(&self, f: &mut fmt::Formatter) -> fmt::Result {
                f.write_str("a JSON value")
            }
            fn visit_str<E: serde::de::Error>(self, v: &str) -> Result<CellDe, E> {
                Ok(CellDe(Cell::Text(sym(v))))
            }
            fn visit_unit<E: serde::de::Error>(self) -> Result<CellDe, E> {
                Ok(CellDe(Cell::Null))
            }
            fn visit_bool<E: serde::de::Error>(self, v: bool) -> Result<CellDe, E> {
                Ok(CellDe(Cell::Bool(v)))
            }
            fn visit_i64<E: serde::de::Error>(self, v: i64) -> Result<CellDe, E> {
                Ok(CellDe(Cell::Int(v)))
            }
            fn visit_u64<E: serde::de::Error>(self, v: u64) -> Result<CellDe, E> {
                Ok(CellDe(match i64::try_from(v) {
                    Ok(i) => Cell::Int(i),
                    Err(_) => Cell::Float(v as f64),
                }))
            }
            fn visit_f64<E: serde::de::Error>(self, v: f64) -> Result<CellDe, E> {
                Ok(CellDe(Cell::Float(v)))
            }
            fn visit_seq<A: serde::de::SeqAccess<'de>>(self, a: A) -> Result<CellDe, A::Error> {
                let v = Value::deserialize(serde::de::value::SeqAccessDeserializer::new(a))?;
                Ok(CellDe(Cell::Text(sym(&v.to_string()))))
            }
            fn visit_map<A: MapAccess<'de>>(self, a: A) -> Result<CellDe, A::Error> {
                let v = Value::deserialize(serde::de::value::MapAccessDeserializer::new(a))?;
                Ok(CellDe(Cell::Text(sym(&v.to_string()))))
            }
        }
        d.deserialize_any(V)
    }
}

fn empty_sym() -> Sym {
    Sym(sym(""))
}

/// Ids are strings in the standard, but some exporters write numbers.
fn de_id<'de, D: Deserializer<'de>>(d: D) -> Result<String, D::Error> {
    Ok(match Value::deserialize(d)? {
        Value::String(s) => s,
        Value::Null => String::new(),
        other => other.to_string(),
    })
}

fn de_opt_str<'de, D: Deserializer<'de>>(d: D) -> Result<String, D::Error> {
    de_id(d)
}

#[derive(Deserialize)]
struct AttrDecl {
    #[serde(deserialize_with = "de_id")]
    name: String,
    #[serde(rename = "type", default, deserialize_with = "de_opt_str")]
    typ: String,
}

#[derive(Deserialize)]
struct TypeDecl {
    #[serde(default)]
    attributes: Vec<AttrDecl>,
}

#[derive(Deserialize)]
struct Rel2 {
    #[serde(rename = "objectId")]
    object_id: Sym,
    #[serde(default = "empty_sym")]
    qualifier: Sym,
}

#[derive(Deserialize)]
struct EvAttr2 {
    name: Sym,
    #[serde(default)]
    value: CellDe,
}

#[derive(Deserialize)]
struct Ev2 {
    id: Sym,
    #[serde(rename = "type")]
    typ: Sym,
    time: Sym,
    #[serde(default)]
    attributes: Option<Vec<EvAttr2>>,
    #[serde(default)]
    relationships: Option<Vec<Rel2>>,
}

#[derive(Deserialize)]
struct ObAttr2 {
    name: Sym,
    #[serde(default)]
    value: CellDe,
    #[serde(default)]
    time: Option<StrictSym>,
}

#[derive(Deserialize)]
struct Ob2 {
    id: Sym,
    #[serde(rename = "type")]
    typ: Sym,
    #[serde(default)]
    attributes: Option<Vec<ObAttr2>>,
    #[serde(default)]
    relationships: Option<Vec<Rel2>>,
}

/// pm4py's extension of OCEL 1.0 JSON: qualified relations.
#[derive(Deserialize)]
struct TypedRel1 {
    #[serde(rename = "ocel:oid", deserialize_with = "de_id")]
    oid: String,
    #[serde(rename = "ocel:qualifier", default, deserialize_with = "de_opt_str")]
    qualifier: String,
}

#[derive(Deserialize)]
struct Ev1 {
    #[serde(rename = "ocel:activity", deserialize_with = "de_id")]
    activity: String,
    #[serde(rename = "ocel:timestamp", deserialize_with = "de_id")]
    timestamp: String,
    #[serde(rename = "ocel:omap", default)]
    omap: Vec<Value>,
    #[serde(rename = "ocel:vmap", default)]
    vmap: Option<Ordered<Value>>,
    #[serde(rename = "ocel:typedOmap", default)]
    typed_omap: Option<Vec<TypedRel1>>,
}

#[derive(Deserialize)]
struct Ob1 {
    #[serde(rename = "ocel:type", deserialize_with = "de_id")]
    typ: String,
    #[serde(rename = "ocel:ovmap", default)]
    ovmap: Option<Ordered<Value>>,
    #[serde(rename = "ocel:o2o", default)]
    o2o: Option<Vec<TypedRel1>>,
}

#[derive(Deserialize)]
struct Root {
    #[serde(rename = "objectTypes", default)]
    object_types: Option<Vec<TypeDecl>>,
    #[serde(rename = "eventTypes", default)]
    event_types: Option<Vec<TypeDecl>>,
    #[serde(default)]
    events: Option<Vec<Ev2>>,
    #[serde(default)]
    objects: Option<Vec<Ob2>>,
    #[serde(rename = "ocel:events", default)]
    events1: Option<Ordered<Ev1>>,
    #[serde(rename = "ocel:objects", default)]
    objects1: Option<Ordered<Ob1>>,
    #[serde(rename = "ocel:global-log", default)]
    global_log: Option<Value>,
    #[serde(rename = "ocel:global-event", default)]
    global_event: Option<Value>,
    #[serde(rename = "ocel:global-object", default)]
    global_object: Option<Value>,
    #[serde(rename = "ocel:objectTypes", default)]
    object_types1: Option<Ordered<Ordered<Value>>>,
    #[serde(rename = "ocel:eventTypes", default)]
    event_types1: Option<Ordered<Ordered<Value>>>,
    #[serde(rename = "ocel:objectChanges", default)]
    object_changes1: Option<Vec<serde_json::Map<String, Value>>>,
}

fn value_id(v: &Value) -> String {
    match v {
        Value::String(s) => s.clone(),
        other => other.to_string(),
    }
}

/// The object and event rows of one OCEL 2.0 element, straight into the
/// columns.
fn push_object(raw: &mut Raw, ob: Ob2) {
    let i = raw.ob_id.len() as i64;
    raw.ob_id.push_sym(ob.id);
    raw.ob_type.push_sym(ob.typ);
    for a in ob.attributes.unwrap_or_default() {
        raw.ob_attr_idx.push(i);
        raw.ob_attr_name.push_sym(a.name);
        raw.ob_attr_val.push_cell(a.value.0);
        raw.ob_attr_time.push_sym(a.time.and_then(|t| t.0));
        raw.ob_attr_change.push(false);
    }
    for r in ob.relationships.unwrap_or_default() {
        raw.o2o_src.push(i);
        raw.o2o_tgt.push_sym(r.object_id);
        raw.o2o_q.push_sym(r.qualifier);
    }
}

fn push_event(raw: &mut Raw, ev: Ev2) {
    let i = raw.ev_id.len() as i64;
    raw.ev_id.push_sym(ev.id);
    raw.ev_type.push_sym(ev.typ);
    raw.ev_time.push_sym(ev.time);
    for a in ev.attributes.unwrap_or_default() {
        raw.ev_attr_idx.push(i);
        raw.ev_attr_name.push_sym(a.name);
        raw.ev_attr_val.push_cell(a.value.0);
    }
    for r in ev.relationships.unwrap_or_default() {
        raw.rel_ev.push(i);
        raw.rel_oid.push_sym(r.object_id);
        raw.rel_q.push_sym(r.qualifier);
    }
}

/// A file read a stretch at a time: the bytes from the current position
/// on, refilled when a value runs past what is loaded and trimmed behind
/// the position, so memory stays at one stretch however big the file is.
struct Window {
    file: std::fs::File,
    buf: Vec<u8>,
    eof: bool,
    stretch: usize,
    /// Where `buf[0]` is in the file.
    base: u64,
}

const STRETCH: usize = 16 << 20;

impl Window {
    /// Load more of the file; false at its end.
    fn more(&mut self) -> bool {
        use std::io::Read;
        if self.eof {
            return false;
        }
        // read_to_end fills spare capacity without zeroing it first. A
        // read error ends the file here, as a short read would.
        let old = self.buf.len();
        let want = self.stretch.max(old);
        self.buf.reserve(want);
        let got = (&mut self.file).take(want as u64).read_to_end(&mut self.buf);
        if !matches!(got, Ok(n) if n == want) {
            self.eof = true;
        }
        self.buf.len() > old
    }

    fn byte(&mut self, i: usize) -> Option<u8> {
        while i >= self.buf.len() {
            if !self.more() {
                return None;
            }
        }
        Some(self.buf[i])
    }

    fn skip_ws(&mut self, mut i: usize) -> usize {
        while matches!(self.byte(i), Some(b' ' | b'\n' | b'\t' | b'\r')) {
            i += 1;
        }
        i
    }

    /// One value of type T starting at `at` (which must be `{`, `[` or
    /// `"`) and the position after it. A value cut off by the end of what
    /// is loaded is tried again with more loaded.
    fn value<T: serde::de::DeserializeOwned>(&mut self, at: usize) -> Option<(T, usize)> {
        if !matches!(self.byte(at), Some(b'{' | b'[' | b'"')) {
            return None;
        }
        loop {
            let mut it = serde_json::Deserializer::from_slice(&self.buf[at..]).into_iter::<T>();
            match it.next() {
                Some(Ok(v)) => return Some((v, at + it.byte_offset())),
                _ if self.more() => {}
                _ => return None,
            }
        }
    }

    /// Skip a value of any kind.
    fn skip_value(&mut self, at: usize) -> Option<usize> {
        match self.byte(at)? {
            b'{' | b'[' | b'"' => self.value::<serde::de::IgnoredAny>(at).map(|(_, end)| end),
            _ => {
                // A number or a literal: up to the next delimiter.
                let mut end = at;
                while !matches!(self.byte(end)?, b',' | b'}' | b']' | b' ' | b'\n' | b'\t' | b'\r') {
                    end += 1;
                }
                let text = std::str::from_utf8(&self.buf[at..end]).ok()?;
                serde_json::from_str::<serde::de::IgnoredAny>(text).ok()?;
                Some(end)
            }
        }
    }

    fn is_null(&mut self, at: usize) -> bool {
        (0..4).all(|k| self.byte(at + k) == Some(b"null"[k]))
    }

    /// Forget everything before `at`; returns the new index of `at`.
    fn trim(&mut self, at: usize) -> usize {
        if at < self.stretch {
            return at;
        }
        self.buf.drain(..at);
        self.base += at as u64;
        0
    }

    /// Start again at byte `at` of the file.
    fn seek(&mut self, at: u64) -> bool {
        use std::io::Seek;
        self.buf.clear();
        self.eof = false;
        self.base = at;
        self.file.seek(std::io::SeekFrom::Start(at)).is_ok()
    }

    /// The last place after `from` in what is loaded where one element of
    /// an array of objects may end and the next begin: a `{` that follows
    /// `}` and a comma. It may also be inside a nested value; whoever cuts
    /// here has to check that the pieces fit. Only what is before `upto` is
    /// looked at, so pieces stay small.
    fn last_cut(&self, from: usize, upto: usize) -> Option<usize> {
        let b = &self.buf;
        let mut end = b.len().min(upto);
        for _ in 0..4096 {
            let at = from + 1 + memchr::memrchr(b'{', b.get(from + 1..end)?)?;
            let mut k = at;
            let mut back = |k: &mut usize| {
                while *k > from && matches!(b[*k - 1], b' ' | b'\n' | b'\t' | b'\r') {
                    *k -= 1;
                }
                (*k > from).then(|| b[*k - 1])
            };
            // Relationships and attributes are arrays of objects too, so
            // `},{` alone is mostly not an element boundary. Events and
            // objects are written with their id first; theirs are the
            // cuts taken. (A file that orders its keys otherwise is read
            // without cuts, on one core.)
            let mut key = at + 1;
            while matches!(b.get(key), Some(b' ' | b'\n' | b'\t' | b'\r')) {
                key += 1;
            }
            if b.get(key..key + 4) == Some(b"\"id\"".as_slice()) && back(&mut k) == Some(b',') {
                k -= 1;
                if back(&mut k) == Some(b'}') {
                    return Some(at);
                }
            }
            end = at;
        }
        None
    }
}

enum Elements {
    Events(Vec<Ev2>),
    Objects(Vec<Ob2>),
}

/// What a core made of a piece of an array.
enum Piece {
    /// The piece's rows as columns, numbered from zero, with the symbol
    /// ids of the log's shared table. `stop` is where, in the piece,
    /// something other than a comma followed an element (the array ends
    /// there, or the cut was not between two elements); None when the
    /// elements fill the piece exactly.
    Parsed { rows: Raw, stop: Option<usize> },
    /// Not a run of elements at all.
    Bad,
}

/// Parse the elements in `bytes`, with a symbol table of its own, and
/// turn them into columns on this core.
fn parse_piece(bytes: &[u8], events: bool, shared: &SharedSymbols) -> Piece {
    fn ws(b: &[u8], mut i: usize) -> usize {
        while matches!(b.get(i), Some(b' ' | b'\n' | b'\t' | b'\r')) {
            i += 1;
        }
        i
    }
    // The thread may be using its table for something else: set it aside.
    let saved = SYMBOLS.with(|t| std::mem::take(&mut *t.borrow_mut()));
    let mut evs: Vec<Ev2> = Vec::new();
    let mut obs: Vec<Ob2> = Vec::new();
    let mut pos = ws(bytes, 0);
    let mut stop = None;
    let mut bad = false;
    while pos < bytes.len() {
        if bytes[pos] != b'{' {
            bad = true;
            break;
        }
        let end = if events {
            let mut it = serde_json::Deserializer::from_slice(&bytes[pos..]).into_iter::<Ev2>();
            match it.next() {
                Some(Ok(v)) => {
                    evs.push(v);
                    pos + it.byte_offset()
                }
                _ => {
                    bad = true;
                    break;
                }
            }
        } else {
            let mut it = serde_json::Deserializer::from_slice(&bytes[pos..]).into_iter::<Ob2>();
            match it.next() {
                Some(Ok(v)) => {
                    obs.push(v);
                    pos + it.byte_offset()
                }
                _ => {
                    bad = true;
                    break;
                }
            }
        };
        pos = ws(bytes, end);
        match bytes.get(pos) {
            Some(b',') => pos = ws(bytes, pos + 1),
            Some(_) => {
                stop = Some(pos);
                break;
            }
            None => {
                // A piece ends after a comma; ending on an element means
                // the cut was wrong.
                bad = true;
            }
        }
    }
    let strs = SYMBOLS.with(|t| std::mem::replace(&mut *t.borrow_mut(), saved).take());
    if bad {
        return Piece::Bad;
    }
    let map: Vec<u32> = strs.into_iter().map(|s| shared.id_box(s)).collect();
    let mut rows = Raw::default();
    add_elements(&mut rows, if events { Elements::Events(evs) } else { Elements::Objects(obs) }, &map);
    Piece::Parsed { rows, stop }
}

fn remap_rels(rels: &mut Option<Vec<Rel2>>, map: &[u32]) {
    for r in rels.iter_mut().flatten() {
        r.object_id.0 = map[r.object_id.0 as usize];
        r.qualifier.0 = map[r.qualifier.0 as usize];
    }
}

/// Add elements to the columns, their symbols renumbered by `map`.
fn add_elements(raw: &mut Raw, elements: Elements, map: &[u32]) {
    let cell = |c: &mut CellDe| {
        if let Cell::Text(id) = &mut c.0 {
            *id = map[*id as usize];
        }
    };
    match elements {
        Elements::Events(evs) => {
            for mut ev in evs {
                ev.id.0 = map[ev.id.0 as usize];
                ev.typ.0 = map[ev.typ.0 as usize];
                ev.time.0 = map[ev.time.0 as usize];
                for a in ev.attributes.iter_mut().flatten() {
                    a.name.0 = map[a.name.0 as usize];
                    cell(&mut a.value);
                }
                remap_rels(&mut ev.relationships, map);
                push_event(raw, ev);
            }
        }
        Elements::Objects(obs) => {
            for mut ob in obs {
                ob.id.0 = map[ob.id.0 as usize];
                ob.typ.0 = map[ob.typ.0 as usize];
                for a in ob.attributes.iter_mut().flatten() {
                    a.name.0 = map[a.name.0 as usize];
                    cell(&mut a.value);
                    if let Some(StrictSym(Some(t))) = &mut a.time {
                        t.0 = map[t.0 as usize];
                    }
                }
                remap_rels(&mut ob.relationships, map);
                push_object(raw, ob);
            }
        }
    }
}

/// An OCEL 2.0 JSON file read one event and one object at a time.
///
/// The plain route (`parse_json_whole`) loads the file and turns all of it
/// into structs before the columns are filled: the file and a second form
/// of it in memory at once, 2.4 GB for a 1.5 GB log. This walks the
/// top-level object itself, hands each element of `events` and `objects`
/// to serde on its own, and keeps only a stretch of the file loaded.
///
/// It handles the shape every writer produces. Anything else (OCEL 1.0
/// keys, a repeated key, `events` that is not an array of objects, an
/// element serde refuses, text after the document) returns None, and the
/// caller parses the file the plain way, which gives the right result or
/// the right error for those.
fn parse_json_stream(path: &str, stretch: usize) -> Option<Raw> {
    let file = std::fs::File::open(path).ok()?;
    let stretch = stretch.clamp(1, 64 << 20);
    // The elements of `events` and `objects` are parsed in pieces on all
    // cores. A piece is cut where one element seems to end and the next to
    // begin; whether it was is known once the piece is parsed (see Piece).
    let piece_bytes = (stretch / 8).clamp(1, 2 << 20);
    // The log's strings: every core adds the ones of its pieces.
    let shared = SharedSymbols::new();
    let result = rayon::scope(|scope| {
        // This thread parses the elements no piece covers, with its own
        // table like any piece; whatever that held is set aside.
        let saved = SYMBOLS.with(|t| std::mem::take(&mut *t.borrow_mut()));
        let result = stream_document(scope, file, stretch, piece_bytes, &shared);
        SYMBOLS.with(|t| *t.borrow_mut() = saved);
        result
    });
    result.map(|mut raw| {
        raw.strs = Strs::pack(shared.finish());
        raw
    })
}

/// The elements this thread parsed itself (`one`), added to the columns.
/// Its table is piece-local like any other: `known` holds the shared id of
/// each of its strings so far, and the table starts over now and then so a
/// file read without cuts does not keep every string twice.
fn add_own(raw: &mut Raw, one: Elements, known: &mut Vec<u32>, shared: &SharedSymbols) {
    SYMBOLS.with(|t| {
        let mut t = t.borrow_mut();
        for s in &t.strs[known.len()..] {
            known.push(shared.id(s));
        }
        add_elements(raw, one, known);
        if t.strs.len() > 1 << 16 {
            t.take();
            known.clear();
        }
    });
}

fn stream_document<'s>(
    scope: &rayon::Scope<'s>,
    file: std::fs::File,
    stretch: usize,
    piece_bytes: usize,
    shared: &'s SharedSymbols,
) -> Option<Raw> {
    use std::sync::atomic::{AtomicUsize, Ordering};
    use std::sync::{mpsc, Arc};

    let mut w = Window { file, buf: Vec::new(), eof: false, stretch, base: 0 };
    let mut raw = Raw::default();
    let mut known: Vec<u32> = Vec::new();
    let mut object_types: Option<Vec<TypeDecl>> = None;
    let mut event_types: Option<Vec<TypeDecl>> = None;
    let (mut saw_events, mut saw_objects) = (false, false);
    let mut seen: Vec<String> = Vec::new();
    let in_flight = Arc::new(AtomicUsize::new(0));
    let max_in_flight = 2 * rayon::current_num_threads().max(1);
    let mut i = w.skip_ws(0);
    if w.byte(i) != Some(b'{') {
        return None;
    }
    i = w.skip_ws(i + 1);
    if w.byte(i) == Some(b'}') {
        return None;
    }
    loop {
        let (key, after) = w.value::<String>(i)?;
        if seen.contains(&key) || key.starts_with("ocel:") {
            return None;
        }
        i = w.skip_ws(after);
        if w.byte(i) != Some(b':') {
            return None;
        }
        i = w.skip_ws(i + 1);
        match key.as_str() {
            "events" | "objects" if !w.is_null(i) => {
                if w.byte(i) != Some(b'[') {
                    return None;
                }
                i = w.skip_ws(i + 1);
                let events = key == "events";
                // True right after an element: a comma or the closing
                // bracket comes next.
                let mut after_element = false;
                if w.byte(i) == Some(b']') {
                    i += 1;
                } else {
                    // Pieces, on the other cores, for as long as cuts are found.
                    let (done, ready) = mpsc::channel::<(usize, Piece)>();
                    let mut starts: Vec<u64> = Vec::new(); // where each piece is in the file
                    let mut waiting: Vec<(usize, Piece)> = Vec::new();
                    let mut added = 0usize;
                    let mut stop_at: Option<u64> = None;
                    let mut cutting = true;
                    // Pieces cut but not yet added to the columns are held
                    // to about one per core: parsing is faster than adding,
                    // and parsed pieces would pile up in memory otherwise.
                    let cap = rayon::current_num_threads().max(2);
                    while cutting || added < starts.len() {
                        if cutting && starts.len() - added < cap {
                            while w.buf.len() < i + piece_bytes && w.more() {}
                            match w.last_cut(i, i + 2 * piece_bytes) {
                                Some(cut) if stop_at.is_none() => {
                                    let piece = w.buf[i..cut].to_vec();
                                    let id = starts.len();
                                    starts.push(w.base + i as u64);
                                    if in_flight.load(Ordering::Relaxed) >= max_in_flight {
                                        let _ = done.send((id, parse_piece(&piece, events, shared)));
                                    } else {
                                        in_flight.fetch_add(1, Ordering::Relaxed);
                                        let (done, in_flight) = (done.clone(), in_flight.clone());
                                        scope.spawn(move |_| {
                                            let _ = done.send((id, parse_piece(&piece, events, shared)));
                                            in_flight.fetch_sub(1, Ordering::Relaxed);
                                        });
                                    }
                                    i = w.trim(cut);
                                }
                                _ => cutting = false,
                            }
                        }
                        // Take what is ready, in order; once cutting is
                        // over, wait for the rest.
                        loop {
                            match ready.try_recv() {
                                Ok(p) => waiting.push(p),
                                Err(_) if (cutting && starts.len() - added < cap) || added == starts.len() => break,
                                Err(_) => {
                                    if !waiting.iter().any(|p| p.0 == added) {
                                        if !matches!(rayon::yield_now(), Some(rayon::Yield::Executed)) {
                                            std::thread::yield_now();
                                        }
                                        continue;
                                    }
                                }
                            }
                            while let Some(k) = waiting.iter().position(|p| p.0 == added) {
                                let (id, piece) = waiting.swap_remove(k);
                                added += 1;
                                if stop_at.is_some() {
                                    continue; // cut after the array had ended: not part of it
                                }
                                match piece {
                                    Piece::Bad => return None,
                                    Piece::Parsed { rows, stop } => {
                                        raw.append(rows);
                                        if let Some(at) = stop {
                                            stop_at = Some(starts[id] + at as u64);
                                            cutting = false;
                                        }
                                    }
                                }
                            }
                        }
                    }
                    if let Some(at) = stop_at {
                        // The array ended inside a piece: go back to where.
                        if !w.seek(at) {
                            return None;
                        }
                        i = 0;
                        after_element = true;
                    }
                    // The rest of the array, one element at a time.
                    loop {
                        if after_element {
                            i = w.skip_ws(i);
                            match w.byte(i)? {
                                b',' => i = w.skip_ws(i + 1),
                                b']' => {
                                    i += 1;
                                    break;
                                }
                                _ => return None,
                            }
                        }
                        if w.byte(i) != Some(b'{') {
                            return None;
                        }
                        if events {
                            let (ev, end) = w.value::<Ev2>(i)?;
                            add_own(&mut raw, Elements::Events(vec![ev]), &mut known, shared);
                            i = end;
                        } else {
                            let (ob, end) = w.value::<Ob2>(i)?;
                            add_own(&mut raw, Elements::Objects(vec![ob]), &mut known, shared);
                            i = end;
                        }
                        i = w.trim(i);
                        after_element = true;
                    }
                }
                if events {
                    saw_events = true;
                } else {
                    saw_objects = true;
                }
            }
            "objectTypes" | "eventTypes" if !w.is_null(i) => {
                let (decls, end) = w.value::<Vec<TypeDecl>>(i)?;
                if key == "objectTypes" {
                    object_types = Some(decls);
                } else {
                    event_types = Some(decls);
                }
                i = end;
            }
            _ => i = w.skip_value(i)?,
        }
        seen.push(key);
        i = w.skip_ws(i);
        match w.byte(i)? {
            b',' => i = w.skip_ws(i + 1),
            b'}' => {
                i += 1;
                break;
            }
            _ => return None,
        }
    }
    i = w.skip_ws(i);
    if w.byte(i).is_some() || !(saw_events || saw_objects) {
        return None;
    }
    raw.version = "2.0";
    for (scope, decls) in [("object", &object_types), ("event", &event_types)] {
        for t in decls.iter().flatten() {
            for a in &t.attributes {
                raw.attr_types.push((scope.to_string(), a.name.clone(), a.typ.clone()));
            }
        }
    }
    Some(raw)
}

pub fn parse_json(bytes: &[u8]) -> Result<Raw, String> {
    parse_json_whole(bytes)
}

fn parse_json_whole(bytes: &[u8]) -> Result<Raw, String> {
    let root: Root = serde_json::from_slice(bytes).map_err(|e| format!("invalid OCEL JSON: {e}"))?;
    let mut raw = Raw::default();
    if root.events.is_some() || root.objects.is_some() {
        raw.version = "2.0";
        for (scope, decls) in [("object", &root.object_types), ("event", &root.event_types)] {
            for t in decls.iter().flatten() {
                for a in &t.attributes {
                    raw.attr_types.push((scope.to_string(), a.name.clone(), a.typ.clone()));
                }
            }
        }
        for ob in root.objects.unwrap_or_default() {
            push_object(&mut raw, ob);
        }
        for ev in root.events.unwrap_or_default() {
            push_event(&mut raw, ev);
        }
        return Ok(raw);
    }
    if root.events1.is_none() && root.objects1.is_none() {
        return Err("the JSON file is not an OCEL log (no events or objects)".into());
    }
    raw.version = "1.0";
    let mut g = serde_json::Map::new();
    for (k, v) in [
        ("ocel:global-log", root.global_log),
        ("ocel:global-event", root.global_event),
        ("ocel:global-object", root.global_object),
    ] {
        if let Some(v) = v {
            g.insert(k.to_string(), v);
        }
    }
    raw.globals = Some(Value::Object(g));
    for (scope, decls) in [("object", root.object_types1), ("event", root.event_types1)] {
        for (_, attrs) in decls.map(|d| d.0).unwrap_or_default() {
            for (name, typ) in attrs.0 {
                if let Value::String(t) = typ {
                    raw.attr_types.push((scope.to_string(), name, t));
                }
            }
        }
    }
    for (i, (oid, ob)) in root.objects1.map(|o| o.0).unwrap_or_default().into_iter().enumerate() {
        raw.ob_id.push(oid);
        raw.ob_type.push(ob.typ);
        for (k, v) in ob.ovmap.map(|m| m.0).unwrap_or_default() {
            raw.ob_attr_idx.push(i as i64);
            raw.ob_attr_name.push(k);
            raw.ob_attr_val.push(Val::from_json(v));
            raw.ob_attr_time.push(None);
            raw.ob_attr_change.push(false);
        }
        for r in ob.o2o.unwrap_or_default() {
            raw.o2o_src.push(i as i64);
            raw.o2o_tgt.push(r.oid);
            raw.o2o_q.push(r.qualifier);
        }
    }
    if let Some(changes) = root.object_changes1 {
        // Later entries for the same id replace earlier ones, so the last wins.
        let pos: rustc_hash::FxHashMap<u32, usize> =
            raw.ob_id.0.iter().enumerate().map(|(i, &id)| (id, i)).collect();
        let mut add = Vec::new();
        for mut ch in changes {
            let oid = ch.get("ocel:oid").map(value_id).unwrap_or_default();
            let field = ch.get("ocel:field").map(value_id).unwrap_or_default();
            let time = ch.get("ocel:timestamp").map(value_id);
            let Some(&i) = pos.get(&sym(&oid)) else { continue };
            let v = ch.remove(&field).unwrap_or(Value::Null);
            add.push((i, field, v, time));
        }
        for (i, field, v, time) in add {
            raw.ob_attr_idx.push(i as i64);
            raw.ob_attr_name.push(field);
            raw.ob_attr_val.push(Val::from_json(v));
            raw.ob_attr_time.push(time);
            raw.ob_attr_change.push(true);
        }
    }
    for (i, (eid, ev)) in root.events1.map(|o| o.0).unwrap_or_default().into_iter().enumerate() {
        raw.ev_id.push(eid);
        raw.ev_type.push(ev.activity);
        raw.ev_time.push(ev.timestamp);
        for (k, v) in ev.vmap.map(|m| m.0).unwrap_or_default() {
            raw.ev_attr_idx.push(i as i64);
            raw.ev_attr_name.push(k);
            raw.ev_attr_val.push(Val::from_json(v));
        }
        if let Some(typed) = ev.typed_omap {
            for r in typed {
                raw.rel_ev.push(i as i64);
                raw.rel_oid.push(r.oid);
                raw.rel_q.push(r.qualifier);
            }
        } else {
            for o in &ev.omap {
                raw.rel_ev.push(i as i64);
                raw.rel_oid.push(value_id(o));
                raw.rel_q.push(String::new());
            }
        }
    }
    Ok(raw)
}

// ── XML ─────────────────────────────────────────────────────────────

fn attr_map(e: &quick_xml::events::BytesStart) -> Result<Vec<(String, String)>, String> {
    let mut out = Vec::new();
    for a in e.attributes() {
        let a = a.map_err(|e| format!("invalid XML attribute: {e}"))?;
        let k = String::from_utf8_lossy(a.key.as_ref()).into_owned();
        let v = a
            .unescape_value()
            .map_err(|e| format!("invalid XML attribute value: {e}"))?
            .into_owned();
        out.push((k, v));
    }
    Ok(out)
}

fn get<'a>(attrs: &'a [(String, String)], key: &str) -> Option<&'a str> {
    attrs.iter().find(|(k, _)| k == key).map(|(_, v)| v.as_str())
}

/// Strip an optional "ocel:" prefix from an OCEL 1.0 key.
fn bare(key: &str) -> &str {
    key.strip_prefix("ocel:").unwrap_or(key)
}

/// A typed OCEL 1.0 XML value element (`<float key=.. value=..>` ...).
fn typed_value(tag: &str, value: &str) -> (Val, &'static str) {
    match tag {
        "float" => (value.trim().parse::<f64>().map(Val::Float).unwrap_or(Val::Str(value.into())), "float"),
        "int" | "integer" => (
            value.trim().parse::<i64>().map(Val::Int).unwrap_or(Val::Str(value.into())),
            "integer",
        ),
        "boolean" => match value.trim().to_ascii_lowercase().as_str() {
            "true" => (Val::Bool(true), "boolean"),
            "false" => (Val::Bool(false), "boolean"),
            _ => (Val::Str(value.into()), "boolean"),
        },
        "date" => (Val::Str(value.into()), "time"),
        _ => (Val::Str(value.into()), "string"),
    }
}

pub fn parse_xml(bytes: &[u8]) -> Result<Raw, String> {
    use quick_xml::events::Event;
    use quick_xml::reader::Reader;

    let mut reader = Reader::from_reader(bytes);
    reader.config_mut().trim_text(false);
    let mut raw = Raw { version: "2.0", ..Default::default() };
    let mut stack: Vec<String> = Vec::new();
    let mut buf = Vec::new();
    let mut text = String::new();
    let mut saw_v1 = false;
    let mut seen_types: rustc_hash::FxHashSet<(String, String)> = Default::default();

    // The element being filled: 2.0 <attribute> text targets.
    enum Pending {
        None,
        EvAttr(String),
        ObAttr(String, Option<String>),
    }
    let mut pending = Pending::None;
    // Current declaration scope for <object-type>/<event-type>.
    let mut decl_scope: Option<&'static str> = None;

    loop {
        let ev = reader
            .read_event_into(&mut buf)
            .map_err(|e| format!("invalid OCEL XML at byte {}: {e}", reader.buffer_position()))?;
        match ev {
            Event::Start(ref e) | Event::Empty(ref e) => {
                let is_empty = matches!(ev, Event::Empty(_));
                let tag = String::from_utf8_lossy(e.name().as_ref()).into_owned();
                let attrs = attr_map(e)?;
                let parent = stack.last().map(|s| s.as_str()).unwrap_or("");
                let grand = if stack.len() >= 2 { stack[stack.len() - 2].as_str() } else { "" };
                match tag.as_str() {
                    "object-type" => decl_scope = Some("object"),
                    "event-type" => decl_scope = Some("event"),
                    "event" if parent == "events" => {
                        if let Some(id) = get(&attrs, "id") {
                            raw.ev_id.push(id.to_string());
                            raw.ev_type.push(get(&attrs, "type").unwrap_or("").to_string());
                            raw.ev_time.push(get(&attrs, "time").unwrap_or("").to_string());
                        } else {
                            saw_v1 = true;
                            raw.ev_id.push(String::new());
                            raw.ev_type.push(String::new());
                            raw.ev_time.push(String::new());
                        }
                    }
                    "object" if parent == "objects" && grand == "log" => {
                        if let Some(id) = get(&attrs, "id") {
                            raw.ob_id.push(id.to_string());
                            raw.ob_type.push(get(&attrs, "type").unwrap_or("").to_string());
                        } else {
                            saw_v1 = true;
                            raw.ob_id.push(String::new());
                            raw.ob_type.push(String::new());
                        }
                    }
                    "attribute" if parent == "attributes" => {
                        let name = get(&attrs, "name").unwrap_or("").to_string();
                        match grand {
                            "object-type" | "event-type" => {
                                let scope = decl_scope.unwrap_or("object");
                                let typ = get(&attrs, "type").unwrap_or("string").to_string();
                                if seen_types.insert((scope.to_string(), name.clone())) {
                                    raw.attr_types.push((scope.to_string(), name, typ));
                                }
                            }
                            "event" => pending = Pending::EvAttr(name),
                            "object" => {
                                pending =
                                    Pending::ObAttr(name, get(&attrs, "time").map(|s| s.to_string()))
                            }
                            _ => {}
                        }
                        text.clear();
                        if is_empty {
                            finish_attr(&mut raw, &mut pending, "");
                        }
                    }
                    // Some exporters write <object object-id=".."/> for a relationship.
                    "relationship" | "object"
                        if parent == "objects"
                            && (grand == "event" || grand == "object")
                            && get(&attrs, "object-id").is_some() =>
                    {
                        let oid = get(&attrs, "object-id").unwrap_or("").to_string();
                        let q = get(&attrs, "qualifier").unwrap_or("").to_string();
                        if grand == "event" && !raw.ev_id.is_empty() {
                            raw.rel_ev.push(raw.ev_id.len() as i64 - 1);
                            raw.rel_oid.push(oid);
                            raw.rel_q.push(q);
                        } else if grand == "object" && !raw.ob_id.is_empty() {
                            raw.o2o_src.push(raw.ob_id.len() as i64 - 1);
                            raw.o2o_tgt.push(oid);
                            raw.o2o_q.push(q);
                        }
                    }
                    _ => {
                        // OCEL 1.0 typed key/value elements.
                        if let (Some(key), Some(value)) = (get(&attrs, "key"), get(&attrs, "value")) {
                            v1_value(&mut raw, &stack, &tag, key, value, &mut seen_types);
                        }
                    }
                }
                if !is_empty {
                    stack.push(tag);
                }
            }
            Event::Text(t) => {
                if !matches!(pending, Pending::None) {
                    let s = t.unescape().map_err(|e| format!("invalid XML text: {e}"))?;
                    text.push_str(&s);
                }
            }
            Event::CData(t) => {
                if !matches!(pending, Pending::None) {
                    text.push_str(&String::from_utf8_lossy(&t));
                }
            }
            Event::End(_) => {
                let tag = stack.pop().unwrap_or_default();
                if tag == "attribute" && !matches!(pending, Pending::None) {
                    let t = std::mem::take(&mut text);
                    finish_attr(&mut raw, &mut pending, &t);
                }
                if tag == "object-type" || tag == "event-type" {
                    decl_scope = None;
                }
            }
            Event::Eof => break,
            _ => {}
        }
        buf.clear();
    }
    if !stack.is_empty() {
        return Err("invalid OCEL XML: the file ends inside an element".into());
    }
    if raw.ev_id.is_empty() && raw.ob_id.is_empty() {
        return Err("the XML file is not an OCEL log (no events or objects)".into());
    }
    if saw_v1 {
        raw.version = "1.0";
    }
    return Ok(raw);

    fn finish_attr(raw: &mut Raw, pending: &mut Pending, text: &str) {
        match std::mem::replace(pending, Pending::None) {
            Pending::EvAttr(name) => {
                raw.ev_attr_idx.push(raw.ev_id.len() as i64 - 1);
                raw.ev_attr_name.push(name);
                raw.ev_attr_val.push(Val::Str(text.to_string()));
            }
            Pending::ObAttr(name, time) => {
                raw.ob_attr_idx.push(raw.ob_id.len() as i64 - 1);
                raw.ob_attr_name.push(name);
                raw.ob_attr_val.push(Val::Str(text.to_string()));
                raw.ob_attr_time.push(time);
                raw.ob_attr_change.push(false);
            }
            Pending::None => {}
        }
    }
}

/// An OCEL 1.0 `<string key=".." value=".."/>` style element inside an
/// event or object. `stack` is the open elements above it.
fn v1_value(
    raw: &mut Raw,
    stack: &[String],
    tag: &str,
    key: &str,
    value: &str,
    seen: &mut rustc_hash::FxHashSet<(String, String)>,
) {
    let n = stack.len();
    let parent = stack.last().map(|s| s.as_str()).unwrap_or("");
    // Direct child of <event> or <object>: the id, type, activity, timestamp.
    if parent == "event" && n >= 2 && stack[n - 2] == "events" {
        let i = raw.ev_id.len() - 1;
        match bare(key) {
            "id" => raw.ev_id.set(i, value),
            "activity" => raw.ev_type.set(i, value),
            "timestamp" => raw.ev_time.set(i, value),
            _ => {}
        }
        return;
    }
    if parent == "object" && n >= 2 && stack[n - 2] == "objects" {
        let i = raw.ob_id.len() - 1;
        match bare(key) {
            "id" => raw.ob_id.set(i, value),
            "type" => raw.ob_type.set(i, value),
            _ => {}
        }
        return;
    }
    // Inside <list key="omap"|"vmap"|"ovmap">.
    if parent == "list" && n >= 2 {
        // The list's own key is not on the stack; find it via the element
        // above: omap entries are "object-id" strings, others are attributes.
        let owner = stack[n - 2].as_str();
        if owner == "event" && !raw.ev_id.is_empty() {
            let i = raw.ev_id.len() as i64 - 1;
            if bare(key) == "object-id" {
                raw.rel_ev.push(i);
                raw.rel_oid.push(value.to_string());
                raw.rel_q.push(String::new());
            } else {
                let (v, t) = typed_value(tag, value);
                if seen.insert(("event".into(), key.to_string())) {
                    raw.attr_types.push(("event".into(), key.to_string(), t.into()));
                }
                raw.ev_attr_idx.push(i);
                raw.ev_attr_name.push(key.to_string());
                raw.ev_attr_val.push(v);
            }
        } else if owner == "object" && !raw.ob_id.is_empty() {
            let (v, t) = typed_value(tag, value);
            if seen.insert(("object".into(), key.to_string())) {
                raw.attr_types.push(("object".into(), key.to_string(), t.into()));
            }
            raw.ob_attr_idx.push(raw.ob_id.len() as i64 - 1);
            raw.ob_attr_name.push(key.to_string());
            raw.ob_attr_val.push(v);
            raw.ob_attr_time.push(None);
            raw.ob_attr_change.push(false);
        }
    }
}

/// Read and parse a file; the file's bytes are freed before the Python
/// objects are built, so a big log doesn't hold both at once.
fn parse_file(path: &str, json: bool, stretch: usize) -> Result<Raw, String> {
    SYMBOLS.with(|t| t.borrow_mut().take());
    // OCEL 2.0 JSON in its usual shape is read a stretch at a time.
    let streamed = if json { parse_json_stream(path, stretch) } else { None };
    // The cores that parsed pieces keep what they freed; hand it back
    // before the Python columns are built.
    crate::misc::xes::release_freed_memory();
    let parsed = match streamed {
        Some(raw) => Ok(raw),
        None => {
            SYMBOLS.with(|t| t.borrow_mut().take());
            let data = std::fs::read(path).map_err(|e| format!("could not read the file: {e}"));
            data.and_then(|data| if json { parse_json(&data) } else { parse_xml(&data) })
        }
    };
    let strs = SYMBOLS.with(|t| t.borrow_mut().take());
    parsed.map(|mut raw| {
        if !strs.is_empty() || raw.strs.is_empty() {
            raw.strs = Strs::Boxes(strs); // the plain route fills this thread's table
        }
        raw
    })
}

/// `stretch_bytes` is how much of the file is loaded at a time; tests pass
/// a tiny one so that values straddle the reloads.
#[pyfunction]
#[pyo3(signature = (path, stretch_bytes=STRETCH))]
pub fn ocel_parse_json<'py>(py: Python<'py>, path: &str, stretch_bytes: usize) -> PyResult<Bound<'py, PyDict>> {
    let raw = py.allow_threads(|| parse_file(path, true, stretch_bytes)).map_err(PyValueError::new_err)?;
    raw.into_py(py)
}

#[pyfunction]
pub fn ocel_parse_xml<'py>(py: Python<'py>, path: &str) -> PyResult<Bound<'py, PyDict>> {
    let raw = py.allow_threads(|| parse_file(path, false, STRETCH)).map_err(PyValueError::new_err)?;
    raw.into_py(py)
}
