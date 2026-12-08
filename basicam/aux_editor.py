"""Machine settings > Auxiliaries (v5 Block 3).

One check box per auxiliary kind. Only the ticked ones exist on the machine: they are the only ones
shown in the Auxiliaries tab, offered per operation and switched in the G-code. A ticked entry shows its
settings (on / off command, delays, required with a feedback input, gas and pressure where they apply).
"""
from __future__ import annotations

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox, QLineEdit,
                               QVBoxLayout, QWidget)

from basicam.auxiliaries import AUX_KINDS, DEFAULT_COMMANDS, GASES, AuxOutput

GAS_KINDS = ("process_gas", "air_assist")


class AuxRow(QWidget):
    """A kind's check box with its settings below it (shown only while ticked)."""

    def __init__(self, kind: str, parent=None) -> None:
        super().__init__(parent)
        self.kind = kind
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.enabled = QCheckBox(AUX_KINDS[kind])
        layout.addWidget(self.enabled)
        self.details = QWidget()
        form = QFormLayout(self.details)
        form.setContentsMargins(24, 0, 0, 6)
        on_default, off_default = DEFAULT_COMMANDS.get(kind, ("", ""))
        self.on_command = QLineEdit()
        self.on_command.setPlaceholderText(on_default or "command")
        self.off_command = QLineEdit()
        self.off_command.setPlaceholderText(off_default or "command")
        form.addRow("On command", self.on_command)
        form.addRow("Off command", self.off_command)
        self.pre_delay = QDoubleSpinBox()
        self.pre_delay.setRange(0.0, 60.0)
        self.pre_delay.setSuffix(" s")
        self.pre_delay.setToolTip("Wait after switching it on (purge, spin-up) before cutting.")
        self.post_delay = QDoubleSpinBox()
        self.post_delay.setRange(0.0, 60.0)
        self.post_delay.setSuffix(" s")
        form.addRow("Wait after on", self.pre_delay)
        form.addRow("Wait after off", self.post_delay)
        self.required = QCheckBox("Required: a program does not start unless its feedback input is active")
        self.feedback = QLineEdit()
        self.feedback.setPlaceholderText("e.g. P")
        self.feedback.setToolTip("Controller input (Pn: letter) that reports it running.")
        form.addRow("", self.required)
        form.addRow("Feedback input", self.feedback)
        self.gas = QComboBox()
        self.gas.addItems(list(GASES))
        self.pressure = QDoubleSpinBox()
        self.pressure.setRange(0.0, 40.0)
        self.pressure.setSuffix(" bar")
        if kind in GAS_KINDS:
            form.addRow("Gas", self.gas)
            form.addRow("Pressure", self.pressure)
        layout.addWidget(self.details)
        self.details.setVisible(False)
        self.enabled.toggled.connect(self.details.setVisible)

    def load(self, output: AuxOutput | None) -> None:
        self.enabled.setChecked(output is not None)
        self.details.setVisible(output is not None)
        output = output or AuxOutput(self.kind)
        self.on_command.setText(output.on_command)
        self.off_command.setText(output.off_command)
        self.pre_delay.setValue(float(output.pre_delay_s))
        self.post_delay.setValue(float(output.post_delay_s))
        self.required.setChecked(bool(output.required))
        self.feedback.setText(output.feedback_input)
        self.gas.setCurrentText(output.gas or "Air")
        self.pressure.setValue(float(output.pressure_bar))

    def output(self) -> AuxOutput | None:
        if not self.enabled.isChecked():
            return None
        return AuxOutput(self.kind, self.on_command.text().strip(), self.off_command.text().strip(),
                         float(self.pre_delay.value()), float(self.post_delay.value()), self.required.isChecked(),
                         self.feedback.text().strip(), self.gas.currentText() if self.kind in GAS_KINDS else "Air",
                         float(self.pressure.value()) if self.kind in GAS_KINDS else 0.0)


class AuxiliariesBox(QGroupBox):
    """Every auxiliary kind, ticked if the machine has it."""

    def __init__(self, parent=None) -> None:
        super().__init__("Auxiliaries (only what this machine has)", parent)
        layout = QVBoxLayout(self)
        # v10 Block 4: preset holders keep a measured tool length; collets do not
        self.indexed_box = QCheckBox("Indexed / preset tool holders")
        self.indexed_box.setToolTip(
            "On: each tool sits in its own preset holder, so its measured length offset is reused (G43 H<n> where "
            "the controller supports it). Off (routers, ER collets): the length changes every time the tool is "
            "clamped, so the Z offset is set at every tool change."
        )
        layout.addWidget(self.indexed_box)
        self.rows = {kind: AuxRow(kind) for kind in AUX_KINDS}
        for row in self.rows.values():
            layout.addWidget(row)

    def load(self, outputs: list[AuxOutput]) -> None:
        by_kind = {o.kind: o for o in outputs or []}
        for kind, row in self.rows.items():
            row.load(by_kind.get(kind))

    def set_indexed_holders(self, on: bool) -> None:
        self.indexed_box.setChecked(bool(on))

    def indexed_holders(self) -> bool:
        return self.indexed_box.isChecked()

    def outputs(self) -> list[AuxOutput]:
        return [o for o in (row.output() for row in self.rows.values()) if o is not None]
