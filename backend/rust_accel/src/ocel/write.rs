//! OCEL 2.0 JSON writer, following the JSON schema of the OCEL 2.0
//! specification (ocel-standard.org): objectTypes, eventTypes, objects
//! (with time-stamped attribute values and object-to-object
//! relationships) and events (with attributes and event-to-object
//! relationships).

use numpy::PyReadonlyArray1;
use pyo3::exceptions::{PyOSError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyBool, PyFloat, PyInt, PyString};
use serde_json::Value;
use std::io::Write;

use crate::discovery::log::{text_of, Text};
use crate::misc::runs::{write_runs, RunsError};
use crate::misc::xes::Objs;

/// Days since 1970-01-01 to (year, month, day), proleptic Gregorian.
fn civil(days: i64) -> (i64, u32, u32) {
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z.rem_euclid(146_097);
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = (doy - (153 * mp + 2) / 5 + 1) as u32;
    let m = if mp < 10 { mp + 3 } else { mp - 9 } as u32;
    let y = yoe + era * 400 + if m <= 2 { 1 } else { 0 };
    (y, m, d)
}

/// ISO 8601 UTC text for a timestamp in ns since the epoch.
pub fn iso(ns: i64) -> String {
    let secs = ns.div_euclid(1_000_000_000);
    let frac = ns.rem_euclid(1_000_000_000);
    let (y, mo, d) = civil(secs.div_euclid(86_400));
    let sod = secs.rem_euclid(86_400);
    let (h, mi, s) = (sod / 3600, (sod % 3600) / 60, sod % 60);
    let mut out = format!("{y:04}-{mo:02}-{d:02}T{h:02}:{mi:02}:{s:02}");
    if frac != 0 {
        let f = format!("{frac:09}");
        out.push('.');
        out.push_str(f.trim_end_matches('0'));
    }
    out.push('Z');
    out
}

fn py_value(v: &Bound<'_, PyAny>) -> PyResult<Option<Value>> {
    if v.is_none() {
        return Ok(None);
    }
    if v.downcast::<PyBool>().is_ok() {
        return Ok(Some(Value::Bool(v.extract()?)));
    }
    if v.downcast::<PyInt>().is_ok() {
        return Ok(Some(match v.extract::<i64>() {
            Ok(i) => Value::from(i),
            Err(_) => Value::String(v.str()?.to_string()),
        }));
    }
    if v.downcast::<PyFloat>().is_ok() {
        let f: f64 = v.extract()?;
        return Ok(if f.is_nan() { None } else { serde_json::Number::from_f64(f).map(Value::Number) });
    }
    if let Ok(s) = v.downcast::<PyString>() {
        return Ok(Some(Value::String(s.to_str()?.to_string())));
    }
    // numpy scalars and anything else.
    if let Ok(f) = v.extract::<f64>() {
        if v.hasattr("is_integer")? || f.is_nan() {
            return Ok(if f.is_nan() { None } else { serde_json::Number::from_f64(f).map(Value::Number) });
        }
    }
    Ok(Some(Value::String(v.str()?.to_string())))
}

/// Group positions 0..n by owner: CSR offsets and the positions in order.
fn csr(owner: &[i64], n: usize) -> PyResult<(Vec<usize>, Vec<usize>)> {
    let mut off = vec![0usize; n + 1];
    for &o in owner {
        if o < 0 || o as usize >= n {
            return Err(PyValueError::new_err("owner index out of range"));
        }
        off[o as usize + 1] += 1;
    }
    for i in 0..n {
        off[i + 1] += off[i];
    }
    let mut fill = off.clone();
    let mut pos = vec![0usize; owner.len()];
    for (i, &o) in owner.iter().enumerate() {
        pos[fill[o as usize]] = i;
        fill[o as usize] += 1;
    }
    Ok((off, pos))
}

type TypeDecls = Vec<(String, Vec<(String, String)>)>;

struct W<T: Write>(T);

