"""The machine control strip (v9 Block 4): one standard set of controls on every tab that moves the machine.

Every manual-control tab (Preflight, Jog, Run, Manual cut) shows the same strip beside its own controls:

A narrow column that sits beside the jog pad:

* Machine: Home, Unlock ($X), Reset (clears endstop locks; resets and unlocks an alarm), Feed hold, Resume.
* The endstop lock line: which axis directions are locked because an endstop was hit while jogging.
* Spindle: an On / Off toggle that is separate from the speed. The speed is edited on its own and
  applied with Set speed (live while the spindle runs, otherwise used at the next start).
  Laser machines show the gated test fire instead of the toggle.

The strip holds no machine logic: the main window passes the handlers and refreshes every strip from
one place, so all tabs always show the same state.
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

ACTION_TEXT = {
    "home": "Home",
    "unlock": "Unlock",
    "reset": "Reset",
    "hold": "Feed hold",
    "resume": "Resume",
}
ACTION_TIPS = {
    "home": "Run the homing cycle ($H); it proves the axes move and verifies the machine position.",
    "unlock": "Clear the controller's alarm lock ($X) without homing.",
    "reset": "Clear the endstop locks. If the controller is in alarm or moving, also soft-reset it and unlock "
             "the alarm, so the axes can be jogged off the endstop.",
    "hold": "Pause motion (feed hold, !).",
    "resume": "Resume after a feed hold (cycle start, ~).",
}


class MachineControlStrip(QWidget):
    """``handlers``: home, unlock, reset, hold, resume, spindle_toggled(strip, on), set_speed(strip),
    speed_edited(strip, rpm), laser_test(strip). ``preflight``: the Preflight tab's copy (its spindle uses
    the preflight gate)."""

    def __init__(self, handlers: dict, preflight: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.preflight = bool(preflight)
        self.setObjectName("machineControlStrip")
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(4)

        machine = QGroupBox("Machine")
        grid = QGridLayout(machine)
        grid.setContentsMargins(6, 4, 6, 4)
        grid.setSpacing(4)
        self.buttons: dict[str, QPushButton] = {}
        places = {"home": (0, 0, 1), "unlock": (0, 1, 1), "hold": (1, 0, 1), "resume": (1, 1, 1), "reset": (2, 0, 2)}
        for key in ("home", "unlock", "hold", "resume", "reset"):
            button = QPushButton(ACTION_TEXT[key])
            button.setAutoDefault(False)
            button.setToolTip(ACTION_TIPS[key])
            handler = handlers.get(key)
            if handler is not None:
                button.clicked.connect(lambda _c=False, f=handler: f())
            row, col, span = places[key]
            grid.addWidget(button, row, col, 1, span)
            self.buttons[key] = button
        self.lock_label = QLabel("")
        self.lock_label.setObjectName("warningLabel")
        self.lock_label.setWordWrap(True)
        self.lock_label.setVisible(False)
        grid.addWidget(self.lock_label, 3, 0, 1, 2)
        root.addWidget(machine)

        self.spindle_group = QGroupBox("Spindle")
        spindle = QGridLayout(self.spindle_group)
        spindle.setContentsMargins(6, 4, 6, 4)
        spindle.setSpacing(4)
        self.spindle_toggle = QPushButton("Spindle OFF")
        self.spindle_toggle.setMinimumWidth(80)
        self.spindle_toggle.setCheckable(True)
        self.spindle_toggle.setAutoDefault(False)
        self.spindle_toggle.setObjectName("spindleToggle")
        toggled = handlers.get("spindle_toggled")
        if toggled is not None:
            self.spindle_toggle.toggled.connect(lambda on: toggled(self, on))
        spindle.addWidget(self.spindle_toggle, 0, 0, 1, 2)
        self.rpm = QSpinBox()
        self.rpm.setRange(1, 60000)
        self.rpm.setValue(5000)
        self.rpm.setSingleStep(100)
        self.rpm.setSuffix(" rpm")
        self.rpm.setToolTip("Spindle speed. Editing it does not start or stop the spindle; Set speed applies it.")
        edited = handlers.get("speed_edited")
        if edited is not None:
            self.rpm.valueChanged.connect(lambda value: edited(self, value))
        spindle.addWidget(self.rpm, 1, 0)
        self.set_speed_button = QPushButton("Set speed")
        self.set_speed_button.setAutoDefault(False)
        self.set_speed_button.setToolTip("Apply the speed now while the spindle runs (otherwise it is used at the next start).")
        set_speed = handlers.get("set_speed")
        if set_speed is not None:
            self.set_speed_button.clicked.connect(lambda *_: set_speed(self))
        spindle.addWidget(self.set_speed_button, 1, 1)
        self.direction = QComboBox()
        self.direction.addItems(["CW (M3)", "CCW (M4)"])
        self.direction.setToolTip("Reverse (M4) only on machines whose spindle may run backwards (machine settings).")
        spindle.addWidget(self.direction, 2, 0)
        self.state_label = QLabel("Spindle off")
        self.state_label.setObjectName("mutedText")
        self.state_label.setMinimumWidth(40)
        spindle.addWidget(self.state_label, 2, 1)
        self.laser_button = QPushButton("Laser test fire")
        self.laser_button.setAutoDefault(False)
        self.laser_button.setToolTip("1 % power for 0.1 s; needs Options > Safety: Allow laser Test fire.")
        laser = handlers.get("laser_test")
        if laser is not None:
            self.laser_button.clicked.connect(lambda *_: laser(self))
        spindle.addWidget(self.laser_button, 3, 0, 1, 2)
        root.addWidget(self.spindle_group)
        root.addStretch(1)

    def set_locks(self, text: str) -> None:
        self.lock_label.setText(text)
        self.lock_label.setVisible(bool(text))

    def set_laser(self, laser: bool) -> None:
        """Lasers: the test fire replaces the spindle toggle and speed (KILL stops the beam)."""
        self.spindle_group.setTitle("Laser" if laser else "Spindle")
        for widget in (self.spindle_toggle, self.rpm, self.set_speed_button, self.direction):
            widget.setVisible(not laser)
        self.laser_button.setVisible(laser)


class ColumnFlow(QWidget):
    """A tab page made of columns that sit side by side when the dock is wide and wrap into rows when it
    is narrow (the machine dock is a tall column on the right in Machine mode, a wide strip at the bottom
    otherwise), so a tab fits its dock without scrolling either way."""

    def __init__(self, columns: list[QWidget], stretch: tuple[int, ...] = (), parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.columns = columns
        self.stretch = stretch
        self.spacing = 8
        self._rows: list[list[int]] | None = None
        self.outer = QVBoxLayout(self)
        self.outer.setContentsMargins(4, 4, 4, 4)
        self.outer.setSpacing(self.spacing)
        for column in columns:
            column.setParent(self)
        self._arrange(self._pack(10_000))

    def _pack(self, width: int) -> list[list[int]]:
        """Greedy: as many columns per row as fit, in order."""
        rows: list[list[int]] = [[]]
        used = 0
        for index, column in enumerate(self.columns):
            need = column.minimumSizeHint().width()
            if rows[-1] and used + self.spacing + need > width:
                rows.append([])
                used = 0
            used += (self.spacing if rows[-1] else 0) + need
            rows[-1].append(index)
        return rows

    def _arrange(self, rows: list[list[int]]) -> None:
        if rows == self._rows:
            return
        self._rows = rows
        while self.outer.count():
            item = self.outer.takeAt(0)
            layout = item.layout()
            if layout is not None:
                while layout.count():
                    layout.takeAt(0)
                layout.deleteLater()
        for row in rows:
            line = QHBoxLayout()
            line.setSpacing(self.spacing)
            for index in row:
                factor = self.stretch[index] if index < len(self.stretch) else 0
                line.addWidget(self.columns[index], factor)
            self.outer.addLayout(line)
        self.outer.addStretch(1)

    def arrangement(self) -> list[list[int]]:
        return [list(row) for row in (self._rows or [])]

    def minimumSizeHint(self):
        from PySide6.QtCore import QSize

        widest = max((c.minimumSizeHint().width() for c in self.columns), default=0)
        return QSize(widest + 8, super().minimumSizeHint().height())

    def resizeEvent(self, event) -> None:
        self._arrange(self._pack(max(1, event.size().width() - 8)))
        super().resizeEvent(event)


def column(*items, stretch_last: bool = True) -> QWidget:
    """Widgets and layouts stacked into one column widget."""
    widget = QWidget()
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(4)
    for item in items:
        if isinstance(item, QWidget):
            layout.addWidget(item)
        else:
            layout.addLayout(item)
    if stretch_last:
        layout.addStretch(1)
    return widget


def side_by_side(*columns, stretch: tuple[int, ...] = ()) -> QWidget:
    """A tab page laid out in columns that wrap when the dock is narrow (see ColumnFlow)."""
    widgets = [c if isinstance(c, QWidget) else column(c, stretch_last=False) for c in columns]
    return ColumnFlow(widgets, stretch)
