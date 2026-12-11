"""The optional Rust engine (v12 Block 1): the only module that imports ``basicam_rs``.

The extension is found in the Python environment (``scripts/build_rust``) or in ``accelerator/`` beside the installed
program (the installer's "Rust expansion"). Without it, or with ``BASICAM_DISABLE_RUST=1``, every caller runs its
Python code; nothing here may raise.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

API_VERSION = 1  # the same number as in rust/basicam_rs/src/lib.rs
DISABLE_VARIABLE = "BASICAM_DISABLE_RUST"
FOLDER = "accelerator"
PARTS = {"SERIAL": "SerialEngine", "FONTS": "scan_fonts", "MOTION": "screen_program", "GEOM2D": "nest_position",
         "MESH": "load_stl", "GCODE": "gcode_syntax_faults"}


def _load():
    """(module or None, why not)"""
    if os.environ.get(DISABLE_VARIABLE, "").strip().casefold() in ("1", "true", "yes", "on"):
        return None, f"turned off by {DISABLE_VARIABLE}"
    folder = Path(__file__).resolve().parent.parent / FOLDER
    if folder.is_dir() and str(folder) not in sys.path:
        sys.path.append(str(folder))
    try:
        import basicam_rs
    except ModuleNotFoundError:
        return None, "not installed"
    except Exception as error:  # a damaged file or one for another system
        return None, f"could not be loaded: {error}"
    found = getattr(basicam_rs, "API_VERSION", None)
    if found != API_VERSION:
        return None, f"is for another version of the program (interface {found}, needs {API_VERSION})"
    return basicam_rs, ""


rs, REASON = _load()
HAS_RUST_SERIAL, HAS_RUST_FONTS, HAS_RUST_MOTION, HAS_RUST_GEOM2D, HAS_RUST_MESH, HAS_RUST_GCODE = (
    hasattr(rs, name) for name in PARTS.values())


def engine_text() -> str:
    """For Help > About."""
    return "Engine: Native Rust" if rs is not None else "Engine: Standard Python"


def status_line() -> str:
    """For the start-up log."""
    if rs is not None:
        return f"{engine_text()} (basicam_rs {rs.__version__})"
    return engine_text() if REASON == "not installed" else f"{engine_text()} (the Rust expansion {REASON})"