impl<T: Write> W<T> {
    fn raw(&mut self, s: &str) -> std::io::Result<()> {
        self.0.write_all(s.as_bytes())
    }
    fn s(&mut self, s: &str) -> std::io::Result<()> {
        // Nearly every string needs no escaping: quotes around it will do.
        if s.bytes().all(|b| b >= 0x20 && b != b'"' && b != b'\\') {
            self.0.write_all(b"\"")?;
            self.0.write_all(s.as_bytes())?;
            return self.0.write_all(b"\"");
        }
        serde_json::to_writer(&mut self.0, s).map_err(std::io::Error::other)
    }
    fn decls(&mut self, key: &str, decls: &TypeDecls) -> std::io::Result<()> {
        self.raw(&format!("\"{key}\":["))?;
        for (i, (name, attrs)) in decls.iter().enumerate() {
            if i > 0 {
                self.raw(",")?;
            }
            self.raw("{\"name\":")?;
            self.s(name)?;
            self.raw(",\"attributes\":[")?;
            for (j, (an, at)) in attrs.iter().enumerate() {
                if j > 0 {
                    self.raw(",")?;
                }
                self.raw("{\"name\":")?;
                self.s(an)?;
                self.raw(",\"type\":")?;
                self.s(at)?;
                self.raw("}")?;
            }
            self.raw("]}")?;
        }
        self.raw("]")
    }
}

fn io(e: PyErr) -> std::io::Error {
    std::io::Error::other(e.to_string())
}

/// One character of a JSON string, escaped the way serde_json escapes it.
fn json_char(out: &mut Vec<u8>, ch: char) {
    match ch {
        '"' => out.extend_from_slice(b"\\\""),
        '\\' => out.extend_from_slice(b"\\\\"),
        '\u{08}' => out.extend_from_slice(b"\\b"),
        '\u{0c}' => out.extend_from_slice(b"\\f"),
        '\n' => out.extend_from_slice(b"\\n"),
        '\r' => out.extend_from_slice(b"\\r"),
        '\t' => out.extend_from_slice(b"\\t"),
        c if (c as u32) < 0x20 => {
            const HEX: &[u8; 16] = b"0123456789abcdef";
            out.extend_from_slice(b"\\u00");
            out.push(HEX[(c as usize) >> 4]);
            out.push(HEX[(c as usize) & 15]);
        }
        c => {
            let mut buf = [0u8; 4];
            out.extend_from_slice(c.encode_utf8(&mut buf).as_bytes());
        }
    }
}

/// A Python str as a JSON string, read where it is. False for a str that
/// holds a lone surrogate (Python refuses to encode those).
fn json_text(out: &mut Vec<u8>, t: &Text) -> bool {
    out.push(b'"');
    if let Some(bytes) = t.narrow() {
        // Nearly every string is plain ASCII with nothing to escape.
        if bytes.iter().all(|&b| (0x20..0x80).contains(&b) && b != b'"' && b != b'\\') {
            out.extend_from_slice(bytes);
        } else {
            for &b in bytes {
                json_char(out, b as char);
            }
        }
    } else {
        for c in t.chars() {
            match char::from_u32(c) {
                Some(ch) => json_char(out, ch),
                None => return false,
            }
        }
    }
    out.push(b'"');
    true
}

/// The str `obj` as a JSON string. On a worker (`py` is None) a cell that
/// is not exactly a str, or cannot be encoded, gives false: the calling
/// thread then writes the run, with Python's own conversion and errors.
fn put_str(out: &mut Vec<u8>, obj: &PyObject, py: Option<Python<'_>>) -> std::io::Result<bool> {
    if let Some(t) = unsafe { text_of(obj.as_ptr()) } {
        let start = out.len();
        if json_text(out, &t) {
            return Ok(true);
        }
        out.truncate(start);
    }
    let Some(py) = py else { return Ok(false) };
    let item = obj.bind(py);
    let s = item.downcast::<PyString>().map_err(|e| std::io::Error::other(e.to_string()))?;
    W(out).s(s.to_str().map_err(io)?)?;
    Ok(true)
}

/// Attribute values, sorted out once by the calling thread so that the
/// workers need no Python: a str is written from where it is, anything
/// else (numbers, bools, numpy scalars) is turned into JSON text here.
struct Vals<'a> {
    objs: Objs<'a>,
    kind: Vec<u8>,
    /// JSON text of value k: `json[at[k]..at[k + 1]]`.
    at: Vec<usize>,
    json: Vec<u8>,
}

const MISSING: u8 = 0;
const TEXT: u8 = 1;
const JSON: u8 = 2;

