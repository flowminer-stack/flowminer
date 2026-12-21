//! Conformance checking (pm4py replacement): token-based replay with
//! precision and generalization, alignments, footprints and playout.
//! The Python side is app/services/pm/conformance.py.

use pyo3::prelude::*;

mod common;
mod tbr;

/// Called from the crate's #[pymodule].
pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(tbr::conf_token_replay, m)?)?;
    m.add_function(wrap_pyfunction!(tbr::conf_precision_tbr, m)?)?;
    m.add_function(wrap_pyfunction!(tbr::conf_generalization_tbr, m)?)?;
    Ok(())
}
