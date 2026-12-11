"""Choosing a machine preset: brand, model, version and upgrade packages (v11 Block 6)."""
from __future__ import annotations

from html import escape

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
                               QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from basicam.ui_tips import gate
from basicam import machine_presets as mp
from basicam.theme import color as theme_color


class MachinePresetDialog(QDialog):
    """Left: the choice. Right: the values it fills in, editable. Typical (not published) values are marked,
    and values only the owner knows are highlighted and have to be entered before OK works."""

    def __init__(self, parent=None, machine=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Machine preset")
        self.resize(900, 640)
        self.machine = machine
        self._edited: set[str] = set()
        self._filling = False
        self.library_added = False
        outer = QVBoxLayout(self)
        columns = QHBoxLayout()
        outer.addLayout(columns, 1)

        left = QVBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find a machine or control board")
        self.search.setClearButtonEnabled(True)
        left.addWidget(self.search)
        self.found = QComboBox()
        self.found.setVisible(False)
        left.addWidget(self.found)
        form = QFormLayout()
        self.brand, self.model, self.version = QComboBox(), QComboBox(), QComboBox()
        self.brand.addItems(mp.brands())
        for label, combo in (("Brand", self.brand), ("Model", self.model), ("Version", self.version)):
            form.addRow(label, combo)
        left.addLayout(form)
        self.upgrade_group = QGroupBox("Upgrades fitted")
        self.upgrade_layout = QVBoxLayout(self.upgrade_group)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.upgrade_group)
        left.addWidget(scroll, 1)
        columns.addLayout(left, 1)

        values = QWidget()
        self.form = QFormLayout(values)
        self.name = QLineEdit()
        self.name.textEdited.connect(lambda *_: self._edited.add("name"))
        self.form.addRow("Name", self.name)
        self.fields: dict[str, list[QDoubleSpinBox]] = {}
        self.labels: dict[str, list[QLabel]] = {}
        for key, titles, maximum in (
            ("travel", ("Work area X · mm", "Work area Y · mm", "Work area Z · mm"), 5000.0),
            ("feed", ("Max feed X · mm/min", "Max feed Y · mm/min", "Max feed Z · mm/min"), 100000.0),
            ("rapid", ("Rapid rate · mm/min",), 100000.0),
            ("rpm", ("Spindle min · rpm", "Spindle max · rpm"), 100000.0),
        ):
            self.fields[key], self.labels[key] = [], []
            for title in titles:
                spin = QDoubleSpinBox()
                spin.setRange(0.0, maximum)
                spin.setDecimals(0 if key == "rpm" else 1)
                spin.valueChanged.connect(lambda _v, k=key: self._value_edited(k))
                label = QLabel(title)
                label.setProperty("title", title)
                self.form.addRow(label, spin)
                self.fields[key].append(spin)
                self.labels[key].append(label)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.form.addRow(self.summary)
        right = QScrollArea()
        right.setWidgetResizable(True)
        right.setWidget(values)
        columns.addWidget(right, 1)

        self.problem = QLabel()
        self.problem.setObjectName("warningLabel")
        self.problem.setWordWrap(True)
        outer.addWidget(self.problem)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.library_button = QPushButton("Add machine library...")
        self.library_button.setToolTip("Adds machines and G-code formats from a library file (.json), such as the one on the program's "
                                       "download page. Nothing is downloaded by itself.")
        self.library_button.clicked.connect(self._choose_library)
        bottom = QHBoxLayout()
        bottom.addWidget(self.library_button)
        bottom.addWidget(self.buttons, 1)
        outer.addLayout(bottom)

        self.boxes: list[QCheckBox] = []
        self.brand.currentTextChanged.connect(self._brand_changed)
        self.model.currentTextChanged.connect(self._model_changed)
        self.version.currentTextChanged.connect(self._version_changed)
        self.search.textEdited.connect(self._search)
        self.found.activated.connect(self._found)
        preset, upgrades = mp.preset_of(machine) if machine is not None else (None, [])
        if preset is not None:
            self._edited.add("name")
            self.name.setText(machine.name)
        self.select(preset or mp.presets()[0], upgrades)
        if preset is not None:
            self._show_machine_values(preset, upgrades)

    # ---------------------------------------------------------------- libraries
    def _choose_library(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Add machine library", "", "Machine library (*.json)")
        if path:
            self.add_library(path)

    def add_library(self, path: str) -> bool:
        from basicam import machine_library
        from basicam.data import DataError

        chosen, ticked = self.preset(), self.upgrades()
        try:
            holds = machine_library.add_library(path)
        except DataError as error:
            QMessageBox.critical(self, "Machine library not added", str(error))
            return False
        self.library_added = True
        typed = {key: [spin.value() for spin in self.fields[key]] for key in self._edited & set(self.fields)}
        self.select((chosen and mp.find(chosen.brand, chosen.model, chosen.version)) or mp.presets()[0], ticked)
        for key, numbers in typed.items():
            for spin, number in zip(self.fields[key], numbers):
                spin.setValue(number)
            self._edited.add(key)
        self._refresh()
        QMessageBox.information(self, "Machine library added", f"The library holds {holds}.")
        return True

    # ---------------------------------------------------------------- choosing
    def _fill(self, combo: QComboBox, items: list[str], current: str = "") -> None:
        combo.blockSignals(True)
        combo.clear()
        combo.addItems(items)
        if current in items:
            combo.setCurrentText(current)
        combo.blockSignals(False)

    def select(self, preset, upgrades=()) -> None:
        self._fill(self.brand, mp.brands(), preset.brand)
        self._fill(self.model, mp.models(preset.brand), preset.model)
        self._fill(self.version, mp.versions(preset.brand, preset.model), preset.version)
        self._version_changed()
        for box in self.boxes:
            box.setChecked(box.property("upgrade") in set(upgrades))

    def _brand_changed(self, *_args) -> None:
        self._fill(self.model, mp.models(self.brand.currentText()))
        self._model_changed()

    def _model_changed(self, *_args) -> None:
        self._fill(self.version, mp.versions(self.brand.currentText(), self.model.currentText()))
        self._version_changed()

    def _version_changed(self, *_args) -> None:
        self._edited &= {"name"}
        while self.upgrade_layout.count():
            widget = self.upgrade_layout.takeAt(0).widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        self.boxes = []
        preset = self.preset()
        for upgrade in preset.upgrades if preset is not None else ():
            box = QCheckBox(upgrade.name)
            box.setProperty("upgrade", upgrade.name)
            box.toggled.connect(lambda on, u=upgrade: self._upgrade_toggled(u, on))
            self.upgrade_layout.addWidget(box)
            self.boxes.append(box)
        if not self.boxes:
            self.upgrade_layout.addWidget(QLabel("No standard packages for this machine."))
        self.upgrade_layout.addStretch(1)
        self._refresh()

    def _upgrade_toggled(self, upgrade, on: bool) -> None:
        if on and upgrade.group:  # one spindle, one bed, one controller
            same = {u.name for u in self.preset().upgrades if u.group == upgrade.group and u.name != upgrade.name}
            for box in self.boxes:
                if box.property("upgrade") in same and box.isChecked():
                    box.setChecked(False)
        for key in upgrade.sets:  # the package decides this value again
            self._edited.discard({"z": "travel"}.get(key, key))
        self._refresh()

    def _search(self, text: str) -> None:
        hits = mp.search(text)[:60]
        self.found.clear()
        for preset in hits:
            self.found.addItem(f"{preset.brand} · {preset.model} · {preset.version}", (preset.brand, preset.model, preset.version))
        self.found.setVisible(bool(text.strip()))
        if hits:
            self.select(hits[0])
        elif text.strip():
            self.found.addItem("Nothing found")

    def _found(self, index: int) -> None:
        key = self.found.itemData(index)
        preset = mp.find(*key) if key else None
        if preset is not None:
            self.select(preset)

    # ---------------------------------------------------------------- values
    def preset(self):
        return mp.find(self.brand.currentText(), self.model.currentText(), self.version.currentText())

    def upgrades(self) -> list[str]:
        return [box.property("upgrade") for box in self.boxes if box.isChecked()]

    def entered(self) -> dict:
        """The values the owner typed over the preset's."""
        out = {}
        for key in self._edited & set(self.fields):
            numbers = tuple(spin.value() for spin in self.fields[key])
            out[key] = numbers[0] if key == "rapid" else numbers
        return out

    def _value_edited(self, key: str) -> None:
        if not self._filling:
            self._edited.add(key)
            self._refresh()

    def _show_machine_values(self, preset, upgrades) -> None:
        """Reopened for a machine: what the owner changed since stays as typed."""
        m, values = self.machine, mp.values_for(preset, upgrades)
        now = {"travel": m.travel_mm, "feed": m.max_feed_mm_min, "rapid": (m.rapid_mm_min,), "rpm": (m.spindle_min_rpm, m.spindle_max_rpm)}
        self._filling = True
        for key, numbers in now.items():
            stock = values[key] if isinstance(values[key], (tuple, list)) else (values[key],)
            if any(abs(float(a) - float(b)) > 0.05 for a, b in zip(numbers, stock)):
                self._edited.add(key)
                for spin, number in zip(self.fields[key], numbers):
                    spin.setValue(float(number))
        self._filling = False
        self._refresh()

    def _refresh(self) -> None:
        preset = self.preset()
        if preset is None:
            return
        values = mp.values_for(preset, self.upgrades())
        self._filling = True
        for key, spins in self.fields.items():
            if key not in self._edited:
                numbers = values[key] if isinstance(values[key], (tuple, list)) else (values[key],)
                for spin, number in zip(spins, numbers):
                    spin.setValue(float(number))
            for label, spin in zip(self.labels[key], spins):
                title = label.property("title")
                wanted = key in preset.enter and spin.value() <= 0 and title != "Spindle min · rpm"
                marked = key in preset.check and key not in self._edited
                label.setText(f"{title} (enter yours)" if wanted else f"{title} (typical, check)" if marked else title)
                label.setStyleSheet(f"color: {theme_color('warning')}; font-weight: 700;" if wanted else
                                    f"color: {theme_color('warning')};" if marked else "")
                spin.setStyleSheet(f"border: 2px solid {theme_color('warning')};" if wanted else "")
        self._filling = False
        if "name" not in self._edited:
            self.name.setText("My machine" if preset.brand == mp.BOARDS else preset.title)
        self.summary.setText(self._summary(preset, values))
        problems = mp.problems(preset, self.upgrades(), self.entered())
        self.problem.setText("\n".join(problems))
        gate(self.buttons.button(QDialogButtonBox.StandardButton.Ok), not problems, "\n".join(problems))

    @staticmethod
    def _summary(preset, values: dict) -> str:
        from basicam.auxiliaries import AUX_KINDS

        lathe = str(values["layout"]).startswith("lathe")
        key = "grbl_laser" if values["process"] == "laser" and values["post"] == "grbl" else values["post"]
        post, style = mp.post_for(key, lathe), mp.FORMATS[key]
        fitted = [AUX_KINDS.get(kind, kind) for kind in values["aux"]]
        fitted += [text for key, text in (("homing", "Homing switches"), ("probe", "Probe"), ("laser_head", "Laser module")) if values[key]]
        if values["changer"]:
            fitted.append(f"Tool changer ({values['changer']})")
        rows = [("Controller", values["controller"]), ("Tool holder", values["holder"].replace("Split", "Split collet") + (
                '"' if values["holder"].startswith("Split") else "") if values["holder"] else "Choose it in Tool holding"
                 if values["process"] == "mill" else "None"),
                ("Fitted", ", ".join(fitted) or "Nothing extra"), ("G-code format", style.label), ("Format source", style.source),
                ("Header", " ".join(post["header"])), ("Footer", " / ".join(post["footer"]))]
        if not values["spindle_controlled"]:
            rows.insert(2, ("Spindle", "Switched on by hand"))
        if preset.source:
            rows.append(("Machine source", preset.source))
        rows += [("Note", text) for text in (preset.note, style.note) if text]
        return "<br>".join(f"<b>{name}:</b> {escape(str(text))}" for name, text in rows)

    def apply_to(self, machine):
        mp.apply_preset(machine, self.preset(), self.upgrades(), self.entered())
        machine.name = self.name.text().strip() or self.preset().title
        note = self.preset().note
        if note and note not in machine.notes:
            machine.notes = f"{machine.notes}\n{note}".strip()
        return machine


__all__ = ["MachinePresetDialog"]
