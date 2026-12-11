"""v10 Block 5: the tool-change stop (jog pad, DRO, Set Z here on a shim, Probe Z, Re-check).

A mixin for the main window plus the dialog. The program stream holds *before* a tool change that needs
a Z offset; Continue (or Resume) is refused until the Z offset is set. The window provides
``_new_jog_pad``, ``_send_machine_line``, ``_part_zero_wcs``, ``grbl_status``, ``current_machine``,
``tools``, ``program_pump``, ``terminal_core``.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from basicam.ui_tips import gate
from basicam.tool_change_gate import (
    DEFAULT_SHIM_MM,
    RECHECK_TOLERANCE_MM,
    ToolChangeStop,
    probe_z_lines,
    recheck,
    set_z_command,
    tool_change_stops,
)


class ToolChangeDialog(QDialog):
    """Not modal: the jog pad in it moves the machine while the program waits."""

    def __init__(self, window, stop: ToolChangeStop) -> None:
        super().__init__(window)
        self.window_ref = window
        self.stop = stop
        self.setWindowTitle("Tool change")
        self.setModal(False)
        layout = QVBoxLayout(self)
        tool = window._tool_named(stop.tool)
        stored = getattr(tool, "length_offset_mm", None) if tool is not None else None
        heading = QLabel(f"Insert <b>{stop.tool}</b>" + (f" (T{tool.tool_number})" if getattr(tool, "tool_number", 0) else "")
                         + ", then set its Z offset before the program continues.")
        heading.setWordWrap(True)
        layout.addWidget(heading)
        self.stored_label = QLabel(
            f"Stored length offset: {stored:.3f} mm. Re-check touches off and compares (warns over "
            f"{RECHECK_TOLERANCE_MM:.2f} mm)." if stored is not None else
            "No stored length offset: touch off on the part top (or probe) now."
        )
        self.stored_label.setWordWrap(True)
        layout.addWidget(self.stored_label)
        body = QHBoxLayout()
        self.pad = window._new_jog_pad(False)
        body.addWidget(self.pad)
        side = QVBoxLayout()
        self.dro_label = QLabel("")
        self.dro_label.setObjectName("sectionTitle")
        side.addWidget(self.dro_label)
        shim_row = QHBoxLayout()
        shim_row.addWidget(QLabel("Shim / paper"))
        self.shim_spin = QDoubleSpinBox()
        self.shim_spin.setRange(0.0, 10.0)
        self.shim_spin.setDecimals(3)
        self.shim_spin.setSuffix(" mm")
        self.shim_spin.setValue(DEFAULT_SHIM_MM)
        self.shim_spin.setToolTip("Thickness of the paper slip or shim under the tool tip; it is added to Z.")
        shim_row.addWidget(self.shim_spin)
        side.addLayout(shim_row)
        hint = QLabel("Slide a paper slip or shim under the tip and jog Z down until it just drags.")
        hint.setWordWrap(True)
        hint.setObjectName("mutedText")
        side.addWidget(hint)
        self.set_z_button = QPushButton("Set Z here")
        self.set_z_button.setToolTip("Z of the part zero = the shim thickness at the current tool tip (G10 L20).")
        self.set_z_button.clicked.connect(lambda *_: window.tool_change_set_z(self.shim_spin.value()))
        side.addWidget(self.set_z_button)
        machine = getattr(window, "current_machine", None)
        self.probe_button = QPushButton("Probe Z")
        self.probe_button.setToolTip("Probe down onto the touch plate / tool setter (G38.2) and set Z to its thickness.")
        self.probe_button.clicked.connect(lambda *_: window.tool_change_probe_z())
        self.probe_button.setVisible(bool(getattr(machine, "probe_present", False)))
        side.addWidget(self.probe_button)
        self.recheck_button = QPushButton("Re-check")
        self.recheck_button.setToolTip("Touch off on the shim and compare with the stored length offset.")
        self.recheck_button.clicked.connect(lambda *_: window.tool_change_recheck(self.shim_spin.value()))
        self.recheck_button.setVisible(stored is not None)
        side.addWidget(self.recheck_button)
        self.status_label = QLabel("Z offset not set yet.")
        self.status_label.setWordWrap(True)
        side.addWidget(self.status_label)
        side.addStretch(1)
        body.addLayout(side)
        layout.addLayout(body)
        buttons = QHBoxLayout()
        self.stop_button = QPushButton("Stop program")
        self.stop_button.setToolTip("End the program here; the tool stays where it is.")
        self.stop_button.clicked.connect(lambda *_: window.stop_program_stream())
        buttons.addWidget(self.stop_button)
        buttons.addStretch(1)
        self.continue_button = QPushButton("Continue")
        self.continue_button.setToolTip("Continue the program with the new tool (only after its Z offset is set).")
        gate(self.continue_button, False, "Set the new tool's Z offset first.")
        self.continue_button.clicked.connect(lambda *_: window.resume_after_tool_change())
        buttons.addWidget(self.continue_button)
        layout.addLayout(buttons)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.refresh()

    def refresh(self) -> None:
        window = self.window_ref
        status = getattr(window, "grbl_status", None)
        if status is not None and status.machine_position:
            work = getattr(window, "tracked_work_pos", [0.0, 0.0, 0.0])
            self.dro_label.setText(f"Z {float(work[2]):+.3f}  (M {float(status.machine_position[2]):+.3f})")
        state = getattr(window, "_tool_change_state", {}) or {}
        gate(self.continue_button, bool(state.get("z_set")), "Set the new tool's Z offset first.")
        if state.get("message"):
            self.status_label.setText(state["message"])


class ToolChangeMixin:
    """Program stops for the Z offset at tool changes."""

    def _tool_named(self, name: str):
        return next((t for t in getattr(self, "tools", []) if t.name == name), None)

    def _compute_tool_change_stops(self, program: list[str]) -> dict:
        machine = getattr(self, "current_machine", None)
        indexed = bool(getattr(machine, "indexed_holders", False)) if machine is not None else False
        table = getattr(machine, "tool_table", None)
        numbers = {n: e.tool for n, e in getattr(table, "pockets", {}).items()} if table is not None else {}
        by_name = {t.name: t for t in getattr(self, "tools", [])}
        return {stop.index: stop for stop in tool_change_stops(program, by_name, indexed, numbers)}

    def _stream_gate(self, index: int, _raw: str) -> bool:
        """Pump thread: hold before a tool change that needs a Z offset (read-only)."""
        if index in (getattr(self, "_tool_change_stops", None) or {}):
            return True
        single = getattr(self, "_single_block_gate", None)
        return bool(single(index, _raw)) if single is not None else False

    def _stream_held_index(self) -> int | None:
        pump = getattr(self, "program_pump", None)
        if pump is not None:
            return pump.held_at
        return getattr(self, "stream_held_at", None)

    def tool_change_waiting(self) -> ToolChangeStop | None:
        state = getattr(self, "_tool_change_state", None)
        return state.get("stop") if state else None

    def _check_tool_change_hold(self) -> None:
        """Window side: open the dialog once when the stream holds at a tool change."""
        held = self._stream_held_index()
        stops = getattr(self, "_tool_change_stops", None) or {}
        if held is None or held not in stops:
            return
        state = getattr(self, "_tool_change_state", None)
        if state and state.get("stop") is stops[held]:
            dialog = state.get("dialog")
            if dialog is not None:
                dialog.refresh()
            return
        stop = stops[held]
        self._tool_change_state = {"stop": stop, "z_set": False, "message": "", "probing": False}
        self.terminal_core.log("info", f"Tool change: insert {stop.tool}, then set its Z offset. The program waits.")
        self.statusBar().showMessage(f"Tool change: insert {stop.tool} and set Z before continuing.", 15000)
        dialog = ToolChangeDialog(self, stop)
        self._tool_change_state["dialog"] = dialog
        dialog.show()
        self._set_machine_controls()

    def _tool_change_note(self, message: str, z_set: bool | None = None) -> None:
        state = getattr(self, "_tool_change_state", None)
        if not state:
            return
        state["message"] = message
        if z_set is not None:
            state["z_set"] = bool(z_set)
        self.terminal_core.log("info", f"Tool change: {message}")
        dialog = state.get("dialog")
        if dialog is not None:
            dialog.refresh()

    def tool_change_set_z(self, shim_mm: float = DEFAULT_SHIM_MM) -> bool:
        """Set Z here: the tool tip rests on the shim; Z of the part zero = shim thickness."""
        stop = self.tool_change_waiting()
        if stop is None or self.grbl_controller is None:
            return False
        result = self.readiness("set_zero")
        if not result.allowed:
            self._refuse(result, "Set Z")
            return False
        wcs = self._part_zero_wcs()
        self._send_machine_line(set_z_command(shim_mm, wcs))
        self._remember_measured_length(stop.tool, shim_mm)
        self._tool_change_note(f"Z set on a {float(shim_mm):.3f} mm shim for {stop.tool}.", z_set=True)
        return True

    def _remember_measured_length(self, tool_name: str, shim_mm: float) -> None:
        """With indexed holders the touch-off is stored as the tool's length offset (machine Z at the reference)."""
        machine = getattr(self, "current_machine", None)
        tool = self._tool_named(tool_name)
        status = getattr(self, "grbl_status", None)
        if not getattr(machine, "indexed_holders", False) or tool is None or status is None or not status.machine_position:
            return
        tool.length_offset_mm = round(float(status.machine_position[2]) - float(shim_mm), 4)
        if hasattr(self, "_set_tool_inventory"):
            self._set_tool_inventory(self.tools)

    def tool_change_recheck(self, shim_mm: float = DEFAULT_SHIM_MM) -> tuple[bool, float] | None:
        """Touch off and compare with the stored length; a difference over 0.05 mm is a warning."""
        stop = self.tool_change_waiting()
        status = getattr(self, "grbl_status", None)
        tool = self._tool_named(stop.tool) if stop is not None else None
        if stop is None or tool is None or status is None or not status.machine_position:
            return None
        measured = float(status.machine_position[2]) - float(shim_mm)
        ok, diff = recheck(getattr(tool, "length_offset_mm", None), measured)
        if ok:
            self.tool_change_set_z(shim_mm)
            self._tool_change_note(f"Re-check OK: {diff:+.3f} mm from the stored length; Z set.", z_set=True)
        else:
            self.terminal_core.log("warning", f"Tool change: re-check differs by {diff:+.3f} mm (over "
                                              f"{RECHECK_TOLERANCE_MM:.2f} mm). Check the tool and the holder.")
            self._tool_change_note(f"Re-check differs by {diff:+.3f} mm: check the tool seating, then Set Z here.")
        return ok, diff

    def tool_change_probe_z(self) -> bool:
        stop = self.tool_change_waiting()
        machine = getattr(self, "current_machine", None)
        if stop is None or self.grbl_controller is None or not getattr(machine, "probe_present", False):
            return False
        result = self.readiness("set_zero")
        if not result.allowed:
            self._refuse(result, "Probe Z")
            return False
        for line in probe_z_lines(float(getattr(machine, "probe_plate_mm", 0.0) or 0.0), self._part_zero_wcs()):
            self._send_machine_line(line)
        self._tool_change_state["probing"] = True
        self._tool_change_note("Probing Z...")
        return True

    def _tool_change_line(self, line: str) -> None:
        """Controller replies while a tool change waits: the probe result."""
        state = getattr(self, "_tool_change_state", None)
        if not state or not state.get("probing"):
            return
        text = str(line).strip()
        if text.startswith("[PRB:"):
            state["probing"] = False
            if text.endswith(":1]"):
                self._tool_change_note("Probe touched: Z set.", z_set=True)
            else:
                self._tool_change_note("The probe did not touch: Z is not set.")
        elif text.upper().startswith(("ALARM", "ERROR")):
            state["probing"] = False
            self._tool_change_note(f"Probe failed ({text}): Z is not set.")

    def resume_after_tool_change(self) -> bool:
        """Continue the program after the tool change; refused until the Z offset is set."""
        state = getattr(self, "_tool_change_state", None)
        stop = state.get("stop") if state else None
        if stop is None:
            return False
        if not state.get("z_set"):
            self._refuse(_Refusal("Set the new tool's Z offset first (Set Z here or Probe Z).", "Set Z"),
                         "Continue after tool change")
            return False
        dialog = state.get("dialog")
        self._tool_change_state = None
        self._tool_change_stops.pop(stop.index, None)
        if stop.tool:
            self.loaded_tool_name = stop.tool  # v10 Block 9: undercut tools are never lifted after a stop
        pump = getattr(self, "program_pump", None)
        if pump is not None:
            pump.release(skip=stop.manual)
        else:
            self.stream_held_at = None
            self._stream_release = stop.index
            if stop.manual:
                self._stream_skip = stop.index
        if dialog is not None:
            dialog.close()
        self.terminal_core.log("info", f"Tool change done: continuing with {stop.tool}.")
        if pump is None and hasattr(self, "_stream_next"):
            self._stream_next()
        self._set_machine_controls()
        return True

    def _clear_tool_change(self) -> None:
        state = getattr(self, "_tool_change_state", None)
        self._tool_change_state = None
        self._tool_change_stops = {}
        dialog = state.get("dialog") if state else None
        if dialog is not None:
            dialog.close()


class _Refusal:
    allowed = False

    def __init__(self, reason: str, next_step: str = "") -> None:
        self.reason = reason
        self.next_step = next_step
