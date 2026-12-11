"""v10 Block 10: Run tab > Broken-tool alarm (spindle load monitoring).

Off by default. When the controller reports spindle feedback and the alarm is on, a sudden load drop to near
no-load, a load spike (binding) or a collapse of the actual speed during a cutting move stops feed AND spindle:
a bound tool that keeps turning can friction-weld its shank into the collet. Sequence: feed hold (!) at once;
at Hold:0 the real-time spindle stop (0x9E); if the spindle is not confirmed stopped within
SPINDLE_STOP_TIMEOUT_S, a soft reset (Ctrl-X), which stops everything. Z is never lifted (the tool may be
bound or broken in the cut). Controllers without feedback show "Not supported by this controller".
"""

from __future__ import annotations

import re

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QCheckBox, QComboBox, QGroupBox, QHBoxLayout, QLabel, QVBoxLayout

from basicam.ui_tips import gate
from basicam.localization import source_text
from basicam.program_pump import code_of
from basicam.spindle_monitor import SENSITIVITIES, SpindleMonitor

ALARM_KEY = "machine/broken_tool_alarm"
SPINDLE_STOP_TIMEOUT_S = 1.5  # feed hold + spindle stop must be confirmed by then, else soft reset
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
        level = source_text(level)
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
        if getattr(self, "_spindle_stop_stage", ""):
            self._advance_spindle_stop(status)
            return
        monitor = self._spindle()
        cutting = self._spindle_cutting(status)
        operation = operation_at(list(getattr(self, "stream_lines", []) or []), self._spindle_position()) if cutting else ""
        before = monitor.supported
        reason = monitor.check(status, operation, cutting)
        tell = getattr(getattr(self, "program_pump", None), "set_load_limits", None)
        if tell is not None and not reason:  # the engine holds the feed itself; the messages and the spindle stop stay here
            tell(monitor.limits(operation) if cutting else None)
        if reason:
            self._spindle_alarm(reason)
        elif before != monitor.supported or cutting:
            self._refresh_spindle_load()

    def _spindle_alarm(self, reason: str) -> None:
        """Stop feed and spindle: feed hold now, spindle stop at Hold:0, soft reset if not confirmed in time."""
        self._send_realtime(b"!", "Feed hold (!): spindle load alarm")
        self._spindle_stop_stage = "holding"
        self._spindle_stop_deadline = self._clock() + SPINDLE_STOP_TIMEOUT_S
        self._spindle_stop_reason = reason
        QTimer.singleShot(int(SPINDLE_STOP_TIMEOUT_S * 1000) + 200, self._spindle_stop_timeout)  # even without reports
        self.terminal_core.log("error", f"{reason} Stopping feed and spindle.")
        self.statusBar().showMessage(reason, 20000)
        self._refresh_spindle_load()

    def _advance_spindle_stop(self, status) -> None:
        stage = getattr(self, "_spindle_stop_stage", "")
        state = str(getattr(status, "state", "")).casefold()
        if stage == "holding" and state == "hold:0":
            self._send_realtime(b"\x9e", "Spindle stop (load alarm)")
            self._spindle_stop_stage = "spindle"
        elif stage == "spindle" and (status.spindle_off_confirmed() or
                                     (getattr(status, "spindle_actual_rpm", None) is not None
                                      and float(status.spindle_actual_rpm) <= 0.0)):
            self._spindle_stop_done("Feed held and spindle stopped. Z was not lifted. Check the tool, then Stop "
                                    "(or Resume: the spindle restarts first).")
            return
        self._spindle_stop_timeout()

    def _spindle_stop_timeout(self) -> None:
        if getattr(self, "_spindle_stop_stage", "") and self._clock() > getattr(self, "_spindle_stop_deadline", 0.0):
            # the hold or the spindle stop was not confirmed: a soft reset stops motion and spindle for certain
            pump = getattr(self, "program_pump", None)
            if pump is not None:
                pump.stop()
            if getattr(self, "streaming_program", False):
                self._finish_stream(False)
            self._send_realtime(b"\x18", "Soft reset (load alarm: stop not confirmed in time)")
            self._spindle_stop_done("Feed hold / spindle stop not confirmed in time: soft reset sent (motion and "
                                    "spindle stopped; the position may need re-homing). Z was not lifted.")

    def _spindle_stop_done(self, note: str) -> None:
        self._spindle_stop_stage = ""
        reason = getattr(self, "_spindle_stop_reason", "")
        self.terminal_core.log("error", f"{reason} {note}")
        self.statusBar().showMessage(f"{reason} {note}", 30000)
        self._refresh_spindle_load()

    def _refresh_spindle_load(self) -> None:
        label = getattr(self, "spindle_load_label", None)
        if label is None:
            return
        monitor = self._spindle()
        label.setText(monitor.status_text())
        unsupported = monitor.supported is False
        for control in (self.spindle_alarm_box, self.spindle_sensitivity):
            gate(control, not unsupported, "This controller does not report the spindle load.")
