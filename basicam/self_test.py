"""``--self-test REPORT``: prove that an installed build works, without showing a window (installer checks and CI).

Builds the main window offscreen with throw-away settings, adds a text, engraves it, generates the program and
writes what it found to REPORT. The user's settings are only read, for the language.
"""
from __future__ import annotations

import os
import sys
import tempfile
import traceback
from pathlib import Path
from unittest import mock


def run(report: str) -> int:
    lines: list[str] = []
    try:
        _check(lines)
        lines.append("OK")
        code = 0
    except BaseException:  # noqa: BLE001 - the report is the only place it can be seen
        lines.append(traceback.format_exc())
        lines.append("FAILED")
        code = 1
    text = "\n".join(lines) + "\n"
    Path(report).write_text(text, encoding="utf-8")
    if sys.stdout is not None:
        try:
            print(text)
        except (OSError, UnicodeError):
            pass
    return code


def _check(lines: list[str]) -> None:
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    import pyvista as pv
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QMessageBox

    pv.OFF_SCREEN = True
    from basicam import app as app_module
    from basicam import localization, text_geometry
    from basicam.about import about_text
    from basicam.machine_presets import presets
    from basicam.materials import DEFAULT_MATERIALS

    lines.append(about_text())
    application = QApplication.instance() or QApplication(["BasiCAM CNC"])
    lines.append("Language: " + localization.activate(application, QSettings("BasiCAM", "BasiCAM CNC")))
    lines.append("Languages: " + ", ".join(pack.locale for pack in localization.available()))
    lines.append(f"{len(presets())} machine presets, {len(DEFAULT_MATERIALS)} materials")

    def refuse(*args, **_kwargs):
        raise RuntimeError("message box: " + " | ".join(str(a) for a in args[1:3]))

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        import trimesh

        from basicam.importers import load_part_geometry

        block = Path(folder) / "block.stl"
        trimesh.creation.box(extents=(10, 20, 5)).export(block)
        part = load_part_geometry(block, 1.0)
        lines.append(f"STL import: {part.solid_conversion_message}")
        if part.solid_shape is None:
            raise RuntimeError("An STL file could not be converted to a solid.")
        ini = str(Path(folder) / "settings.ini")
        with mock.patch.object(app_module, "QSettings", side_effect=lambda *_a, **_k: QSettings(ini, QSettings.Format.IniFormat)), \
                mock.patch.dict(os.environ, {"LOCALAPPDATA": folder, "XDG_DATA_HOME": folder}), \
                mock.patch.object(app_module.BasiCAMWindow, "_ask_part_zero", lambda _self, _bounds: "front_left"), \
                mock.patch.object(QMessageBox, "warning", side_effect=refuse), \
                mock.patch.object(QMessageBox, "critical", side_effect=refuse):
            QSettings(ini, QSettings.Format.IniFormat).setValue("machine/usb_keep_awake", False)
            window = app_module.BasiCAMWindow()
            try:
                window.active_setup.work_type = "flat"
                text = text_geometry.make_text(text_geometry.TextSpec("BasiCAM 1", height_mm=10.0))
                window.add_text(text, position=(5.0, 5.0), cut_as="Engrave")
                window.depth.setValue(0.3)
                window.add_operation()
                program = window._build_full_gcode_program(window._gcode_settings())
                cuts = sum(line.startswith("G1 ") for line in program.splitlines())
                lines.append(f"Engraved a text: {cuts} cutting moves")
                if cuts < 20:
                    raise RuntimeError("The program has too few moves.")
            finally:
                window.plotter.close()
                window.terminal_core.close()


__all__ = ["run"]
