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
use pyo3::types::{IntoPyDict, PyBytes, PyDict, PyList, PyTuple};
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

fn push_digits(out: &mut Vec<u8>, mut v: i64, width: usize) {
    let mut buf = [b'0'; 20];
    let mut at = buf.len();
    while v > 0 || buf.len() - at < width {
        at -= 1;
        buf[at] = b'0' + (v % 10) as u8;
        v /= 10;
    }
    out.extend_from_slice(&buf[at..]);
}

/// `YYYY-MM-DDTHH:MM:SS[.fraction]+00:00` appended to `out`.
fn write_datetime_ns(out: &mut Vec<u8>, ns: i64) {
    let secs = ns.div_euclid(1_000_000_000);
    let frac = ns.rem_euclid(1_000_000_000);
    let days = secs.div_euclid(86400);
    let rem = secs.rem_euclid(86400);
    let (y, m, d) = civil_from_days(days);
    if !(0..=9999).contains(&y) {
        // Outside what the fast path prints: the general formatter.
        out.extend_from_slice(format!("{:04}", y).as_bytes());
    } else {
        push_digits(out, y, 4);
    }
    out.push(b'-');
    push_digits(out, m, 2);
    out.push(b'-');
    push_digits(out, d, 2);
    out.push(b'T');
    push_digits(out, rem / 3600, 2);
    out.push(b':');
    push_digits(out, (rem / 60) % 60, 2);
    out.push(b':');
    push_digits(out, rem % 60, 2);
    if frac != 0 {
        out.push(b'.');
        let start = out.len();
        push_digits(out, frac, 9);
        while out.len() > start && out[out.len() - 1] == b'0' {
            out.pop();
        }
    }
    out.extend_from_slice(b"+00:00");
}

#[cfg(test)]
fn format_datetime_ns(ns: i64) -> String {
    let mut out = Vec::new();
    write_datetime_ns(&mut out, ns);
    String::from_utf8(out).unwrap()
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

/// The values of one column, in the narrowest form that holds them. A
/// column is almost always of one kind, so its cells cost 1 to 8 bytes
/// here instead of a tagged value with a heap string each.
enum Data {
    Empty,
    /// Text, as indices into the column's dictionary `strs`.
    Sym(Vec<u32>),
    Int(Vec<i64>),
    Float(Vec<f64>),
    Bool(Vec<bool>),
    /// ns since the epoch, `NO_DATE` for a date that did not parse.
    Date(Vec<i64>),
    /// Values of more than one kind, or nested attributes.
    Mixed(Vec<Val>),
}

const NO_DATE: i64 = i64::MIN;

struct Column {
    name: String,
    kinds: u8,
    /// Row of each value, ascending.
    rows: Vec<u32>,
    /// Trace attributes: value k covers rows rows[k]..ends[k]. Empty for
    /// event attributes (one row each). Keeps one copy per trace instead
    /// of one per event.
    ends: Vec<u32>,
    data: Data,
    /// Distinct text values of a `Sym` column and where each one is.
    strs: Vec<Box<str>>,
    dict: FxHashMap<&'static str, u32>,
}

/// One cell, for building the Python column.
enum Cell<'a> {
    Sym(u32),
    Int(i64),
    Float(f64),
    Bool(bool),
    Date(i64),
    Val(&'a Val),
}

impl Column {
    fn new(name: String) -> Self {
        Column { name, kinds: 0, rows: Vec::new(), ends: Vec::new(), data: Data::Empty, strs: Vec::new(), dict: Default::default() }
    }

    fn len(&self) -> usize {
        self.rows.len()
    }

    fn covered(&self) -> usize {
        if self.ends.is_empty() {
            self.rows.len()
        } else {
            self.rows.iter().zip(&self.ends).map(|(r, e)| (e - r) as usize).sum()
        }
    }

    fn cell(&self, k: usize) -> Cell<'_> {
        match &self.data {
            Data::Empty => unreachable!(),
            Data::Sym(v) => Cell::Sym(v[k]),
            Data::Int(v) => Cell::Int(v[k]),
            Data::Float(v) => Cell::Float(v[k]),
            Data::Bool(v) => Cell::Bool(v[k]),
            Data::Date(v) => Cell::Date(v[k]),
            Data::Mixed(v) => Cell::Val(&v[k]),
        }
    }

    /// (row, value index) for every row that has a value, rows ascending.
    fn rows(&self) -> Box<dyn Iterator<Item = (u32, usize)> + '_> {
        if self.ends.is_empty() {
            Box::new(self.rows.iter().enumerate().map(|(k, r)| (*r, k)))
        } else {
            Box::new(self.rows.iter().zip(&self.ends).enumerate().flat_map(|(k, (r, e))| (*r..*e).map(move |x| (x, k))))
        }
    }

    fn intern(&mut self, s: &str) -> u32 {
        if let Some(&id) = self.dict.get(s) {
            return id;
        }
        let id = self.strs.len() as u32;
        let b: Box<str> = s.into();
        // The key is the boxed text itself: a Box's contents stay where
        // they are when `strs` grows, and `dict` never outlives `strs`.
        let key: &'static str = unsafe { &*(&*b as *const str) };
        self.strs.push(b);
        self.dict.insert(key, id);
        id
    }

    /// Start a value at `row`. A repeated key in one event keeps the last
    /// value, so an earlier value on the same row goes first.
    fn begin(&mut self, row: u32, kind: u8) {
        self.kinds |= kind;
        if self.rows.last() == Some(&row) {
            self.rows.pop();
            match &mut self.data {
                Data::Empty => {}
                Data::Sym(v) => {
                    v.pop();
                }
                Data::Int(v) => {
                    v.pop();
                }
                Data::Float(v) => {
                    v.pop();
                }
                Data::Bool(v) => {
                    v.pop();
                }
                Data::Date(v) => {
                    v.pop();
                }
                Data::Mixed(v) => {
                    v.pop();
                }
            }
        }
        self.rows.push(row);
    }

    /// Turn the typed values into tagged ones: the column has two kinds.
    fn mix(&mut self) -> &mut Vec<Val> {
        let data = std::mem::replace(&mut self.data, Data::Empty);
        let vals: Vec<Val> = match data {
            Data::Empty => Vec::new(),
            Data::Sym(v) => v.into_iter().map(|id| Val::Str(self.strs[id as usize].to_string())).collect(),
            Data::Int(v) => v.into_iter().map(Val::Int).collect(),
            Data::Float(v) => v.into_iter().map(Val::Float).collect(),
            Data::Bool(v) => v.into_iter().map(Val::Bool).collect(),
            Data::Date(v) => v.into_iter().map(|d| Val::Date((d != NO_DATE).then_some(d))).collect(),
            Data::Mixed(v) => v,
        };
        self.dict = Default::default();
        self.strs = Vec::new();
        self.data = Data::Mixed(vals);
        match &mut self.data {
            Data::Mixed(v) => v,
            _ => unreachable!(),
        }
    }

    fn push_str(&mut self, row: u32, s: &str) {
        self.begin(row, K_STR);
        if matches!(self.data, Data::Empty) {
            self.data = Data::Sym(Vec::new());
        }
        if matches!(self.data, Data::Sym(_)) {
            let id = self.intern(s);
            if let Data::Sym(v) = &mut self.data {
                v.push(id);
            }
        } else {
            self.mix().push(Val::Str(s.to_string()));
        }
    }

    fn push_int(&mut self, row: u32, x: i64) {
        self.begin(row, K_INT);
        match &mut self.data {
            Data::Int(v) => v.push(x),
            Data::Empty => self.data = Data::Int(vec![x]),
            _ => self.mix().push(Val::Int(x)),
        }
    }

    fn push_float(&mut self, row: u32, x: f64) {
        self.begin(row, K_FLOAT);
        match &mut self.data {
            Data::Float(v) => v.push(x),
            Data::Empty => self.data = Data::Float(vec![x]),
            _ => self.mix().push(Val::Float(x)),
        }
    }

    fn push_bool(&mut self, row: u32, x: bool) {
        self.begin(row, K_BOOL);
        match &mut self.data {
            Data::Bool(v) => v.push(x),
            Data::Empty => self.data = Data::Bool(vec![x]),
            _ => self.mix().push(Val::Bool(x)),
        }
    }

    fn push_date(&mut self, row: u32, x: Option<i64>) {
        self.begin(row, K_DATE);
        match &mut self.data {
            Data::Date(v) => v.push(x.unwrap_or(NO_DATE)),
            Data::Empty => self.data = Data::Date(vec![x.unwrap_or(NO_DATE)]),
            _ => self.mix().push(Val::Date(x)),
        }
    }

    fn push_val(&mut self, row: u32, v: Val) {
        match v {
            Val::Str(s) => self.push_str(row, &s),
            Val::Int(x) => self.push_int(row, x),
            Val::Float(x) => self.push_float(row, x),
            Val::Bool(x) => self.push_bool(row, x),
            Val::Date(x) => self.push_date(row, x),
            nested => {
                self.begin(row, K_OBJ);
                self.mix().push(nested);
            }
        }
    }

    /// The value of an attribute element, typed by its XES tag, read
    /// straight from the element's text. An element without a value reads
    /// as an empty string.
    fn push_raw(&mut self, row: u32, tag: &[u8], raw: Option<&str>) {
        let Some(raw) = raw else {
            return self.push_str(row, "");
        };
        match tag {
            b"date" => self.push_date(row, parse_datetime_ns(raw)),
            b"int" => match raw.trim().parse::<i64>() {
                Ok(v) => self.push_int(row, v),
                Err(_) => match raw.trim().parse::<f64>() {
                    Ok(f) => self.push_float(row, f),
                    Err(_) => self.push_str(row, raw),
                },
            },
            b"float" => match raw.trim().parse::<f64>() {
                Ok(f) => self.push_float(row, f),
                Err(_) => self.push_str(row, raw),
            },
            b"boolean" => {
                let t = raw.trim();
                self.push_bool(row, t.eq_ignore_ascii_case("true") || t == "1")
            }
            _ => self.push_str(row, raw),
        }
    }
}

