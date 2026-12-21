//! Shared Petri net representation for the Rust side.
//!
//! Python serialises a net with `app.services.pm.objects.net_to_rust` and
//! rebuilds one from `Net::to_py` output with `net_from_rust`. Places and
//! transitions are indices; a silent transition has `label == None`.

use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};

#[derive(Clone, Debug, Default)]
pub struct Transition {
    pub name: String,
    pub label: Option<String>,
    /// (place index, arc weight)
    pub inputs: Vec<(usize, u32)>,
    pub outputs: Vec<(usize, u32)>,
}

#[derive(Clone, Debug, Default)]
pub struct Net {
    pub places: Vec<String>,
    pub transitions: Vec<Transition>,
    pub initial_marking: Vec<(usize, u32)>,
    pub final_marking: Vec<(usize, u32)>,
}

fn pairs(obj: &Bound<'_, PyAny>) -> PyResult<Vec<(usize, u32)>> {
    let mut out = Vec::new();
    for item in obj.try_iter()? {
        let item = item?;
        if let Ok(i) = item.extract::<usize>() {
            out.push((i, 1));
        } else {
            out.push(item.extract::<(usize, u32)>()?);
        }
    }
    Ok(out)
}

impl Net {
    /// Parse the dict produced by `net_to_rust`.
    pub fn from_py(d: &Bound<'_, PyDict>) -> PyResult<Net> {
        let get = |k: &str| -> PyResult<Bound<'_, PyAny>> {
            d.get_item(k)?
                .ok_or_else(|| pyo3::exceptions::PyKeyError::new_err(k.to_string()))
        };
        let places: Vec<String> = get("places")?.extract()?;
        let mut transitions = Vec::new();
        for t in get("transitions")?.try_iter()? {
            let t = t?;
            let t = t.downcast::<PyDict>()?;
            let name: String = t.get_item("name")?.map(|v| v.str().map(|s| s.to_string())).transpose()?.unwrap_or_default();
            let label: Option<String> = match t.get_item("label")? {
                Some(v) if !v.is_none() => Some(v.str()?.to_string()),
                _ => None,
            };
            let inputs = match t.get_item("inputs")? { Some(v) => pairs(&v)?, None => vec![] };
            let outputs = match t.get_item("outputs")? { Some(v) => pairs(&v)?, None => vec![] };
            transitions.push(Transition { name, label, inputs, outputs });
        }
        Ok(Net {
            places,
            transitions,
            initial_marking: pairs(&get("initial_marking")?)?,
            final_marking: pairs(&get("final_marking")?)?,
        })
    }

    /// The dict shape `net_from_rust` reads.
    pub fn to_py<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyDict>> {
        let d = PyDict::new(py);
        d.set_item("places", PyList::new(py, &self.places)?)?;
        let ts = PyList::empty(py);
        for t in &self.transitions {
            let td = PyDict::new(py);
            td.set_item("name", &t.name)?;
            td.set_item("label", &t.label)?;
            td.set_item("inputs", t.inputs.clone())?;
            td.set_item("outputs", t.outputs.clone())?;
            ts.append(td)?;
        }
        d.set_item("transitions", ts)?;
        d.set_item("initial_marking", self.initial_marking.clone())?;
        d.set_item("final_marking", self.final_marking.clone())?;
        Ok(d)
    }

    pub fn add_place(&mut self, name: impl Into<String>) -> usize {
        self.places.push(name.into());
        self.places.len() - 1
    }

    pub fn add_transition(&mut self, name: impl Into<String>, label: Option<String>) -> usize {
        self.transitions.push(Transition { name: name.into(), label, ..Default::default() });
        self.transitions.len() - 1
    }

    pub fn arc_pt(&mut self, place: usize, trans: usize) {
        self.transitions[trans].inputs.push((place, 1));
    }

    pub fn arc_tp(&mut self, trans: usize, place: usize) {
        self.transitions[trans].outputs.push((place, 1));
    }
}
