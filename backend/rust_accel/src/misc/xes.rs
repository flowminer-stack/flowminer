//! IEEE XES (1849-2016) reading and writing.
//!
//! Written against the XES standard. The reader returns one column per
//! attribute key, typed from the XES element names (`string`, `date`,
//! `int`, `float`, `boolean`, `id`, plus `list` / `container` and nested
//! attributes). Trace attributes come back as `case:<key>` columns repeated
//! on every event of the trace. quick-xml does not read DTDs, so external
//! entities are never resolved.

use numpy::{IntoPyArray, PyReadonlyArray1};
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyDict, PyList, PyTuple};
use quick_xml::events::{BytesStart, Event};
use quick_xml::reader::Reader;
use rustc_hash::FxHashMap;

// ── dates ────────────────────────────────────────────────────────────

fn days_from_civil(y: i64, m: i64, d: i64) -> i64 {
    // Howard Hinnant's days_from_civil.
    let y = if m <= 2 { y - 1 } else { y };
    let era = if y >= 0 { y } else { y - 399 } / 400;
    let yoe = y - era * 400;
    let mp = (m + 9) % 12;
    let doy = (153 * mp + 2) / 5 + d - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146097 + doe - 719468
}

fn civil_from_days(z: i64) -> (i64, i64, i64) {
    let z = z + 719468;
    let era = if z >= 0 { z } else { z - 146096 } / 146097;
    let doe = z - era * 146097;
    let yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    let y = yoe + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    (if m <= 2 { y + 1 } else { y }, m, d)
}

fn digits(s: &[u8], at: usize, n: usize) -> Option<i64> {
    if at + n > s.len() {
        return None;
    }
    let mut v = 0i64;
    for &c in &s[at..at + n] {
        if !c.is_ascii_digit() {
            return None;
        }
        v = v * 10 + (c - b'0') as i64;
    }
    Some(v)
}

/// ISO 8601 / xs:dateTime to nanoseconds since the epoch, UTC. A value
/// without an offset is read as UTC. `None` if it does not parse.
pub fn parse_datetime_ns(s: &str) -> Option<i64> {
    let b = s.trim().as_bytes();
    let year = digits(b, 0, 4)?;
    if b.get(4) != Some(&b'-') || b.get(7) != Some(&b'-') {
        return None;
    }
    let month = digits(b, 5, 2)?;
    let day = digits(b, 8, 2)?;
    if !(1..=12).contains(&month) || !(1..=31).contains(&day) {
        return None;
    }
    let mut i = 10;
    let (mut hh, mut mm, mut ss, mut frac_ns) = (0i64, 0i64, 0i64, 0i64);
    if i < b.len() && (b[i] == b'T' || b[i] == b't' || b[i] == b' ') {
        hh = digits(b, i + 1, 2)?;
        if b.get(i + 3) != Some(&b':') {
            return None;
        }
        mm = digits(b, i + 4, 2)?;
        i += 6;
        if b.get(i) == Some(&b':') {
            ss = digits(b, i + 1, 2)?;
            i += 3;
            if matches!(b.get(i), Some(&b'.') | Some(&b',')) {
                i += 1;
                let start = i;
                let mut scale = 100_000_000i64;
                while i < b.len() && b[i].is_ascii_digit() {
                    if scale > 0 {
                        frac_ns += (b[i] - b'0') as i64 * scale;
                        scale /= 10;
                    }
                    i += 1;
                }
                if i == start {
                    return None;
                }
            }
        }
        if hh > 24 || mm > 59 || ss > 60 {
            return None;
        }
    }
    let mut offset_s = 0i64;
    if i < b.len() {
        match b[i] {
            b'Z' | b'z' => i += 1,
            b'+' | b'-' => {
                let sign = if b[i] == b'-' { -1 } else { 1 };
                let oh = digits(b, i + 1, 2)?;
                let mut j = i + 3;
                if b.get(j) == Some(&b':') {
                    j += 1;
                }
                let om = digits(b, j, 2).unwrap_or(0);
                j = if digits(b, j, 2).is_some() { j + 2 } else { j };
                offset_s = sign * (oh * 3600 + om * 60);
                i = j;
            }
            _ => return None,
        }
    }
    if i != b.len() {
        return None;
    }
    let days = days_from_civil(year, month, day);
    let secs = days * 86400 + hh * 3600 + mm * 60 + ss - offset_s;
    secs.checked_mul(1_000_000_000)?.checked_add(frac_ns)
}