/// The columns of one scope, found by attribute key.
#[derive(Default)]
struct Columns {
    cols: Vec<Column>,
    idx: FxHashMap<String, usize>,
    /// The column after the one last written: events list their
    /// attributes in the same order, so this is usually the next key.
    hint: usize,
}

impl Columns {
    /// The position of the column `name`, made if it is new.
    fn index_of(&mut self, name: &str) -> usize {
        match self.idx.get(name) {
            Some(&i) => i,
            None => {
                self.cols.push(Column::new(name.to_string()));
                self.idx.insert(name.to_string(), self.cols.len() - 1);
                self.cols.len() - 1
            }
        }
    }

    fn get(&mut self, name: &str) -> &mut Column {
        let i = if self.cols.get(self.hint).is_some_and(|c| c.name == name) {
            self.hint
        } else {
            match self.idx.get(name) {
                Some(&i) => i,
                None => {
                    self.cols.push(Column::new(name.to_string()));
                    self.idx.insert(name.to_string(), self.cols.len() - 1);
                    self.cols.len() - 1
                }
            }
        };
        self.hint = i + 1;
        &mut self.cols[i]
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

/// `key` and `value` of an attribute element, straight from the tag's
/// bytes. Handles the form every XES writer produces, `name="text"` pairs
/// with no entity in the text; returns None for anything else (an escape,
/// a missing quote, bytes that are not UTF-8) and the caller takes the
/// general route, which gives the same answer more slowly.
fn key_value_plain<'a>(e: &'a BytesStart) -> Option<(Option<&'a str>, Option<&'a str>)> {
    let b: &'a [u8] = e.attributes_raw();
    let mut key = None;
    let mut val = None;
    let mut i = 0;
    loop {
        while i < b.len() && b[i].is_ascii_whitespace() {
            i += 1;
        }
        if i >= b.len() {
            break;
        }
        let name_start = i;
        while i < b.len() && b[i] != b'=' && !b[i].is_ascii_whitespace() {
            i += 1;
        }
        let name = &b[name_start..i];
        if name.is_empty() || i + 1 >= b.len() || b[i] != b'=' {
            return None;
        }
        let quote = b[i + 1];
        if quote != b'"' && quote != b'\'' {
            return None;
        }
        let start = i + 2;
        let len = memchr_byte(quote, &b[start..])?;
        let text = &b[start..start + len];
        i = start + len + 1;
        // The name without its namespace prefix.
        let local = match name.iter().position(|&c| c == b':') {
            Some(p) => &name[p + 1..],
            None => name,
        };
        if local == b"key" || local == b"value" {
            if text.contains(&b'&') {
                return None;
            }
            let text = std::str::from_utf8(text).ok()?;
            if local == b"key" {
                key = Some(text);
            } else {
                val = Some(text);
            }
        }
    }
    Some((key, val))
}

#[inline]
fn memchr_byte(needle: u8, hay: &[u8]) -> Option<usize> {
    hay.iter().position(|&c| c == needle)
}

/// `key` and `value` of an attribute element without copying them when
/// they hold no escapes.
fn key_value_ref<'a>(e: &'a BytesStart) -> (Option<std::borrow::Cow<'a, str>>, Option<std::borrow::Cow<'a, str>>) {
    let mut key = None;
    let mut val = None;
    for a in e.attributes().with_checks(false).flatten() {
        let k = a.key.local_name();
        let k = k.as_ref();
        if k == b"key" || k == b"value" {
            let s: std::borrow::Cow<'a, str> = match a.unescape_value() {
                Ok(c) => c,
                Err(_) => match a.value {
                    std::borrow::Cow::Borrowed(b) => String::from_utf8_lossy(b),
                    std::borrow::Cow::Owned(ref b) => std::borrow::Cow::Owned(String::from_utf8_lossy(b).into_owned()),
                },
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

/// A plain attribute of an event whose start tag has been read and whose
/// end tag has not: its text, kept in buffers that are reused.
#[derive(Default)]
struct Pending {
    open: bool,
    tag: Vec<u8>,
    key: String,
    has_value: bool,
    value: String,
}

impl Pending {
    fn hold(&mut self, tag: &[u8], key: Option<&str>, value: Option<&str>) {
        self.open = true;
        self.tag.clear();
        self.tag.extend_from_slice(tag);
        self.key.clear();
        self.key.push_str(key.unwrap_or(""));
        self.has_value = value.is_some();
        self.value.clear();
        self.value.push_str(value.unwrap_or(""));
    }

    /// The attribute as a frame for the nested-attribute path.
    fn frame(&mut self) -> Frame {
        self.open = false;
        Frame {
            tag: self.tag.clone(),
            key: self.key.clone(),
            value: typed_value(&self.tag, self.has_value.then(|| self.value.clone())),
            children: Vec::new(),
        }
    }
}

struct Parsed {
    n_rows: u32,
    event_cols: Vec<Column>,
    trace_cols: Vec<Column>,
}

fn parse<R: std::io::BufRead>(mut reader: Reader<R>) -> Result<Parsed, String> {
    reader.config_mut().trim_text(true);
    reader.config_mut().check_end_names = false;

    let mut events = Columns::default();
    let mut traces = Columns::default();

    let mut scope = Scope::Log;
    let mut in_trace = false;
    let mut trace_attrs: Vec<(String, Val)> = Vec::new();
    let mut trace_first_row: u32 = 0;
    let mut n_rows: u32 = 0;
    let mut stack: Vec<Frame> = Vec::new();
    // Depth of skipped elements (attributes of the log, globals, ...).
    let mut skip_depth = 0usize;
    let mut buf = Vec::new();
    let mut pending = Pending::default();

    let finish_attr = |frame: Frame,
                       stack: &mut Vec<Frame>,
                       scope: &Scope,
                       trace_attrs: &mut Vec<(String, Val)>,
                       events: &mut Columns,
                       n_rows: u32| {
        let tag_is_values = frame.tag == b"values";
        let key = frame.key.clone();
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
            Scope::Event => events.get(&key).push_val(n_rows, v),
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
                if pending.open {
                    // The attribute being read has a child: it is nested.
                    stack.push(pending.frame());
                }
                if skip_depth > 0 {
                    if !empty {
                        skip_depth += 1;
                    }
                } else if scope == Scope::Event
                    && stack.is_empty()
                    && !pending.open
                    && matches!(tag, b"string" | b"date" | b"int" | b"float" | b"boolean" | b"id")
                {
                    // The usual case, a plain attribute of an event: from
                    // the element's text to the column, nothing in between.
                    let general;
                    let (key, raw) = match key_value_plain(e) {
                        Some(kv) => kv,
                        None => {
                            general = key_value_ref(e);
                            (general.0.as_deref(), general.1.as_deref())
                        }
                    };
                    if empty {
                        events.get(key.unwrap_or("")).push_raw(n_rows, tag, raw);
                    } else {
                        // <string ...></string>: it is plain if its end tag
                        // comes next; a child element makes it nested.
                        pending.hold(tag, key, raw);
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
                        finish_attr(frame, &mut stack, &scope, &mut trace_attrs, &mut events, n_rows);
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
                if pending.open {
                    pending.open = false;
                    events.get(&pending.key).push_raw(n_rows, &pending.tag, pending.has_value.then_some(pending.value.as_str()));
                } else if skip_depth > 0 {
                    skip_depth -= 1;
                } else if let Some(frame) = stack.pop() {
                    finish_attr(frame, &mut stack, &scope, &mut trace_attrs, &mut events, n_rows);
                } else if tag == b"event" && scope == Scope::Event {
                    n_rows += 1;
                    // Events directly under <log> have no trace.
                    scope = if in_trace { Scope::Trace } else { Scope::Log };
                } else if tag == b"trace" {
                    for (k, v) in trace_attrs.drain(..) {
                        if trace_first_row == n_rows {
                            continue;
                        }
                        let c = traces.get(&format!("case:{k}"));
                        c.push_val(trace_first_row, v);
                        // push_val replaced a value on the same row
                        // (repeated key) or added a new one.
                        if c.ends.len() < c.len() {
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
    Ok(Parsed { n_rows, event_cols: events.cols, trace_cols: traces.cols })
}

// ── parsing on all cores ─────────────────────────────────────────────
//
// A trace is self-contained: nothing the parser knows carries over from
// one `<trace>` to the next except the row count. So the document is cut
// at trace starts into pieces of a few megabytes, the pieces are parsed
// on all cores while the file is still being read and decompressed, and
// their columns are joined in document order. The result is the one the
// single pass gives.

const PIECE: usize = 4 << 20;

/// A piece after the first starts inside the root element; this opens
/// one for it, so the document's closing tag has something to close.
const ROOT: &[u8] = b"<log>";

/// Where the last `<trace` start tag of `buf` begins, if it sits right
/// after the end of another tag (so not inside a value or text).
fn last_trace_start(buf: &[u8]) -> Option<usize> {
    for at in memchr::memmem::rfind_iter(buf, b"<trace") {
        if at == 0 {
            return None;
        }
        let after = buf.get(at + 6).copied();
        if !matches!(after, Some(b' ' | b'\t' | b'\r' | b'\n' | b'>' | b'/')) {
            continue;
        }
        let before = buf[..at].iter().rev().find(|c| !c.is_ascii_whitespace());
        if before == Some(&b'>') {
            return Some(at);
        }
    }
    None
}

/// A comment or CDATA section can hold anything, a `<trace` included. True
/// when `buf`, which starts outside any such section, may end inside one:
/// its last opener has no closer after it. (An opener that itself sits
/// inside the other kind of section also reads as open; the caller then
/// stops cutting, which is always safe.)
fn ends_in_opaque_section(buf: &[u8]) -> bool {
    // Both openers start with "<!": one forward pass finds the last of
    // each. (Two backward searches over every 4 MB piece took a third of
    // the reading thread's time.)
    let (mut comment, mut cdata) = (None, None);
    for at in memchr::memmem::find_iter(buf, b"<!") {
        let rest = &buf[at + 2..];
        if rest.starts_with(b"--") {
            comment = Some(at);
        } else if rest.starts_with(b"[CDATA[") {
            cdata = Some(at);
        }
    }
    let open = |opener: Option<usize>, len: usize, closer: &[u8]| match opener {
        Some(at) => memchr::memmem::find(&buf[at + len..], closer).is_none(),
        None => false,
    };
    open(comment, 4, b"-->") || open(cdata, 9, b"]]>")
}

impl Column {
    /// Append the values of `other`, a later piece of the same column,
    /// whose rows start at `offset`.
    fn append(&mut self, mut other: Column, offset: u32) {
        self.kinds |= other.kinds;
        self.rows.extend(other.rows.iter().map(|r| r + offset));
        self.ends.extend(other.ends.iter().map(|r| r + offset));
        let theirs = std::mem::replace(&mut other.data, Data::Empty);
        let ours = std::mem::replace(&mut self.data, Data::Empty);
        self.data = match (ours, theirs) {
            (ours, Data::Empty) => ours,
            (Data::Empty, Data::Sym(v)) => {
                self.strs = std::mem::take(&mut other.strs);
                self.dict = std::mem::take(&mut other.dict);
                Data::Sym(v)
            }
            (Data::Empty, theirs) => theirs,
            (Data::Sym(mut a), Data::Sym(b)) => {
                if b.len() >= 64 && other.strs.len() * 10 >= b.len() * 9 {
                    // Nearly every value of the piece is distinct: a column
                    // of ids. Its strings are taken as they are, without a
                    // lookup each (2.5M of them on BPIC 2018). A value that
                    // does come back in a later piece gets a second copy.
                    let base = self.strs.len() as u32;
                    a.extend(b.into_iter().map(|id| id + base));
                    self.strs.append(&mut other.strs);
                } else {
                    let map: Vec<u32> = other.strs.iter().map(|s| self.intern(s)).collect();
                    a.extend(b.into_iter().map(|id| map[id as usize]));
                }
                Data::Sym(a)
            }
            (Data::Int(mut a), Data::Int(b)) => {
                a.extend(b);
                Data::Int(a)
            }
            (Data::Float(mut a), Data::Float(b)) => {
                a.extend(b);
                Data::Float(a)
            }
            (Data::Bool(mut a), Data::Bool(b)) => {
                a.extend(b);
                Data::Bool(a)
            }
            (Data::Date(mut a), Data::Date(b)) => {
                a.extend(b);
                Data::Date(a)
            }
            (ours, theirs) => {
                // Two kinds: both sides as tagged values.
                self.data = ours;
                other.data = theirs;
                let tail = std::mem::take(other.mix());
                let all = self.mix();
                all.extend(tail);
                std::mem::replace(&mut self.data, Data::Empty)
            }
        };
    }
}

/// The worker threads allocate each piece in their own malloc arena, and
/// glibc keeps what they free. Hand it back, or the process holds several
/// hundred MB it no longer uses while the Python columns are built.
pub(crate) fn release_freed_memory() {
    #[cfg(all(target_os = "linux", target_env = "gnu"))]
    {
        extern "C" {
            fn malloc_trim(pad: usize) -> i32;
        }
        unsafe {
            malloc_trim(0);
        }
    }
}

/// The pieces joined so far, in document order.
#[derive(Default)]
struct Joined {
    events: Columns,
    traces: Columns,
    n_rows: u32,
    /// How many pieces have been added.
    pieces: usize,
}

impl Joined {
    fn add(&mut self, piece: Parsed) {
        let offset = self.n_rows;
        // On this thread, one column after another. (Spread over the pool
        // each piece waited for a core that was busy parsing.)
        for c in piece.event_cols {
            let at = self.events.index_of(&c.name);
            self.events.cols[at].append(c, offset);
        }
        for c in piece.trace_cols {
            let at = self.traces.index_of(&c.name);
            self.traces.cols[at].append(c, offset);
        }
        self.n_rows += piece.n_rows;
        self.pieces += 1;
    }
}

/// Parse a document read from `src`, in pieces on all cores.
fn parse_pieces<R: std::io::Read + Send>(mut src: R, piece_bytes: usize) -> Result<Parsed, String> {
    let piece_bytes = piece_bytes.clamp(16, 64 << 20);
    use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
    use std::sync::mpsc;

    // Three jobs side by side: this thread reads, gunzips and cuts; the
    // pool parses the pieces; one more thread joins them, in document
    // order, as soon as every earlier piece is joined, so finished pieces
    // do not pile up next to the columns they end up in.
    let (done, ready) = mpsc::channel::<(usize, Result<Parsed, String>)>();
    let failed = AtomicBool::new(false);
    let in_flight = AtomicUsize::new(0);
    let max_in_flight = 2 * rayon::current_num_threads().max(1);
    let mut seq = 0usize;
    let mut carry: Vec<u8> = Vec::new();
    let mut tail: Option<Result<Parsed, String>> = None;
    let mut read_error: Option<String> = None;

    let joined: Result<Joined, String> = std::thread::scope(|threads| {
        let failed = &failed;
        let joiner = threads.spawn(move || {
            let mut joined = Joined::default();
            let mut waiting: Vec<(usize, Parsed)> = Vec::new();
            let mut error: Option<String> = None;
            for (id, piece) in ready {
                match piece {
                    Err(e) => {
                        error.get_or_insert(e);
                        failed.store(true, Ordering::Relaxed);
                    }
                    Ok(p) if error.is_none() => waiting.push((id, p)),
                    Ok(_) => {}
                }
                while let Some(k) = waiting.iter().position(|w| w.0 == joined.pieces) {
                    let (_, p) = waiting.swap_remove(k);
                    joined.add(p);
                }
            }
            match error {
                Some(e) => Err(e),
                None => Ok(joined),
            }
        });
        rayon::scope(|scope| {
            let in_flight = &in_flight;
            loop {
                // Top the buffer up to a piece and a bit.
                // read_to_end fills spare capacity without zeroing it first.
                let mut eof = false;
                carry.reserve(piece_bytes);
                match std::io::Read::read_to_end(&mut std::io::Read::take(&mut src, piece_bytes as u64), &mut carry) {
                    Ok(n) => eof = n < piece_bytes,
                    Err(e) => {
                        read_error = Some(format!("cannot read the XES file: {e}"));
                        eof = true;
                    }
                }
                if read_error.is_some() || failed.load(Ordering::Relaxed) {
                    break;
                }
                let cut = if eof { None } else { last_trace_start(&carry) };
                let opaque = cut.is_some_and(|c| ends_in_opaque_section(&carry[..c]));
                if eof || opaque {
                    // The rest in one pass: what is buffered, then the source.
                    let head = std::mem::take(&mut carry);
                    let open: &[u8] = if seq == 0 { b"" } else { ROOT };
                    let rest = std::io::Read::chain(open, std::io::Read::chain(std::io::Cursor::new(head), &mut src));
                    tail = Some(parse(Reader::from_reader(std::io::BufReader::with_capacity(1 << 20, rest))));
                    break;
                }
                let Some(cut) = cut else {
                    continue; // no trace start in sight yet: read on
                };
                let rest = carry.split_off(cut);
                let piece = std::mem::replace(&mut carry, rest);
                let id = seq;
                seq += 1;
                let work = move || {
                    let open: &[u8] = if id == 0 { b"" } else { ROOT };
                    (id, parse(Reader::from_reader(std::io::Read::chain(open, piece.as_slice()))))
                };
                if in_flight.load(Ordering::Relaxed) >= max_in_flight {
                    // The cores are behind: parse this piece here instead
                    // of reading further ahead.
                    let _ = done.send(work());
                } else {
                    in_flight.fetch_add(1, Ordering::Relaxed);
                    let done = done.clone();
                    scope.spawn(move |_| {
                        let _ = done.send(work());
                        in_flight.fetch_sub(1, Ordering::Relaxed);
                    });
                }
            }
        });
        // Every piece is parsed and sent; closing the channel ends the joiner.
        drop(done);
        joiner.join().unwrap_or_else(|_| Err("the XES reader failed while joining its pieces".to_string()))
    });
    if let Some(e) = read_error {
        return Err(e);
    }
    let mut joined = joined?;
    release_freed_memory();
    if let Some(t) = tail {
        let t = t?;
        if joined.pieces == 0 {
            return Ok(t); // the whole document in one pass
        }
        joined.add(t);
    }
    Ok(Parsed { n_rows: joined.n_rows, event_cols: joined.events.cols, trace_cols: joined.traces.cols })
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

fn object_array<'py>(py: Python<'py>, items: Vec<PyObject>) -> Bound<'py, numpy::PyArray1<PyObject>> {
    numpy::PyArray1::from_owned_object_array(py, numpy::ndarray::Array1::from_vec(items))
}

fn column_to_py<'py>(py: Python<'py>, mut c: Column, n: usize) -> PyResult<Bound<'py, PyDict>> {
    let d = PyDict::new(py);
    d.set_item("name", &c.name)?;
    let complete = c.covered() == n;
    let kinds = c.kinds;
    // An event column with a value on every row is its array already.
    let whole = complete && c.ends.is_empty();
    if kinds == K_INT && complete {
        let arr: Vec<i64> = match std::mem::replace(&mut c.data, Data::Empty) {
            Data::Int(v) if whole => v,
            data => {
                c.data = data;
                c.rows().map(|(_, k)| if let Cell::Int(i) = c.cell(k) { i } else { 0 }).collect()
            }
        };
        d.set_item("kind", "int")?;
        d.set_item("data", arr.into_pyarray(py))?;
    } else if kinds != 0 && kinds & !(K_INT | K_FLOAT) == 0 {
        let arr: Vec<f64> = match std::mem::replace(&mut c.data, Data::Empty) {
            Data::Float(v) if whole => v,
            data => {
                c.data = data;
                let mut arr = vec![f64::NAN; n];
                for (r, k) in c.rows() {
                    arr[r as usize] = match c.cell(k) {
                        Cell::Int(i) => i as f64,
                        Cell::Val(Val::Int(i)) => *i as f64,
                        Cell::Float(f) => f,
                        Cell::Val(Val::Float(f)) => *f,
                        _ => f64::NAN,
                    };
                }
                arr
            }
        };
        d.set_item("kind", "float")?;
        d.set_item("data", arr.into_pyarray(py))?;
    } else if kinds == K_BOOL && complete {
        let arr: Vec<bool> = match std::mem::replace(&mut c.data, Data::Empty) {
            Data::Bool(v) if whole => v,
            data => {
                c.data = data;
                c.rows().map(|(_, k)| matches!(c.cell(k), Cell::Bool(true))).collect()
            }
        };
        d.set_item("kind", "bool")?;
        d.set_item("data", arr.into_pyarray(py))?;
    } else if kinds == K_DATE {
        let arr: Vec<i64> = match std::mem::replace(&mut c.data, Data::Empty) {
            Data::Date(v) if whole => v,
            data => {
                c.data = data;
                let mut arr = vec![NO_DATE; n]; // NaT
                for (r, k) in c.rows() {
                    if let Cell::Date(ns) = c.cell(k) {
                        arr[r as usize] = ns;
                    }
                }
                arr
            }
        };
        d.set_item("kind", "date")?;
        d.set_item("data", arr.into_pyarray(py))?;
    } else if kinds == K_STR {
        let nan = f64::NAN.into_pyobject(py)?.into_any().unbind();
        // Equal values share one Python string: trace attributes repeat on
        // every event of the case, and most event values repeat too.
        let strings: Vec<PyObject> =
            c.strs.iter().map(|s| pyo3::types::PyString::new(py, s).into_any().unbind()).collect();
        let mut items: Vec<PyObject> = Vec::with_capacity(n);
        let mut next = 0u32;
        if let (true, Data::Sym(ids)) = (whole, &c.data) {
            // A value on every row: the cells are the ids, in order.
            items.extend(ids.iter().map(|&id| strings[id as usize].clone_ref(py)));
            next = n as u32;
        }
        for (r, k) in c.rows().take(if next == 0 { usize::MAX } else { 0 }) {
            while next < r {
                items.push(nan.clone_ref(py));
                next += 1;
            }
            if let Cell::Sym(id) = c.cell(k) {
                items.push(strings[id as usize].clone_ref(py));
            } else {
                items.push(nan.clone_ref(py));
            }
            next += 1;
        }
        while (next as usize) < n {
            items.push(nan.clone_ref(py));
            next += 1;
        }
        d.set_item("kind", "object")?;
        d.set_item("data", object_array(py, items))?;
        // Freeing millions of strings need not hold the caller up.
        rayon::spawn(move || drop(c));
    } else {
        let nan = f64::NAN.into_pyobject(py)?.into_any().unbind();
        let mut items: Vec<PyObject> = Vec::with_capacity(n);
        let mut next = 0u32;
        for (r, k) in c.rows() {
            while next < r {
                items.push(nan.clone_ref(py));
                next += 1;
            }
            items.push(match c.cell(k) {
                Cell::Sym(id) => pyo3::types::PyString::new(py, &c.strs[id as usize]).into_any().unbind(),
                Cell::Int(i) => val_to_py(py, &Val::Int(i))?,
                Cell::Float(f) => val_to_py(py, &Val::Float(f))?,
                Cell::Bool(b) => val_to_py(py, &Val::Bool(b))?,
                Cell::Date(ns) => val_to_py(py, &Val::Date((ns != NO_DATE).then_some(ns)))?,
                Cell::Val(v) => val_to_py(py, v)?,
            });
            next += 1;
        }
        while (next as usize) < n {
            items.push(nan.clone_ref(py));
            next += 1;
        }
        d.set_item("kind", "object")?;
        d.set_item("data", object_array(py, items))?;
    }
    Ok(d)
}

fn parsed_to_py<'py>(py: Python<'py>, parsed: Parsed, compact: bool) -> PyResult<Bound<'py, PyDict>> {
    let n = parsed.n_rows as usize;
    // Column order: by the first row that has the attribute; within a row,
    // the event's attributes in document order, then the trace's.
    let mut order: Vec<(u32, u8, usize, Column)> = Vec::new();
    for (i, c) in parsed.event_cols.into_iter().enumerate() {
        order.push((c.rows.first().copied().unwrap_or(u32::MAX), 0, i, c));
    }
    for (i, c) in parsed.trace_cols.into_iter().enumerate() {
        order.push((c.rows.first().copied().unwrap_or(u32::MAX), 1, i, c));
    }
    order.sort_by_key(|o| (o.0, o.1, o.2));
    let cols = PyList::empty(py);
    // Each column is freed as soon as its Python form exists.
    for (_, _, _, mut c) in order {
        if compact && !c.ends.is_empty() && c.kinds & K_OBJ == 0 && c.covered() == n {
            // A trace attribute that every trace has: one value per trace
            // and how many rows each covers. numpy repeats them, instead
            // of this loop filling in millions of cells one by one.
            let lengths: Vec<i64> = c.rows.iter().zip(&c.ends).map(|(r, e)| (e - r) as i64).collect();
            let k = c.rows.len();
            c.rows = (0..k as u32).collect();
            c.ends = Vec::new();
            let d = column_to_py(py, c, k)?;
            d.set_item("repeat", lengths.into_pyarray(py))?;
            cols.append(d)?;
            continue;
        }
        cols.append(column_to_py(py, c, n)?)?;
    }
    release_freed_memory();
    let out = PyDict::new(py);
    out.set_item("n_rows", n)?;
    out.set_item("columns", cols)?;
    Ok(out)
}

/// Parse XES bytes (already decompressed) into columns.
///
/// Returns `{"n_rows": int, "columns": [{"name", "kind", "data"}...]}`, event
/// attributes first in order of first appearance, then `case:` trace
/// attributes. `kind` is `int` / `float` / `bool` (numpy arrays),
/// `date` (int64 ns, `i64::MIN` for missing) or `object` (an object array
/// with NaN for missing).
///
/// `piece_bytes` is the size of the pieces parsed in parallel; tests pass
/// a tiny one to put a cut between every two traces.
///
/// With `compact`, a trace attribute that every trace has comes as one
/// value per trace plus `repeat`, the number of rows of each trace; the
/// caller expands it (`numpy.repeat`).
#[pyfunction]
#[pyo3(signature = (data, piece_bytes=PIECE, compact=false))]
pub fn xes_read<'py>(py: Python<'py>, data: &[u8], piece_bytes: usize, compact: bool) -> PyResult<Bound<'py, PyDict>> {
    let parsed = py.allow_threads(|| parse_pieces(data, piece_bytes)).map_err(PyValueError::new_err)?;
    parsed_to_py(py, parsed, compact)
}

/// :func:`xes_read` of a file, plain or gzipped. The file is read (and
/// decompressed) as it is parsed, so neither the file nor the XML text is
/// ever in memory as a whole.
#[pyfunction]
#[pyo3(signature = (path, piece_bytes=PIECE, compact=false))]
pub fn xes_read_path<'py>(py: Python<'py>, path: std::path::PathBuf, piece_bytes: usize, compact: bool) -> PyResult<Bound<'py, PyDict>> {
    use std::io::{BufReader, Read, Seek};
    let parsed = py
        .allow_threads(|| -> Result<Parsed, String> {
            let mut file = std::fs::File::open(&path).map_err(|e| format!("cannot open {}: {e}", path.display()))?;
            let mut magic = [0u8; 2];
            let got = file.read(&mut magic).map_err(|e| e.to_string())?;
            file.rewind().map_err(|e| e.to_string())?;
            if got == 2 && magic == [0x1f, 0x8b] {
                // MultiGzDecoder reads every member, like Python's gzip.
                parse_pieces(flate2::read::MultiGzDecoder::new(BufReader::with_capacity(1 << 16, file)), piece_bytes)
            } else {
                parse_pieces(file, piece_bytes)
            }
        })
        .map_err(PyValueError::new_err)?;
    parsed_to_py(py, parsed, compact)
}

