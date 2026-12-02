"""High-contrast DRO pinned above the machine tabs (v6 Block 3).

Dark mode: black background, white numbers; light mode: white background, black numbers. Each axis
row has its letter and frame in the axis colour (X red, Y green, Z blue, or the colour-vision variant).
The spindle cell reads the current RPM and is outlined green when on, red when off.
"""
from __future__ import annotations

from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from basicam.theme import color

AXIS_TOKENS = {"X": "axis_x", "Y": "axis_y", "Z": "axis_z"}


class DroWidget(QFrame):
    def __init__(self, axes: str = "XYZ", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("dro")
        self.font_px = 22
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.setSpacing(4)
        self.caption = QLabel("Work position")
        self.caption.setObjectName("droCaption")
        outer.addWidget(self.caption)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(6)
        self.grid.setVerticalSpacing(4)
        outer.addLayout(self.grid)
        self.rows: dict[str, tuple[QFrame, QLabel, QLabel, QLabel]] = {}
        self.set_axes(axes)
        spindle_row = QHBoxLayout()
        self.spindle_frame = QFrame()
        self.spindle_frame.setObjectName("droSpindle")
        inner = QHBoxLayout(self.spindle_frame)
        inner.setContentsMargins(8, 2, 8, 2)
        self.spindle_label = QLabel("S")
        self.spindle_value = QLabel("0 rpm")
        inner.addWidget(self.spindle_label)
        inner.addStretch(1)
        inner.addWidget(self.spindle_value)
        spindle_row.addWidget(self.spindle_frame, 1)
        outer.addLayout(spindle_row)
        self.spindle_on = False
        self.restyle()

    def set_axes(self, axes: str) -> None:
        wanted = [a for a in (axes or "XYZ").upper() if a.isalpha()]
        if list(self.rows) == wanted:
            return
        for frame, *_ in self.rows.values():
            frame.setParent(None)
            frame.deleteLater()
        self.rows = {}
        for row, axis in enumerate(wanted):
            frame = QFrame()
            frame.setObjectName("droAxis")
            line = QHBoxLayout(frame)
            line.setContentsMargins(8, 2, 8, 2)
            letter = QLabel(axis)
            value = QLabel("+0.000")
            machine = QLabel("M +0.000")
            line.addWidget(letter)
            line.addStretch(1)
            line.addWidget(value)
            line.addWidget(machine)
            self.grid.addWidget(frame, row, 0)
            self.rows[axis] = (frame, letter, value, machine)
        self.restyle()

    def set_font_px(self, px: int) -> None:
        self.font_px = int(px)
        self.restyle()

    def axis_color(self, axis: str) -> str:
        return color(AXIS_TOKENS.get(axis, "axis_z" if axis not in "XY" else AXIS_TOKENS[axis]))

    def restyle(self) -> None:
        bg, fg = color("dro_bg"), color("dro_text")
        self.setStyleSheet(f"QFrame#dro {{ background: {bg}; border: 1px solid {color('line')}; }}"
                           f"QLabel#droCaption {{ color: {fg}; background: transparent; font-size: 11px; }}")
        for axis, (frame, letter, value, machine) in self.rows.items():
            axis_color = color(AXIS_TOKENS[axis]) if axis in AXIS_TOKENS else color("highlight")
            frame.setStyleSheet(f"QFrame#droAxis {{ background: {bg}; border: 2px solid {axis_color}; border-radius: 4px; }}")
            letter.setStyleSheet(f"color: {axis_color}; background: transparent; font-weight: 900; font-size: {self.font_px}px;")
            value.setStyleSheet(f"color: {fg}; background: transparent; font-family: Consolas, 'Courier New', monospace;"
                                f" font-weight: 700; font-size: {self.font_px}px;")
            machine.setStyleSheet(f"color: {fg}; background: transparent; font-family: Consolas, monospace; font-size: 11px;")
        if hasattr(self, "spindle_frame"):  # not yet built while the axis rows are first made
            self._style_spindle()

    def _style_spindle(self) -> None:
        bg, fg = color("dro_bg"), color("dro_text")
        outline = color("spindle_on") if self.spindle_on else color("spindle_off")
        self.spindle_frame.setStyleSheet(
            f"QFrame#droSpindle {{ background: {bg}; border: 3px solid {outline}; border-radius: 4px; }}")
        for label in (self.spindle_label, self.spindle_value):
            label.setStyleSheet(f"color: {fg}; background: transparent; font-family: Consolas, monospace;"
                                f" font-weight: 700; font-size: {max(12, self.font_px - 6)}px;")

    def set_position(self, work: dict, machine: dict | None = None, source: str = "") -> None:
        for axis, (_frame, _letter, value, mlabel) in self.rows.items():
            if axis in work and work[axis] is not None:
                value.setText(f"{float(work[axis]):+.3f}")
            if machine and machine.get(axis) is not None:
                mlabel.setText(f"M {float(machine[axis]):+.3f}")
        self.caption.setText(f"Work position ({source})" if source else "Work position")

    def set_spindle(self, rpm: float | None, on: bool) -> None:
        self.spindle_value.setText(f"{float(rpm or 0):.0f} rpm")
        if bool(on) != self.spindle_on:
            self.spindle_on = bool(on)
            self._style_spindle()
        self.spindle_label.setText("S ON" if on else "S off")
