"""v10 Block 3: edge finder / centre finding for the part zero (Jog tab > Edge finder...).

Jog to an edge, Record edge 1; jog to the opposite edge, Record edge 2: the middle becomes the part
zero on that axis. With one edge, the edge itself (one radius past the contact) becomes zero. The
dialog never moves the machine; it is not modal, so the jog pad stays usable.
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from basicam.work_zero import EdgeFinder

OUTSIDE, INSIDE = "Outside (part, boss)", "Inside (bore, slot)"


class EdgeFinderDialog(QDialog):
    """``position() -> (x, y, z) machine coordinates | None``; ``set_zero(axis, mpos, note) -> bool``."""

    def __init__(self, parent, position, set_zero) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edge finder")
        self.setModal(False)
        self._position = position
        self._set_zero = set_zero
        self.finder = EdgeFinder()
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.axis_combo = QComboBox()
        self.axis_combo.addItems(["X", "Y"])
        self.axis_combo.setToolTip("The axis to find: X edges are left / right, Y edges front / back.")
        self.axis_combo.currentTextChanged.connect(lambda *_: self.clear())
        form.addRow("Axis", self.axis_combo)
        self.feature_combo = QComboBox()
        self.feature_combo.addItems([OUTSIDE, INSIDE])
        self.feature_combo.setToolTip(
            "Outside: touch the part's two outer faces. Inside: touch the two walls of a bore or slot. "
            "Decides which side of each contact the edge is on."
        )
        self.feature_combo.currentTextChanged.connect(lambda *_: self._refresh())
        form.addRow("Feature", self.feature_combo)
        self.radius_spin = QDoubleSpinBox()
        self.radius_spin.setRange(0.0, 25.0)
        self.radius_spin.setDecimals(3)
        self.radius_spin.setSuffix(" mm")
        self.radius_spin.setToolTip(
            "Radius of the edge finder or probe tip (half its diameter); 0 = no compensation. The centre of "
            "two edges does not depend on it; a single edge and the width do."
        )
        self.radius_spin.valueChanged.connect(lambda value: self._set_radius(value))
        form.addRow("Tip radius", self.radius_spin)
        self.direction_combo = QComboBox()
        self.direction_combo.addItems(["Moving +", "Moving -"])
        self.direction_combo.setToolTip("One edge only: the direction the tip was moving when it touched.")
        form.addRow("One edge: touched", self.direction_combo)
        layout.addLayout(form)
        row = QHBoxLayout()
        self.record_button = QPushButton("Record edge 1")
        self.record_button.setToolTip("Store the current machine position as an edge contact.")
        self.record_button.clicked.connect(lambda *_: self.record())
        row.addWidget(self.record_button)
        clear = QPushButton("Clear")
        clear.setToolTip("Forget the recorded edges.")
        clear.clicked.connect(lambda *_: self.clear())
        row.addWidget(clear)
        layout.addLayout(row)
        self.result_label = QLabel("")
        self.result_label.setWordWrap(True)
        layout.addWidget(self.result_label)
        self.apply_button = QPushButton("Set as part zero")
        self.apply_button.setToolTip("Send G10 L20 for this axis in the setup's work offset; the machine does not move.")
        self.apply_button.clicked.connect(lambda *_: self.apply())
        layout.addWidget(self.apply_button)
        self._refresh()

    def _set_radius(self, value: float) -> None:
        self.finder.radius = float(value)
        self._refresh()

    def _directions(self) -> None:
        """Two edges: which side of each contact the edge is, from the feature type and the contact order."""
        if len(self.finder.edges) != 2:
            if len(self.finder.edges) == 1:
                contact, _old = self.finder.edges[0]
                self.finder.edges[0] = (contact, 1 if self.direction_combo.currentIndex() == 0 else -1)
            return
        (a, _da), (b, _db) = self.finder.edges
        low_dir = 1 if self.feature_combo.currentText() == OUTSIDE else -1
        if a <= b:
            self.finder.edges = [(a, low_dir), (b, -low_dir)]
        else:
            self.finder.edges = [(a, -low_dir), (b, low_dir)]

    def record(self) -> bool:
        pos = self._position()
        if pos is None:
            self.result_label.setText("No machine position yet: connect and wait for a status report.")
            return False
        axis = self.axis_combo.currentText()
        self.finder.axis = axis
        self.finder.record(float(pos["XYZ".index(axis)]), 1)
        self._refresh()
        return True

    def clear(self) -> None:
        self.finder.clear()
        self.finder.axis = self.axis_combo.currentText()
        self._refresh()

    def target(self) -> tuple[float | None, str]:
        """(machine coordinate that becomes zero, how) for the recorded edges."""
        self._directions()
        axis = self.finder.axis
        if len(self.finder.edges) == 2:
            centre = self.finder.centre()
            return centre, f"{axis} centre of two edges (width {self.finder.width():.3f} mm)"
        if len(self.finder.edges) == 1:
            return self.finder.single_edge(), f"{axis} edge (tip radius {self.finder.radius:.3f} mm)"
        return None, ""

    def _refresh(self) -> None:
        count = len(self.finder.edges)
        self.record_button.setText("Record edge 2" if count == 1 else "Record edge 1")
        target, how = self.target()
        if target is None:
            self.result_label.setText("Jog until the tip touches an edge, then Record edge 1.")
        else:
            self.result_label.setText(f"{how}: zero at machine {self.finder.axis} {target:+.3f}")
        self.apply_button.setEnabled(target is not None)

    def apply(self) -> bool:
        target, how = self.target()
        if target is None:
            return False
        ok = bool(self._set_zero(self.finder.axis, float(target), how))
        if ok:
            self.result_label.setText(f"Part zero set: {how}.")
            self.finder.clear()
            self.record_button.setText("Record edge 1")
        return ok
