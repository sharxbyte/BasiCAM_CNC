"""The Modify box of Smart Dimension (v8 Block 2), as SOLIDWORKS shows it at the placement point.

A value field that takes units and expressions, with arrows and the mouse wheel stepping the value while
it has focus, and four buttons: OK (Enter), Cancel (Esc), Rebuild (apply and keep editing) and Reverse
direction (flip which side moves). Every edit is reported live so the geometry follows the value.
"""
from __future__ import annotations

import re

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLineEdit, QToolButton

_LEADING_NUMBER = re.compile(r"^\s*=?\s*([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)(.*)$")


def step_text(text: str, step: float, minimum: float | None = None) -> str | None:
    """``text`` with its leading number moved by ``step`` (the unit after it is kept); None if it has none
    or is an expression."""
    match = _LEADING_NUMBER.match(text or "")
    if match is None:
        return None
    rest = match.group(2)
    if any(op in rest for op in "+*/()") or (rest.strip().startswith("-")):
        return None  # an expression: stepping it would change its meaning
    value = float(match.group(1)) + float(step)
    if minimum is not None:
        value = max(value, float(minimum))
    decimals = max(len(match.group(1).split(".")[1]) if "." in match.group(1) else 0, _decimals(step))
    number = f"{value:.{decimals}f}"
    return number + rest


def _decimals(step: float) -> int:
    text = f"{abs(float(step)):.6f}".rstrip("0")
    return len(text.split(".")[1]) if "." in text else 0


class DimensionModifyBox(QFrame):
    """Value field plus OK / Cancel / Rebuild / Reverse direction; signals carry the field text."""

    accepted = Signal(str)
    rejected = Signal()
    rebuild = Signal(str)
    reverse = Signal()
    edited = Signal(str)  # live: every change of the value

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("dimensionModifyBox")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setAutoFillBackground(True)
        self.step = 1.0
        self.minimum: float | None = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 3, 4, 3)
        layout.setSpacing(3)
        self.line = QLineEdit(self)
        self.line.setObjectName("dimensionValueBox")
        self.line.setPlaceholderText("value, e.g. 25, 1/2in*2")
        self.line.setFixedWidth(150)
        self.line.installEventFilter(self)
        self.line.textEdited.connect(self.edited.emit)
        self.line.returnPressed.connect(lambda: self.accepted.emit(self.line.text()))
        layout.addWidget(self.line)
        self.buttons = {}
        for key, text, tip, slot in (
            ("ok", "✓", "Apply and close (Enter)", lambda: self.accepted.emit(self.line.text())),
            ("cancel", "✗", "Cancel and restore the geometry (Esc)", self.rejected.emit),
            ("rebuild", "⟳", "Rebuild: apply this value and keep editing", lambda: self.rebuild.emit(self.line.text())),
            ("reverse", "⇄", "Reverse direction: the other side moves", self.reverse.emit),
        ):
            button = QToolButton(self)
            button.setText(text)
            button.setToolTip(tip)
            button.setObjectName(f"dimensionModify_{key}")
            button.setAutoRaise(True)
            button.clicked.connect(slot)
            layout.addWidget(button)
            self.buttons[key] = button
        self.adjustSize()

    # --- QLineEdit-like surface (older callers use the box as the value field) ---
    def text(self) -> str:
        return self.line.text()

    def setText(self, text: str) -> None:
        self.line.setText(text)

    def selectAll(self) -> None:
        self.line.selectAll()

    def setFocus(self, *args) -> None:  # noqa: N802 - Qt naming
        self.line.setFocus(*args)

    def step_by(self, steps: float) -> bool:
        """Arrows / wheel: move the value by ``steps`` x the step; True when the value changed."""
        new = step_text(self.line.text(), steps * self.step, self.minimum)
        if new is None:
            return False
        self.line.setText(new)
        self.edited.emit(new)
        return True

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 - Qt naming
        if watched is self.line:
            if event.type() == QEvent.Type.KeyPress:
                key = event.key()
                if key == Qt.Key.Key_Escape:
                    self.rejected.emit()
                    return True
                if key in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                    fine = 0.1 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1.0
                    self.step_by((1.0 if key == Qt.Key.Key_Up else -1.0) * fine)
                    return True
            if event.type() == QEvent.Type.Wheel and self.line.hasFocus():
                delta = event.angleDelta().y()
                if delta:
                    self.step_by(1.0 if delta > 0 else -1.0)
                return True
        return super().eventFilter(watched, event)
