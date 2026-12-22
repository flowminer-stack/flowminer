//! misc algorithms (pm4py replacement). See app/services/pm/log.py and
//! app/services/pm/advanced.py.

use pyo3::prelude::*;

pub mod corr;
pub mod declare;
pub mod ilp;
pub mod org;
pub(crate) mod runs;
pub mod xes;

/// Called from the crate's #[pymodule]. Add this area's functions here.
pub fn register(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(xes::xes_read, m)?)?;
    m.add_function(wrap_pyfunction!(xes::xes_read_path, m)?)?;
    m.add_function(wrap_pyfunction!(xes::xes_write, m)?)?;
    m.add_function(wrap_pyfunction!(org::discover_roles, m)?)?;
    m.add_function(wrap_pyfunction!(corr::discover_correlation_dfg, m)?)?;
    m.add_function(wrap_pyfunction!(ilp::discover_petri_net_ilp, m)?)?;
    m.add_function(wrap_pyfunction!(declare::declare_counts, m)?)?;
    m.add_function(wrap_pyfunction!(declare::skeleton_counts, m)?)?;
    Ok(())
}
