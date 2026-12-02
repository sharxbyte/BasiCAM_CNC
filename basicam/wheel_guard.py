"""No value changes by mouse wheel in the machine controls (v6 Block 1).

The machine panel scrolls; hovering a spin box, combo box or slider while scrolling used to change its
value (a feed, a step, an RPM). Inside any widget marked with :func:`mark_no_wheel_edits`, a wheel event
over such a field scrolls the surrounding page instead, unless the field was clicked and selected first
(it then has focus and is highlighted yellow by the style sheet).
"""
from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt
from PySide6.QtWidgets import QAbstractScrollArea, QAbstractSpinBox, QApplication, QComboBox, QSlider, QWidget

PROPERTY = "noWheelEdits"
GUARDED = (QAbstractSpinBox, QComboBox, QSlider)


def mark_no_wheel_edits(widget: QWidget) -> None:
    """Fields inside ``widget`` (and its children, including later ones) ignore the wheel."""
    widget.setProperty(PROPERTY, True)
    install()


def _guarded_area(widget: QWidget) -> bool:
    current = widget
    while current is not None:
        if current.property(PROPERTY):
            return True
        current = current.parentWidget()
    return False


class WheelGuard(QObject):
    def eventFilter(self, watched, event) -> bool:  # noqa: N802 (Qt API)
        if event.type() != QEvent.Type.Wheel or not isinstance(watched, GUARDED):
            return False
        if not _guarded_area(watched):
            return False
        if watched.hasFocus():
            return False  # clicked / selected first (highlighted yellow): the wheel may change it
        area = watched.parentWidget()
        while area is not None and not isinstance(area, QAbstractScrollArea):
            area = area.parentWidget()
        if area is not None:
            bar = area.verticalScrollBar()
            if bar is not None and bar.isVisible():
                QCoreApplication.sendEvent(bar, event)
        return True  # the field never sees the wheel


_GUARD: WheelGuard | None = None


def install() -> None:
    """One application-wide filter (idempotent)."""
    global _GUARD
    app = QApplication.instance()
    if app is None or _GUARD is not None:
        return
    _GUARD = WheelGuard(app)
    app.installEventFilter(_GUARD)


def field_focus_policy(root: QWidget) -> None:
    """Fields take focus by click or Tab only, never by the wheel."""
    for widget in root.findChildren(QWidget):
        if isinstance(widget, GUARDED):
            widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