// ── writing ──────────────────────────────────────────────────────────

use std::io::Write;

fn escape_char(out: &mut Vec<u8>, ch: char) {
    match ch {
        '&' => out.extend_from_slice(b"&amp;"),
        '<' => out.extend_from_slice(b"&lt;"),
        '>' => out.extend_from_slice(b"&gt;"),
        '"' => out.extend_from_slice(b"&quot;"),
        '\'' => out.extend_from_slice(b"&apos;"),
        // XML 1.0 forbids most control characters, even escaped.
        c if (c as u32) < 0x20 && c != '\t' && c != '\n' && c != '\r' => {}
        c => {
            let mut buf = [0u8; 4];
            out.extend_from_slice(c.encode_utf8(&mut buf).as_bytes());
        }
    }
}

/// True for a byte that goes into the document as it is: ASCII, not a
/// control character, none of the five that XML escapes.
#[inline]
fn plain_byte(b: u8) -> bool {
    b >= 0x20 && b < 0x80 && !matches!(b, b'&' | b'<' | b'>' | b'"' | b'\'')
}

fn escape_into(out: &mut Vec<u8>, s: &str) {
    if s.bytes().all(plain_byte) {
        out.extend_from_slice(s.as_bytes());
        return;
    }
    for ch in s.chars() {
        escape_char(out, ch);
    }
}

