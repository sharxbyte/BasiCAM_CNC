"""v10 Block 11: first-run setup wizard (replaces the "Are you a new user?" question).

1. Light or dark mode, applied as soon as it is picked.
2. Beginner, Standard or Advanced (v12 Block 3).
3. "Set up your primary machine?": opens Machine setup (or the machine inventory when there is no machine yet);
   it can be skipped and done later.
Shown once; Help > Run first-time setup again shows it again. Old installs that answered the new-user question
with "Don't ask again" keep their answer and do not see the wizard.
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from basicam import experience
from basicam.safety import FIRST_RUN_DONT_ASK_KEY, SafetyGates, _as_bool

WIZARD_DONE_KEY = "first_run/wizard_done"
THEME_KEY = "view/theme"


def migrate_first_run(settings) -> None:
    """An install that already answered the old new-user question (Don't ask again) is set up."""
    if settings.value(WIZARD_DONE_KEY, None) is None and _as_bool(settings.value(FIRST_RUN_DONT_ASK_KEY, False)):
        settings.setValue(WIZARD_DONE_KEY, True)


def should_show_first_run_wizard(settings) -> bool:
    migrate_first_run(settings)
    return not _as_bool(settings.value(WIZARD_DONE_KEY, False))


def apply_first_run_answers(settings, theme: str, mode: str) -> None:
    """``mode``: an experience mode; the wizard has shown the Advanced warning."""
    settings.setValue(THEME_KEY, "light" if str(theme).casefold() == "light" else "dark")
    SafetyGates(settings).set_mode(mode, acknowledged=True)
    settings.setValue(WIZARD_DONE_KEY, True)
    settings.setValue(FIRST_RUN_DONT_ASK_KEY, True)  # the old question is never asked again


class FirstRunWizard(QDialog):
    """Three short pages; Finish saves the answers. Closing it early marks nothing as done."""

    def __init__(self, settings, parent=None, apply_theme=None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.apply_theme = apply_theme
        self.setWindowTitle("Welcome to BasiCAM CNC")
        self.setup_machine = False
        layout = QVBoxLayout(self)
        self.pages = QStackedWidget()
        layout.addWidget(self.pages, 1)

        # 1. theme
        page = QWidget()
        col = QVBoxLayout(page)
        col.addWidget(QLabel("Light or dark mode?"))
        self.dark_radio = QRadioButton("Dark")
        self.light_radio = QRadioButton("Light")
        group = QButtonGroup(page)
        group.addButton(self.dark_radio)
        group.addButton(self.light_radio)
        current = str(settings.value(THEME_KEY, "dark") or "dark").casefold()
        (self.light_radio if current == "light" else self.dark_radio).setChecked(True)
        self.light_radio.toggled.connect(self._theme_picked)
        col.addWidget(self.dark_radio)
        col.addWidget(self.light_radio)
        terms = QLabel(
            "BasiCAM CNC is free for hobby and commercial use (GPL-3.0-or-later). It comes with no "
            "warranty: you use it at your own risk and must check every toolpath before running it. "
            "See Help > Terms of Use and License."
        )
        terms.setWordWrap(True)
        terms.setObjectName("firstRunTerms")
        col.addWidget(terms)
        col.addStretch(1)
        self.pages.addWidget(page)

        # 2. experience mode
        page = QWidget()
        col = QVBoxLayout(page)
        col.addWidget(QLabel("How much experience do you have?"))
        group = QButtonGroup(page)
        self.mode_radios: dict[str, QRadioButton] = {}
        current_mode = SafetyGates(settings).mode
        for mode in experience.MODES:
            radio = QRadioButton(experience.LABELS[mode])
            radio.setToolTip(experience.ABOUT[mode])
            radio.setChecked(mode == current_mode)
            group.addButton(radio)
            col.addWidget(radio)
            about = QLabel(experience.ABOUT[mode])
            about.setObjectName("mutedText")
            about.setWordWrap(True)
            col.addWidget(about)
            self.mode_radios[mode] = radio
        info = QLabel("Machine control is available in every mode. Change the mode later in Options > Preferences.")
        info.setWordWrap(True)
        col.addWidget(info)
        col.addStretch(1)
        self.pages.addWidget(page)

        # 3. machine
        page = QWidget()
        col = QVBoxLayout(page)
        col.addWidget(QLabel("Set up your primary machine?"))
        info = QLabel(
            "Machine setup covers the model, features and auxiliaries, work area, tool holder and tool inventory, "
            "hard and soft limits and indexed tool holders. You can skip this and do it later from Machine > "
            "Machine setup."
        )
        info.setWordWrap(True)
        col.addWidget(info)
        self.machine_yes = QRadioButton("Set it up now")
        self.machine_later = QRadioButton("Later")
        group = QButtonGroup(page)
        group.addButton(self.machine_yes)
        group.addButton(self.machine_later)
        self.machine_yes.setChecked(True)
        col.addWidget(self.machine_yes)
        col.addWidget(self.machine_later)
        col.addStretch(1)
        self.pages.addWidget(page)

        row = QHBoxLayout()
        self.step_label = QLabel()
        row.addWidget(self.step_label)
        row.addStretch(1)
        self.back_button = QPushButton("Back")
        self.back_button.clicked.connect(lambda: self.go(self.pages.currentIndex() - 1))
        self.next_button = QPushButton("Next")
        self.next_button.clicked.connect(self._next)
        row.addWidget(self.back_button)
        row.addWidget(self.next_button)
        layout.addLayout(row)
        self.go(0)

    def _theme_picked(self, *_args) -> None:
        theme = "light" if self.light_radio.isChecked() else "dark"
        self.settings.setValue(THEME_KEY, theme)
        if self.apply_theme is not None:
            self.apply_theme(theme)

    def go(self, index: int) -> None:
        index = max(0, min(self.pages.count() - 1, int(index)))
        self.pages.setCurrentIndex(index)
        self.step_label.setText(f"Step {index + 1} of {self.pages.count()}")
        self.back_button.setEnabled(index > 0)
        self.next_button.setText("Finish" if index == self.pages.count() - 1 else "Next")

    def _next(self) -> None:
        if self.pages.currentIndex() == 1 and not self._mode_confirmed():
            return
        if self.pages.currentIndex() < self.pages.count() - 1:
            self.go(self.pages.currentIndex() + 1)
            return
        self.finish()

    @property
    def mode(self) -> str:
        return next(m for m, radio in self.mode_radios.items() if radio.isChecked())

    def _mode_confirmed(self) -> bool:
        """Advanced has one warning; declining it goes back to Standard and stays on the page."""
        if self.mode != experience.ADVANCED or SafetyGates(self.settings).advanced_mode:
            return True
        buttons = QMessageBox.StandardButton
        if QMessageBox.warning(self, "Advanced mode", experience.ADVANCED_WARNING, buttons.Yes | buttons.Cancel,
                               buttons.Cancel) == buttons.Yes:
            return True
        self.mode_radios[experience.STANDARD].setChecked(True)
        return False

    def finish(self) -> None:
        self.setup_machine = self.machine_yes.isChecked()
        apply_first_run_answers(self.settings, "light" if self.light_radio.isChecked() else "dark",
                                self.mode)
        self.accept()
