"""The KILL button (v4 Block 3).

Every screen with machine control has exactly one KILL: at the window's bottom right, red, and one
tenth of the window's width by one tenth of its height, following every resize. It runs the host's
kill sequence (feed hold, soft reset, spindle and beam off).
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QBoxLayout, QHBoxLayout, QPushButton, QWidget

from basicam.theme import color

FRACTION = 0.1  # of the window's width and of its height
MIN_SIZE = (120, 48)


class KillButton(QPushButton):
    """KILL sized from ``host`` (the window it sits in). Place it at the host's bottom right."""

    MARGIN = 6

    def __init__(self, on_kill, host: QWidget, parent: QWidget | None = None, overlay: bool = False,
                 reserve=None) -> None:
        """``overlay``: the button is a child of ``host`` placed at its bottom-right corner itself
        (layouts such as a status bar cannot squeeze it); ``reserve(height, width)`` is called on every fit so
        the host can keep that much room free at the bottom right (the main window's status bar)."""
        super().__init__("KILL", host if overlay else parent)
        self.overlay = overlay
        self.reserve = reserve
        self.setObjectName("killButton")
        self.setAutoDefault(False)
        self.setDefault(False)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # Enter / Space in a form never fires it by accident
        self.setToolTip("Feed hold, soft reset, spindle and beam off. Software stop: use the physical E-stop in an emergency.")
        self.host = host
        self._on_kill = on_kill
        self.clicked.connect(lambda *_: self._on_kill() if self._on_kill else None)
        host.installEventFilter(self)
        self.fit_to_host()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt API)
        if watched is self.host and event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self.fit_to_host()
        return False

    def target_size(self) -> tuple[int, int]:
        width = max(MIN_SIZE[0], int(round(self.host.width() * FRACTION)))
        height = max(MIN_SIZE[1], int(round(self.host.height() * FRACTION)))
        return width, height

    def fit_to_host(self) -> None:
        width, height = self.target_size()
        self.setFixedSize(width, height)
        if self.reserve is not None:
            self.reserve(height + 2 * self.MARGIN, width + 2 * self.MARGIN)
        if self.overlay:
            self.move(self.host.width() - width - self.MARGIN, self.host.height() - height - self.MARGIN)
            self.raise_()
        font_px = max(14, min(int(height * 0.4), int(width * 0.22)))
        red = color("kill")
        self.setStyleSheet(
            f"QPushButton#killButton {{ background-color: {red}; color: #ffffff; border: 2px solid #ffffff;"
            f" border-radius: 6px; font-weight: 900; font-size: {font_px}px; letter-spacing: 2px; }}"
            f"QPushButton#killButton:hover {{ border: 3px solid #ffffff; }}"
            f"QPushButton#killButton:pressed {{ background-color: #a11d1d; }}"
            "QPushButton#killButton:disabled { background-color: rgba(214, 40, 40, 0.45);"
            " color: rgba(255, 255, 255, 0.7); border: 2px solid rgba(255, 255, 255, 0.4); }"
        )


def add_bottom_right(layout: QBoxLayout, kill: KillButton, *before: QWidget) -> QHBoxLayout:
    """A dialog's last row: ``before`` widgets (for example its button box) on the left, KILL alone
    at the bottom right."""
    row = QHBoxLayout()
    for widget in before:
        row.addWidget(widget, 0, Qt.AlignmentFlag.AlignBottom)
    row.addStretch(1)
    row.addWidget(kill, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)
    layout.addLayout(row)
    return row
