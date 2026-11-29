"""A two-position slide switch with a label on each side ("Setup ◯ Machine").

Unchecked = left label, checked = right label. The knob slides to the active side and the active label
is drawn in the accent colour; both states have the same size and font, only the colours change.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QSizePolicy

from basicam.theme import color

TRACK_W, TRACK_H, GAP, PAD = 40, 20, 8, 4


class ToggleSwitch(QAbstractButton):
    def __init__(self, left: str, right: str, parent=None) -> None:
        super().__init__(parent)
        self.left_text = left
        self.right_text = right
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(f"{left} / {right}")

    def _font(self) -> QFont:
        font = QFont(self.font())
        font.setBold(True)
        return font

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt API)
        metrics = QFontMetrics(self._font())
        width = metrics.horizontalAdvance(self.left_text) + metrics.horizontalAdvance(self.right_text)
        return QSize(width + TRACK_W + 2 * GAP + 2 * PAD, max(TRACK_H, metrics.height()) + 2 * PAD)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt API)
        return self.sizeHint()

    def current_text(self) -> str:
        return self.right_text if self.isChecked() else self.left_text

    def paintEvent(self, _event) -> None:  # noqa: N802 (Qt API)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = self._font()
        painter.setFont(font)
        metrics = QFontMetrics(font)
        h = self.height()
        left_w = metrics.horizontalAdvance(self.left_text)
        right_w = metrics.horizontalAdvance(self.right_text)
        on = self.isChecked()
        active, idle = QColor(color("text")), QColor(color("muted"))
        if not self.isEnabled():
            active = idle = QColor(color("disabled_text"))
        x = PAD
        painter.setPen(idle if on else active)
        painter.drawText(QRectF(x, 0, left_w, h), Qt.AlignmentFlag.AlignVCenter, self.left_text)
        track = QRectF(x + left_w + GAP, (h - TRACK_H) / 2, TRACK_W, TRACK_H)
        painter.setPen(QPen(QColor(color("line")), 1))
        painter.setBrush(QColor(color("accent")))
        painter.drawRoundedRect(track, TRACK_H / 2, TRACK_H / 2)
        knob = TRACK_H - 6
        knob_x = track.right() - knob - 3 if on else track.left() + 3
        painter.setPen(QPen(QColor(color("line")), 1))
        painter.setBrush(QColor(color("panel")))
        painter.drawEllipse(QRectF(knob_x, track.top() + 3, knob, knob))
        if self.hasFocus():
            painter.setPen(QPen(QColor(color("highlight")), 1, Qt.PenStyle.DotLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(track.adjusted(-2, -2, 2, 2), TRACK_H / 2 + 2, TRACK_H / 2 + 2)
        painter.setPen(active if on else idle)
        painter.drawText(QRectF(track.right() + GAP, 0, right_w, h), Qt.AlignmentFlag.AlignVCenter, self.right_text)
        painter.end()
