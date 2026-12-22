fn main() {
    // Makes pyo3's Python-version cfgs (Py_3_12, Py_3_14...) usable here.
    pyo3_build_config::use_pyo3_cfgs();
}