fn format_datetime_ns(ns: i64) -> String {
    let secs = ns.div_euclid(1_000_000_000);
    let frac = ns.rem_euclid(1_000_000_000);
    let days = secs.div_euclid(86400);
    let rem = secs.rem_euclid(86400);
    let (y, m, d) = civil_from_days(days);
    let mut out = format!(
        "{:04}-{:02}-{:02}T{:02}:{:02}:{:02}",
        y, m, d, rem / 3600, (rem / 60) % 60, rem % 60
    );
    if frac != 0 {
        let f = format!("{:09}", frac);
        out.push('.');
        out.push_str(f.trim_end_matches('0'));
    }
    out.push_str("+00:00");
    out
}

// ── reading ──────────────────────────────────────────────────────────

#[derive(Clone, Debug)]
enum Val {
    Str(String),
    Int(i64),
    Float(f64),
    Bool(bool),
    Date(Option<i64>),
    Nested(Box<Nested>),
}

#[derive(Clone, Debug)]
struct Nested {
    value: Option<Box<Val>>,
    is_list: bool,
    children: Vec<(String, Val)>,
}

const K_STR: u8 = 1;
const K_INT: u8 = 2;
const K_FLOAT: u8 = 4;
const K_BOOL: u8 = 8;
const K_DATE: u8 = 16;
const K_OBJ: u8 = 32;

fn kind_of(v: &Val) -> u8 {
    match v {
        Val::Str(_) => K_STR,
        Val::Int(_) => K_INT,
        Val::Float(_) => K_FLOAT,
        Val::Bool(_) => K_BOOL,
        Val::Date(_) => K_DATE,
        Val::Nested(_) => K_OBJ,
    }
}

struct Column {
    name: String,
    kinds: u8,
    /// (row, value), rows ascending
    vals: Vec<(u32, Val)>,
    /// Trace attributes: vals[k] covers rows vals[k].0..ends[k]. Empty for
    /// event attributes (one row each). Keeps one copy per trace instead
    /// of one per event.
    ends: Vec<u32>,
}

impl Column {
    fn covered(&self) -> usize {
        if self.ends.is_empty() {
            self.vals.len()
        } else {
            self.vals.iter().zip(&self.ends).map(|((r, _), e)| (e - r) as usize).sum()
        }
    }

    fn rows(&self) -> Box<dyn Iterator<Item = (u32, &Val)> + '_> {
        if self.ends.is_empty() {
            Box::new(self.vals.iter().map(|(r, v)| (*r, v)))
        } else {
            Box::new(self.vals.iter().zip(&self.ends).flat_map(|((r, v), e)| (*r..*e).map(move |x| (x, v))))
        }
    }
}

fn typed_value(tag: &[u8], raw: Option<String>) -> Option<Val> {
    let raw = raw?;
    Some(match tag {
        b"string" | b"id" => Val::Str(raw),
        b"date" => Val::Date(parse_datetime_ns(&raw)),
        b"int" => match raw.trim().parse::<i64>() {
            Ok(v) => Val::Int(v),
            Err(_) => match raw.trim().parse::<f64>() {
                Ok(f) => Val::Float(f),
                Err(_) => Val::Str(raw),
            },
        },
        b"float" => match raw.trim().parse::<f64>() {
            Ok(f) => Val::Float(f),
            Err(_) => Val::Str(raw),
        },
        b"boolean" => {
            let t = raw.trim();
            Val::Bool(t.eq_ignore_ascii_case("true") || t == "1")
        }
        _ => Val::Str(raw),
    })
}