/// Escape a Python str read in place (no UTF-8 copy is made of it).
fn escape_text(out: &mut Vec<u8>, t: &crate::discovery::log::Text) -> PyResult<()> {
    if let Some(bytes) = t.narrow() {
        // Nearly every value is plain ASCII and is copied in one go.
        if bytes.iter().copied().all(plain_byte) {
            out.extend_from_slice(bytes);
        } else {
            for &b in bytes {
                escape_char(out, b as char);
            }
        }
        return Ok(());
    }
    for c in t.chars() {
        let ch = char::from_u32(c).ok_or_else(|| PyValueError::new_err("a text value holds a lone surrogate"))?;
        escape_char(out, ch);
    }
    Ok(())
}

/// The arrays of one column, held for as long as the document is written.
enum WCol<'a> {
    Str(Vec<Option<String>>),
    /// An object array read in place: str cells, others where the mask says missing.
    Obj(PyReadonlyArray1<'a, PyObject>, Option<PyReadonlyArray1<'a, bool>>),
    Int(PyReadonlyArray1<'a, i64>, PyReadonlyArray1<'a, bool>),
    Float(PyReadonlyArray1<'a, f64>),
    Bool(PyReadonlyArray1<'a, bool>, PyReadonlyArray1<'a, bool>),
    Date(PyReadonlyArray1<'a, i64>, PyReadonlyArray1<'a, bool>),
}

