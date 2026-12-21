//! misc algorithms (pm4py replacement). See app/services/pm/log.py and
//! app/services/pm/advanced.py.

use pyo3::prelude::*;

pub mod org;
pub mod xes;

/// Called from the crate's #[pymodule]. Add this area's functions here.
pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(xes::xes_read, m)?)?;
    m.add_function(wrap_pyfunction!(xes::xes_write, m)?)?;
    m.add_function(wrap_pyfunction!(org::discover_roles, m)?)?;
    Ok(())
}