fn is_attr_tag(tag: &[u8]) -> bool {
    matches!(
        tag,
        b"string" | b"date" | b"int" | b"float" | b"boolean" | b"id" | b"list" | b"container"
    )
}

fn key_value(e: &BytesStart) -> (Option<String>, Option<String>) {
    let mut key = None;
    let mut val = None;
    for a in e.attributes().with_checks(false).flatten() {
        let k = a.key.local_name();
        let k = k.as_ref();
        if k == b"key" || k == b"value" {
            let s = match a.unescape_value() {
                Ok(c) => c.into_owned(),
                Err(_) => String::from_utf8_lossy(&a.value).into_owned(),
            };
            if k == b"key" {
                key = Some(s);
            } else {
                val = Some(s);
            }
        }
    }
    (key, val)
}

/// Frame of an attribute element being read, for nested attributes.
struct Frame {
    tag: Vec<u8>,
    key: String,
    value: Option<Val>,
    children: Vec<(String, Val)>,
}

impl Frame {
    fn finish(self) -> Val {
        if self.children.is_empty() && self.tag != b"list" && self.tag != b"container" {
            return self.value.unwrap_or(Val::Str(String::new()));
        }
        Val::Nested(Box::new(Nested {
            value: self.value.map(Box::new),
            is_list: self.tag == b"list",
            children: self.children,
        }))
    }
}

#[derive(PartialEq)]
enum Scope {
    Log,
    Trace,
    Event,
}

struct Parsed {
    n_rows: u32,
    event_cols: Vec<Column>,
    trace_cols: Vec<Column>,
}

