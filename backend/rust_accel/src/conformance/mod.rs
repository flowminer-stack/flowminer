//! Conformance checking (pm4py replacement): token-based replay with
//! precision and generalization, alignments, footprints and playout.
//! The Python side is app/services/pm/conformance.py.

use pyo3::prelude::*;

mod align;
mod common;
mod footprints;
mod lp;
mod playout;
mod tbr;

/// Called from the crate's #[pymodule].
pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(tbr::conf_token_replay, m)?)?;
    m.add_function(wrap_pyfunction!(tbr::conf_precision_tbr, m)?)?;
    m.add_function(wrap_pyfunction!(tbr::conf_generalization_tbr, m)?)?;
    m.add_function(wrap_pyfunction!(align::conf_align, m)?)?;
    m.add_function(wrap_pyfunction!(footprints::conf_footprints_net, m)?)?;
    m.add_function(wrap_pyfunction!(footprints::conf_footprints_log, m)?)?;
    m.add_function(wrap_pyfunction!(footprints::conf_footprints_conformance, m)?)?;
    m.add_function(wrap_pyfunction!(footprints::conf_footprints_conformance_tree, m)?)?;
    m.add_function(wrap_pyfunction!(footprints::conf_footprints_tree, m)?)?;
    m.add_function(wrap_pyfunction!(footprints::conf_concurrent_transitions, m)?)?;
    m.add_function(wrap_pyfunction!(playout::conf_playout, m)?)?;
    Ok(())
}
