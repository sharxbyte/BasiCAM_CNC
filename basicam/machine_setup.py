"""Machine setup on first connect (v7 Block 6).

When a machine profile that has not been set up connects for the first time, a non-modal **Machine
setup** window asks about the workspace, axes, homing, rates, spindle, auxiliaries, probe and tool
change, prefilled from what the controller reports ($I axes, $$ settings), and saves the answers to that
machine. Controller settings are never changed from here; the window only records the machine.
"""
from __future__ import annotations

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QGroupBox,
                               QHBoxLayout, QLabel, QPushButton, QScrollArea, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from basicam.aux_editor import AuxiliariesBox
from basicam.machine_types import LAYOUT_LABELS, PROCESSES

TOOL_CHANGE_MODES = ("Manual", "Manual with tool length probe", "Automatic")


def controller_values(settings: dict, axes: str = "") -> dict:
    """What the controller reported, in machine-profile terms (missing values are left out)."""
    out: dict = {}
    if axes:
        out["axes"] = axes
    travel = [settings.get(n) for n in (130, 131, 132)]
    if all(v is not None for v in travel):
        out["travel_mm"] = tuple(abs(float(v)) for v in travel)
    rates = [settings.get(n) for n in (110, 111, 112)]
    if all(v is not None for v in rates):
        out["max_feed_mm_min"] = tuple(float(v) for v in rates)
    if 22 in settings:
        out["has_homing_switches"] = bool(settings[22])
    if 23 in settings:
        # $23 bit set = that axis homes toward its minimum; the profile keeps one direction (X's)
        out["homing_direction"] = "min" if int(settings[23]) & 1 else "max"
    if 30 in settings:
        out["spindle_max_rpm"] = int(settings[30])
    if 31 in settings:
        out["spindle_min_rpm"] = int(settings[31])
    if 32 in settings:
        out["laser_mode"] = bool(settings[32])
    return out