/// A column as slices, for the inner loop.
enum Cells<'a> {
    Str(&'a [Option<String>]),
    Obj(Objs<'a>, Option<std::borrow::Cow<'a, [bool]>>),
    Int(std::borrow::Cow<'a, [i64]>, std::borrow::Cow<'a, [bool]>),
    Float(std::borrow::Cow<'a, [f64]>),
    Bool(std::borrow::Cow<'a, [bool]>, std::borrow::Cow<'a, [bool]>),
    Date(std::borrow::Cow<'a, [i64]>, std::borrow::Cow<'a, [bool]>),
}

/// The cells of an object column: the array's own, or gathered from a
/// strided view.
enum Objs<'a> {
    Borrowed(&'a [PyObject]),
    Owned(Vec<PyObject>),
}

impl std::ops::Deref for Objs<'_> {
    type Target = [PyObject];
    fn deref(&self) -> &[PyObject] {
        match self {
            Objs::Borrowed(s) => s,
            Objs::Owned(v) => v,
        }
    }
}

fn cow<'a, T: numpy::Element + Clone>(a: &'a PyReadonlyArray1<'_, T>) -> std::borrow::Cow<'a, [T]> {
    match a.as_slice() {
        Ok(s) => std::borrow::Cow::Borrowed(s),
        Err(_) => std::borrow::Cow::Owned(a.as_array().iter().cloned().collect()),
    }
}

