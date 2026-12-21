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

/// The file flattened into columns. Event and object attribute values are
/// long tables (owner index, name, value); relations point at events by
/// position and at objects by id.
#[derive(Default)]
pub struct Raw {
    pub ev_id: Vec<String>,
    pub ev_type: Vec<String>,
    pub ev_time: Vec<String>,
    pub ev_attr_idx: Vec<i64>,
    pub ev_attr_name: Vec<String>,
    pub ev_attr_val: Vec<Val>,
    pub ob_id: Vec<String>,
    pub ob_type: Vec<String>,
    pub ob_attr_idx: Vec<i64>,
    pub ob_attr_name: Vec<String>,
    pub ob_attr_val: Vec<Val>,
    pub ob_attr_time: Vec<Option<String>>,
    /// True for values that are explicitly changes (never the initial value).
    pub ob_attr_change: Vec<bool>,
    pub rel_ev: Vec<i64>,
    pub rel_oid: Vec<String>,
    pub rel_q: Vec<String>,
    pub o2o_src: Vec<i64>,
    pub o2o_tgt: Vec<String>,
    pub o2o_q: Vec<String>,
    /// (scope, attribute name, declared type); scope is "event" or "object".
    pub attr_types: Vec<(String, String, String)>,
    pub version: &'static str,
    pub globals: Option<Value>,
}

/// Python strings with repeats shared: attribute names, types, qualifiers
/// and many values repeat across hundreds of thousands of rows, and one
/// Python str per row would dominate the memory of a big log.
struct Interner<'py> {
    py: Python<'py>,
    seen: rustc_hash::FxHashMap<String, Bound<'py, PyString>>,
}

impl<'py> Interner<'py> {
    fn new(py: Python<'py>) -> Self {
        Interner { py, seen: Default::default() }
    }

    fn get(&mut self, s: String) -> Bound<'py, PyString> {
        if let Some(p) = self.seen.get(&s) {
            return p.clone();
        }
        let p = PyString::new(self.py, &s);
        self.seen.insert(s, p.clone());
        p
    }

    /// A column of shared strings as an object array, which pandas takes
    /// as it is (a list would be copied into one). The column is freed as
    /// it is read.
    fn list(&mut self, col: Vec<String>) -> PyResult<Bound<'py, PyAny>> {
        let items: Vec<PyObject> = col.into_iter().map(|s| self.get(s).into_any().unbind()).collect();
        Ok(object_array(self.py, items))
    }

    /// Ids are mostly unique, so they skip the table.
    fn unique_list(&self, col: Vec<String>) -> PyResult<Bound<'py, PyAny>> {
        let py = self.py;
        let items: Vec<PyObject> = col.into_iter().map(|s| PyString::new(py, &s).into_any().unbind()).collect();
        Ok(object_array(py, items))
    }

    fn vals(&mut self, col: Vec<Val>) -> PyResult<Bound<'py, PyAny>> {
        let py = self.py;
        let items: Vec<PyObject> = col
            .into_iter()
            .map(|v| match v {
                Val::Str(s) => self.get(s).into_any().unbind(),
                other => other.to_py(py),
            })
            .collect();
        Ok(object_array(py, items))
    }
}

fn object_array<'py>(py: Python<'py>, items: Vec<PyObject>) -> Bound<'py, PyAny> {
    numpy::PyArray1::from_owned_object_array(py, numpy::ndarray::Array1::from_vec(items)).into_any()
}