class MachineSetupDialog(QDialog):
    """Non-modal: KILL, the console and the DRO stay usable while it is open."""

    def __init__(self, machine, settings: dict, axes: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Machine setup · {machine.name}")
        self.setObjectName("machineSetupWindow")
        self.setModal(False)
        self.machine = machine
        self.reported = controller_values(settings or {}, axes)
        self.choice = ""  # "finish", "skip" or "never"
        outer = QVBoxLayout(self)
        intro = QLabel("Tell BasiCAM about this machine. Values the controller reported are filled in and shown on the "
                       "right; nothing is sent to the controller from here.")
        intro.setWordWrap(True)
        outer.addWidget(intro)
        # v8: tabs - Machine (as before, plus Tool holding) and the optional Table
        self.tabs = QTabWidget()
        page = QWidget()
        layout = QVBoxLayout(page)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(page)
        self.tabs.addTab(scroll, "Machine")
        outer.addWidget(self.tabs, 1)

        general = QGroupBox("Machine")
        form = QFormLayout(general)
        self.process = QComboBox()
        for key, label in PROCESSES.items():
            self.process.addItem(label, key)
        self.process.setCurrentIndex(max(0, self.process.findData(machine.process)))
        form.addRow("Type", self.process)
        self.layout_combo = QComboBox()
        for key, label in LAYOUT_LABELS.items():
            self.layout_combo.addItem(label, key)
        self.layout_combo.setCurrentIndex(max(0, self.layout_combo.findData(machine.layout)))
        form.addRow("Axes layout", self._with_reported(self.layout_combo, "axes", lambda v: f"controller axes: {v}"))
        layout.addWidget(general)

        work = QGroupBox("Workspace and homing")
        wform = QFormLayout(work)
        travel = self.reported.get("travel_mm", machine.travel_mm)
        self.travel = []
        for i, axis in enumerate("XYZ"):
            spin = QDoubleSpinBox()
            spin.setRange(0.0, 10000.0)
            spin.setDecimals(1)
            spin.setSuffix(" mm")
            spin.setValue(float(travel[i]))
            self.travel.append(spin)
            wform.addRow(f"{axis} travel", self._with_reported(
                spin, "travel_mm", lambda v, i=i: f"controller ${130 + i}: {v[i]:g} mm"))
        self.homing = QCheckBox("Homing switches")
        self.homing.setChecked(bool(self.reported.get("has_homing_switches", machine.has_homing_switches)))
        wform.addRow("", self._with_reported(self.homing, "has_homing_switches", lambda v: f"$22={int(v)}"))
        self.homing_direction = QComboBox()
        self.homing_direction.addItem("To the maximum end (GRBL default)", "max")
        self.homing_direction.addItem("To the minimum end", "min")
        self.homing_direction.setCurrentIndex(
            max(0, self.homing_direction.findData(self.reported.get("homing_direction", machine.homing_direction))))
        wform.addRow("Homes", self._with_reported(self.homing_direction, "homing_direction", lambda v: "from $23"))
        rates = self.reported.get("max_feed_mm_min", machine.max_feed_mm_min)
        self.rates = []
        for i, axis in enumerate("XYZ"):
            spin = QDoubleSpinBox()
            spin.setRange(1.0, 100000.0)
            spin.setDecimals(0)
            spin.setSuffix(" mm/min")
            spin.setValue(float(rates[i]))
            self.rates.append(spin)
            wform.addRow(f"{axis} max rate", self._with_reported(
                spin, "max_feed_mm_min", lambda v, i=i: f"${110 + i}: {v[i]:g}"))
        layout.addWidget(work)

        spindle = QGroupBox("Spindle")
        sform = QFormLayout(spindle)
        self.rpm_min = QSpinBox()
        self.rpm_max = QSpinBox()
        for spin in (self.rpm_min, self.rpm_max):
            spin.setRange(0, 100000)
            spin.setSuffix(" rpm")
        self.rpm_min.setValue(int(self.reported.get("spindle_min_rpm", machine.spindle_min_rpm)))
        self.rpm_max.setValue(int(self.reported.get("spindle_max_rpm", machine.spindle_max_rpm)))
        sform.addRow("Minimum", self._with_reported(self.rpm_min, "spindle_min_rpm", lambda v: f"$31: {v}"))
        sform.addRow("Maximum", self._with_reported(self.rpm_max, "spindle_max_rpm", lambda v: f"$30: {v}"))
        self.spindle_controlled = QCheckBox("The controller switches the spindle (M3 / M5)")
        self.spindle_controlled.setChecked(bool(machine.spindle_controlled))
        sform.addRow("", self.spindle_controlled)
        self.spindle_reverse = QCheckBox("May run in reverse (M4)")
        self.spindle_reverse.setChecked(bool(machine.spindle_reverse))
        sform.addRow("", self.spindle_reverse)
        self.pause_retract = QDoubleSpinBox()
        self.pause_retract.setRange(0.0, 50.0)
        self.pause_retract.setSuffix(" mm")
        self.pause_retract.setValue(float(machine.pause_retract_mm))
        sform.addRow("Pause retract", self.pause_retract)
        layout.addWidget(spindle)

        self.aux_box = AuxiliariesBox()
        self.aux_box.load(list(machine.aux_outputs or []))
        self.aux_box.set_indexed_holders(bool(getattr(machine, "indexed_holders", False)))
        layout.addWidget(self.aux_box)

        extras = QGroupBox("Probe and tool change")
        eform = QFormLayout(extras)
        self.probe = QCheckBox("Z probe / touch plate present")
        self.probe.setChecked(bool(machine.probe_present))
        eform.addRow("", self.probe)
        self.plate = QDoubleSpinBox()
        self.plate.setRange(0.0, 100.0)
        self.plate.setDecimals(3)
        self.plate.setSuffix(" mm")
        self.plate.setValue(float(machine.probe_plate_mm))
        eform.addRow("Plate height", self.plate)
        self.tool_change = QComboBox()
        self.tool_change.addItems(list(TOOL_CHANGE_MODES))
        self.tool_change.setCurrentText(machine.tool_change_mode if machine.tool_change_mode in TOOL_CHANGE_MODES
                                        else "Manual")
        eform.addRow("Tool change", self.tool_change)
        self.soft_limits = QCheckBox("Set up soft limits next")
        self.soft_limits.setChecked(not machine.has_soft_limits())
        eform.addRow("", self.soft_limits)
        layout.addWidget(extras)

        from basicam.tool_holding_ui import ToolHoldingEditor

        self.holding_editor = ToolHoldingEditor()  # v8 Block 6
        self.holding_editor.load(getattr(machine, "tool_holding", {}) or {})
        layout.addWidget(self.holding_editor)

        # v8 Block 7: the optional Table tab (setup finishes without it)
        from basicam.machine_table_ui import TableEditor

        table_page = QWidget()
        table_layout = QVBoxLayout(table_page)
        note = QLabel("Optional. Model the machine table and its T-slots to draw them, snap clamps into the slots "
                      "and keep the tool above the table top. Saved with this machine until you change it.")
        note.setWordWrap(True)
        table_layout.addWidget(note)
        self.table_editor = TableEditor()
        self.table_editor.load(getattr(machine, "table", {}) or {})
        table_layout.addWidget(self.table_editor)
        table_layout.addStretch(1)
        table_scroll = QScrollArea()
        table_scroll.setWidgetResizable(True)
        table_scroll.setWidget(table_page)
        self.tabs.addTab(table_scroll, "Table")

        buttons = QDialogButtonBox()
        self.finish_button = QPushButton("Save to this machine")
        self.skip_button = QPushButton("Skip for now")
        self.never_button = QPushButton("Don't ask again for this machine")
        for button, choice in ((self.finish_button, "finish"), (self.skip_button, "skip"), (self.never_button, "never")):
            button.setAutoDefault(False)
            button.clicked.connect(lambda _c=False, c=choice: self._choose(c))
            buttons.addButton(button, QDialogButtonBox.ButtonRole.ActionRole)
        outer.addWidget(buttons)

    def _with_reported(self, field: QWidget, key: str, text) -> QWidget:
        """The field with what the controller reported beside it (or nothing)."""
        if key not in self.reported:
            return field
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(field, 1)
        note = QLabel(text(self.reported[key]))
        note.setObjectName("mutedText")
        row.addWidget(note)
        return box

    def apply_to(self, machine) -> None:
        machine.process = str(self.process.currentData())
        machine.layout = str(self.layout_combo.currentData())
        machine.travel_mm = tuple(float(s.value()) for s in self.travel)
        machine.has_homing_switches = self.homing.isChecked()
        machine.homing_direction = str(self.homing_direction.currentData())
        machine.max_feed_mm_min = tuple(float(s.value()) for s in self.rates)
        machine.spindle_min_rpm = int(self.rpm_min.value())
        machine.spindle_max_rpm = int(self.rpm_max.value())
        machine.spindle_controlled = self.spindle_controlled.isChecked()
        machine.spindle_reverse = self.spindle_reverse.isChecked()
        machine.pause_retract_mm = float(self.pause_retract.value())
        machine.aux_outputs = self.aux_box.outputs()
        machine.indexed_holders = self.aux_box.indexed_holders()
        machine.probe_present = self.probe.isChecked()
        machine.probe_plate_mm = float(self.plate.value())
        machine.tool_change_mode = self.tool_change.currentText()
        machine.tool_holding = self.holding_editor.holding()
        machine.table = self.table_editor.table()
        machine.setup_done = True

    def _choose(self, choice: str) -> None:
        self.choice = choice
        if choice == "finish":
            self.apply_to(self.machine)
            self.accept()
        else:
            self.reject()
