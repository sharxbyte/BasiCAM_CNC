"""Manual controller jog pad (roadmap v3 Block 9).

X / Y arrows in a cross (diagonals move X and Y together), Z arrows in a column beside it, one
increment selector per axis with the usual steps plus Custom..., a Link X/Y toggle, XY and Z feeds,
an optional hold-to-move mode, rows for rotary / extra axes, and a KILL button set apart from the
arrows. The pad never talks to the controller itself: every button calls the host's guarded jog
(``jog(moves, feed) -> bool``), ``go_to_zero()`` and, for hold-to-move,
``jog_hold(axis, sign, feed) -> bool`` / ``jog_cancel()``.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from basicam.ui_tips import gate


STEPS_MM = (0.01, 0.1, 1.0, 10.0, 100.0)
STEPS_IN = (0.001, 0.01, 0.1, 1.0)
STEPS_DEG = (0.1, 1.0, 5.0, 15.0, 45.0, 90.0)
CUSTOM = "Custom..."
MM_PER_IN = 25.4
ROTARY_LETTERS = "ABC"
# v4 Block 5: conservative jog feeds; the host also caps them at half the controller's max rate
DEFAULT_FEED_XY_MM_MIN = 500.0
DEFAULT_FEED_Z_MM_MIN = 200.0
PAD_BUTTON_MIN_PX = 46  # v9 Block 4: compact machine panel (still a large target)


def capped_feeds(controller: dict | None, profile_max=None) -> tuple[float, float]:
    """Default jog feeds (mm/min): 500 XY / 200 Z, never more than half the controller's max rate
    ($110-$112, where reported) and never more than the machine profile's max feeds (v4 Block 5)."""
    controller = controller or {}
    xy = [DEFAULT_FEED_XY_MM_MIN] + [0.5 * float(controller[k]) for k in (110, 111) if controller.get(k)]
    z = [DEFAULT_FEED_Z_MM_MIN] + ([0.5 * float(controller[112])] if controller.get(112) else [])
    if profile_max:
        xy += [float(v) for v in profile_max[:2] if v]
        z += [float(profile_max[2])] if len(profile_max) > 2 and profile_max[2] else []
    return max(1.0, min(xy)), max(1.0, min(z))


def pad_button_size(metrics) -> int:
    """Side of a square pad button: two text lines ("▼" over "Y+", "X/Y" over "⌂") always fit."""
    lines = 2 * metrics.lineSpacing() + 12
    widest = max(metrics.horizontalAdvance(text) for text in ("X/Y", "Z−", "Y+", "A+", "▼")) + 20
    return max(PAD_BUTTON_MIN_PX, lines, widest)


def _fmt(value: float) -> str:
    return f"{value:g}"


class AxisIncrement(QComboBox):
    """Increment for one axis: the usual steps, any custom ones, and Custom... (typed with units)."""

    changedMm = Signal(float)

    def __init__(self, axis: str, inches: bool = False, rotary: bool = False, parse=None, parent=None) -> None:
        super().__init__(parent)
        self.axis = axis
        self.inches = inches
        self.rotary = rotary
        self.parse = parse  # text -> mm (units, fractions); None: plain numbers in the display unit
        self.custom: list[float] = []  # mm (or degrees)
        self._last_index = 0
        self._fill(1.0 if not inches and not rotary else (MM_PER_IN * 0.1 if inches else 1.0))
        self.activated.connect(self._activated)

    def unit(self) -> str:
        return "°" if self.rotary else ("in" if self.inches else "mm")

    def _defaults_mm(self) -> list[float]:
        if self.rotary:
            return list(STEPS_DEG)
        if self.inches:
            return [v * MM_PER_IN for v in STEPS_IN]
        return list(STEPS_MM)

    def _shown(self, mm: float) -> str:
        if self.rotary:
            return f"{_fmt(mm)}°"
        return f"{_fmt(round(mm / MM_PER_IN, 6))} in" if self.inches else f"{_fmt(mm)} mm"

    def _fill(self, select_mm: float) -> None:
        self.blockSignals(True)
        self.clear()
        values = sorted(set(round(v, 6) for v in self._defaults_mm() + self.custom))
        for value in values:
            self.addItem(self._shown(value), float(value))
        self.addItem(CUSTOM, None)
        self.blockSignals(False)
        self.set_mm(select_mm)

    def set_custom(self, values: list[float]) -> None:
        current = self.mm()
        self.custom = [float(v) for v in values if float(v) > 0]
        self._fill(current)

    def set_mm(self, value: float) -> None:
        value = round(float(value), 6)
        index = self.findData(value)
        if index < 0:
            self.custom.append(value)
            self._fill(value)
            return
        self.setCurrentIndex(index)
        self._last_index = index

    def mm(self) -> float:
        data = self.itemData(self._last_index if self.currentData() is None else self.currentIndex())
        return float(data) if data is not None else 1.0

    def _activated(self, index: int) -> None:
        if self.itemData(index) is not None:
            self._last_index = index
            self.changedMm.emit(self.mm())
            return
        text, ok = QInputDialog.getText(self, f"{self.axis} increment", f"Increment ({self.unit()}), for example "
                                        + ("2.5" if self.rotary else ("0.05 or 1/8\"" if self.inches else "0.05, 2.5 or 0.1in")))
        value = None
        if ok and text.strip():
            try:
                if self.rotary or self.parse is None:
                    value = float(text) * (MM_PER_IN if (self.inches and not self.rotary) else 1.0)
                else:
                    value = float(self.parse(text))
            except (TypeError, ValueError):
                value = None
        if value is None or value <= 0:
            if ok:
                QMessageBox.warning(self, "Increment", "Type a positive number, with a unit if you like (mm, in, \").")
            self.setCurrentIndex(self._last_index)
            return
        self.set_mm(value)
        self.changedMm.emit(self.mm())