impl WCol<'_> {
    fn cells<'a>(&'a self, py: Python<'_>) -> Cells<'a> {
        match self {
            WCol::Str(v) => Cells::Str(v),
            WCol::Obj(v, m) => Cells::Obj(
                match v.as_slice() {
                    Ok(s) => Objs::Borrowed(s),
                    Err(_) => Objs::Owned(v.as_array().iter().map(|o| o.clone_ref(py)).collect()),
                },
                m.as_ref().map(cow),
            ),
            WCol::Int(v, m) => Cells::Int(cow(v), cow(m)),
            WCol::Float(v) => Cells::Float(cow(v)),
            WCol::Bool(v, m) => Cells::Bool(cow(v), cow(m)),
            WCol::Date(v, m) => Cells::Date(cow(v), cow(m)),
        }
    }
}

impl Cells<'_> {
    fn len(&self) -> usize {
        match self {
            Cells::Str(v) => v.len(),
            Cells::Obj(v, m) => m.as_ref().map_or(v.len(), |m| v.len().min(m.len())),
            Cells::Int(v, m) | Cells::Date(v, m) => v.len().min(m.len()),
            Cells::Float(v) => v.len(),
            Cells::Bool(v, m) => v.len().min(m.len()),
        }
    }

    fn tag(&self) -> &'static str {
        match self {
            Cells::Str(_) | Cells::Obj(..) => "string",
            Cells::Int(..) => "int",
            Cells::Float(_) => "float",
            Cells::Bool(..) => "boolean",
            Cells::Date(..) => "date",
        }
    }

    fn missing(&self, i: usize) -> bool {
        match self {
            Cells::Str(v) => v[i].is_none(),
            Cells::Obj(_, m) => m.as_ref().is_some_and(|m| m[i]),
            Cells::Int(_, m) | Cells::Date(_, m) => m[i],
            Cells::Bool(_, m) => m[i],
            Cells::Float(v) => v[i].is_nan(),
        }
    }

    /// Append the escaped value of row `i`, which is not missing. Without
    /// `py` (on a thread that does not hold the GIL) a cell that needs
    /// Python to be turned into text is not written and false comes back.
    fn write(&self, py: Option<Python<'_>>, i: usize, out: &mut Vec<u8>) -> PyResult<bool> {
        match self {
            Cells::Str(v) => escape_into(out, v[i].as_deref().unwrap_or("")),
            Cells::Obj(v, _) => {
                let obj = &v[i];
                match (unsafe { crate::discovery::log::text_of(obj.as_ptr()) }, py) {
                    (Some(t), _) => escape_text(out, &t)?,
                    // Not a plain str (a bool, a number, a str subclass): its str().
                    (None, Some(py)) => escape_into(out, obj.bind(py).str()?.to_str()?),
                    // True and False are two objects known by address: a
                    // boolean attribute that some events lack is a column
                    // of those and NaN.
                    (None, None) if obj.as_ptr() == unsafe { pyo3::ffi::Py_True() } => out.extend_from_slice(b"True"),
                    (None, None) if obj.as_ptr() == unsafe { pyo3::ffi::Py_False() } => out.extend_from_slice(b"False"),
                    (None, None) => return Ok(false),
                }
            }
            Cells::Int(v, _) => {
                let _ = write!(out, "{}", v[i]);
            }
            Cells::Float(v) => {
                let _ = write!(out, "{:?}", v[i]);
            }
            Cells::Bool(v, _) => out.extend_from_slice(if v[i] { b"true" } else { b"false" }),
            Cells::Date(v, _) => write_datetime_ns(out, v[i]),
        }
        Ok(true)
    }
}

