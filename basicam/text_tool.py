"""The Text tool (v12 Block 5): any installed font or the built-in single-line font, with a live preview drawn from
the very contours that are cut. Text stays editable: double-click it in the sketch tree."""
from __future__ import annotations

import math

import numpy as np
import pyvista as pv
from PySide6.QtCore import QAbstractListModel, QModelIndex, QSortFilterProxyModel, Qt, QTimer
from PySide6.QtGui import QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QMessageBox,
    QPlainTextEdit,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from basicam import text_geometry as tg
from basicam.font_index import KINDS, SCRIPTS, shared_index
from basicam.sketch_workflow import SketchDimension, SketchPlane, build_standard_sketch_plane
from basicam.theme import color as theme_color

PREVIEW_DELAY_MS = 40
CUT_CHOICES = ("Engrave", "Pocket", "Profile", "Decide later")
STANDARD_PLANES = ("XY plane", "XZ plane", "YZ plane")


def text_mesh(feat) -> pv.PolyData:
    """Every outline of a text as one set of lines."""
    lines = [np.asarray(p, dtype=float) for p in tg.polylines(feat) if len(p) >= 2]
    if not lines:
        return pv.lines_from_points(np.asarray(feat.points, dtype=float))
    cells, start = [], 0
    for line in lines:
        cells.append(np.concatenate(([len(line)], np.arange(start, start + len(line)))))
        start += len(line)
    return pv.PolyData(np.vstack(lines), lines=np.concatenate(cells))


