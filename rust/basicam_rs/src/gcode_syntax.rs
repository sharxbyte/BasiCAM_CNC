//! The syntax part of the check before a G-code file is saved: which lines are not made of words. The `gcode` crate reads
//! the lines; `syntax_faults_python` in gcode_check.py gives the same answer.
use gcode::core::{
    parse, BlockVisitor, CommandVisitor, ControlFlow, Diagnostics, Number, ProgramVisitor, Span, TokenType,
};
use pyo3::prelude::*;

/// What the parser reports about one line. It leaves out a G, M or T whose number it cannot read, and the type of that
/// report is not public; so the codes it did read are counted as well.
#[derive(Default)]
struct Faulty {
    found: bool,
    codes: usize,
}

struct Part<'a>(&'a mut Faulty);

macro_rules! note_faults {
    ($($kind:ty),*) => {$(
        impl Diagnostics for $kind {
            fn emit_unknown_content(&mut self, _text: &str, _span: Span) {
                self.mark();
            }
            fn emit_unexpected(&mut self, _actual: &str, _expected: &[TokenType], _span: Span) {
                self.mark();
            }
            fn emit_parse_int_error(&mut self, _value: &str, _error: std::num::ParseIntError, _span: Span) {
                self.mark();
            }
        }
    )*};
}

impl Faulty {
    fn mark(&mut self) {
        self.found = true;
    }
}

impl Part<'_> {
    fn mark(&mut self) {
        self.0.mark();
    }
}

note_faults!(Faulty, Part<'_>);

impl ProgramVisitor for Faulty {
    fn start_block(&mut self) -> ControlFlow<impl BlockVisitor + '_> {
        ControlFlow::Continue(Part(self))
    }
}

impl CommandVisitor for Part<'_> {}

impl BlockVisitor for Part<'_> {
    // comments and file marks are taken out before this check, so they are out of place here
    fn comment(&mut self, _value: &str, _span: Span) {
        self.mark();
    }
    fn program_delimiter(&mut self, _span: Span) {
        self.mark();
    }
    fn start_general_code(&mut self, _number: Number) -> ControlFlow<impl CommandVisitor + '_> {
        self.0.codes += 1;
        ControlFlow::Continue(Part(self.0))
    }
    fn start_miscellaneous_code(&mut self, _number: Number) -> ControlFlow<impl CommandVisitor + '_> {
        self.0.codes += 1;
        ControlFlow::Continue(Part(self.0))
    }
    fn start_tool_change_code(&mut self, _number: Number) -> ControlFlow<impl CommandVisitor + '_> {
        self.0.codes += 1;
        ControlFlow::Continue(Part(self.0))
    }
}

/// Line numbers (from 1) of the lines that are not blocks. Each line is read on its own, so a fault stays on its line.
#[pyfunction]
pub fn gcode_syntax_faults(py: Python<'_>, text: &str) -> Vec<usize> {
    py.detach(|| {
        text.split('\n')
            .enumerate()
            .filter(|(_, line)| {
                let mut found = Faulty::default();
                parse(line, &mut found);
                found.found || found.codes != line.chars().filter(|c| "GMTgmt".contains(*c)).count()
            })
            .map(|(i, _)| i + 1)
            .collect()
    })
}