fn parse(data: &[u8]) -> Result<Parsed, String> {
    let mut reader = Reader::from_reader(data);
    reader.config_mut().trim_text(true);
    reader.config_mut().check_end_names = false;

    let mut event_cols: Vec<Column> = Vec::new();
    let mut event_idx: FxHashMap<String, usize> = FxHashMap::default();
    let mut trace_cols: Vec<Column> = Vec::new();
    let mut trace_idx: FxHashMap<String, usize> = FxHashMap::default();

    let mut scope = Scope::Log;
    let mut in_trace = false;
    let mut trace_attrs: Vec<(String, Val)> = Vec::new();
    let mut trace_first_row: u32 = 0;
    let mut n_rows: u32 = 0;
    let mut stack: Vec<Frame> = Vec::new();
    // Depth of skipped elements (attributes of the log, globals, ...).
    let mut skip_depth = 0usize;
    let mut buf = Vec::new();

    fn put(cols: &mut Vec<Column>, idx: &mut FxHashMap<String, usize>, name: String, row: u32, v: Val) {
        let i = match idx.get(&name) {
            Some(&i) => i,
            None => {
                cols.push(Column { name: name.clone(), kinds: 0, vals: Vec::new(), ends: Vec::new() });
                idx.insert(name, cols.len() - 1);
                cols.len() - 1
            }
        };
        let c = &mut cols[i];
        c.kinds |= kind_of(&v);
        // A repeated key in one event keeps the last value.
        if let Some(last) = c.vals.last_mut() {
            if last.0 == row {
                last.1 = v;
                return;
            }
        }
        c.vals.push((row, v));
    }

    let finish_attr = |frame: Frame,
                           stack: &mut Vec<Frame>,
                           scope: &Scope,
                           trace_attrs: &mut Vec<(String, Val)>,
                           event_cols: &mut Vec<Column>,
                           event_idx: &mut FxHashMap<String, usize>,
                           n_rows: u32| {
        let key = frame.key.clone();
        let tag_is_values = frame.tag == b"values";
        let v = frame.finish();
        if let Some(parent) = stack.last_mut() {
            if tag_is_values {
                // <values> wrapper inside a list: lift its children.
                if let Val::Nested(n) = v {
                    parent.children.extend(n.children);
                }
            } else {
                parent.children.push((key, v));
            }
            return;
        }
        match scope {
            Scope::Event => put(event_cols, event_idx, key, n_rows, v),
            Scope::Trace => trace_attrs.push((key, v)),
            Scope::Log => {}
        }
    };

    loop {
        let ev = reader
            .read_event_into(&mut buf)
            .map_err(|e| format!("XES parse error at byte {}: {e}", reader.buffer_position()))?;
        match ev {
            Event::Start(ref e) | Event::Empty(ref e) => {
                let empty = matches!(ev, Event::Empty(_));
                let name = e.name();
                let tag = name.local_name();
                let tag = tag.as_ref();
                if skip_depth > 0 {
                    if !empty {
                        skip_depth += 1;
                    }
                } else if !stack.is_empty() || (scope != Scope::Log && (is_attr_tag(tag))) {
                    let (key, raw) = key_value(e);
                    let value = if tag == b"list" || tag == b"container" || tag == b"values" {
                        None
                    } else {
                        typed_value(tag, raw)
                    };
                    let frame = Frame { tag: tag.to_vec(), key: key.unwrap_or_default(), value, children: Vec::new() };
                    if empty {
                        finish_attr(frame, &mut stack, &scope, &mut trace_attrs, &mut event_cols, &mut event_idx, n_rows);
                    } else {
                        stack.push(frame);
                    }
                } else if tag == b"trace" && scope == Scope::Log {
                    scope = Scope::Trace;
                    in_trace = !empty;
                    trace_attrs.clear();
                    trace_first_row = n_rows;
                    if empty {
                        scope = Scope::Log;
                    }
                } else if tag == b"event" && scope == Scope::Trace {
                    if empty {
                        n_rows += 1;
                    } else {
                        scope = Scope::Event;
                    }
                } else if tag == b"event" && scope == Scope::Log {
                    // An event outside any trace (event stream): one row, no case.
                    trace_attrs.clear();
                    trace_first_row = n_rows;
                    if empty {
                        n_rows += 1;
                    } else {
                        scope = Scope::Event;
                    }
                } else if tag == b"log" {
                    // the root
                } else if !empty {
                    skip_depth = 1;
                }
            }
            Event::End(ref e) => {
                let name = e.name();
                let tag = name.local_name();
                let tag = tag.as_ref();
                if skip_depth > 0 {
                    skip_depth -= 1;
                } else if let Some(frame) = stack.pop() {
                    finish_attr(frame, &mut stack, &scope, &mut trace_attrs, &mut event_cols, &mut event_idx, n_rows);
                } else if tag == b"event" && scope == Scope::Event {
                    n_rows += 1;
                    // Events directly under <log> have no trace.
                    scope = if in_trace { Scope::Trace } else { Scope::Log };
                } else if tag == b"trace" {
                    for (k, v) in trace_attrs.drain(..) {
                        if trace_first_row == n_rows {
                            continue;
                        }
                        let name = format!("case:{k}");
                        put(&mut trace_cols, &mut trace_idx, name, trace_first_row, v);
                        let i = trace_idx[&format!("case:{k}")];
                        let c = &mut trace_cols[i];
                        // put() replaced a value on the same row (repeated
                        // key) or pushed a new one.
                        if c.ends.len() < c.vals.len() {
                            c.ends.push(n_rows);
                        }
                    }
                    scope = Scope::Log;
                    in_trace = false;
                }
            }
            Event::Eof => break,
            _ => {}
        }
        buf.clear();
    }
    Ok(Parsed { n_rows, event_cols, trace_cols })
}