def plane_at(name: str, normal, point) -> SketchPlane:
    """The plane through ``point`` with horizontal along world X (Y for planes facing X) and its zero at the
    world origin, so positions read the same when the text is made and when it is edited."""
    point = np.asarray(point, dtype=float)
    if name in STANDARD_PLANES:
        plane = build_standard_sketch_plane(name)
        plane.origin = plane.normal * float(np.dot(point, plane.normal))
        return plane
    n = np.asarray(normal, dtype=float)
    n = n / max(float(np.linalg.norm(n)), 1e-12)
    helper = np.array([1.0, 0.0, 0.0]) if abs(n[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = helper - n * float(np.dot(helper, n))
    u /= np.linalg.norm(u)
    return SketchPlane(name=name, origin=n * float(np.dot(point, n)), normal=n, u_axis=u, v_axis=np.cross(n, u))


def placement_of(feat) -> tuple[SketchPlane, tuple[float, float], float]:
    """(plane, lower-left corner, angle) of an existing text, read from its frame."""
    p = np.asarray(feat.points, dtype=float)
    plane = plane_at(feat.plane, np.cross(p[1] - p[0], p[3] - p[0]), p[0])
    direction = p[1] - p[0]
    angle = math.degrees(math.atan2(float(np.dot(direction, plane.v_axis)), float(np.dot(direction, plane.u_axis))))
    return plane, plane.world_to_uv(p[0]), angle


# ---------------------------------------------------------------- font list
class FontModel(QAbstractListModel):
    def __init__(self, index, parent=None) -> None:
        super().__init__(parent)
        self.index_ = index
        self.names: list[str] = []
        self.reload()

    def reload(self) -> None:
        from basicam.stroke_font import FAMILY

        self.beginResetModel()
        self.names = [FAMILY] + sorted((n for n in self.index_.families if n != FAMILY), key=str.casefold)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: B008, N802 (Qt API)
        return 0 if parent.isValid() else len(self.names)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if index.isValid() and role == Qt.ItemDataRole.DisplayRole:
            return self.names[index.row()]
        return None


class FontFilter(QSortFilterProxyModel):
    """Search words, script and style. Fonts not read yet only show while no script or style is chosen."""

    def __init__(self, index, parent=None) -> None:
        super().__init__(parent)
        self.index_ = index
        self.words: list[str] = []
        self.script = self.kind = ""

    def set_filter(self, text: str, script: str, kind: str) -> None:
        self.words = text.casefold().split()
        self.script, self.kind = script, kind
        self.invalidate()

    def filterAcceptsRow(self, row: int, _parent) -> bool:  # noqa: N802 (Qt API)
        name = self.sourceModel().names[row]
        family = self.index_.families.get(name)
        if family is None or any(w not in name.casefold() for w in self.words):
            return False
        return (not self.script or self.script in family.scripts) and (not self.kind or self.kind == family.kind)


class TextPreview(QWidget):
    """The contours that will be cut, filled with holes open; strokes as lines."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.data: dict | None = None
        self.setMinimumHeight(130)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setToolTip("Drawn from the contours that are cut, not from the screen font.")

    def show_text(self, data: dict | None) -> None:
        self.data = data
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802 (Qt API)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), theme_color("viewport_bg"))
        rings = [r for p in (self.data or {}).get("polygons", []) for r in p]
        strokes = (self.data or {}).get("strokes", [])
        if not rings and not strokes:
            painter.end()
            return
        points = np.vstack([np.asarray(r) for r in rings + strokes])
        low, high = points.min(axis=0), points.max(axis=0)
        size = np.maximum(high - low, 1e-6)
        scale = min((self.width() - 24) / size[0], (self.height() - 24) / size[1])
        dx = (self.width() - size[0] * scale) / 2.0 - low[0] * scale
        dy = (self.height() + size[1] * scale) / 2.0 + low[1] * scale

        def path_of(parts, closed: bool) -> QPainterPath:
            path = QPainterPath()
            path.setFillRule(Qt.FillRule.OddEvenFill)
            for part in parts:
                path.moveTo(dx + part[0][0] * scale, dy - part[0][1] * scale)
                for x, y in part[1:]:
                    path.lineTo(dx + x * scale, dy - y * scale)
                if closed:
                    path.closeSubpath()
            return path

        ink = theme_color("text")
        from PySide6.QtGui import QColor

        painter.fillPath(path_of(rings, True), QColor(ink))
        if strokes:
            painter.setPen(QPen(QColor(ink), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            painter.drawPath(path_of(strokes, False))
        painter.end()


class TextToolDialog(QDialog):
    """Text, font, size and place. ``result_data`` holds the finished geometry when accepted."""

    def __init__(self, parent=None, spec: tg.TextSpec | None = None, position: tuple[float, float] | None = None,
                 angle: float = 0.0, editing: bool = False, plane_label: str = "XY plane", index=None) -> None:
        super().__init__(parent)
        from basicam.guidance_ui import WhyDisabled, muted_label

        spec = spec or tg.TextSpec()
        self.index_ = index if index is not None else shared_index()
        self.result_data: dict | None = None
        self.auto_position = position is None
        self.setWindowTitle("Edit text" if editing else "Add text")
        self.resize(860, 620)
        layout = QVBoxLayout(self)
        self.text_edit = QPlainTextEdit(spec.text)
        self.text_edit.setPlaceholderText("Type the text here; Enter starts a new line")
        self.text_edit.setToolTip("The text to cut. Enter starts a new line.")
        self.text_edit.setFixedHeight(84)
        self.text_edit.setTabChangesFocus(True)
        layout.addWidget(self.text_edit)

        middle = QHBoxLayout()
        fonts = QVBoxLayout()
        search_row = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search fonts")
        self.search.setClearButtonEnabled(True)
        self.search.setToolTip("Shows the fonts whose name has all these words.")
        search_row.addWidget(self.search, 1)
        self.script_box = QComboBox()
        self.script_box.addItems(["All scripts", *SCRIPTS])
        self.script_box.setToolTip("Only fonts with letters of this script.")
        search_row.addWidget(self.script_box)
        self.kind_box = QComboBox()
        self.kind_box.addItems(["All styles", *KINDS])
        self.kind_box.setToolTip("Only fonts of this style. Single line: one stroke per letter, for engraving.")
        search_row.addWidget(self.kind_box)
        fonts.addLayout(search_row)
        self.model = FontModel(self.index_, self)
        self.proxy = FontFilter(self.index_, self)
        self.proxy.setSourceModel(self.model)
        self.list = QListView()
        self.list.setModel(self.proxy)
        self.list.setUniformItemSizes(True)
        self.list.setToolTip("Installed fonts. The preview below shows the chosen one.")
        fonts.addWidget(self.list, 1)
        self.status = muted_label(" ")
        fonts.addWidget(self.status)
        middle.addLayout(fonts, 3)

        form = QFormLayout()
        self.height_spin = self._spin(spec.height_mm, 0.2, 2000.0, " mm", "Height of the capital letters.")
        form.addRow("Height", self.height_spin)
        style_row = QHBoxLayout()
        self.bold = QCheckBox("Bold")
        self.bold.setChecked(spec.bold)
        self.bold.setToolTip("The font's bold letters, or thicker strokes when it has none.")
        self.italic = QCheckBox("Italic")
        self.italic.setChecked(spec.italic)
        self.italic.setToolTip("The font's italic letters, or slanted by 12 degrees when it has none.")
        style_row.addWidget(self.bold)
        style_row.addWidget(self.italic)
        form.addRow("Style", style_row)
        self.letter_spacing = self._spin(spec.letter_spacing_mm, -50.0, 500.0, " mm", "Extra space between letters; negative moves them closer.")
        form.addRow("Letter spacing", self.letter_spacing)
        self.line_spacing = self._spin(spec.line_spacing, 0.3, 5.0, " x", "Distance between lines; 1 is the normal distance.")
        self.line_spacing.setSingleStep(0.1)
        form.addRow("Line spacing", self.line_spacing)
        self.align = QComboBox()
        self.align.addItems(list(tg.ALIGNMENTS))
        self.align.setCurrentText(spec.align)
        self.align.setToolTip("How lines of different length line up.")
        form.addRow("Align", self.align)
        place = "Left end of the last baseline, measured from the origin on the " + plane_label + "."
        x, y = position or (0.0, 0.0)
        self.x_spin = self._spin(x, -100000.0, 100000.0, " mm", place)
        self.y_spin = self._spin(y, -100000.0, 100000.0, " mm", place)
        form.addRow("Position across", self.x_spin)
        form.addRow("Position up", self.y_spin)
        self.angle = self._spin(angle, -360.0, 360.0, " \u00b0", "Turns the text counter-clockwise about its lower-left corner.")
        form.addRow("Angle", self.angle)
        self.size_label = muted_label(" ")
        form.addRow("Size", self.size_label)
        self.cut_as = QComboBox()
        self.cut_as.addItems(list(CUT_CHOICES))
        self.cut_as.setToolTip("Engrave follows the outline or stroke, Pocket clears the letters, Profile cuts around them.")
        if editing:
            self.cut_as.hide()
        else:
            form.addRow("Cut as", self.cut_as)
        middle.addLayout(form, 2)
        layout.addLayout(middle, 3)

        self.preview = TextPreview()
        layout.addWidget(self.preview, 2)
        self.problem = QLabel("")
        self.problem.setObjectName("warningLabel")
        self.problem.setWordWrap(True)
        layout.addWidget(self.problem)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok.setText("Update text" if editing else "Add text")
        self.ok.setToolTip("Puts the text in the sketch; it can be edited later.")
        self.ok.setAutoDefault(False)
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self._why_ok = WhyDisabled(self.ok, lambda: self.problem.text())

        self.family = spec.family
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(PREVIEW_DELAY_MS)
        self.timer.timeout.connect(self.refresh_preview)
        self.text_edit.textChanged.connect(self.timer.start)
        for spin in (self.height_spin, self.letter_spacing, self.line_spacing):
            spin.valueChanged.connect(lambda _v: self.timer.start())
        for box in (self.bold, self.italic):
            box.toggled.connect(lambda _on: self.timer.start())
        self.align.currentIndexChanged.connect(lambda _i: self.timer.start())
        for spin in (self.x_spin, self.y_spin):
            spin.valueChanged.connect(self._placed_by_hand)
        self.search.textChanged.connect(self._filter)
        self.script_box.currentIndexChanged.connect(self._filter)
        self.kind_box.currentIndexChanged.connect(self._filter)
        self.list.selectionModel().currentChanged.connect(self._font_picked)
        self.index_.changed.connect(self._fonts_changed)
        self.index_.start()
        self._fonts_changed()
        self.refresh_preview()
        self.text_edit.setFocus()

    @staticmethod
    def _spin(value: float, low: float, high: float, suffix: str, tip: str) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(low, high)
        spin.setDecimals(3)
        spin.setSuffix(suffix)
        spin.setValue(float(value))
        spin.setToolTip(tip)
        return spin

    # ---------------------------------------------------------------- fonts
    def _filter(self, *_args) -> None:
        script = self.script_box.currentText() if self.script_box.currentIndex() else ""
        kind = self.kind_box.currentText() if self.kind_box.currentIndex() else ""
        self.proxy.set_filter(self.search.text(), script, kind)
        self._select_family()
        self._show_status()

    def _fonts_changed(self) -> None:
        picker = self.list.selectionModel()
        picker.blockSignals(True)
        self.model.reload()
        picker.blockSignals(False)
        self._select_family()
        self._show_status()
        self.timer.start()  # the faces of the chosen font may have just arrived

    def _show_status(self) -> None:
        shown, total = self.proxy.rowCount(), self.model.rowCount()
        text = self.index_.status()
        self.status.setText(text if shown == total else f"{text}, {shown} shown" if shown else f"{text}; none matches the search and filters")
        self.status.setVisible(True)

    def _select_family(self) -> None:
        """Keep the chosen font selected; a filter that hides it does not change the text."""
        if self.family not in self.model.names:
            return
        at = self.proxy.mapFromSource(self.model.index(self.model.names.index(self.family)))
        if at.isValid():
            self.list.setCurrentIndex(at)
            self.list.scrollTo(at)

    def _font_picked(self, current, _previous=None) -> None:
        name = current.data() if current.isValid() else None
        if name and name != self.family:
            self.family = name
            self.timer.start()

    # ---------------------------------------------------------------- result
    def spec(self) -> tg.TextSpec:
        return tg.TextSpec(
            text=self.text_edit.toPlainText(), family=self.family, height_mm=self.height_spin.value(),
            bold=self.bold.isChecked(), italic=self.italic.isChecked(), letter_spacing_mm=self.letter_spacing.value(),
            line_spacing=self.line_spacing.value(), align=self.align.currentText(),
        )

    def refresh_preview(self) -> None:
        try:
            self.result_data = tg.make_text(self.spec(), self.index_.faces(self.family))
            problem = ""
        except ValueError as error:
            self.result_data, problem = None, str(error)
        self.problem.setText(problem)
        self.problem.setVisible(bool(problem))
        self.ok.setEnabled(self.result_data is not None)
        self._why_ok.refresh()
        data = self.result_data
        self.size_label.setText(f"{data['width']:.1f} x {data['frame_height']:.1f} mm" if data else "-")
        self.preview.show_text(data)

    def _placed_by_hand(self, *_args) -> None:
        self.auto_position = False

    def _accept(self) -> None:
        self.timer.stop()
        self.refresh_preview()  # never the geometry of an older text
        if self.result_data is not None:
            self.accept()

    def done(self, result: int) -> None:
        self.timer.stop()
        try:
            self.index_.changed.disconnect(self._fonts_changed)
        except (RuntimeError, TypeError):
            pass
        super().done(result)


class TextToolMixin:
    """Mixed into the main window (``self`` is the window)."""

    def _text_plane(self) -> SketchPlane | None:
        """Where a new text goes: the open sketch, the selected flat face, or the chosen work plane."""
        manager = self.sketch_workflow
        if not self.sketch_mode.isChecked():
            if not self.start_sketch_on_selection():
                name = self.work_plane.currentText()
                manager.active_plane = build_standard_sketch_plane(name, origin=np.asarray(self.active_setup.origin_mm, dtype=float))
        plane = manager.active_plane or build_standard_sketch_plane("XY plane")
        if plane.is_curved_surface:
            QMessageBox.information(self, "Text", "Text goes on a flat face or a work plane. Select a flat face, or clear the "
                                                  "selection to use the work plane.")
            return None
        return plane

    def open_text_tool(self, feat=None) -> None:
        """Add a text, or edit ``feat``."""
        if not tg.is_text(feat):
            feat = None
        if feat is not None:
            if not self.sketch_workflow.can_edit(feat):
                self.statusBar().showMessage("This text belongs to another sketch. Finish the open sketch first.", 6000)
                return
            plane, at, angle = placement_of(feat)
            dialog = TextToolDialog(self, tg.spec_of(feat.text), at, angle, editing=True, plane_label=plane.name)
        else:
            plane = self._text_plane()
            if plane is None:
                return
            spec = tg.TextSpec(family=str(self.settings.value("text/family", tg.TextSpec.family)),
                               height_mm=float(self.settings.value("text/height_mm", 10.0, type=float)))
            dialog = TextToolDialog(self, spec, plane_label=plane.name)
        if dialog.exec() != QDialog.DialogCode.Accepted or dialog.result_data is None:
            return
        position = None if dialog.auto_position else (dialog.x_spin.value(), dialog.y_spin.value())
        if feat is not None:
            self.update_text(feat, dialog.result_data, position or at, dialog.angle.value())
            return
        self.settings.setValue("text/family", dialog.family)
        self.settings.setValue("text/height_mm", dialog.height_spin.value())
        self.add_text(dialog.result_data, plane, position, dialog.angle.value(), dialog.cut_as.currentText())

    def _centered_on_work(self, plane: SketchPlane, data: dict) -> tuple[float, float]:
        """Middle of the parts (else the stock) on this plane; the origin when there is neither."""
        meshes = [p.mesh for p in self.parts if p.mesh is not None and p.mesh.n_points] or (
            [self.stock_mesh] if getattr(self, "stock_mesh", None) is not None and self.stock_mesh.n_points else [])
        if not meshes:
            return 0.0, 0.0
        corners = np.vstack([pv.PolyData(m.outline_corners().points).points if m.n_cells else m.points for m in meshes])
        uv = np.asarray([plane.world_to_uv(c) for c in corners])
        middle = (uv.min(axis=0) + uv.max(axis=0)) / 2.0
        return float(middle[0] - data["width"] / 2.0), float(middle[1] - data["frame_height"] / 2.0)

    def add_text(self, data: dict, plane: SketchPlane | None = None, position=None, angle: float = 0.0, cut_as: str = "Decide later"):
        """A fully placed Text entity in the open sketch, or in a sketch of its own; returns it."""
        manager = self.sketch_workflow
        plane = plane or manager.active_plane or build_standard_sketch_plane("XY plane")
        grid = plane_at(plane.name, plane.normal, plane.origin)
        if position is None:
            position = self._centered_on_work(grid, data)
        self._push_history("Add text")
        own_sketch = manager.active_owner is None
        if own_sketch:
            sketch = manager.begin_sketch(plane.name)
            if plane.source_part_index is not None:
                manager.sketches[sketch]["part_index"] = int(plane.source_part_index)
        try:
            feat = manager.create_feature(tg.KIND, plane.name, tg.frame_points(grid, data, position, angle), text=data)
            feat.name = f"Text {feat.feature_id.split('_')[-1]} \u00b7 {self._text_title(data)}"
            self._fix_text_position(feat)
        finally:
            if own_sketch:
                manager.end_sketch()
        self._solve_sketches()
        self.active_sketch_id = feat.feature_id
        self.sketch_visible.setChecked(True)
        self._refresh_sketch_tree()
        if cut_as != "Decide later" and not own_sketch:
            self.sketch_mode.setChecked(False)  # the next step is the operation
        self._refresh_scene(reset_camera=len(manager.features) == 1 and not self.parts)
        if cut_as != "Decide later":
            if self.operation_kind.findText(cut_as) >= 0:
                self.operation_kind.setCurrentText(cut_as)
            self.assign_selected_sketch_to_target()
            self.show_workflow_tab("Operations")
        return feat

    def update_text(self, feat, data: dict, position, angle: float) -> None:
        """New shapes and place for an existing text; its operations follow."""
        plane, _at, _angle = placement_of(feat)
        self._push_history("Edit text")
        old_name = feat.name
        feat.points = tg.frame_points(plane, data, position, angle)
        feat.text = dict(data)
        prefix = feat.name.split(" \u00b7 ")[0]
        feat.name = f"{prefix} \u00b7 {self._text_title(data)}"
        for setup in self.setups:
            for op in setup.operations:
                if op.target == old_name:
                    op.target = feat.name
        if self.operation_target == old_name:
            self.operation_target = feat.name
            self.target_label.setText(f"Target: {feat.name}")
        self._fix_text_position(feat)
        self._solve_sketches()
        if feat.feature_id in self.assignment_ledger.operations:
            self.assignment_ledger.confirm(feat, self.setups)  # edited on purpose: the operations follow without asking
        self.clear_toolpath_preview()
        self._refresh_sketch_tree()
        self._refresh_operation_stack()
        self._refresh_scene(reset_camera=False)

    @staticmethod
    def _text_title(data: dict) -> str:
        text = " ".join(str(data["text"]).split())
        return text if len(text) <= 24 else text[:23] + "\u2026"

    @staticmethod
    def _fix_text_position(feat) -> None:
        """X, Y and Z of the lower-left corner: a placed text is fully defined."""
        feat.dimensions = [d for d in feat.dimensions if d.kind not in ("X", "Y", "Z")] + [
            SketchDimension(f"{feat.feature_id}_{axis}", axis, axis, float(feat.points[0][i]), target_ids=[feat.feature_id])
            for i, axis in enumerate("XYZ")]


__all__ = ["TextPreview", "TextToolDialog", "TextToolMixin", "placement_of", "plane_at", "text_mesh"]