impl<'a> Vals<'a> {
    fn of(py: Python<'_>, objs: Objs<'a>) -> PyResult<Vals<'a>> {
        let mut kind = Vec::with_capacity(objs.len());
        let mut at = Vec::with_capacity(objs.len() + 1);
        let mut json = Vec::new();
        at.push(0);
        for obj in objs.iter() {
            let v = obj.bind(py);
            kind.push(if v.downcast_exact::<PyString>().is_ok() {
                TEXT
            } else {
                match py_value(v)? {
                    None => MISSING,
                    Some(val) => {
                        serde_json::to_writer(&mut json, &val).map_err(|e| PyValueError::new_err(e.to_string()))?;
                        JSON
                    }
                }
            });
            at.push(json.len());
        }
        Ok(Vals { objs, kind, at, json })
    }

    fn len(&self) -> usize {
        self.kind.len()
    }

    /// Value k, which is not missing.
    fn write(&self, out: &mut Vec<u8>, k: usize, py: Option<Python<'_>>) -> std::io::Result<bool> {
        if self.kind[k] == TEXT {
            return put_str(out, &self.objs[k], py);
        }
        out.extend_from_slice(&self.json[self.at[k]..self.at[k + 1]]);
        Ok(true)
    }
}

fn rels(out: &mut Vec<u8>, idx: &[usize], oid: &[PyObject], q: &[PyObject], py: Option<Python<'_>>) -> std::io::Result<bool> {
    out.extend_from_slice(b"\"relationships\":[");
    for (j, &k) in idx.iter().enumerate() {
        if j > 0 {
            out.push(b',');
        }
        out.extend_from_slice(b"{\"objectId\":");
        if !put_str(out, &oid[k], py)? {
            return Ok(false);
        }
        out.extend_from_slice(b",\"qualifier\":");
        if !put_str(out, &q[k], py)? {
            return Ok(false);
        }
        out.push(b'}');
    }
    out.push(b']');
    Ok(true)
}

/// One stretch of the document.
enum Run {
    Head,
    Objects(usize, usize),
    /// Between the last object and the first event.
    Middle,
    Events(usize, usize),
    Tail,
}

