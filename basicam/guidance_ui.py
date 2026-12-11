"""Guidance in the window (v12 Blocks 3 and 4): experience modes, the step-by-step panel, the empty-workspace
hint, and why a control cannot be used yet, in its tool tip and beside it."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QFrame, QGridLayout, QLabel, QMessageBox, QPushButton, QToolButton, QVBoxLayout, QWidget

from basicam import experience

EMPTY_HINT = "Import a part (Ctrl+O), start a Sketch, or add Text to begin"
COLLAPSED_KEY = "ui/steps_collapsed"


class WhyDisabled(QObject):
    """Keeps a control's tool tip (and the label beside it) saying why it is off and how to turn it on."""

    def __init__(self, control, reason, label: QLabel | None = None) -> None:
        super().__init__(control)
        self.control, self.reason, self.label = control, reason, label
        self.tip = self._shown = control.toolTip()
        if isinstance(control, QAction):
            control.changed.connect(self.refresh)
        else:
            control.installEventFilter(self)
        self._busy = False
        self.refresh()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 (Qt API)
        if event.type() == QEvent.Type.EnabledChange:
            self.refresh()
        return False

    def refresh(self) -> None:
        if self._busy:
            return
        self._busy = True
        try:
            if self.control.toolTip() != self._shown:
                self.tip = self.control.toolTip()  # another part of the program gave it a new tip
            off = not self.control.isEnabled()
            why = (self.reason() if callable(self.reason) else self.reason) if off else ""
            self.control.setProperty("whyDisabled", why)
            # tr() works on whole texts, so each sentence is one text of its own
            from basicam.localization import tr

            self.control.setToolTip(f"{tr(self.tip)}\n{tr(why)}".strip() if why else self.tip)
            self._shown = self.control.toolTip()
            if self.label is not None:
                self.label.setText(why)
                self.label.setVisible(bool(why))
        finally:
            self._busy = False


