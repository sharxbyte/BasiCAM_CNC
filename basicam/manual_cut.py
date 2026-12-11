"""Manual cut tab (v4 Block 9).

A simple cut from the machine screen: pick the tool and material, get the feed and speed (each with
an Override box), type how far to move in X, Y and Z from the current position, and run it as one
simultaneous linear move. Every edit is checked live by the motion guard: a field whose move would
cross a hard limit or enter a keep-out zone (or a fixture, or stock beyond the cutting length) turns
red with the reason, and Run move stays disabled. Nothing here can override hard limits or keep-outs.

The value logic is in plain functions so it can be tested without Qt.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from basicam.ui_tips import gate


AXES = "XYZ"


@dataclass(frozen=True)
class CutValues:
    feed_mm_min: float
    plunge_mm_min: float
    rpm: int
    depth_mm: float


def scaled_feed(feed: float, plunge: float, move: tuple[float, float, float]) -> float:
    """One linear move moves every axis together. When Z goes down, the feed is lowered so Z's share
    of the speed is never above the plunge feed: F = min(feed, plunge * |d| / |dz|)."""
    length = math.sqrt(sum(v * v for v in move))
    dz = move[2]
    if dz < 0 and length > 0:
        return max(1.0, min(float(feed), float(plunge) * length / abs(dz)))
    return max(1.0, float(feed))


def move_line(move: tuple[float, float, float], feed: float) -> str:
    """One G91 G1 line with every moving axis, so they move simultaneously."""
    words = " ".join(f"{axis}{value:.3f}" for axis, value in zip(AXES, move) if abs(value) > 1e-9)
    return f"G91 G1 {words} F{feed:.1f}"


def cut_lines(move: tuple[float, float, float], values: CutValues, spindle_line: str = "",
              spinup_s: float = 0.0) -> list[str]:
    """The lines for a manual cut: spindle on (when the controller switches it) and its spin-up
    dwell, then the move, then back to absolute mode."""
    lines: list[str] = []
    if spindle_line:
        lines.append(spindle_line)
        if spinup_s > 0:
            lines.append(f"G4 P{spinup_s:.1f}")
    lines.append(move_line(move, scaled_feed(values.feed_mm_min, values.plunge_mm_min, move)))
    lines.append("G90")
    return lines


def relative_position(machine_pos, zero) -> tuple[float, float, float]:
    return tuple(float(machine_pos[i]) - float(zero[i]) for i in range(3))


def move_to(machine_pos, target) -> tuple[float, float, float]:
    return tuple(float(target[i]) - float(machine_pos[i]) for i in range(3))


class ManualCutTab(QWidget):
    """Callbacks:

    - ``tools() -> list`` of tool definitions; ``current_tool() -> str`` (name to preselect)
    - ``materials() -> list[str]``; ``current_material() -> str``
    - ``recommend(tool, material) -> CutValues``
    - ``position() -> (work xyz, machine xyz) | None``
    - ``check(move, tool) -> list[(axis or None, reason)]`` (the motion guard; empty when allowed)
    - ``run(move, values, tool) -> bool`` (readiness gate, spindle, confirmation, send)
    """

    changed = Signal()

    def __init__(self, tools: Callable, current_tool: Callable, materials: Callable, current_material: Callable,
                 recommend: Callable, position: Callable, check: Callable, run: Callable, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("manualCutTab")
        self._tools, self._current_tool = tools, current_tool
        self._materials, self._current_material = materials, current_material
        self._recommend, self._position, self._check, self._run = recommend, position, check, run
        self.relative_zero: tuple[float, float, float] | None = None
        self._red = "#d63333"
        # v9 Block 4: two columns (tool and feeds | move and position) so the tab fits the dock unscrolled
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        root = QVBoxLayout()
        right = QVBoxLayout()
        outer.addLayout(root, 1)
        outer.addLayout(right, 1)

        setup = QGroupBox("Tool and material")
        form = QFormLayout(setup)
        self.tool_combo = QComboBox()
        self.material_combo = QComboBox()
        for combo in (self.tool_combo, self.material_combo):  # long names elide instead of widening the tab
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(10)
        form.addRow("Tool", self.tool_combo)
        form.addRow("Material", self.material_combo)
        root.addWidget(setup)

        values_box = QGroupBox("Feed and speed")
        grid = QGridLayout(values_box)
        self.value_spins: dict[str, QDoubleSpinBox | QSpinBox] = {}
        self.override_boxes: dict[str, QCheckBox] = {}
        SHORT = {"feed": "feed", "plunge": "plunge", "rpm": "rpm", "depth": "depth"}
        rows = (("feed", "Feed", " mm/min", 1.0, 20000.0), ("plunge", "Plunge feed", " mm/min", 1.0, 20000.0),
                ("rpm", "Spindle", " rpm", 0, 60000), ("depth", "Depth per pass", " mm", 0.01, 100.0))
        for row, (key, label, suffix, low, high) in enumerate(rows):
            spin = QSpinBox() if key == "rpm" else QDoubleSpinBox()
            spin.setRange(low, high)
            if isinstance(spin, QDoubleSpinBox):
                spin.setDecimals(2 if key == "depth" else 1)
            spin.setSuffix(suffix)
            spin.setMaximumWidth(120)
            gate(spin, False, "Calculated from the tool and material. Tick Override to type your own.")
            spin.valueChanged.connect(lambda *_: self.changed.emit())
            override = QCheckBox(f"Override {SHORT[key]}")
            override.setToolTip(f"Type your own {label.lower()} instead of the one calculated from the tool and material.")
            override.toggled.connect(lambda on, k=key: self._override_toggled(k, on))
            grid.addWidget(QLabel(label), row, 0)
            grid.addWidget(spin, row, 1)
            grid.addWidget(override, row, 2)
            self.value_spins[key] = spin
            self.override_boxes[key] = override
        root.addWidget(values_box)
        root.addStretch(1)
        root = right

        move_box = QGroupBox("Move from the current position")
        move_grid = QGridLayout(move_box)
        self.move_spins: dict[str, QDoubleSpinBox] = {}
        self.reason_labels: dict[str, QLabel] = {}
        for row, axis in enumerate(AXES):
            spin = QDoubleSpinBox()
            spin.setRange(-10000.0, 10000.0)
            spin.setDecimals(3)
            spin.setSuffix(" mm")
            spin.valueChanged.connect(lambda *_: self.refresh_check())
            reason = QLabel("")
            reason.setWordWrap(True)
            move_grid.addWidget(QLabel(axis), row, 0)
            move_grid.addWidget(spin, row, 1)
            move_grid.addWidget(reason, row, 2)
            self.move_spins[axis] = spin
            self.reason_labels[axis] = reason
        self.general_reason = QLabel("")
        self.general_reason.setWordWrap(True)
        move_grid.addWidget(self.general_reason, 3, 0, 1, 3)
        root.addWidget(move_box)

        dro_box = QGroupBox("Position")
        dro = QGridLayout(dro_box)
        self.now_label = QLabel("Now: -")
        self.target_label = QLabel("Target: -")
        dro.addWidget(self.now_label, 0, 0, 1, 3)
        dro.addWidget(self.target_label, 1, 0, 1, 3)
        self.relative_toggle = QCheckBox("Relative DRO")
        self.relative_toggle.setToolTip("Show how far each axis has moved from a zero you set here.")
        self.relative_toggle.toggled.connect(lambda *_: self.refresh_position())
        self.relative_label = QLabel("")
        self.zero_relative_button = QPushButton("Zero relative")
        self.zero_relative_button.clicked.connect(self.zero_relative)
        self.relative_home_button = QPushButton("Relative home")
        self.relative_home_button.setToolTip("Move back to the relative zero in one simultaneous move.")
        self.relative_home_button.clicked.connect(self.relative_home)
        dro.addWidget(self.relative_toggle, 2, 0, 1, 3)
        dro.addWidget(self.zero_relative_button, 3, 0)
        dro.addWidget(self.relative_home_button, 3, 1)
        dro.addWidget(self.relative_label, 4, 0, 1, 3)
        root.addWidget(dro_box)

        self.run_button = QPushButton("Run move")  # under the move it runs (v9 Block 4: one row less)
        self.run_button.setObjectName("primaryButton")
        self.run_button.clicked.connect(self.run_move)
        move_grid.addWidget(self.run_button, 4, 1)
        root.addStretch(1)

        self.tool_combo.currentIndexChanged.connect(lambda *_: self.recalculate())
        self.material_combo.currentIndexChanged.connect(lambda *_: self.recalculate())
        self.reload()

    # ------------------------------------------------------------ data
    def set_error_color(self, color: str) -> None:
        self._red = color
        self.refresh_check()

    def reload(self) -> None:
        """Refill the tool and material lists (tool inventory, material library)."""
        self.tool_combo.blockSignals(True)
        self.material_combo.blockSignals(True)
        try:
            self.tool_combo.clear()
            for tool in self._tools() or []:
                self.tool_combo.addItem(str(getattr(tool, "name", tool)), tool)
            index = self.tool_combo.findText(str(self._current_tool() or ""))
            self.tool_combo.setCurrentIndex(max(index, 0))
            self.material_combo.clear()
            self.material_combo.addItems([str(m) for m in self._materials() or []])
            index = self.material_combo.findText(str(self._current_material() or ""))
            self.material_combo.setCurrentIndex(max(index, 0))
        finally:
            self.tool_combo.blockSignals(False)
            self.material_combo.blockSignals(False)
        self.recalculate()

    def tool(self):
        return self.tool_combo.currentData()

    def calculated(self) -> CutValues | None:
        tool = self.tool()
        if tool is None:
            return None
        return self._recommend(tool, self.material_combo.currentText())

    def recalculate(self) -> None:
        """Values without Override follow the tool and material."""
        values = self.calculated()
        if values is not None:
            for key, value in (("feed", values.feed_mm_min), ("plunge", values.plunge_mm_min),
                               ("rpm", values.rpm), ("depth", values.depth_mm)):
                if not self.override_boxes[key].isChecked():
                    self.value_spins[key].setValue(value)
        self.refresh_check()

    def _override_toggled(self, key: str, on: bool) -> None:
        gate(self.value_spins[key], on, "Calculated from the tool and material. Tick Override to type your own.")
        if not on:
            self.recalculate()

    def values(self) -> CutValues:
        return CutValues(float(self.value_spins["feed"].value()), float(self.value_spins["plunge"].value()),
                         int(self.value_spins["rpm"].value()), float(self.value_spins["depth"].value()))

    def move(self) -> tuple[float, float, float]:
        return tuple(float(self.move_spins[a].value()) for a in AXES)

    # ------------------------------------------------------------ live check and position
    def refresh_check(self) -> bool:
        """Check the typed move with the motion guard; mark refused fields red. Returns True when allowed."""
        move = self.move()
        problems = self._check(move, self.tool()) if any(abs(v) > 1e-9 for v in move) else []
        by_axis: dict[str, list[str]] = {a: [] for a in AXES}
        general: list[str] = []
        for axis, reason in problems or []:
            if axis in by_axis:
                by_axis[axis].append(reason)
            else:
                general.append(reason)
        for axis in AXES:
            red = bool(by_axis[axis]) or (bool(general) and abs(move[AXES.index(axis)]) > 1e-9)
            self.move_spins[axis].setStyleSheet(f"border: 2px solid {self._red}; color: {self._red};" if red else "")
            self.reason_labels[axis].setText("; ".join(by_axis[axis]))
            self.reason_labels[axis].setStyleSheet(f"color: {self._red};" if by_axis[axis] else "")
        self.general_reason.setText("; ".join(general))
        self.general_reason.setStyleSheet(f"color: {self._red};" if general else "")
        allowed = not problems
        gate(self.run_button, allowed and any(abs(v) > 1e-9 for v in move),
             "The move is refused; see the red fields." if not allowed else "Type a distance first.")
        self.refresh_position()
        return allowed

    def refresh_position(self) -> None:
        pos = self._position()
        if pos is None:
            self.now_label.setText("Now: position unknown")
            self.target_label.setText("Target: -")
            self.relative_label.setText("")
            gate(self.relative_home_button, False, "The machine position is unknown.")
            return
        work, machine = pos
        move = self.move()
        fmt = lambda p: "  ".join(f"{a} {v:.3f}" for a, v in zip(AXES, p))  # noqa: E731
        self.now_label.setText(f"Now: work {fmt(work)}   |   machine {fmt(machine)}")
        target_work = tuple(work[i] + move[i] for i in range(3))
        target_machine = tuple(machine[i] + move[i] for i in range(3))
        self.target_label.setText(f"Target: work {fmt(target_work)}   |   machine {fmt(target_machine)}")
        if self.relative_toggle.isChecked() and self.relative_zero is not None:
            self.relative_label.setText("Relative: " + fmt(relative_position(machine, self.relative_zero)))
        else:
            self.relative_label.setText("")
        gate(self.relative_home_button, self.relative_zero is not None, "Use Zero relative first.")

    # ------------------------------------------------------------ actions
    def zero_relative(self) -> None:
        pos = self._position()
        if pos is not None:
            self.relative_zero = tuple(float(v) for v in pos[1])
            self.relative_toggle.setChecked(True)
            self.refresh_position()

    def relative_home(self) -> bool:
        pos = self._position()
        if pos is None or self.relative_zero is None:
            return False
        move = move_to(pos[1], self.relative_zero)
        if not any(abs(v) > 1e-9 for v in move):
            return True
        if self._check(move, self.tool()):
            self.general_reason.setText("Relative home is refused: " + "; ".join(r for _a, r in self._check(move, self.tool())))
            self.general_reason.setStyleSheet(f"color: {self._red};")
            return False
        return bool(self._run(move, self.values(), self.tool()))

    def run_move(self) -> bool:
        if not self.refresh_check():
            return False
        return bool(self._run(self.move(), self.values(), self.tool()))
