"""A tab bar that can highlight tabs in a colour (v6 Block 2: the Preflight tab is green until done).

Style sheets colour every tab alike, so the highlight is painted over the normal tab: a translucent fill
and a solid outline in the ``preflight`` theme colour, readable in both themes.
"""
from __future__ import annotations

from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QTabBar, QTabWidget

from basicam.theme import color


class HighlightTabBar(QTabBar):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.highlighted: set[int] = set()

    def set_highlighted(self, index: int, on: bool) -> None:
        changed = (index in self.highlighted) != bool(on)
        if on:
            self.highlighted.add(index)
        else:
            self.highlighted.discard(index)
        if changed:
            self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt API)
        super().paintEvent(event)
        if not self.highlighted:
            return
        painter = QPainter(self)
        green = QColor(color("preflight"))
        fill = QColor(green)
        fill.setAlpha(70)
        for index in self.highlighted:
            if 0 <= index < self.count() and self.isTabVisible(index):
                rect = self.tabRect(index).adjusted(1, 1, -1, -1)
                painter.fillRect(rect, fill)
                painter.setPen(QPen(green, 2))
                painter.drawRect(rect)
        painter.end()


class HighlightTabWidget(QTabWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.highlight_bar = HighlightTabBar(self)
        self.setTabBar(self.highlight_bar)
