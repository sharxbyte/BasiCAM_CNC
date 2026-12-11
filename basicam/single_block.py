"""v10 Block 7: single-block run.

With Single block on, the stream holds before every motion block; Next block (the button, Enter on the
Run tab, or Cycle start / Resume) sends exactly one. The toggle can change while a program runs: on, it
holds at the next motion block; off, a waiting block is sent and streaming continues. Feed hold, Resume,
KILL and Reset are unchanged. Uses the program pump's gate (Block 5); a tool-change stop wins over it.
"""

from __future__ import annotations

import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QCheckBox, QGroupBox, QLabel, QPushButton, QVBoxLayout

from basicam.program_pump import code_of

_AXIS_WORD = re.compile(r"(?<![A-Z])[XYZABCUVW]\s*[-+]?\d*\.?\d", re.IGNORECASE)
_SETTING_CODES = re.compile(r"\bG(10|92|43|49|4)\b(?!\.)", re.IGNORECASE)
_HOME_CODES = re.compile(r"\bG(28|30)\b", re.IGNORECASE)  # moves without axis words


def is_motion_block(raw_line: str) -> bool:
    """A line that moves the machine: axis words (not G10 / G92 / G43 / G4 settings) or a motion code."""
    code = code_of(raw_line)
    if not code or code.startswith(("$", "%")):
        return False
    if _SETTING_CODES.search(code):
        return False
    return bool(_AXIS_WORD.search(code) or _HOME_CODES.search(code))


class SingleBlockMixin:
    """Run tab > Single block."""

    single_block_enabled = False

    def _single_block_gate(self, _index: int, raw: str) -> bool:
        """Pump thread (read-only): hold before each motion block while single block is on."""
        return bool(self.single_block_enabled) and is_motion_block(raw)

    def _build_single_block_box(self) -> QGroupBox:
        box = QGroupBox("Single block")
        layout = QVBoxLayout(box)
        layout.setContentsMargins(6, 4, 6, 4)
        self.single_block_box = QCheckBox("Single block")
        self.single_block_box.setToolTip(
            "Send one motion block at a time; Next block, Enter or Cycle start sends the next one. It can be "
            "switched on or off while the program runs (it takes effect at the next block)."
        )
        self.single_block_box.toggled.connect(self.set_single_block)
        layout.addWidget(self.single_block_box)
        self.single_block_current = QLabel("Sent: -")
        self.single_block_current.setWordWrap(True)
        layout.addWidget(self.single_block_current)
        self.single_block_next_label = QLabel("Next: -")
        self.single_block_next_label.setWordWrap(True)
        layout.addWidget(self.single_block_next_label)
        self.single_block_button = QPushButton("Next block")
        self.single_block_button.setToolTip("Send the next motion block (Enter on this tab, or Cycle start).")
        self.single_block_button.clicked.connect(lambda *_: self.single_block_next())
        self.single_block_button.setEnabled(False)
        layout.addWidget(self.single_block_button)
        self.single_block_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Return), box)
        self.single_block_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.single_block_shortcut.activated.connect(lambda: self.single_block_next())
        return box

    def set_single_block(self, on: bool) -> None:
        self.single_block_enabled = bool(on)
        tell = getattr(getattr(self, "program_pump", None), "set_single_block", None)
        if tell is not None:
            tell(bool(on))
        box = getattr(self, "single_block_box", None)
        if box is not None and box.isChecked() != bool(on):
            box.blockSignals(True)
            box.setChecked(bool(on))
            box.blockSignals(False)
        if not on and self.single_block_waiting():
            self._release_single_block()  # switched off mid-run: carry on streaming
        self._refresh_single_block()

    def single_block_waiting(self) -> bool:
        """The stream holds at a motion block (not at a tool change)."""
        if not getattr(self, "streaming_program", False):
            return False
        held = self._stream_held_index()
        if held is None:
            return False
        return held not in (getattr(self, "_tool_change_stops", None) or {})

    def single_block_next(self) -> bool:
        """Send exactly one held motion block."""
        if not self.single_block_waiting():
            return False
        self._release_single_block()
        self._refresh_single_block()
        return True

    def _release_single_block(self) -> None:
        pump = getattr(self, "program_pump", None)
        if pump is not None:
            pump.release()
            return
        held = getattr(self, "stream_held_at", None)
        self.stream_held_at = None
        self._stream_release = held
        if not getattr(self, "stream_waiting", False):
            self._stream_next()

    def _refresh_single_block(self) -> None:
        if not hasattr(self, "single_block_current"):
            return
        lines = list(getattr(self, "stream_lines", []) or [])
        offset = int(getattr(self, "stream_source_offset", 0) or 0)
        waiting = self.single_block_waiting()
        held = self._stream_held_index() if waiting else None
        pump = getattr(self, "program_pump", None)
        sent_index = (pump.index if pump is not None else getattr(self, "stream_index", 0)) - (0 if waiting else 1)
        if held is not None:
            sent_index = held - 1
        while sent_index >= 0 and sent_index < len(lines) and not code_of(lines[sent_index]):
            sent_index -= 1
        if getattr(self, "streaming_program", False) and 0 <= sent_index < len(lines):
            self.single_block_current.setText(f"Sent: line {offset + sent_index + 1}: {code_of(lines[sent_index])}")
        else:
            self.single_block_current.setText("Sent: -")
        if held is not None and held < len(lines):
            self.single_block_next_label.setText(f"Next: line {offset + held + 1}: {code_of(lines[held])}")
        else:
            self.single_block_next_label.setText("Next: -")
        self.single_block_button.setEnabled(waiting)
        self.single_block_shortcut.setEnabled(waiting)