fn val_to_py(py: Python<'_>, v: &Val) -> PyResult<PyObject> {
    Ok(match v {
        Val::Str(s) => s.into_pyobject(py)?.into_any().unbind(),
        Val::Int(i) => i.into_pyobject(py)?.into_any().unbind(),
        Val::Float(f) => f.into_pyobject(py)?.into_any().unbind(),
        Val::Bool(b) => pyo3::types::PyBool::new(py, *b).to_owned().into_any().unbind(),
        Val::Date(d) => match d {
            Some(ns) => {
                let pd = py.import("pandas")?;
                pd.getattr("Timestamp")?.call((*ns,), Some(&[("tz", "UTC")].into_py_dict(py)?))?.unbind()
            }
            None => f64::NAN.into_pyobject(py)?.into_any().unbind(),
        },
        Val::Nested(n) => {
            let d = PyDict::new(py);
            match &n.value {
                Some(v) => d.set_item("value", val_to_py(py, v)?)?,
                None => d.set_item("value", py.None())?,
            }
            if n.is_list {
                let l = PyList::empty(py);
                for (k, c) in &n.children {
                    l.append(PyTuple::new(py, [k.into_pyobject(py)?.into_any(), val_to_py(py, c)?.into_bound(py)])?)?;
                }
                d.set_item("children", l)?;
            } else {
                let c = PyDict::new(py);
                for (k, cv) in &n.children {
                    c.set_item(k, val_to_py(py, cv)?)?;
                }
                d.set_item("children", c)?;
            }
            d.into_any().unbind()
        }
    })
}

use pyo3::types::IntoPyDict;

fn column_to_py<'py>(py: Python<'py>, c: &Column, n: usize) -> PyResult<Bound<'py, PyDict>> {
    let d = PyDict::new(py);
    d.set_item("name", &c.name)?;
    let complete = c.covered() == n;
    let kinds = c.kinds;
    if kinds == K_INT && complete {
        let arr: Vec<i64> = c.rows().map(|(_, v)| if let Val::Int(i) = v { *i } else { 0 }).collect();
        d.set_item("kind", "int")?;
        d.set_item("data", arr.into_pyarray(py))?;
    } else if kinds != 0 && kinds & !(K_INT | K_FLOAT) == 0 {
        let mut arr = vec![f64::NAN; n];
        for (r, v) in c.rows() {
            arr[r as usize] = match v {
                Val::Int(i) => *i as f64,
                Val::Float(f) => *f,
                _ => f64::NAN,
            };
        }
        d.set_item("kind", "float")?;
        d.set_item("data", arr.into_pyarray(py))?;
    } else if kinds == K_BOOL && complete {
        let arr: Vec<bool> = c.rows().map(|(_, v)| matches!(v, Val::Bool(true))).collect();
        d.set_item("kind", "bool")?;
        d.set_item("data", arr.into_pyarray(py))?;
    } else if kinds == K_DATE {
        let mut arr = vec![i64::MIN; n]; // NaT
        for (r, v) in c.rows() {
            if let Val::Date(Some(ns)) = v {
                arr[r as usize] = *ns;
            }
        }
        d.set_item("kind", "date")?;
        d.set_item("data", arr.into_pyarray(py))?;
    } else if kinds == K_STR {
        let nan = f64::NAN.into_pyobject(py)?.into_any();
        let l = PyList::empty(py);
        // Equal values share one Python string: trace attributes repeat on
        // every event of the case, and most event values repeat too.
        let mut interned: std::collections::HashMap<&str, Bound<'py, pyo3::types::PyString>> =
            std::collections::HashMap::new();
        let mut it = c.rows().peekable();
        for r in 0..n as u32 {
            match it.peek() {
                Some((row, Val::Str(s))) if *row == r => {
                    let o = interned
                        .entry(s.as_str())
                        .or_insert_with(|| pyo3::types::PyString::new(py, s));
                    l.append(&*o)?;
                    it.next();
                }
                _ => l.append(&nan)?,
            }
        }
        d.set_item("kind", "object")?;
        d.set_item("data", l)?;
    } else {
        let nan = f64::NAN.into_pyobject(py)?.into_any();
        let l = PyList::empty(py);
        let mut it = c.rows().peekable();
        for r in 0..n as u32 {
            match it.peek() {
                Some((row, v)) if *row == r => {
                    l.append(val_to_py(py, v)?)?;
                    it.next();
                }
                _ => l.append(&nan)?,
            }
        }
        d.set_item("kind", "object")?;
        d.set_item("data", l)?;
    }
    Ok(d)
}

