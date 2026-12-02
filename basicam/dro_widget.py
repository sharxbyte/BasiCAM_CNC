"""High-contrast DRO pinned above the machine tabs (v6 Block 3, horizontal since v7 Block 2).

Dark mode: black background, white numbers; light mode: white background, black numbers. The axes sit
side by side in one row (X | Y | Z | rotary axes | spindle); each cell has the axis letter and frame in the
axis colour (X red, Y green, Z blue, or the colour-vision variant), the large work value and the machine
value under it. The spindle cell reads the current RPM and is outlined green when on, red when off. On a
narrow panel the row wraps instead of clipping numbers.
"""
from __future__ import annotations

from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from basicam.flow_layout import FlowLayout
from basicam.theme import color

AXIS_TOKENS = {"X": "axis_x", "Y": "axis_y", "Z": "axis_z"}
VALUE_TEMPLATE = "-0000.000"  # the widest value a cell must show without clipping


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
        self.row_host = QWidget()
        self.row_host.setObjectName("droRow")
        self.flow = FlowLayout(self.row_host, spacing=6, align_right=False)
        policy = self.row_host.sizePolicy()
        policy.setHeightForWidth(True)  # wraps to a second line on a narrow panel
        self.row_host.setSizePolicy(policy)
        outer.addWidget(self.row_host)
        self.rows: dict[str, tuple[QFrame, QLabel, QLabel, QLabel]] = {}
        self.spindle_frame = QFrame()
        self.spindle_frame.setObjectName("droSpindle")
        inner = QVBoxLayout(self.spindle_frame)
        inner.setContentsMargins(8, 2, 8, 2)
        inner.setSpacing(0)
        self.spindle_label = QLabel("S off")
        self.spindle_value = QLabel("0 rpm")
        inner.addWidget(self.spindle_label)
        inner.addWidget(self.spindle_value)
        self.spindle_on = False
        self.set_axes(axes)
        self.restyle()

    def cells(self) -> list[QFrame]:
        """The cells in display order: axes, then the spindle."""
        return [frame for frame, *_ in self.rows.values()] + [self.spindle_frame]

    def set_axes(self, axes: str) -> None:
        wanted = [a for a in (axes or "XYZ").upper() if a.isalpha()]
        if list(self.rows) == wanted:
            return
        while self.flow.count():
            self.flow.takeAt(0)
        for frame, *_ in self.rows.values():
            frame.setParent(None)
            frame.deleteLater()
        self.rows = {}
        for axis in wanted:
            frame = QFrame()
            frame.setObjectName("droAxis")
            column = QVBoxLayout(frame)
            column.setContentsMargins(8, 2, 8, 2)
            column.setSpacing(0)
            top = QHBoxLayout()
            letter = QLabel(axis)
            value = QLabel("+0.000")
            top.addWidget(letter)
            top.addStretch(1)
            top.addWidget(value)
            column.addLayout(top)
            machine = QLabel("M +0.000")
            column.addWidget(machine)
            self.flow.addWidget(frame)
            self.rows[axis] = (frame, letter, value, machine)
        self.flow.addWidget(self.spindle_frame)
        self.restyle()

    def set_font_px(self, px: int) -> None:
        self.font_px = int(px)
        self.restyle()

    def restyle(self) -> None:
        bg, fg = color("dro_bg"), color("dro_text")
        self.setStyleSheet(f"QFrame#dro {{ background: {bg}; border: 1px solid {color('line')}; }}"
                           f"QWidget#droRow {{ background: transparent; }}"
                           f"QLabel#droCaption {{ color: {fg}; background: transparent; font-size: 11px; }}")
        mono = "font-family: Consolas, 'Courier New', monospace;"
        for axis, (frame, letter, value, machine) in self.rows.items():
            axis_color = color(AXIS_TOKENS[axis]) if axis in AXIS_TOKENS else color("highlight")
            frame.setStyleSheet(f"QFrame#droAxis {{ background: {bg}; border: 2px solid {axis_color}; border-radius: 4px; }}")
            letter.setStyleSheet(f"color: {axis_color}; background: transparent; font-weight: 900; font-size: {self.font_px}px;")
            value.setStyleSheet(f"color: {fg}; background: transparent; {mono} font-weight: 700; font-size: {self.font_px}px;")
            machine.setStyleSheet(f"color: {fg}; background: transparent; {mono} font-size: {max(10, self.font_px // 2)}px;")
            # a cell is never narrower than its widest value, so numbers are never clipped
            value.setMinimumWidth(value.fontMetrics().horizontalAdvance(VALUE_TEMPLATE) + 4)
        if hasattr(self, "spindle_frame"):
            self._style_spindle()
        self.flow.invalidate()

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
