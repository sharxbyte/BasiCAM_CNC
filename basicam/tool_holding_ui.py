"""Tool holding editor (v8 Block 6): the machine's holding system and the collets the owner has.

Used in Machine settings and in the first-connect Machine setup; ``load`` / ``holding`` exchange the
plain dict stored on the machine profile (``MachineProfile.tool_holding``).
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox, QLabel, QListWidget,
                               QListWidgetItem, QVBoxLayout, QWidget)

from basicam import tool_holding as th


class ToolHoldingEditor(QGroupBox):
    changed = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__("Tool holding", parent)
        self.setObjectName("toolHoldingEditor")
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.system = QComboBox()
        for system in th.SYSTEMS:
            label = {"Split": "Split router collets", "R8": "R8 collets", "ISO20": "ISO20 (ER16)", "BT30": "BT30 (ER)",
                     "CAT40": "CAT40 (ER)", "BT40": "BT40 (ER)"}.get(system, system)
            label = label.replace("Chuck ", "Drill chuck ") + (" mm" if system.startswith("Chuck") else "")
            self.system.addItem(label, system)
        self.system.setToolTip("How tools are held in the spindle: an ER collet size, split router collets, "
                               "a drill chuck or your own holder.")
        self.system.currentIndexChanged.connect(self._system_changed)
        form.addRow("System", self.system)
        layout.addLayout(form)
        self.sizes_label = QLabel("Collets you have (tick each one)")
        layout.addWidget(self.sizes_label)
        self.sizes = QListWidget()
        self.sizes.setMaximumHeight(150)
        self.sizes.itemChanged.connect(lambda *_: self.changed.emit())
        layout.addWidget(self.sizes)
        self.custom_box = QWidget()
        custom = QFormLayout(self.custom_box)
        custom.setContentsMargins(0, 0, 0, 0)
        self.custom_fields = {}
        for key, title, value in (("min_mm", "Smallest shank", 0.5), ("max_mm", "Largest shank", 13.0),
                                  ("nut_diameter_mm", "Nut / body diameter", 30.0), ("nut_length_mm", "Nut / body length", 20.0)):
            spin = QDoubleSpinBox()
            spin.setRange(0.0, 500.0)
            spin.setDecimals(2)
            spin.setSuffix(" mm")
            spin.setValue(value)
            spin.valueChanged.connect(lambda *_: self.changed.emit())
            custom.addRow(title, spin)
            self.custom_fields[key] = spin
        layout.addWidget(self.custom_box)
        self.summary = QLabel("")
        self.summary.setObjectName("mutedText")
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.load({})

    def _fill_sizes(self, system: str, owned: list[float] | None) -> None:
        self.sizes.blockSignals(True)
        self.sizes.clear()
        if system in th.FIXED_COLLETS:
            entries = [(label, round(v[0], 4)) for label, v in th.FIXED_COLLETS[system].items()]
        else:
            entries = [(th._fmt(size), size) for size in th.all_sizes(system)]
        for label, size in entries:
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, float(size))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            have = owned is None or any(abs(float(size) - float(s)) < 1e-3 for s in owned)
            item.setCheckState(Qt.CheckState.Checked if have else Qt.CheckState.Unchecked)
            self.sizes.addItem(item)
        self.sizes.blockSignals(False)

    def _system_changed(self, *_args) -> None:
        system = self.system.currentData()
        self._fill_sizes(system, None)
        self._update_visibility()
        self.changed.emit()

    def _update_visibility(self) -> None:
        system = self.system.currentData()
        listed = system in th.ER_SYSTEMS or system in th.FIXED_COLLETS
        self.sizes_label.setVisible(listed)
        self.sizes.setVisible(listed)
        self.custom_box.setVisible(system == "Custom")
        lo, hi = th.system_range(self.holding())
        self.summary.setText(f"Holds {lo:g}-{hi:g} mm shanks." if hi > 0 else "No collet ticked: no tool can be held.")

    def load(self, holding: dict | None) -> None:
        data = th.normalise(holding)
        self.system.blockSignals(True)
        self.system.setCurrentIndex(max(0, self.system.findData(data["system"])))
        self.system.blockSignals(False)
        self._fill_sizes(data["system"], data["sizes"])
        for key, spin in self.custom_fields.items():
            if key in data["custom"]:
                spin.setValue(float(data["custom"][key]))
        self._update_visibility()

    def holding(self) -> dict:
        system = self.system.currentData() or th.DEFAULT_SYSTEM
        sizes = [float(self.sizes.item(i).data(Qt.ItemDataRole.UserRole)) for i in range(self.sizes.count())
                 if self.sizes.item(i).checkState() == Qt.CheckState.Checked]
        custom = {key: float(spin.value()) for key, spin in self.custom_fields.items()} if system == "Custom" else {}
        return {"system": system, "sizes": sizes, "custom": custom}
