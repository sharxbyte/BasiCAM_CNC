"""Dialogs for part materials, stock kinds and the material library (Materials tab)."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from basicam.materials import FAMILIES, PROCESSES, Material, MaterialStore
from basicam.stock import BAR_SHAPES, STOCK_KINDS, StockSpec


def _spin(value: float, maximum: float = 100000.0, decimals: int = 3, suffix: str = " mm") -> QDoubleSpinBox:
    spin = QDoubleSpinBox()
    spin.setRange(0.0, maximum)
    spin.setDecimals(decimals)
    spin.setValue(float(value))
    spin.setSuffix(suffix)
    return spin


def make_searchable(combo: QComboBox, materials: list[Material]) -> None:
    """Type part of a name, or another name of the material ("10crv2"), to find it in the list."""
    combo.setEditable(True)
    combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    entries: dict[str, str] = {}
    for material in materials:
        entries[material.name] = material.name
        for alias in material.aliases:
            entries[f"{alias} ({material.name})"] = material.name
    completer = QCompleter(list(entries), combo)
    completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
    completer.setFilterMode(Qt.MatchFlag.MatchContains)
    combo.setCompleter(completer)
    last = {"name": combo.currentText()}

    def settle(*_args) -> None:
        text = combo.currentText()
        name = entries.get(text) or next((m.name for m in materials if text.strip() and m.matches(text)), last["name"])
        last["name"] = name
        combo.setCurrentIndex(max(combo.findText(name), 0))
        combo.setEditText(name)

    completer.activated.connect(lambda _text: QTimer.singleShot(0, combo, settle))
    combo.lineEdit().editingFinished.connect(settle)
    combo.settle = settle


class SharedMaterialDialog(QDialog):
    """Step 1 after opening several parts: do they all share one material and thickness?"""

    def __init__(self, part_names: list[str], materials: list[str], default_material: str, parent=None, library=()) -> None:
        super().__init__(parent)
        self.setWindowTitle("Parts material")
        self.same = True
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(f"{len(part_names)} parts opened. Are all parts the same material type and thickness?"))
        form = QFormLayout()
        self.material = QComboBox()
        self.material.addItems(materials)
        if default_material in materials:
            self.material.setCurrentText(default_material)
        if library:
            make_searchable(self.material, library)
        self.thickness = _spin(0.0)
        self.thickness.setSpecialValueText("From part")
        form.addRow("Material", self.material)
        form.addRow("Thickness", self.thickness)
        layout.addLayout(form)
        buttons = QDialogButtonBox()
        self.yes_button = buttons.addButton("Yes, all the same", QDialogButtonBox.ButtonRole.AcceptRole)
        self.no_button = buttons.addButton("No, set each part", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        self.yes_button.clicked.connect(lambda: self._finish(True))
        self.no_button.clicked.connect(lambda: self._finish(False))
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _finish(self, same: bool) -> None:
        self.same = same
        self.accept()


class PartMaterialsDialog(QDialog):
    """One row per part: material, thickness, quantity, allow rotation (nesting)."""

    COLUMNS = ("Part", "Material", "Thickness", "Quantity", "Allow rotation")

    def __init__(self, part_names: list[str], materials: list[str], default_material: str, parent=None, library=()) -> None:
        super().__init__(parent)
        self.setWindowTitle("Material for each part")
        self.resize(720, 360)
        layout = QVBoxLayout(self)
        self.table = QTableWidget(len(part_names), len(self.COLUMNS))
        self.table.setHorizontalHeaderLabels(list(self.COLUMNS))
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.rows: list[tuple[QComboBox, QDoubleSpinBox, QSpinBox, QCheckBox]] = []
        for row, name in enumerate(part_names):
            self.table.setCellWidget(row, 0, QLabel(name))
            material = QComboBox()
            material.addItems(materials)
            if default_material in materials:
                material.setCurrentText(default_material)
            if library:
                make_searchable(material, library)
            thickness = _spin(0.0)
            thickness.setSpecialValueText("From part")
            quantity = QSpinBox()
            quantity.setRange(1, 100000)
            rotation = QCheckBox()
            rotation.setToolTip("Let nesting rotate this part to fit more parts on the stock.")
            for column, widget in enumerate((material, thickness, quantity, rotation), start=1):
                self.table.setCellWidget(row, column, widget)
            self.rows.append((material, thickness, quantity, rotation))
        layout.addWidget(self.table, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self) -> list[dict]:
        return [
            {
                "material": m.currentText(),
                "thickness_mm": float(t.value()),
                "quantity": int(q.value()),
                "allow_rotation": bool(r.isChecked()),
            }
            for m, t, q, r in self.rows
        ]


class StockDialog(QDialog):
    """Stock kind and its fields: block, sheet / plate, bar, tube."""

    LABELS = {"block": "Block", "sheet": "Sheet", "plate": "Plate", "bar": "Bar", "tube": "Tube"}

    def __init__(self, spec: StockSpec, materials: list[str], parent=None, library=()) -> None:
        super().__init__(parent)
        self.setWindowTitle("Stock")
        layout = QVBoxLayout(self)
        top = QFormLayout()
        self.kind = QComboBox()
        for kind in STOCK_KINDS:
            self.kind.addItem(self.LABELS[kind], kind)
        self.kind.setCurrentIndex(max(0, STOCK_KINDS.index(spec.kind) if spec.kind in STOCK_KINDS else 0))
        self.material = QComboBox()
        self.material.addItems(materials)
        if spec.material in materials:
            self.material.setCurrentText(spec.material)
        if library:
            make_searchable(self.material, library)
        top.addRow("Type", self.kind)
        top.addRow("Material", self.material)
        layout.addLayout(top)

        self.pages = QStackedWidget()
        # Block / sheet / plate
        flat = QWidget()
        flat_form = QFormLayout(flat)
        self.length = _spin(spec.length)
        self.width = _spin(spec.width)
        self.thickness = _spin(spec.thickness)
        self.margin = _spin(spec.margin)
        self.margin.setToolTip("Unusable border around the sheet edge; nesting stays inside it.")
        self.grain = QComboBox()
        self.grain.addItems(["None", "Along X", "Along Y"])
        self.grain.setCurrentIndex({"none": 0, "x": 1, "y": 2}.get(spec.grain, 0))
        flat_form.addRow("Length (X)", self.length)
        flat_form.addRow("Width (Y)", self.width)
        flat_form.addRow("Thickness (Z)", self.thickness)
        self.margin_label = QLabel("Edge margin")
        flat_form.addRow(self.margin_label, self.margin)
        self.grain_label = QLabel("Grain")
        flat_form.addRow(self.grain_label, self.grain)
        # Bar / tube
        round_page = QWidget()
        round_form = QFormLayout(round_page)
        self.bar_length = _spin(spec.length)
        self.bar_shape = QComboBox()
        self.bar_shape.addItems([s.capitalize() for s in BAR_SHAPES])
        self.bar_shape.setCurrentIndex(BAR_SHAPES.index(spec.bar_shape) if spec.bar_shape in BAR_SHAPES else 0)
        self.diameter = _spin(spec.diameter)
        self.diameter.setToolTip("Round: diameter. Hex and square: across flats. Tube: outer diameter.")
        self.wall = _spin(spec.wall)
        round_form.addRow("Length (X)", self.bar_length)
        self.shape_label = QLabel("Shape")
        round_form.addRow(self.shape_label, self.bar_shape)
        round_form.addRow("Diameter", self.diameter)
        self.wall_label = QLabel("Wall")
        round_form.addRow(self.wall_label, self.wall)
        self.pages.addWidget(flat)
        self.pages.addWidget(round_page)
        layout.addWidget(self.pages)
        self.error = QLabel("")
        self.error.setObjectName("errorText")
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._base = spec
        self.kind.currentIndexChanged.connect(self._kind_changed)
        self._kind_changed()

    def _kind_changed(self) -> None:
        kind = self.kind.currentData()
        round_kind = kind in ("bar", "tube")
        self.pages.setCurrentIndex(1 if round_kind else 0)
        flat = kind in ("sheet", "plate")
        for widget in (self.margin, self.margin_label, self.grain, self.grain_label):
            widget.setVisible(flat)
        for widget in (self.bar_shape, self.shape_label):
            widget.setVisible(kind == "bar")
        for widget in (self.wall, self.wall_label):
            widget.setVisible(kind == "tube")

    def spec(self) -> StockSpec:
        kind = self.kind.currentData()
        round_kind = kind in ("bar", "tube")
        return StockSpec(
            kind=kind,
            length=float(self.bar_length.value() if round_kind else self.length.value()),
            width=float(self.width.value()),
            thickness=float(self.thickness.value()),
            material=self.material.currentText(),
            grain=("none", "x", "y")[self.grain.currentIndex()],
            margin=float(self.margin.value()),
            bar_shape=BAR_SHAPES[self.bar_shape.currentIndex()],
            diameter=float(self.diameter.value()),
            wall=float(self.wall.value()),
            origin_x=self._base.origin_x,
            origin_y=self._base.origin_y,
            origin_z=self._base.origin_z,
            top_at_z0=self._base.top_at_z0,
        )

    def _accept(self) -> None:
        problems = self.spec().validate()
        if problems:
            self.error.setText(" ".join(problems))
            return
        self.accept()


class MaterialsTab(QWidget):
    """Material library editor (a tab in the tool inventory window)."""

    def __init__(self, store: MaterialStore, parent=None) -> None:
        super().__init__(parent)
        self.store = store
        self.materials = store.list()
        root = QHBoxLayout(self)
        left = QVBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search materials")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        left.addWidget(self.search)
        self.list = QListWidget()
        left.addWidget(self.list, 1)
        row = QHBoxLayout()
        add = QPushButton("Add")
        add.clicked.connect(self._add)
        delete = QPushButton("Delete")
        delete.clicked.connect(self._delete)
        row.addWidget(add)
        row.addWidget(delete)
        left.addLayout(row)
        root.addLayout(left, 1)
        form = QFormLayout()
        self.name = QLineEdit()
        self.family = QComboBox()
        self.family.addItems(list(FAMILIES))
        self.density = _spin(1.0, 30.0, 3, " g/cm³")
        self.conductive = QCheckBox("Electrically conductive")
        self.conductive.setToolTip("Plasma and wire EDM can only cut conductive materials.")
        form.addRow("Name", self.name)
        form.addRow("Family", self.family)
        form.addRow("Density", self.density)
        self.machinability = _spin(0.0, 500.0, 0, " %")
        self.machinability.setSpecialValueText("Not set")
        self.machinability.setToolTip("Machinability rating compared with free-cutting steel (AISI B1112 = 100 %).")
        self.surface_speed = _spin(0.0, 5000.0, 0, " SFM")
        self.surface_speed.setSpecialValueText("Built-in value")
        self.surface_speed.setToolTip("Roughing speed for a high-speed-steel cutter; it sets the suggested spindle speed. "
                                      "Carbide usually runs 2 to 3 times faster.")
        self.surface_speed_metric = QLabel()
        self.surface_speed.valueChanged.connect(
            lambda v: self.surface_speed_metric.setText(f"{v * 0.3048:.1f} m/min" if v else ""))
        speed_row = QHBoxLayout()
        speed_row.addWidget(self.surface_speed)
        speed_row.addWidget(self.surface_speed_metric)
        self.chip_load_factor = _spin(1.0, 10.0, 2, " ×")
        self.chip_load_factor.setMinimum(0.05)
        self.chip_load_factor.setToolTip("Feed per tooth compared with mild steel. Used when a surface speed is set.")
        form.addRow("Machinability", self.machinability)
        form.addRow("Surface speed", speed_row)
        form.addRow("Chip load", self.chip_load_factor)
        form.addRow("", self.conductive)
        self.process_checks: dict[str, QCheckBox] = {}
        for process in PROCESSES:
            check = QCheckBox(process.replace("_", " ").capitalize())
            self.process_checks[process] = check
            form.addRow("Can be cut by" if process == PROCESSES[0] else "", check)
        save = QPushButton("Save material")
        save.clicked.connect(self._save_current)
        form.addRow(save)
        root.addLayout(form, 2)
        self.list.currentRowChanged.connect(self._show)
        self._refresh()

    def _refresh(self, select: int = 0) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        self.list.addItems([m.name for m in self.materials])
        self.list.blockSignals(False)
        self._filter(self.search.text())
        if self.materials:
            self.list.setCurrentRow(min(select, len(self.materials) - 1))
            self._show(self.list.currentRow())

    def _filter(self, text: str) -> None:
        """Hide what does not match; other names count too ("10crv2" finds 80CrV2)."""
        for row, material in enumerate(self.materials):
            self.list.item(row).setHidden(bool(text.strip()) and not material.matches(text))

    def _show(self, row: int) -> None:
        if not (0 <= row < len(self.materials)):
            return
        material = self.materials[row]
        self.name.setText(material.name)
        self.family.setCurrentText(material.family)
        self.density.setValue(material.density_g_cm3)
        self.machinability.setValue(material.machinability_pct)
        self.surface_speed.setValue(material.surface_speed_sfm)
        self.chip_load_factor.setValue(material.chip_load_factor)
        self.conductive.setChecked(material.conductive)
        for process, check in self.process_checks.items():
            check.setChecked(bool(material.processes.get(process, True)))

    def _save_current(self) -> None:
        row = self.list.currentRow()
        name = self.name.text().strip()
        if not name:
            return
        material = Material(
            name,
            self.family.currentText(),
            float(self.density.value()),
            {p: c.isChecked() for p, c in self.process_checks.items()},
            self.conductive.isChecked(),
            machinability_pct=float(self.machinability.value()),
            surface_speed_sfm=float(self.surface_speed.value()),
            chip_load_factor=float(self.chip_load_factor.value()),
        )
        if 0 <= row < len(self.materials):  # not edited here
            material.notes, material.aliases = self.materials[row].notes, list(self.materials[row].aliases)
        if 0 <= row < len(self.materials):
            self.materials[row] = material
        else:
            self.materials.append(material)
            row = len(self.materials) - 1
        self.store.save_all(self.materials)
        self._refresh(row)

    def _add(self) -> None:
        base = "New material"
        name, n = base, 2
        while any(m.name == name for m in self.materials):
            name, n = f"{base} {n}", n + 1
        self.materials.append(Material(name))
        self.store.save_all(self.materials)
        self._refresh(len(self.materials) - 1)

    def _delete(self) -> None:
        row = self.list.currentRow()
        if 0 <= row < len(self.materials) and len(self.materials) > 1:
            del self.materials[row]
            self.store.save_all(self.materials)
            self._refresh(max(0, row - 1))


__all__ = ["MaterialsTab", "PartMaterialsDialog", "SharedMaterialDialog", "StockDialog"]
