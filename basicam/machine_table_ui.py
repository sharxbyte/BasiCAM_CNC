"""Table editor (v8 Block 7): the optional machine table and its T-slots, in Machine setup (its own Table
tab) and in machine settings. ``load`` / ``table`` exchange the dict stored on the machine
(``MachineProfile.table``; empty = no table)."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox, QLabel, QSpinBox,
                               QVBoxLayout, QWidget)

from basicam.localization import source_text
from basicam.machine_table import PRESET_NAMES, SLOT_PRESETS, TableSpec


class TableEditor(QGroupBox):
    changed = Signal()

    LENGTHS = (
        ("length_mm", "Length (X)", 1.0, 5000.0), ("width_mm", "Width (Y)", 1.0, 5000.0),
        ("thickness_mm", "Thickness", 1.0, 500.0), ("x_mm", "Front-left corner X", -5000.0, 5000.0),
        ("y_mm", "Front-left corner Y", -5000.0, 5000.0), ("top_z_mm", "Table top Z (machine)", -2000.0, 2000.0),
        ("slot_pitch_mm", "Slot pitch (center to center)", 1.0, 1000.0),
        ("slot_offset_mm", "First slot from the edge", 0.0, 2000.0),
        ("slot_opening_mm", "Slot opening", 1.0, 60.0), ("slot_head_width_mm", "Slot head width", 1.0, 100.0),
        ("slot_head_height_mm", "Slot head height", 0.0, 60.0), ("slot_depth_mm", "Slot total depth", 0.5, 150.0),
    )

    def __init__(self, parent=None) -> None:
        super().__init__("Table", parent)
        self.setObjectName("tableEditor")
        layout = QVBoxLayout(self)
        self.enabled = QCheckBox("Model this machine's table (optional)")
        self.enabled.setToolTip("Nothing requires a table. With one, the view draws it, clamps snap into its slots "
                                "and the motion guard treats its top as a hard floor.")
        self.enabled.toggled.connect(self._toggled)
        layout.addWidget(self.enabled)
        self.body = QWidget()
        form = QFormLayout(self.body)
        form.setContentsMargins(0, 0, 0, 0)
        self.fields: dict[str, QDoubleSpinBox] = {}
        for key, title, lo, hi in self.LENGTHS[:6]:
            form.addRow(title, self._spin(key, lo, hi))
        self.slot_count = QSpinBox()
        self.slot_count.setRange(0, 60)
        self.slot_count.valueChanged.connect(lambda *_: self.changed.emit())
        form.addRow("T-slots", self.slot_count)
        self.direction = QComboBox()
        self.direction.addItem("Along X", "X")
        self.direction.addItem("Along Y", "Y")
        self.direction.currentIndexChanged.connect(lambda *_: self.changed.emit())
        form.addRow("Slots run", self.direction)
        for key, title, lo, hi in self.LENGTHS[6:8]:
            form.addRow(title, self._spin(key, lo, hi))
        self.preset = QComboBox()
        self.preset.addItems(list(PRESET_NAMES))
        self.preset.currentTextChanged.connect(self._preset_changed)
        form.addRow("Slot size", self.preset)
        self.note = QLabel("T6 is not a standard size: these are common hobby-table proportions. Measure your "
                           "slots and adjust the values below.")
        self.note.setWordWrap(True)
        self.note.setObjectName("mutedText")
        form.addRow(self.note)
        for key, title, lo, hi in self.LENGTHS[8:]:
            form.addRow(title, self._spin(key, lo, hi))
        layout.addWidget(self.body)
        self.load({})

    def _spin(self, key: str, lo: float, hi: float) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(lo, hi)
        spin.setDecimals(2)
        spin.setSuffix(" mm")
        spin.valueChanged.connect(self._edited)
        self.fields[key] = spin
        return spin

    def _edited(self, *_args) -> None:
        if getattr(self, "_loading", False):
            return
        sender = self.sender()
        if sender in (self.fields.get(k) for k in ("slot_opening_mm", "slot_head_width_mm", "slot_head_height_mm",
                                                    "slot_depth_mm")) and self.preset.currentText() != "Custom":
            values = tuple(round(self.fields[k].value(), 3) for k in ("slot_opening_mm", "slot_head_width_mm",
                                                                       "slot_head_height_mm", "slot_depth_mm"))
            if values != SLOT_PRESETS.get(self.preset.currentText()):
                self.preset.blockSignals(True)
                self.preset.setCurrentText("Custom")  # an adjusted size is the owner's own
                self.preset.blockSignals(False)
                self.note.setVisible(False)
        self.changed.emit()

    def _preset_changed(self, name: str) -> None:
        name = source_text(name)
        self.note.setVisible(name == "T6")
        if name in SLOT_PRESETS:
            self._loading = True
            try:
                for key, value in zip(("slot_opening_mm", "slot_head_width_mm", "slot_head_height_mm", "slot_depth_mm"),
                                      SLOT_PRESETS[name]):
                    self.fields[key].setValue(value)
            finally:
                self._loading = False
        self.changed.emit()

    def _toggled(self, on: bool) -> None:
        self.body.setVisible(on)
        self.changed.emit()

    def load(self, data: dict | None) -> None:
        spec = TableSpec.from_dict(data)
        self._loading = True
        try:
            self.enabled.setChecked(spec is not None)
            spec = spec or TableSpec()
            for key, spin in self.fields.items():
                spin.setValue(float(getattr(spec, key)))
            self.slot_count.setValue(int(spec.slot_count))
            self.direction.setCurrentIndex(max(0, self.direction.findData(spec.slot_direction)))
            self.preset.blockSignals(True)
            self.preset.setCurrentText(spec.slot_preset if spec.slot_preset in PRESET_NAMES else "Custom")
            self.preset.blockSignals(False)
            self.note.setVisible(self.preset.currentText() == "T6")
        finally:
            self._loading = False
        self.body.setVisible(self.enabled.isChecked())

    def table(self) -> dict:
        """The table as stored on the machine; {} when no table is modelled."""
        if not self.enabled.isChecked():
            return {}
        spec = TableSpec(**{key: float(spin.value()) for key, spin in self.fields.items()})
        spec.slot_count = int(self.slot_count.value())
        spec.slot_direction = str(self.direction.currentData() or "X")
        spec.slot_preset = self.preset.currentText()
        return spec.to_dict()
