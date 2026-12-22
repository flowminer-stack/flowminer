//! Discovery algorithms (pm4py replacement). Python side: app/services/pm/discovery.py
//! and app/services/pm/bpmn.py.

use pyo3::prelude::*;

pub mod alpha;
pub mod bpmn;
pub(crate) mod cuts;
pub mod heuristics;
pub mod imf;
pub(crate) mod log;
pub mod tree_net;

/// Called from the crate's #[pymodule]. Add this area's functions here.
pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(log::log_factorize_str, m)?)?;
    m.add_function(wrap_pyfunction!(log::log_sort_distinct_str, m)?)?;
    m.add_function(wrap_pyfunction!(log::log_all_str, m)?)?;
    m.add_function(wrap_pyfunction!(log::log_case_order, m)?)?;
    m.add_function(wrap_pyfunction!(log::log_order, m)?)?;
    m.add_function(wrap_pyfunction!(log::log_trace_variants, m)?)?;
    m.add_function(wrap_pyfunction!(tree_net::process_tree_to_petri_net, m)?)?;
    m.add_function(wrap_pyfunction!(imf::discover_inductive_tree_imf, m)?)?;
    m.add_function(wrap_pyfunction!(alpha::discover_petri_net_alpha, m)?)?;
    m.add_function(wrap_pyfunction!(heuristics::discover_petri_net_heuristics_classic, m)?)?;
    m.add_function(wrap_pyfunction!(bpmn::petri_net_to_bpmn, m)?)?;
    m.add_function(wrap_pyfunction!(bpmn::bpmn_to_petri_net, m)?)?;
    m.add_function(wrap_pyfunction!(bpmn::layout_bpmn, m)?)?;
    Ok(())
}