/// Write an OCEL as OCEL 2.0 JSON.
///
/// String columns are object arrays of str, read in place. Attribute
/// names come as codes into a short list of names (`*_attr_names`), so
/// the caller does not build a column with one entry per value.
///
/// Objects and events are turned into JSON a few thousand at a time on
/// all cores and written in order (see `misc::runs`).
#[pyfunction]
#[allow(clippy::too_many_arguments)]
pub fn ocel_write_json<'py>(
    py: Python<'py>,
    path: &str,
    object_types: TypeDecls,
    event_types: TypeDecls,
    ob_id: PyReadonlyArray1<'py, PyObject>,
    ob_type: PyReadonlyArray1<'py, PyObject>,
    ob_attr_obj: PyReadonlyArray1<'py, i64>,
    ob_attr_names: Vec<String>,
    ob_attr_name: PyReadonlyArray1<'py, i64>,
    ob_attr_time: PyReadonlyArray1<'py, i64>,
    ob_attr_val: PyReadonlyArray1<'py, PyObject>,
    o2o_src: PyReadonlyArray1<'py, i64>,
    o2o_tgt: PyReadonlyArray1<'py, PyObject>,
    o2o_q: PyReadonlyArray1<'py, PyObject>,
    ev_id: PyReadonlyArray1<'py, PyObject>,
    ev_type: PyReadonlyArray1<'py, PyObject>,
    ev_time: PyReadonlyArray1<'py, i64>,
    ev_attr_ev: PyReadonlyArray1<'py, i64>,
    ev_attr_names: Vec<String>,
    ev_attr_name: PyReadonlyArray1<'py, i64>,
    ev_attr_val: PyReadonlyArray1<'py, PyObject>,
    rel_ev: PyReadonlyArray1<'py, i64>,
    rel_oid: PyReadonlyArray1<'py, PyObject>,
    rel_q: PyReadonlyArray1<'py, PyObject>,
) -> PyResult<()> {
    let (ob_id, ob_type) = (Objs::of(py, &ob_id), Objs::of(py, &ob_type));
    let (o2o_tgt, o2o_q) = (Objs::of(py, &o2o_tgt), Objs::of(py, &o2o_q));
    let (ev_id, ev_type) = (Objs::of(py, &ev_id), Objs::of(py, &ev_type));
    let (rel_oid, rel_q) = (Objs::of(py, &rel_oid), Objs::of(py, &rel_q));
    let (ob_attr_val, ev_attr_val) = (Objs::of(py, &ob_attr_val), Objs::of(py, &ev_attr_val));
    let ob_attr_time = ob_attr_time.as_slice()?;
    let ob_attr_name = ob_attr_name.as_slice()?;
    let ev_attr_name = ev_attr_name.as_slice()?;
    let ev_time = ev_time.as_slice()?;
    if ob_type.len() != ob_id.len() || ev_type.len() != ev_id.len() || ev_time.len() != ev_id.len() {
        return Err(PyValueError::new_err("column lengths differ"));
    }
    if ob_attr_name.len() != ob_attr_val.len() || ob_attr_time.len() != ob_attr_val.len() || ev_attr_name.len() != ev_attr_val.len() {
        return Err(PyValueError::new_err("attribute column lengths differ"));
    }
    if o2o_tgt.len() != o2o_q.len() || rel_oid.len() != rel_q.len() {
        return Err(PyValueError::new_err("relation column lengths differ"));
    }
    let in_range = |codes: &[i64], names: &[String]| codes.iter().all(|&c| c >= 0 && (c as usize) < names.len());
    if !in_range(ob_attr_name, &ob_attr_names) || !in_range(ev_attr_name, &ev_attr_names) {
        return Err(PyValueError::new_err("attribute name code out of range"));
    }
    let (oa_off, oa_pos) = csr(ob_attr_obj.as_slice()?, ob_id.len())?;
    let (oo_off, oo_pos) = csr(o2o_src.as_slice()?, ob_id.len())?;
    let (ea_off, ea_pos) = csr(ev_attr_ev.as_slice()?, ev_id.len())?;
    let (re_off, re_pos) = csr(rel_ev.as_slice()?, ev_id.len())?;
    if oo_pos.len() != o2o_tgt.len() || re_pos.len() != rel_oid.len() {
        return Err(PyValueError::new_err("relation column lengths differ"));
    }
    if oa_pos.len() != ob_attr_val.len() || ea_pos.len() != ev_attr_val.len() {
        return Err(PyValueError::new_err("attribute column lengths differ"));
    }

    let mut file = std::fs::File::create(path).map_err(|e| PyOSError::new_err(e.to_string()))?;
    let os_error = |e: std::io::Error| PyOSError::new_err(e.to_string());
    let ob_vals = Vals::of(py, ob_attr_val).map_err(|e| PyOSError::new_err(e.to_string()))?;
    let ev_vals = Vals::of(py, ev_attr_val).map_err(|e| PyOSError::new_err(e.to_string()))?;
    debug_assert!(ob_vals.len() == oa_pos.len() && ev_vals.len() == ea_pos.len());
    // The attribute names and the dates never change: as JSON once.
    let quoted = |names: &[String]| -> std::io::Result<Vec<Vec<u8>>> {
        names
            .iter()
            .map(|n| {
                let mut b = Vec::new();
                W(&mut b).s(n)?;
                Ok(b)
            })
            .collect()
    };
    let ob_names = quoted(&ob_attr_names).map_err(os_error)?;
    let ev_names = quoted(&ev_attr_names).map_err(os_error)?;

    let object = |out: &mut Vec<u8>, o: usize, py: Option<Python<'_>>| -> std::io::Result<bool> {
        if o > 0 {
            out.push(b',');
        }
        out.extend_from_slice(b"{\"id\":");
        if !put_str(out, &ob_id[o], py)? {
            return Ok(false);
        }
        out.extend_from_slice(b",\"type\":");
        if !put_str(out, &ob_type[o], py)? {
            return Ok(false);
        }
        out.extend_from_slice(b",\"attributes\":[");
        let mut first = true;
        for &k in &oa_pos[oa_off[o]..oa_off[o + 1]] {
            if ob_vals.kind[k] == MISSING {
                continue;
            }
            if !first {
                out.push(b',');
            }
            first = false;
            out.extend_from_slice(b"{\"name\":");
            out.extend_from_slice(&ob_names[ob_attr_name[k] as usize]);
            out.extend_from_slice(b",\"time\":");
            W(&mut *out).s(&iso(ob_attr_time[k]))?;
            out.extend_from_slice(b",\"value\":");
            if !ob_vals.write(out, k, py)? {
                return Ok(false);
            }
            out.push(b'}');
        }
        out.extend_from_slice(b"],");
        if !rels(out, &oo_pos[oo_off[o]..oo_off[o + 1]], &o2o_tgt, &o2o_q, py)? {
            return Ok(false);
        }
        out.push(b'}');
        Ok(true)
    };
    let event = |out: &mut Vec<u8>, e: usize, py: Option<Python<'_>>| -> std::io::Result<bool> {
        if e > 0 {
            out.push(b',');
        }
        out.extend_from_slice(b"{\"id\":");
        if !put_str(out, &ev_id[e], py)? {
            return Ok(false);
        }
        out.extend_from_slice(b",\"type\":");
        if !put_str(out, &ev_type[e], py)? {
            return Ok(false);
        }
        out.extend_from_slice(b",\"time\":");
        W(&mut *out).s(&iso(ev_time[e]))?;
        out.extend_from_slice(b",\"attributes\":[");
        let mut first = true;
        for &k in &ea_pos[ea_off[e]..ea_off[e + 1]] {
            if ev_vals.kind[k] == MISSING {
                continue;
            }
            if !first {
                out.push(b',');
            }
            first = false;
            out.extend_from_slice(b"{\"name\":");
            out.extend_from_slice(&ev_names[ev_attr_name[k] as usize]);
            out.extend_from_slice(b",\"value\":");
            if !ev_vals.write(out, k, py)? {
                return Ok(false);
            }
            out.push(b'}');
        }
        out.extend_from_slice(b"],");
        if !rels(out, &re_pos[re_off[e]..re_off[e + 1]], &rel_oid, &rel_q, py)? {
            return Ok(false);
        }
        out.push(b'}');
        Ok(true)
    };

    const RUN: usize = 2048;
    let mut runs = vec![Run::Head];
    runs.extend((0..ob_id.len()).step_by(RUN).map(|a| Run::Objects(a, ob_id.len().min(a + RUN))));
    runs.push(Run::Middle);
    runs.extend((0..ev_id.len()).step_by(RUN).map(|a| Run::Events(a, ev_id.len().min(a + RUN))));
    runs.push(Run::Tail);
    let render = |k: usize, out: &mut Vec<u8>, py: Option<Python<'_>>| -> std::io::Result<bool> {
        match runs[k] {
            Run::Head => {
                let mut w = W(&mut *out);
                w.raw("{")?;
                w.decls("objectTypes", &object_types)?;
                w.raw(",")?;
                w.decls("eventTypes", &event_types)?;
                w.raw(",\"objects\":[")?;
            }
            Run::Objects(a, b) => {
                for o in a..b {
                    if !object(out, o, py)? {
                        return Ok(false);
                    }
                }
            }
            Run::Middle => out.extend_from_slice(b"],\"events\":["),
            Run::Events(a, b) => {
                for e in a..b {
                    if !event(out, e, py)? {
                        return Ok(false);
                    }
                }
            }
            Run::Tail => out.extend_from_slice(b"]}"),
        }
        Ok(true)
    };
    let written = write_runs(py, runs.len(), |bytes| file.write_all(bytes), |k, out, py| render(k, out, py).map_err(os_error));
    match written {
        Ok(()) => Ok(()),
        Err(RunsError::Render(e)) => Err(e),
        Err(RunsError::Write(e)) => Err(os_error(e)),
    }
}

#[cfg(test)]
mod tests {
    use super::iso;

    #[test]
    fn iso_dates() {
        assert_eq!(iso(0), "1970-01-01T00:00:00Z");
        assert_eq!(iso(1_684_756_482_000_000_000), "2023-05-22T11:54:42Z");
        assert_eq!(iso(1_704_067_200_500_000_000), "2024-01-01T00:00:00.5Z");
        assert_eq!(iso(-1_000_000_000), "1969-12-31T23:59:59Z");
    }
}