/// The traces `bounds[k]..bounds[k + 1]` as XML, appended to `out`. False
/// when a cell needed Python and `py` was not given; `out` is then of no
/// use.
fn write_traces(
    py: Option<Python<'_>>,
    bounds: &[usize],
    order: Option<&[i64]>,
    trace_cols: &[(Vec<u8>, Cells)],
    event_cols: &[(Vec<u8>, Cells)],
    out: &mut Vec<u8>,
) -> PyResult<bool> {
    let row = |r: usize| order.map_or(r, |o| o[r] as usize);
    for w in bounds.windows(2) {
        let (s, e) = (w[0], w[1]);
        if s >= e {
            continue;
        }
        out.extend_from_slice(b"\t<trace>\n");
        let first = row(s);
        for (lead, cells) in trace_cols {
            if !cells.missing(first) {
                out.extend_from_slice(lead);
                if !cells.write(py, first, out)? {
                    return Ok(false);
                }
                out.extend_from_slice(b"\"/>\n");
            }
        }
        for r in s..e {
            let i = row(r);
            out.extend_from_slice(b"\t\t<event>\n");
            for (lead, cells) in event_cols {
                if !cells.missing(i) {
                    out.extend_from_slice(lead);
                    if !cells.write(py, i, out)? {
                        return Ok(false);
                    }
                    out.extend_from_slice(b"\"/>\n");
                }
            }
            out.extend_from_slice(b"\t\t</event>\n");
        }
        out.extend_from_slice(b"\t</trace>\n");
    }
    Ok(true)
}

/// Where the document goes: a file, a chunk at a time, or memory.
enum Sink {
    File(std::fs::File),
    Memory(Vec<u8>),
}

impl Sink {
    /// Move what `buf` holds to the sink once it is big enough (or `all`).
    fn take(&mut self, buf: &mut Vec<u8>, all: bool) -> PyResult<()> {
        if !all && buf.len() < (1 << 20) {
            return Ok(());
        }
        match self {
            Sink::File(f) => f.write_all(buf)?,
            Sink::Memory(m) => m.extend_from_slice(buf),
        }
        buf.clear();
        Ok(())
    }

    /// Append the buffers, in order.
    fn put_all(&mut self, bufs: &[Vec<u8>]) -> std::io::Result<()> {
        for b in bufs {
            match self {
                Sink::File(f) => f.write_all(b)?,
                Sink::Memory(m) => m.extend_from_slice(b),
            }
        }
        Ok(())
    }
}

