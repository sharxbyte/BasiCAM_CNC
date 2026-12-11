//! Optional native accelerator for BasiCAM CNC. `basicam/accel.py` is the only Python module that imports it;
//! every function here has a Python counterpart that the program uses when this extension is absent.
use pyo3::prelude::*;

mod fonts;
mod gcode_syntax;
mod geom2d;
mod mesh;
mod motion;
mod serial;

/// Raised whenever a signature changes; `accel.py` refuses any other number and stays on Python.
const API_VERSION: u32 = 1;

#[pymodule]
fn basicam_rs(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("API_VERSION", API_VERSION)?;
    m.add("__version__", env!("CARGO_PKG_VERSION"))?;
    m.add_function(wrap_pyfunction!(fonts::scan_fonts, m)?)?;
    m.add_function(wrap_pyfunction!(fonts::outline_text, m)?)?;
    m.add_function(wrap_pyfunction!(gcode_syntax::gcode_syntax_faults, m)?)?;
    m.add_function(wrap_pyfunction!(mesh::load_stl, m)?)?;
    m.add_function(wrap_pyfunction!(mesh::group_facets, m)?)?;
    m.add_function(wrap_pyfunction!(motion::screen_program, m)?)?;
    m.add_function(wrap_pyfunction!(geom2d::nest_position, m)?)?;
    m.add_class::<serial::SerialEngine>()?;
    Ok(())
}