/// Parse XES bytes (already decompressed) into columns.
///
/// Returns `{"n_rows": int, "columns": [{"name", "kind", "data"}...]}`, event
/// attributes first in order of first appearance, then `case:` trace
/// attributes. `kind` is `int` / `float` / `bool` (numpy arrays),
/// `date` (int64 ns, `i64::MIN` for missing) or `object` (a list with NaN
/// for missing).
#[pyfunction]
pub fn xes_read<'py>(py: Python<'py>, data: &[u8]) -> PyResult<Bound<'py, PyDict>> {
    let parsed = py.allow_threads(|| parse(data)).map_err(PyValueError::new_err)?;
    let n = parsed.n_rows as usize;
    // Column order: by the first row that has the attribute; within a row,
    // the event's attributes in document order, then the trace's.
    let mut order: Vec<(u32, u8, usize, &Column)> = Vec::new();
    for (i, c) in parsed.event_cols.iter().enumerate() {
        order.push((c.vals.first().map(|v| v.0).unwrap_or(u32::MAX), 0, i, c));
    }
    for (i, c) in parsed.trace_cols.iter().enumerate() {
        order.push((c.vals.first().map(|v| v.0).unwrap_or(u32::MAX), 1, i, c));
    }
    order.sort_by_key(|o| (o.0, o.1, o.2));
    let cols = PyList::empty(py);
    for (_, _, _, c) in order {
        cols.append(column_to_py(py, c, n)?)?;
    }
    let out = PyDict::new(py);
    out.set_item("n_rows", n)?;
    out.set_item("columns", cols)?;
    Ok(out)
}

// ── writing ──────────────────────────────────────────────────────────

fn escape_into(out: &mut String, s: &str) {
    for ch in s.chars() {
        match ch {
            '&' => out.push_str("&amp;"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '"' => out.push_str("&quot;"),
            '\'' => out.push_str("&apos;"),
            // XML 1.0 forbids most control characters, even escaped.
            c if (c as u32) < 0x20 && c != '\t' && c != '\n' && c != '\r' => {}
            c => out.push(c),
        }
    }
}

enum WCol<'a> {
    Str(Vec<Option<String>>),
    Int(PyReadonlyArray1<'a, i64>, PyReadonlyArray1<'a, bool>),
    Float(PyReadonlyArray1<'a, f64>),
    Bool(PyReadonlyArray1<'a, bool>, PyReadonlyArray1<'a, bool>),
    Date(PyReadonlyArray1<'a, i64>, PyReadonlyArray1<'a, bool>),
}

impl WCol<'_> {
    /// (xes tag, value text) or None when missing.
    fn get(&self, i: usize) -> Option<(&'static str, String)> {
        match self {
            WCol::Str(v) => v[i].as_ref().map(|s| ("string", s.clone())),
            WCol::Int(v, m) => (!m.as_array()[i]).then(|| ("int", v.as_array()[i].to_string())),
            WCol::Float(v) => {
                let f = v.as_array()[i];
                (!f.is_nan()).then(|| ("float", format!("{:?}", f)))
            }
            WCol::Bool(v, m) => (!m.as_array()[i]).then(|| ("boolean", if v.as_array()[i] { "true".into() } else { "false".into() })),
            WCol::Date(v, m) => (!m.as_array()[i]).then(|| ("date", format_datetime_ns(v.as_array()[i]))),
        }
    }
}

fn attr_line(out: &mut String, indent: &str, tag: &str, key: &str, val: &str) {
    out.push_str(indent);
    out.push('<');
    out.push_str(tag);
    out.push_str(" key=\"");
    escape_into(out, key);
    out.push_str("\" value=\"");
    escape_into(out, val);
    out.push_str("\"/>\n");
}

