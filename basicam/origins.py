"""Machine zero and part zero (v11 Block 2).

The 3D view is drawn in part-zero coordinates (the same numbers the G-code uses). The grid, its axes and
its numbers belong to the machine: their 0,0,0 is machine zero, which sits at minus the work offset. While
no machine reports a work offset, the offset planned at import (``MachiningSetup.part_zero_mpos``) is used.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import QButtonGroup, QDialog, QDialogButtonBox, QLabel, QRadioButton, QVBoxLayout, QWidget

from basicam.theme import color as theme_color

# key -> (label, fraction along X, fraction along Y); front is Y-, back is Y+
PART_ZERO_CHOICES = {
    "center": ("Center", 0.5, 0.5),
    "front_left": ("Front-left", 0.0, 0.0),
    "front_right": ("Front-right", 1.0, 0.0),
    "back_left": ("Back-left", 0.0, 1.0),
    "back_right": ("Back-right", 1.0, 1.0),
}
DEFAULT_PART_ZERO = "front_left"


def part_zero_point(bounds, choice: str, top: bool = False) -> tuple[float, float, float]:
    """The chosen point of a bounding box (xmin, xmax, ymin, ymax, zmin, zmax)."""
    _label, fx, fy = PART_ZERO_CHOICES.get(choice, PART_ZERO_CHOICES[DEFAULT_PART_ZERO])
    x0, x1, y0, y1, z0, z1 = (float(v) for v in bounds)
    return (x0 + (x1 - x0) * fx, y0 + (y1 - y0) * fy, z1 if top else z0)


def planned_corner(size, machine, table=None) -> tuple[float, float, float]:
    """Machine coordinates of the part's low corner until the work offset is measured: resting on the middle
    of the table, else in the middle of the work envelope, else at machine zero."""
    if machine is None or str(getattr(machine, "layout", "")).startswith("lathe"):
        return (0.0, 0.0, 0.0)
    if table is not None:
        (x0, y0, _), (x1, y1, z) = table.bounds()
    else:
        (x0, x1), (y0, y1), (z, _top) = (machine.hard_bounds(a) for a in "XYZ")
    return ((x0 + x1 - float(size[0])) / 2.0, (y0 + y1 - float(size[1])) / 2.0, float(z))


class _PartZeroDiagram(QWidget):
    """The part's bounding box from above, with a radio button at its center and at each corner."""

    MARGIN_X, MARGIN_Y = 96, 34

    def __init__(self, size_text: tuple[str, str], parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(420, 260)
        self.size_text = size_text
        self.group = QButtonGroup(self)
        self.buttons: dict[str, QRadioButton] = {}
        for key, (label, _fx, _fy) in PART_ZERO_CHOICES.items():
            button = QRadioButton(label, self)
            if key.endswith("_left"):  # text on the outside of the rectangle
                button.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            self.group.addButton(button)
            self.buttons[key] = button

    def _box(self) -> QRectF:
        return QRectF(self.MARGIN_X, self.MARGIN_Y, max(self.width() - 2 * self.MARGIN_X, 40),
                      max(self.height() - 2 * self.MARGIN_Y, 40))

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt API)
        super().resizeEvent(event)
        box = self._box()
        for key, button in self.buttons.items():
            _label, fx, fy = PART_ZERO_CHOICES[key]
            button.adjustSize()
            x, y = box.left() + box.width() * fx, box.bottom() - box.height() * fy
            half = 9  # half the round indicator, so the dot sits on the corner itself
            left = x - button.width() + half if key.endswith("_left") else x - half
            button.move(int(left), int(y - button.height() / 2))

    def paintEvent(self, _event) -> None:  # noqa: N802 (Qt API)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = self._box()
        painter.setPen(QPen(self.palette().windowText().color(), 1.6))
        painter.drawRect(box)
        painter.setPen(QPen(theme_color("axis_x"), 2))
        painter.drawText(QRectF(box.left(), box.bottom() + 6, box.width(), 22), Qt.AlignmentFlag.AlignCenter,
                         f"X+  →   {self.size_text[0]}")
        painter.setPen(QPen(theme_color("axis_y"), 2))
        painter.save()
        painter.translate(QPointF(box.left() - 14, box.center().y()))
        painter.rotate(-90)
        painter.drawText(QRectF(-box.height() / 2, -11, box.height(), 22), Qt.AlignmentFlag.AlignCenter,
                         f"Y+  →   {self.size_text[1]}")
        painter.restore()
        painter.end()


class PartZeroDialog(QDialog):
    """After an import: where on the part is its zero (the active work offset)?"""

    def __init__(self, size_text: tuple[str, str], wcs: str = "G54", top: bool = False,
                 choice: str = DEFAULT_PART_ZERO, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Set part zero")
        self.setModal(True)
        layout = QVBoxLayout(self)
        note = QLabel(f"Part zero ({wcs}) seen from above. Z0 is the {'top' if top else 'bottom'} face of the part.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.diagram = _PartZeroDiagram(size_text, self)
        layout.addWidget(self.diagram, 1)
        self.buttons = self.diagram.buttons
        self.buttons.get(choice, self.buttons[DEFAULT_PART_ZERO]).setChecked(True)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        layout.addWidget(box)

    def choice(self) -> str:
        return next((key for key, button in self.buttons.items() if button.isChecked()), DEFAULT_PART_ZERO)


__all__ = ["DEFAULT_PART_ZERO", "PART_ZERO_CHOICES", "PartZeroDialog", "part_zero_point", "planned_corner"]
