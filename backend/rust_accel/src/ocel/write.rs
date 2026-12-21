//! OCEL 2.0 JSON writer, following the JSON schema of the OCEL 2.0
//! specification (ocel-standard.org): objectTypes, eventTypes, objects
//! (with time-stamped attribute values and object-to-object
//! relationships) and events (with attributes and event-to-object
//! relationships).

use numpy::PyReadonlyArray1;
use pyo3::exceptions::{PyOSError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyBool, PyFloat, PyInt, PyList, PyString};
use serde_json::Value;
use std::io::Write;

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
        serde_json::to_writer(&mut self.0, s).map_err(std::io::Error::other)
    }
    fn v(&mut self, v: &Value) -> std::io::Result<()> {
        serde_json::to_writer(&mut self.0, v).map_err(std::io::Error::other)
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
    fn rels(&mut self, idx: &[usize], oid: &[String], q: &[String]) -> std::io::Result<()> {
        self.raw("\"relationships\":[")?;
        for (j, &k) in idx.iter().enumerate() {
            if j > 0 {
                self.raw(",")?;
            }
            self.raw("{\"objectId\":")?;
            self.s(&oid[k])?;
            self.raw(",\"qualifier\":")?;
            self.s(&q[k])?;
            self.raw("}")?;
        }
        self.raw("]")
    }
}

#[pyfunction]
#[allow(clippy::too_many_arguments)]
pub fn ocel_write_json<'py>(
    path: &str,
    object_types: TypeDecls,
    event_types: TypeDecls,
    ob_id: Vec<String>,
    ob_type: Vec<String>,
    ob_attr_obj: PyReadonlyArray1<'py, i64>,
    ob_attr_name: Vec<String>,
    ob_attr_time: PyReadonlyArray1<'py, i64>,
    ob_attr_val: Bound<'py, PyList>,
    o2o_src: PyReadonlyArray1<'py, i64>,
    o2o_tgt: Vec<String>,
    o2o_q: Vec<String>,
    ev_id: Vec<String>,
    ev_type: Vec<String>,
    ev_time: PyReadonlyArray1<'py, i64>,
    ev_attr_ev: PyReadonlyArray1<'py, i64>,
    ev_attr_name: Vec<String>,
    ev_attr_val: Bound<'py, PyList>,
    rel_ev: PyReadonlyArray1<'py, i64>,
    rel_oid: Vec<String>,
    rel_q: Vec<String>,
) -> PyResult<()> {
    let ob_vals: Vec<Option<Value>> = ob_attr_val.iter().map(|v| py_value(&v)).collect::<PyResult<_>>()?;
    let ev_vals: Vec<Option<Value>> = ev_attr_val.iter().map(|v| py_value(&v)).collect::<PyResult<_>>()?;
    let ob_attr_time = ob_attr_time.as_slice()?;
    let ev_time = ev_time.as_slice()?;
    if ob_type.len() != ob_id.len() || ev_type.len() != ev_id.len() || ev_time.len() != ev_id.len() {
        return Err(PyValueError::new_err("column lengths differ"));
    }
    if ob_attr_name.len() != ob_vals.len() || ob_attr_time.len() != ob_vals.len() || ev_attr_name.len() != ev_vals.len() {
        return Err(PyValueError::new_err("attribute column lengths differ"));
    }
    if o2o_tgt.len() != o2o_q.len() || rel_oid.len() != rel_q.len() {
        return Err(PyValueError::new_err("relation column lengths differ"));
    }
    let (oa_off, oa_pos) = csr(ob_attr_obj.as_slice()?, ob_id.len())?;
    let (oo_off, oo_pos) = csr(o2o_src.as_slice()?, ob_id.len())?;
    let (ea_off, ea_pos) = csr(ev_attr_ev.as_slice()?, ev_id.len())?;
    let (re_off, re_pos) = csr(rel_ev.as_slice()?, ev_id.len())?;

    let file = std::fs::File::create(path).map_err(|e| PyOSError::new_err(e.to_string()))?;
    let mut w = W(std::io::BufWriter::with_capacity(1 << 20, file));
    let res: std::io::Result<()> = (|| {
        w.raw("{")?;
        w.decls("objectTypes", &object_types)?;
        w.raw(",")?;
        w.decls("eventTypes", &event_types)?;
        w.raw(",\"objects\":[")?;
        for o in 0..ob_id.len() {
            if o > 0 {
                w.raw(",")?;
            }
            w.raw("{\"id\":")?;
            w.s(&ob_id[o])?;
            w.raw(",\"type\":")?;
            w.s(&ob_type[o])?;
            w.raw(",\"attributes\":[")?;
            let mut first = true;
            for &k in &oa_pos[oa_off[o]..oa_off[o + 1]] {
                let Some(v) = &ob_vals[k] else { continue };
                if !first {
                    w.raw(",")?;
                }
                first = false;
                w.raw("{\"name\":")?;
                w.s(&ob_attr_name[k])?;
                w.raw(",\"time\":")?;
                w.s(&iso(ob_attr_time[k]))?;
                w.raw(",\"value\":")?;
                w.v(v)?;
                w.raw("}")?;
            }
            w.raw("],")?;
            w.rels(&oo_pos[oo_off[o]..oo_off[o + 1]], &o2o_tgt, &o2o_q)?;
            w.raw("}")?;
        }
        w.raw("],\"events\":[")?;
        for e in 0..ev_id.len() {
            if e > 0 {
                w.raw(",")?;
            }
            w.raw("{\"id\":")?;
            w.s(&ev_id[e])?;
            w.raw(",\"type\":")?;
            w.s(&ev_type[e])?;
            w.raw(",\"time\":")?;
            w.s(&iso(ev_time[e]))?;
            w.raw(",\"attributes\":[")?;
            let mut first = true;
            for &k in &ea_pos[ea_off[e]..ea_off[e + 1]] {
                let Some(v) = &ev_vals[k] else { continue };
                if !first {
                    w.raw(",")?;
                }
                first = false;
                w.raw("{\"name\":")?;
                w.s(&ev_attr_name[k])?;
                w.raw(",\"value\":")?;
                w.v(v)?;
                w.raw("}")?;
            }
            w.raw("],")?;
            w.rels(&re_pos[re_off[e]..re_off[e + 1]], &rel_oid, &rel_q)?;
            w.raw("}")?;
        }
        w.raw("]}")?;
        w.0.flush()
    })();
    res.map_err(|e| PyOSError::new_err(e.to_string()))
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