class JogPad(QWidget):
    settingsChanged = Signal()

    def __init__(self, jog=None, go_to_zero=None, jog_hold=None, jog_cancel=None, parse=None,
                 inches: bool = False, parent=None, z_home=None) -> None:
        super().__init__(parent)
        self.jog_callback = jog
        self.zero_callback = go_to_zero
        self.z_home_callback = z_home
        self.hold_callback = jog_hold
        self.cancel_callback = jog_cancel
        self.parse = parse
        self.inches = inches
        self.flip = {"X": False, "Y": False}
        self.legacy_flip: dict[str, bool] = {}
        self.feeds_saved = False  # True once a saved pad state set the feeds (defaults are not applied then)
        self.buttons: dict[str, QPushButton] = {}
        self.increments: dict[str, AxisIncrement] = {}
        self.extra_axes: list[str] = []
        self._holding: tuple[str, int] | None = None
        root = QVBoxLayout(self)
        root.setContentsMargins(4, 4, 4, 4)

        self.button_size = pad_button_size(self.fontMetrics())
        pad = QGridLayout()
        pad.setSpacing(6)
        # v4 Block 4: seen from above with Y0 at the back, Y+ moves the table toward the operator, so
        # the Y+ arrow is at the bottom. The diagonals follow (bottom right = X+ Y+).
        arrows = {  # key: (row, col, moves, text)
            "X-Y-": (0, 0, {"X": -1, "Y": -1}, "↖"), "Y-": (0, 1, {"Y": -1}, "▲\nY−"), "X+Y-": (0, 2, {"X": 1, "Y": -1}, "↗"),
            "X-": (1, 0, {"X": -1}, "◀\nX−"), "X+": (1, 2, {"X": 1}, "▶\nX+"),
            "X-Y+": (2, 0, {"X": -1, "Y": 1}, "↙"), "Y+": (2, 1, {"Y": 1}, "▼\nY+"), "X+Y+": (2, 2, {"X": 1, "Y": 1}, "↘"),
            "Z+": (0, 4, {"Z": 1}, "▲\nZ+"), "Z-": (2, 4, {"Z": -1}, "▼\nZ−"),
        }
        self.arrow_moves: dict[str, dict[str, int]] = {}
        for key, (row, col, moves, text) in arrows.items():
            button = self._square_button(text)
            button.setToolTip("Jog " + " and ".join(f"{a}{'+' if s > 0 else '−'}" for a, s in moves.items()))
            button.pressed.connect(lambda k=key: self._pressed(k))
            button.released.connect(lambda k=key: self._released(k))
            button.clicked.connect(lambda _c=False, k=key: self._clicked(k))
            pad.addWidget(button, row, col)
            self.buttons[key] = button
            self.arrow_moves[key] = moves
        self.zero_button = self._square_button("X/Y\n⌂")
        self.zero_button.setObjectName("xyHomeButton")
        self.zero_button.setToolTip("Raise Z to a safe height, then go to work X0 Y0 (asks first).")
        self.zero_button.clicked.connect(lambda: self.zero_callback() if self.zero_callback else None)
        pad.addWidget(self.zero_button, 1, 1)
        self.z_home_button = self._square_button("Z\n⌂")
        self.z_home_button.setObjectName("zHomeButton")
        self.z_home_button.setToolTip("Raise Z to the top of its travel (never down to work Z0).")
        self.z_home_button.clicked.connect(lambda: self.z_home_callback() if self.z_home_callback else None)
        pad.addWidget(self.z_home_button, 1, 4)
        pad.setColumnMinimumWidth(3, 12)  # gap between the X/Y cross and the Z column
        pad_row = QHBoxLayout()
        pad_row.addLayout(pad)
        pad_row.addStretch(1)  # the pad keeps its shape when the panel is wider
        root.addLayout(pad_row)

        self.extra_box = QGridLayout()
        self.extra_box.setSpacing(6)
        root.addLayout(self.extra_box)

        # v9 Block 4: steps and feeds in one column beside the arrows, so the pad is short and narrow
        settings = QGridLayout()
        settings.setHorizontalSpacing(4)
        settings.setVerticalSpacing(2)
        for row, axis in enumerate("XYZ"):
            combo = AxisIncrement(axis, inches=inches, parse=parse)
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(6)
            combo.setMaximumWidth(105)
            combo.setToolTip(f"{axis} step for each click")
            combo.changedMm.connect(lambda _v, a=axis: self._increment_changed(a))
            settings.addWidget(QLabel(f"{axis} step"), row, 0)
            settings.addWidget(combo, row, 1)
            self.increments[axis] = combo
        self.link_xy = QCheckBox("Link X/Y")
        self.link_xy.setChecked(True)
        self.link_xy.setToolTip("Keep the X and Y steps equal.")
        self.link_xy.toggled.connect(lambda on: self._increment_changed("X") if on else self.settingsChanged.emit())
        settings.addWidget(self.link_xy, 3, 1)
        unit = "in/min" if inches else "mm/min"
        self.feed_xy = QDoubleSpinBox()
        self.feed_z = QDoubleSpinBox()
        for spin, default, name in ((self.feed_xy, DEFAULT_FEED_XY_MM_MIN, "XY"), (self.feed_z, DEFAULT_FEED_Z_MM_MIN, "Z")):
            spin.setRange(1.0, 100000.0)
            spin.setDecimals(1 if inches else 0)
            spin.setValue(default / (MM_PER_IN if inches else 1.0))
            spin.setToolTip(f"{name} jog feed ({unit})")
            spin.setMaximumWidth(105)
            spin.valueChanged.connect(lambda *_: self.settingsChanged.emit())
        settings.addWidget(QLabel(f"XY {unit}"), 4, 0)
        settings.addWidget(self.feed_xy, 4, 1)
        settings.addWidget(QLabel(f"Z {unit}"), 5, 0)
        settings.addWidget(self.feed_z, 5, 1)
        self.hold_mode = QCheckBox("Hold to move")
        self.hold_mode.setToolTip("Hold an arrow to move, release to stop (uses the controller's jog cancel).")
        self.hold_mode.toggled.connect(lambda *_: self.settingsChanged.emit())
        settings.addWidget(self.hold_mode, 6, 0, 1, 2)
        settings.setRowStretch(7, 1)
        pad_row.insertSpacing(1, 10)
        pad_row.insertLayout(2, settings)

        bottom = QHBoxLayout()
        self.readout = QLabel("")
        self.readout.setObjectName("mutedText")
        self.readout.setWordWrap(True)
        bottom.addWidget(self.readout, 1)
        root.addLayout(bottom)  # v4 Block 3: no KILL on the pad; its window has the one KILL
        self.reason = QLabel("")
        self.reason.setObjectName("warningLabel")
        self.reason.setWordWrap(True)
        self.reason.setVisible(False)
        root.addWidget(self.reason)
        self._update_readout()

    # ------------------------------------------------------------ increments and settings
    def increment_mm(self, axis: str) -> float:
        combo = self.increments.get(axis.upper())
        return combo.mm() if combo is not None else 1.0

    def _increment_changed(self, axis: str) -> None:
        if self.link_xy.isChecked() and axis in ("X", "Y"):
            other = self.increments["Y" if axis == "X" else "X"]
            source = self.increments[axis]
            other.set_custom(source.custom)
            other.set_mm(source.mm())
        self._update_readout()
        self.settingsChanged.emit()

    def _square_button(self, text: str) -> QPushButton:
        button = QPushButton(text)
        button.setFixedSize(self.button_size, self.button_size)
        button.setAutoDefault(False)
        return button

    def set_flip(self, axis: str, on: bool) -> None:
        """Swap an axis's arrows (saved on the machine profile by the host, v4 Block 4)."""
        self.flip[axis.upper()] = bool(on)

    def feed_for(self, moves: dict[str, int]) -> float:
        scale = MM_PER_IN if self.inches else 1.0
        if any(a in ("X", "Y") for a in moves):
            return self.feed_xy.value() * scale
        return self.feed_z.value() * scale

    def set_feed_limits(self, xy_max: float | None, z_max: float | None) -> None:
        """Clamp the feeds to the machine's maximum rates (mm/min)."""
        scale = MM_PER_IN if self.inches else 1.0
        if xy_max:
            self.feed_xy.setMaximum(max(1.0, float(xy_max) / scale))
        if z_max:
            self.feed_z.setMaximum(max(1.0, float(z_max) / scale))

    def apply_default_feeds(self, xy_mm_min: float, z_mm_min: float) -> None:
        """New machine (no saved pad feeds): use the capped defaults."""
        if self.feeds_saved:
            return
        scale = MM_PER_IN if self.inches else 1.0
        self.blockSignals(True)
        try:
            self.feed_xy.setValue(xy_mm_min / scale)
            self.feed_z.setValue(z_mm_min / scale)
        finally:
            self.blockSignals(False)

    def state(self) -> dict:
        """Per-machine pad settings (saved on the machine profile)."""
        return {
            "increments": {a: c.mm() for a, c in self.increments.items()},
            "custom": sorted({round(v, 6) for c in self.increments.values() for v in c.custom}),
            "feed_xy": self.feed_xy.value() * (MM_PER_IN if self.inches else 1.0),
            "feed_z": self.feed_z.value() * (MM_PER_IN if self.inches else 1.0),
            "link_xy": self.link_xy.isChecked(),
            "hold": self.hold_mode.isChecked(),
        }

    def apply_state(self, state: dict | None) -> None:
        state = dict(state or {})
        self.blockSignals(True)
        try:
            custom = [float(v) for v in state.get("custom", []) or []]
            for axis, combo in self.increments.items():
                if combo.rotary:
                    continue
                combo.set_custom([v for v in custom])
                value = (state.get("increments") or {}).get(axis)
                if value:
                    combo.set_mm(float(value))
            scale = MM_PER_IN if self.inches else 1.0
            if state.get("feed_xy"):
                self.feed_xy.setValue(float(state["feed_xy"]) / scale)
            if state.get("feed_z"):
                self.feed_z.setValue(float(state["feed_z"]) / scale)
            self.feeds_saved = bool(state.get("feed_xy") or state.get("feed_z"))
            self.link_xy.setChecked(bool(state.get("link_xy", True)))
            self.hold_mode.setChecked(bool(state.get("hold", False)))
            # flips moved to the machine profile (v4 Block 4); an old saved pad state still carries
            # them, and the host migrates them once
            self.legacy_flip = {a: bool(v) for a, v in (state.get("flip") or {}).items()}
        finally:
            self.blockSignals(False)
        self._update_readout()

    def set_extra_axes(self, axes: str) -> None:
        """Rows of − / + for axes beyond X, Y, Z (degrees for A / B / C)."""
        axes = [a for a in str(axes or "").upper() if a not in "XYZ"]
        if axes == self.extra_axes:
            return
        while self.extra_box.count():
            item = self.extra_box.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        for key in [k for k in self.buttons if k[0] in "ABCUVW"]:
            self.buttons.pop(key)
            self.arrow_moves.pop(key, None)
        for axis in [a for a in self.increments if a not in "XYZ"]:
            self.increments.pop(axis)
        self.extra_axes = axes
        for row, axis in enumerate(axes):
            minus, plus = self._square_button(f"◀\n{axis}−"), self._square_button(f"▶\n{axis}+")
            for key, button, sign in ((f"{axis}-", minus, -1), (f"{axis}+", plus, 1)):
                button.pressed.connect(lambda k=key: self._pressed(k))
                button.released.connect(lambda k=key: self._released(k))
                button.clicked.connect(lambda _c=False, k=key: self._clicked(k))
                self.buttons[key] = button
                self.arrow_moves[key] = {axis: sign}
            combo = AxisIncrement(axis, inches=self.inches, rotary=axis in ROTARY_LETTERS, parse=self.parse)
            combo.changedMm.connect(lambda _v: self.settingsChanged.emit())
            self.increments[axis] = combo
            self.extra_box.addWidget(minus, row, 0)
            self.extra_box.addWidget(plus, row, 1)
            self.extra_box.addWidget(QLabel(f"{axis} step"), row, 2)
            self.extra_box.addWidget(combo, row, 3)

    # ------------------------------------------------------------ enabled state
    def set_enabled_state(self, allowed: bool, axes: str, reason: str = "", connected: bool = False) -> None:
        axes = str(axes or "").upper()
        for key, button in self.buttons.items():
            ok = allowed and all(a in axes for a in self.arrow_moves[key])
            gate(button, ok, reason or "This machine does not have this axis.")
        self._goto_base = {self.zero_button: bool(allowed), self.z_home_button: bool(allowed and "Z" in axes)}
        gate(self.zero_button, bool(allowed), reason)
        gate(self.z_home_button, bool(allowed and "Z" in axes), reason or "This machine does not have this axis.")
        # v9 Block 4: the last jog's refusal / note stays until the next jog (this runs on every status poll)
        text = reason if not allowed else getattr(self, "_note", "")
        self.reason.setText(text)
        self.reason.setVisible(bool(text))

    def show_refusal(self, text: str) -> None:
        """The last jog's refusal or note; it stays until the next jog."""
        self._note = text
        self.reason.setText(text)
        self.reason.setVisible(bool(text))

    def set_goto_enabled(self, allowed: bool, reason: str = "") -> None:
        """X/Y ⌂ and Z ⌂ move to absolute positions: they need a verified position (v9 Block 4)."""
        base = getattr(self, "_goto_base", {})
        for button in (self.zero_button, self.z_home_button):
            if base.get(button, True):  # otherwise set_enabled_state already said why
                gate(button, allowed, reason)

    def set_position(self, text: str) -> None:
        self._position = text
        self._update_readout()

    def _update_readout(self) -> None:
        steps = ", ".join(f"{a} {self.increments[a]._shown(self.increments[a].mm())}" for a in "XYZ" if a in self.increments)
        position = getattr(self, "_position", "")
        self.readout.setText((position + "\n" if position else "") + f"Step: {steps}")

    # ------------------------------------------------------------ jogging
    def moves_for(self, key: str) -> dict[str, float]:
        """Signed distances (mm / degrees) for one button, with flips and per-axis increments."""
        out: dict[str, float] = {}
        for axis, sign in self.arrow_moves[key].items():
            if self.flip.get(axis):
                sign = -sign
            out[axis] = sign * self.increment_mm(axis)
        return out

    def _clicked(self, key: str) -> None:
        if self.hold_mode.isChecked() and len(self.arrow_moves[key]) == 1:
            return  # handled by press / release; diagonals still step (v9 Block 4: they did nothing before)
        if self.jog_callback is None:
            return
        moves = self.moves_for(key)
        if not self.jog_callback(moves, self.feed_for(moves)):
            pass  # the host shows the reason (show_refusal)

    def _pressed(self, key: str) -> None:
        if not self.hold_mode.isChecked() or self.hold_callback is None:
            return
        moves = self.arrow_moves[key]
        if len(moves) != 1:
            return  # diagonals step only
        axis, sign = next(iter(moves.items()))
        if self.flip.get(axis):
            sign = -sign
        if self.hold_callback(axis, sign, self.feed_for(moves)):
            self._holding = (axis, sign)

    def _released(self, key: str) -> None:
        if self._holding is not None and self.cancel_callback is not None:
            self.cancel_callback()
        self._holding = None
