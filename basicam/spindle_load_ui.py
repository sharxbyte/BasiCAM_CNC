"""v10 Block 10: Run tab > Broken-tool alarm (spindle load monitoring).

Off by default. When the controller reports spindle feedback and the alarm is on, a sudden load drop to near
no-load, or a collapse of the actual speed, during a cutting move sends a feed hold (the spindle is left as it
is) and shows "Possible broken tool". Controllers without feedback show "Not supported by this controller".
"""

from __future__ import annotations

import re

from PySide6.QtWidgets import QCheckBox, QComboBox, QGroupBox, QHBoxLayout, QLabel, QVBoxLayout

from basicam.program_pump import code_of
from basicam.spindle_monitor import SENSITIVITIES, SpindleMonitor

ALARM_KEY = "machine/broken_tool_alarm"
SENSITIVITY_KEY = "machine/broken_tool_sensitivity"
_MOTION = re.compile(r"\bG0*([0-3])(?![0-9.])", re.IGNORECASE)
_OPERATION = re.compile(r"Operation:\s*(.+?)(?:\s*·\s*Tool:.*)?\s*\)?\s*$")


def feed_move_at(lines: list[str], index: int) -> bool:
    """The modal motion at ``index`` is a feed (G1 / G2 / G3), looking back to the last motion word."""
    for raw in reversed(lines[: max(0, index) + 1]):
        codes = _MOTION.findall(code_of(raw) or "")
        if codes:
            return codes[-1] != "0"
    return False


def operation_at(lines: list[str], index: int) -> str:
    for raw in reversed(lines[: max(0, index) + 1]):
        text = str(raw).strip()
        if text.startswith((";", "(")):
            match = _OPERATION.search(text)
            if match:
                return match.group(1)
    return ""


class SpindleLoadMixin:
    spindle_monitor: SpindleMonitor | None = None

    def _spindle(self) -> SpindleMonitor:
        if self.spindle_monitor is None:
            self.spindle_monitor = SpindleMonitor()
            settings = getattr(self, "settings", None)
            if settings is not None:
                value = settings.value(ALARM_KEY, False)
                self.spindle_monitor.enabled = (value.strip().casefold() in ("1", "true", "yes", "on")
                                                if isinstance(value, str) else bool(value))
                level = str(settings.value(SENSITIVITY_KEY, "Medium"))
                self.spindle_monitor.sensitivity = level if level in SENSITIVITIES else "Medium"
        return self.spindle_monitor

    def _build_spindle_load_box(self) -> QGroupBox:
        monitor = self._spindle()
        box = QGroupBox("Broken-tool alarm")
        layout = QVBoxLayout(box)
        layout.setContentsMargins(6, 4, 6, 4)
        row = QHBoxLayout()
        self.spindle_alarm_box = QCheckBox("Watch spindle load")
        self.spindle_alarm_box.setToolTip(
            "Feed hold with \"Possible broken tool\" when the spindle load drops to near no-load, or the spindle "
            "stalls, during a cut. Needs a controller that reports spindle speed or load (grblHAL with an encoder "
            "or a VFD read over Modbus); off by default."
        )
        self.spindle_alarm_box.setChecked(monitor.enabled)
        self.spindle_alarm_box.toggled.connect(self.set_spindle_alarm)
        row.addWidget(self.spindle_alarm_box)
        self.spindle_sensitivity = QComboBox()
        self.spindle_sensitivity.addItems(list(SENSITIVITIES))
        self.spindle_sensitivity.setCurrentText(monitor.sensitivity)
        self.spindle_sensitivity.setToolTip("High trips sooner on a smaller load drop; Low needs a bigger drop for longer.")
        self.spindle_sensitivity.currentTextChanged.connect(self.set_spindle_sensitivity)
        row.addWidget(self.spindle_sensitivity)
        layout.addLayout(row)
        self.spindle_load_label = QLabel(monitor.status_text())
        self.spindle_load_label.setWordWrap(True)
        layout.addWidget(self.spindle_load_label)
        self._refresh_spindle_load()
        return box

    def set_spindle_alarm(self, on: bool) -> None:
        monitor = self._spindle()
        monitor.enabled = bool(on)
        monitor.tripped = ""
        settings = getattr(self, "settings", None)
        if settings is not None:
            settings.setValue(ALARM_KEY, bool(on))
        box = getattr(self, "spindle_alarm_box", None)
        if box is not None and box.isChecked() != bool(on):
            box.blockSignals(True)
            box.setChecked(bool(on))
            box.blockSignals(False)
        self._refresh_spindle_load()

    def set_spindle_sensitivity(self, level: str) -> None:
        if level not in SENSITIVITIES:
            return
        self._spindle().sensitivity = level
        settings = getattr(self, "settings", None)
        if settings is not None:
            settings.setValue(SENSITIVITY_KEY, level)

    def _spindle_connected(self) -> None:
        """A new connection: feedback support is learned again from its status reports."""
        self._spindle().reset()
        self._refresh_spindle_load()

    def _spindle_run_started(self) -> None:
        self._spindle().start_run()
        self._refresh_spindle_load()

    def _spindle_position(self) -> int:
        pump = getattr(self, "program_pump", None)
        sent = pump.index if pump is not None else int(getattr(self, "stream_index", 0) or 0)
        return max(0, sent - 1)

    def _spindle_cutting(self, status) -> bool:
        if not getattr(self, "streaming_program", False):
            return False
        if str(getattr(status, "state", "")).split(":")[0].casefold() != "run":
            return False
        lines = list(getattr(self, "stream_lines", []) or [])
        return feed_move_at(lines, self._spindle_position())

    def _spindle_status(self, status) -> None:
        monitor = self._spindle()
        cutting = self._spindle_cutting(status)
        operation = operation_at(list(getattr(self, "stream_lines", []) or []), self._spindle_position()) if cutting else ""
        before = monitor.supported
        reason = monitor.check(status, operation, cutting)
        if reason:
            self._spindle_alarm(reason)
        elif before != monitor.supported or cutting:
            self._refresh_spindle_load()

    def _spindle_alarm(self, reason: str) -> None:
        """Feed hold; the spindle is left as it is so the user can look before deciding."""
        self._send_realtime(b"!", "Feed hold (!): possible broken tool")
        self.terminal_core.log("error", f"{reason} Feed hold sent; the spindle was left running. Check the tool, "
                                        "then Resume or Stop.")
        self.statusBar().showMessage(reason, 20000)
        self._refresh_spindle_load()

    def _refresh_spindle_load(self) -> None:
        label = getattr(self, "spindle_load_label", None)
        if label is None:
            return
        monitor = self._spindle()
        label.setText(monitor.status_text())
        unsupported = monitor.supported is False
        self.spindle_alarm_box.setEnabled(not unsupported)
        self.spindle_sensitivity.setEnabled(not unsupported)