/// Serialise a log as XES. `trace_starts` are the row positions where each
/// trace begins (rows grouped by case, in output order). Each column is
/// `(key, kind, data, missing_mask)`; a key starting with `case:` is a trace
/// attribute taken from the trace's first row. `kind` is `str` (list of
/// str/None), `obj` (object array of str, read in place, with a mask of
/// the missing cells), `int`, `float`, `bool` or `date` (int64 ns).
///
/// With `order`, output row r is input row `order[r]`, so the caller does
/// not have to reorder its columns. With `path` the document is written to
/// that file a megabyte at a time and None is returned; a log of millions
/// of events never exists in memory as XML. Without it the bytes are
/// returned.
#[pyfunction]
#[pyo3(signature = (n_rows, trace_starts, columns, path=None, order=None))]
pub fn xes_write<'py>(
    py: Python<'py>,
    n_rows: usize,
    trace_starts: Vec<usize>,
    columns: Vec<(String, String, Bound<'py, PyAny>, Option<Bound<'py, PyAny>>)>,
    path: Option<std::path::PathBuf>,
    order: Option<PyReadonlyArray1<'py, i64>>,
) -> PyResult<Option<Bound<'py, PyBytes>>> {
    let mut held: Vec<(Vec<u8>, bool, WCol)> = Vec::new();
    let mut prefixes: Vec<String> = Vec::new();
    for (key, kind, data, mask) in &columns {
        let is_trace = key.starts_with("case:");
        let name = if is_trace { &key["case:".len()..] } else { key.as_str() };
        if let Some((p, _)) = name.split_once(':') {
            prefixes.push(p.to_string());
        }
        let mask_arr = |m: &Option<Bound<'py, PyAny>>| -> PyResult<PyReadonlyArray1<'py, bool>> {
            m.as_ref().ok_or_else(|| PyValueError::new_err("mask required"))?.extract()
        };
        let col = match kind.as_str() {
            "str" => WCol::Str(data.extract()?),
            "obj" => WCol::Obj(data.extract()?, mask.as_ref().map(|m| m.extract()).transpose()?),
            "int" => WCol::Int(data.extract()?, mask_arr(mask)?),
            "float" => WCol::Float(data.extract()?),
            "bool" => WCol::Bool(data.extract()?, mask_arr(mask)?),
            "date" => WCol::Date(data.extract()?, mask_arr(mask)?),
            k => return Err(PyValueError::new_err(format!("unknown column kind {k}"))),
        };
        let mut escaped = Vec::new();
        escape_into(&mut escaped, name);
        held.push((escaped, is_trace, col));
    }
    let order = match &order {
        Some(o) => {
            let o = o.as_slice()?;
            if o.len() != n_rows {
                return Err(PyValueError::new_err("order must have one entry per row"));
            }
            if o.iter().any(|&x| x < 0 || x as usize >= n_rows) {
                return Err(PyValueError::new_err("order holds a row that does not exist"));
            }
            Some(o)
        }
        None => None,
    };
    // Per column: its cells as slices and everything of its line that
    // comes before the value, `<tag key="name" value="`, built once.
    let mut trace_cols: Vec<(Vec<u8>, Cells)> = Vec::new();
    let mut event_cols: Vec<(Vec<u8>, Cells)> = Vec::new();
    for (name, is_trace, col) in &held {
        let cells = col.cells(py);
        if cells.len() < n_rows {
            return Err(PyValueError::new_err("a column is shorter than n_rows"));
        }
        let mut lead: Vec<u8> = Vec::new();
        lead.extend_from_slice(if *is_trace { b"\t\t<".as_slice() } else { b"\t\t\t<".as_slice() });
        lead.extend_from_slice(cells.tag().as_bytes());
        lead.extend_from_slice(b" key=\"");
        lead.extend_from_slice(name);
        lead.extend_from_slice(b"\" value=\"");
        if *is_trace {
            trace_cols.push((lead, cells));
        } else {
            event_cols.push((lead, cells));
        }
    }
    let mut sink = match &path {
        Some(p) => Sink::File(std::fs::File::create(p)?),
        None => Sink::Memory(Vec::with_capacity(n_rows * 200 + 1024)),
    };
    let mut out: Vec<u8> = Vec::with_capacity((1 << 20) + 4096);
    out.extend_from_slice(b"<?xml version=\"1.0\" encoding=\"UTF-8\" ?>\n");
    out.extend_from_slice(b"<log xes.version=\"1849-2016\" xes.features=\"nested-attributes\" xmlns=\"http://www.xes-standard.org/\">\n");
    for (name, prefix) in [("Concept", "concept"), ("Time", "time"), ("Organizational", "org"), ("Lifecycle", "lifecycle")] {
        if prefix == "concept" || prefix == "time" || prefixes.iter().any(|p| p == prefix) {
            out.extend_from_slice(
                format!("\t<extension name=\"{name}\" prefix=\"{prefix}\" uri=\"http://www.xes-standard.org/{prefix}.xesext\"/>\n")
                    .as_bytes(),
            );
        }
    }
    out.extend_from_slice(b"\t<classifier name=\"Activity\" keys=\"concept:name\"/>\n");
    let mut bounds = trace_starts;
    bounds.push(n_rows);
    sink.take(&mut out, true)?;
    // Runs of traces of a few thousand rows each are turned into XML side
    // by side and written in order. This thread keeps the GIL throughout,
    // so the Python strs the others read in place cannot change under
    // them. A run with a cell that needs Python (a number or a bool in an
    // object column) is done here instead.
    const RUN_ROWS: usize = 4096;
    let mut runs: Vec<(usize, usize)> = Vec::new(); // bounds[a..=b]
    let mut start = 0usize;
    for k in 1..bounds.len() {
        if bounds[k].saturating_sub(bounds[start]) >= RUN_ROWS || k == bounds.len() - 1 {
            runs.push((start, k));
            start = k;
        }
    }
    // A group of runs is turned into XML while the group before it is
    // written by another thread: copying 2 GB into the page cache takes
    // longer than producing it. Two sets of buffers go back and forth.
    let n_bufs = rayon::current_num_threads().max(1);
    let (to_writer, from_main) = std::sync::mpsc::sync_channel::<(Vec<Vec<u8>>, usize)>(0);
    let (to_main, from_writer) = std::sync::mpsc::channel::<Vec<Vec<u8>>>();
    let (mut sink, written) = std::thread::scope(|threads| {
        let writer = threads.spawn(move || {
            let mut result = Ok(());
            for (bufs, used) in from_main {
                if result.is_ok() {
                    result = sink.put_all(&bufs[..used]);
                }
                let _ = to_main.send(bufs);
            }
            (sink, result)
        });
        let mut spare: Vec<Vec<Vec<u8>>> = vec![(0..n_bufs).map(|_| Vec::new()).collect(); 2];
        let mut rendered: PyResult<()> = Ok(());
        for group in runs.chunks(n_bufs) {
            use rayon::prelude::*;
            let mut bufs = match spare.pop() {
                Some(b) => b,
                None => match from_writer.recv() {
                    Ok(b) => b,
                    Err(_) => break,
                },
            };
            let done: Vec<PyResult<bool>> = group
                .par_iter()
                .zip(bufs.par_iter_mut())
                .map(|(&(a, b), buf)| {
                    buf.clear();
                    write_traces(None, &bounds[a..=b], order, &trace_cols, &event_cols, buf)
                })
                .collect();
            for ((&(a, b), ok), buf) in group.iter().zip(done).zip(bufs.iter_mut()) {
                let ok = match ok {
                    Ok(true) => Ok(()),
                    Ok(false) => {
                        buf.clear();
                        write_traces(Some(py), &bounds[a..=b], order, &trace_cols, &event_cols, buf).map(|_| ())
                    }
                    Err(e) => Err(e),
                };
                if rendered.is_ok() {
                    rendered = ok;
                }
            }
            if rendered.is_err() || to_writer.send((bufs, group.len())).is_err() {
                break;
            }
        }
        drop(to_writer);
        let (sink, written) = writer.join().expect("the XES writing thread does not panic");
        (sink, rendered.and(written.map_err(PyErr::from)))
    });
    written?;
    out.extend_from_slice(b"</log>\n");
    sink.take(&mut out, true)?;
    Ok(match sink {
        Sink::File(mut f) => {
            f.flush()?;
            None
        }
        Sink::Memory(m) => Some(PyBytes::new(py, &m)),
    })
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
