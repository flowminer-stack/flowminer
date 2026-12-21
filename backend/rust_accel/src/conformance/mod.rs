//! conformance algorithms (pm4py replacement). See app/services/pm/.

use pyo3::prelude::*;

/// Called from the crate's #[pymodule]. Add this area's functions here.
pub fn register(_m: &Bound<'_, PyModule>) -> PyResult<()> {
    Ok(())
}