/// Serialise a log as XES. `trace_starts` are the row indices where each
/// trace begins (rows grouped by case, in output order). Each column is
/// `(key, kind, data, missing_mask)`; a key starting with `case:` is a trace
/// attribute taken from the trace's first row. `kind` is `str` (list of
/// str/None), `int`, `float`, `bool` or `date` (int64 ns).
#[pyfunction]
pub fn xes_write<'py>(
    py: Python<'py>,
    n_rows: usize,
    trace_starts: Vec<usize>,
    columns: Vec<(String, String, Bound<'py, PyAny>, Option<Bound<'py, PyAny>>)>,
) -> PyResult<Bound<'py, PyBytes>> {
    let mut cols: Vec<(String, bool, WCol)> = Vec::new();
    for (key, kind, data, mask) in &columns {
        let is_trace = key.starts_with("case:");
        let name = if is_trace { key["case:".len()..].to_string() } else { key.clone() };
        let mask_arr = |m: &Option<Bound<'py, PyAny>>| -> PyResult<PyReadonlyArray1<'py, bool>> {
            m.as_ref().ok_or_else(|| PyValueError::new_err("mask required"))?.extract()
        };
        let col = match kind.as_str() {
            "str" => WCol::Str(data.extract()?),
            "int" => WCol::Int(data.extract()?, mask_arr(mask)?),
            "float" => WCol::Float(data.extract()?),
            "bool" => WCol::Bool(data.extract()?, mask_arr(mask)?),
            "date" => WCol::Date(data.extract()?, mask_arr(mask)?),
            k => return Err(PyValueError::new_err(format!("unknown column kind {k}"))),
        };
        cols.push((name, is_trace, col));
    }
    let prefixes: Vec<&str> = cols.iter().filter_map(|(n, _, _)| n.split_once(':').map(|p| p.0)).collect();
    let mut out = String::with_capacity(n_rows * 200 + 1024);
    out.push_str("<?xml version=\"1.0\" encoding=\"UTF-8\" ?>\n");
    out.push_str("<log xes.version=\"1849-2016\" xes.features=\"nested-attributes\" xmlns=\"http://www.xes-standard.org/\">\n");
    for (name, prefix) in [("Concept", "concept"), ("Time", "time"), ("Organizational", "org"), ("Lifecycle", "lifecycle")] {
        if prefix == "concept" || prefix == "time" || prefixes.contains(&prefix) {
            out.push_str(&format!(
                "\t<extension name=\"{name}\" prefix=\"{prefix}\" uri=\"http://www.xes-standard.org/{prefix}.xesext\"/>\n"
            ));
        }
    }
    out.push_str("\t<classifier name=\"Activity\" keys=\"concept:name\"/>\n");
    let mut bounds = trace_starts.clone();
    bounds.push(n_rows);
    for w in bounds.windows(2) {
        let (s, e) = (w[0], w[1]);
        if s >= e {
            continue;
        }
        out.push_str("\t<trace>\n");
        for (name, is_trace, col) in &cols {
            if *is_trace {
                if let Some((tag, v)) = col.get(s) {
                    attr_line(&mut out, "\t\t", tag, name, &v);
                }
            }
        }
        for i in s..e {
            out.push_str("\t\t<event>\n");
            for (name, is_trace, col) in &cols {
                if !*is_trace {
                    if let Some((tag, v)) = col.get(i) {
                        attr_line(&mut out, "\t\t\t", tag, name, &v);
                    }
                }
            }
            out.push_str("\t\t</event>\n");
        }
        out.push_str("\t</trace>\n");
    }
    out.push_str("</log>\n");
    Ok(PyBytes::new(py, out.as_bytes()))
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn dates() {
        assert_eq!(parse_datetime_ns("1970-01-01T00:00:00Z"), Some(0));
        assert_eq!(parse_datetime_ns("1970-01-01T01:00:00+01:00"), Some(0));
        assert_eq!(parse_datetime_ns("1970-01-01T00:00:01.5"), Some(1_500_000_000));
        assert_eq!(parse_datetime_ns("2020-13-01"), None);
        let ns = parse_datetime_ns("2024-02-29T23:59:59.123456789+00:00").unwrap();
        assert_eq!(format_datetime_ns(ns), "2024-02-29T23:59:59.123456789+00:00");
    }
}