def muted_label(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setObjectName("mutedText")
    label.setWordWrap(True)
    label.setVisible(bool(text))
    return label


class StepPanel(QFrame):
    """Import / Draw / Text > Tool and depth > Preview > Connect and run. Click the title to fold it."""

    def __init__(self, window) -> None:
        super().__init__(window)
        self.window_ = window
        self.setObjectName("stepPanel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.title = QToolButton()
        self.title.setText("STEP BY STEP")
        self.title.setObjectName("sectionToggle")
        self.title.setCheckable(True)
        self.title.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.title.setAutoRaise(True)
        self.title.setToolTip("Show or fold the step-by-step guide.")
        self.title.toggled.connect(self._fold)
        layout.addWidget(self.title)
        self.body = QWidget()
        body = QVBoxLayout(self.body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(4)
        buttons = {
            "shape": (("Import", "Add a part file (STEP, STL, DXF, ...).", window.import_part),
                      ("Draw", "Start a sketch on the work plane.", window.start_guided_sketch),
                      ("Text", "Add text in any installed font.", window.open_text_tool)),
            "cut": (("Tool and depth", "Open the Operations tab: what to cut, the tool, the depth.",
                     lambda: window.show_workflow_tab("Operations")),),
            "preview": (("Show toolpath", "Draw the toolpaths of all operations in the viewport.", window.guided_preview),),
            "run": (("Go to the machine", "Open Machine mode: connect, preflight, part zero, start.",
                     lambda: window.set_ui_mode("machine")),),
        }
        self.headings: dict[str, QLabel] = {}
        self.buttons: dict[str, list[QPushButton]] = {}
        for key, heading, about in experience.STEPS:
            label = QLabel(heading)
            label.setObjectName("stepHeading")
            body.addWidget(label)
            self.headings[key] = label
            hint = muted_label(about)
            hint.setVisible(True)
            body.addWidget(hint)
            row = QGridLayout()  # two beside each other: the panel stays narrow
            row.setSpacing(4)
            self.buttons[key] = []
            for text, tip, slot in buttons[key]:
                button = QPushButton(text)
                button.setToolTip(tip)
                button.clicked.connect(lambda _checked=False, s=slot: s())
                at = len(self.buttons[key])
                row.addWidget(button, at // 2, at % 2, 1, 2 if at % 2 == 0 and at == len(buttons[key]) - 1 else 1)
                self.buttons[key].append(button)
            body.addLayout(row)
        layout.addWidget(self.body)
        folded = window.settings.value(COLLAPSED_KEY, False, type=bool)
        self.title.setChecked(not folded)
        self._fold(not folded)

    def _fold(self, shown: bool) -> None:
        self.body.setVisible(shown)
        self.title.setArrowType(Qt.ArrowType.DownArrow if shown else Qt.ArrowType.RightArrow)
        self.window_.settings.setValue(COLLAPSED_KEY, not shown)

    def show_step(self, current: str) -> None:
        for key, label in self.headings.items():
            font = label.font()
            font.setBold(key == current)
            label.setFont(font)
            label.setProperty("currentStep", key == current)
            for button in self.buttons[key]:
                name = "primaryButton" if key == current else ""
                if button.objectName() != name:
                    button.setObjectName(name)
                    button.style().unpolish(button)
                    button.style().polish(button)


class GuidanceMixin:
    """Mixed into the main window (``self`` is the window)."""

    # ---------------------------------------------------------------- experience mode
    def set_experience_mode(self, mode: str, confirm: bool = True) -> bool:
        """Switch the mode; Advanced asks once, each time it is switched on. False when cancelled."""
        if mode == experience.ADVANCED and not self.safety.advanced_mode and confirm:
            answer = QMessageBox.warning(
                self, "Advanced mode", experience.ADVANCED_WARNING,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel)
            if answer != QMessageBox.StandardButton.Yes:
                return False
        self.safety.set_mode(mode, acknowledged=True)
        self.terminal_core.log("info", f"Experience mode: {experience.LABELS[self.safety.mode]}.")
        self.apply_experience_mode()
        return True

    def apply_experience_mode(self) -> None:
        beginner = self.safety.beginner_mode
        if hasattr(self, "keyboard_confirm_action"):
            self.keyboard_confirm_action.setEnabled(not beginner)
            self.keyboard_confirm_action.setChecked(self.extra_keyboard_confirm)
        self._refresh_advanced_gcode_action()
        self._apply_machine_visibility()
        self._apply_recommended_defaults()
        self.refresh_guidance()

    def _beginner_hides(self, name: str) -> bool:
        return self.safety.beginner_mode and name in experience.BEGINNER_HIDDEN_COMMANDS

    def _apply_beginner_widgets(self) -> None:
        """Runs at the end of ``_apply_machine_visibility``: hides only, the machine rules show."""
        beginner = self.safety.beginner_mode
        editor = getattr(self, "advanced_editor_button", None)
        if editor is not None:
            editor.setVisible(not beginner)
        if beginner:
            for name in experience.BEGINNER_HIDDEN_WIDGETS:
                widget = getattr(self, name, None)
                if widget is not None:
                    widget.setVisible(False)
            tabs = getattr(self, "machine_tabs", None)
            if tabs is not None:
                for index in range(tabs.count()):
                    if tabs.tabText(index) in experience.BEGINNER_HIDDEN_PANELS:
                        tabs.setTabVisible(index, False)

    # ---------------------------------------------------------------- step-by-step panel and hint
    def _install_guidance(self) -> None:
        self.step_panel = StepPanel(self)
        self.project_panel.layout().insertWidget(0, self.step_panel)
        self.empty_hint = QLabel(EMPTY_HINT, self.plotter.interactor)
        self.empty_hint.setObjectName("emptyHint")
        self.empty_hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_hint.setWordWrap(True)
        self._guided_previewed = False
        self._explain_disabled_controls()

    def _explain_disabled_controls(self) -> None:
        add = "Add an operation first (Operations tab)."
        sketch = "Start or open a sketch first (New sketch)."
        for name, reason, beside in (
            ("export_button", add, True), ("generate_action", add, False),
            ("undo_action", "Nothing to undo yet.", False), ("redo_action", "Nothing to redo.", False),
            ("advanced_gcode_action", self._why_no_advanced_gcode, False),
            ("advanced_editor_button", self._why_no_advanced_gcode, True),
            ("keyboard_confirm_action", "Always on in Beginner mode (Options > Preferences).", False),
            ("through_toggle", "Choose a display mode that shows hidden geometry first, such as Wireframe or Transparent.", False),
            ("peck_depth", "Turn on Peck drilling first.", False),
            ("sketch_tools_box", sketch, False), ("sketch_options_box", sketch, False), ("sketch_dimension_box", sketch, False),
            ("main_kill_button", "Connect the machine first (Machine mode). Use the physical E-stop in an emergency.", False),
            ("stop_program_button", "No program is running.", False),
            ("single_block_button", "Only while a program waits after a block (Single block on).", False),
            ("revert_sketch_btn", "There is no earlier version of this sketch to return to.", False),
        ):
            control = getattr(self, name, None)
            if control is None:
                continue
            label = None
            if beside:
                label = muted_label()
                parent = control.parentWidget().layout()
                parent.insertWidget(parent.indexOf(control) + 1, label)
            setattr(self, f"_why_{name}", WhyDisabled(control, reason, label))

    def _why_no_advanced_gcode(self) -> str:
        if self.safety.beginner_mode:
            return "Not available in Beginner mode. Choose Standard or Advanced in Options > Preferences."
        return "Turn on Advanced G-code mode in Options > Settings > Advanced."

    def workspace_is_empty(self) -> bool:
        return not (self.parts or self.sketch_entities or self.active_sketch_id
                    or getattr(self, "pending_sketch_points", None))

    def refresh_guidance(self) -> None:
        """After every scene rebuild: the hint shows on an empty workspace only; the panel marks the next step."""
        hint = getattr(self, "empty_hint", None)
        if hint is None:
            return
        empty = self.workspace_is_empty()
        hint.setVisible(empty and getattr(self, "ui_mode", "design") == "design" and not self.sketch_mode.isChecked())
        self._position_empty_hint()
        self.step_panel.setVisible(self.safety.beginner_mode)
        if not self._has_any_operations():
            self._guided_previewed = False
        self.step_panel.show_step(experience.current_step(not empty, self._has_any_operations(), self._guided_previewed))

    def _position_empty_hint(self) -> None:
        hint = getattr(self, "empty_hint", None)
        if hint is None:
            return
        area = self.plotter.interactor
        width = max(120, min(460, area.width() - 40))
        hint.setFixedWidth(width)
        height = hint.heightForWidth(width)
        if height <= 0:
            height = hint.sizeHint().height()
        hint.setFixedHeight(height)
        hint.move((area.width() - width) // 2, max(8, area.height() - height - 28))
        hint.raise_()

    # ---------------------------------------------------------------- what the steps do
    def show_workflow_tab(self, title: str) -> None:
        self.set_ui_mode("design")
        self.cam_tabs_dock.show()
        for index in range(self.cam_tabs.count()):
            if self.cam_tabs.tabText(index) == title:
                self.cam_tabs.setCurrentIndex(index)
                self.cam_tabs_dock.raise_()
                return

    def start_guided_sketch(self) -> None:
        self.show_workflow_tab("Sketch")
        if not self.sketch_mode.isChecked():
            self.sketch_mode.click()

    def guided_preview(self) -> None:
        if not self._has_any_operations():
            QMessageBox.information(self, "Preview", "There is nothing to preview yet. Add an operation first (Operations tab).")
            self.show_workflow_tab("Operations")
            return
        self.show_workflow_tab("Preview && G-code")
        self.render_toolpath_preview()
        self._guided_previewed = True
        self.refresh_guidance()


__all__ = ["EMPTY_HINT", "GuidanceMixin", "StepPanel", "WhyDisabled", "muted_label"]