impl Raw {
    pub fn into_py(self, py: Python<'_>) -> PyResult<Bound<'_, PyDict>> {
        use numpy::IntoPyArray;
        let d = PyDict::new(py);
        let mut s = Interner::new(py);
        d.set_item("ev_id", s.unique_list(self.ev_id)?)?;
        d.set_item("ev_type", s.list(self.ev_type)?)?;
        d.set_item("ev_time", s.list(self.ev_time)?)?;
        d.set_item("ev_attr_idx", self.ev_attr_idx.into_pyarray(py))?;
        d.set_item("ev_attr_name", s.list(self.ev_attr_name)?)?;
        d.set_item("ev_attr_val", s.vals(self.ev_attr_val)?)?;
        d.set_item("ob_id", s.unique_list(self.ob_id)?)?;
        d.set_item("ob_type", s.list(self.ob_type)?)?;
        d.set_item("ob_attr_idx", self.ob_attr_idx.into_pyarray(py))?;
        d.set_item("ob_attr_name", s.list(self.ob_attr_name)?)?;
        d.set_item("ob_attr_val", s.vals(self.ob_attr_val)?)?;
        let times: Vec<PyObject> = self
            .ob_attr_time
            .into_iter()
            .map(|t| match t {
                Some(t) => s.get(t).into_any().unbind(),
                None => py.None(),
            })
            .collect();
        d.set_item("ob_attr_time", object_array(py, times))?;
        d.set_item("ob_attr_change", self.ob_attr_change.into_pyarray(py))?;
        d.set_item("rel_ev", self.rel_ev.into_pyarray(py))?;
        d.set_item("rel_oid", s.list(self.rel_oid)?)?;
        d.set_item("rel_q", s.list(self.rel_q)?)?;
        d.set_item("o2o_src", self.o2o_src.into_pyarray(py))?;
        d.set_item("o2o_tgt", s.list(self.o2o_tgt)?)?;
        d.set_item("o2o_q", s.list(self.o2o_q)?)?;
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
    #[serde(rename = "objectId", deserialize_with = "de_id")]
    object_id: String,
    #[serde(default, deserialize_with = "de_opt_str")]
    qualifier: String,
}

#[derive(Deserialize)]
struct EvAttr2 {
    #[serde(deserialize_with = "de_id")]
    name: String,
    #[serde(default)]
    value: Value,
}

#[derive(Deserialize)]
struct Ev2 {
    #[serde(deserialize_with = "de_id")]
    id: String,
    #[serde(rename = "type", deserialize_with = "de_id")]
    typ: String,
    #[serde(deserialize_with = "de_id")]
    time: String,
    #[serde(default)]
    attributes: Option<Vec<EvAttr2>>,
    #[serde(default)]
    relationships: Option<Vec<Rel2>>,
}

#[derive(Deserialize)]
struct ObAttr2 {
    #[serde(deserialize_with = "de_id")]
    name: String,
    #[serde(default)]
    value: Value,
    #[serde(default)]
    time: Option<String>,
}

#[derive(Deserialize)]
struct Ob2 {
    #[serde(deserialize_with = "de_id")]
    id: String,
    #[serde(rename = "type", deserialize_with = "de_id")]
    typ: String,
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

pub fn parse_json(bytes: &[u8]) -> Result<Raw, String> {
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
        for (i, ob) in root.objects.unwrap_or_default().into_iter().enumerate() {
            raw.ob_id.push(ob.id);
            raw.ob_type.push(ob.typ);
            for a in ob.attributes.unwrap_or_default() {
                raw.ob_attr_idx.push(i as i64);
                raw.ob_attr_name.push(a.name);
                raw.ob_attr_val.push(Val::from_json(a.value));
                raw.ob_attr_time.push(a.time);
                raw.ob_attr_change.push(false);
            }
            for r in ob.relationships.unwrap_or_default() {
                raw.o2o_src.push(i as i64);
                raw.o2o_tgt.push(r.object_id);
                raw.o2o_q.push(r.qualifier);
            }
        }
        for (i, ev) in root.events.unwrap_or_default().into_iter().enumerate() {
            raw.ev_id.push(ev.id);
            raw.ev_type.push(ev.typ);
            raw.ev_time.push(ev.time);
            for a in ev.attributes.unwrap_or_default() {
                raw.ev_attr_idx.push(i as i64);
                raw.ev_attr_name.push(a.name);
                raw.ev_attr_val.push(Val::from_json(a.value));
            }
            for r in ev.relationships.unwrap_or_default() {
                raw.rel_ev.push(i as i64);
                raw.rel_oid.push(r.object_id);
                raw.rel_q.push(r.qualifier);
            }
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
        let pos: rustc_hash::FxHashMap<&str, usize> =
            raw.ob_id.iter().enumerate().map(|(i, id)| (id.as_str(), i)).collect();
        let mut add = Vec::new();
        for mut ch in changes {
            let oid = ch.get("ocel:oid").map(value_id).unwrap_or_default();
            let field = ch.get("ocel:field").map(value_id).unwrap_or_default();
            let time = ch.get("ocel:timestamp").map(value_id);
            let Some(&i) = pos.get(oid.as_str()) else { continue };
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
            "id" => raw.ev_id[i] = value.to_string(),
            "activity" => raw.ev_type[i] = value.to_string(),
            "timestamp" => raw.ev_time[i] = value.to_string(),
            _ => {}
        }
        return;
    }
    if parent == "object" && n >= 2 && stack[n - 2] == "objects" {
        let i = raw.ob_id.len() - 1;
        match bare(key) {
            "id" => raw.ob_id[i] = value.to_string(),
            "type" => raw.ob_type[i] = value.to_string(),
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
fn parse_file(path: &str, parse: fn(&[u8]) -> Result<Raw, String>) -> Result<Raw, String> {
    let data = std::fs::read(path).map_err(|e| format!("could not read the file: {e}"))?;
    parse(&data)
}

#[pyfunction]
pub fn ocel_parse_json<'py>(py: Python<'py>, path: &str) -> PyResult<Bound<'py, PyDict>> {
    let raw = py.allow_threads(|| parse_file(path, parse_json)).map_err(PyValueError::new_err)?;
    raw.into_py(py)
}

#[pyfunction]
pub fn ocel_parse_xml<'py>(py: Python<'py>, path: &str) -> PyResult<Bound<'py, PyDict>> {
    let raw = py.allow_threads(|| parse_file(path, parse_xml)).map_err(PyValueError::new_err)?;
    raw.into_py(py)
}
