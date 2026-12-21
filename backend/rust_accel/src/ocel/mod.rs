//! Object-centric event logs (pm4py replacement). See app/services/pm/ocel.py.

use pyo3::prelude::*;

pub mod algo;
pub mod parse;
pub mod write;

/// Called from the crate's #[pymodule]. Add this area's functions here.
pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(parse::ocel_parse_json, m)?)?;
    m.add_function(wrap_pyfunction!(parse::ocel_parse_xml, m)?)?;
    m.add_function(wrap_pyfunction!(write::ocel_write_json, m)?)?;
    m.add_function(wrap_pyfunction!(algo::ocel_ocdfg, m)?)?;
    m.add_function(wrap_pyfunction!(algo::ocel_objects_graph, m)?)?;
    m.add_function(wrap_pyfunction!(algo::ocel_objects_summary, m)?)?;
    m.add_function(wrap_pyfunction!(algo::ocel_features, m)?)?;
    Ok(())
}
