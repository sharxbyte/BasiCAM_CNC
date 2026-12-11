"""Headless UI wiring audit for BasiCAM CNC (not bundled).

Run from the project root:
    python tools/ui_audit.py            # static checks
    python tools/ui_audit.py --fire     # also fire every button/action with dialogs stubbed out

Reports controls with no connected signal, empty tool tips, duplicate visible text
in one container, handlers that raise when fired, labels over 40 characters, and
tool tips identical to the label.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
import traceback
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import SIGNAL, QSettings  # noqa: E402
from PySide6.QtGui import QAction, QColor  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QInputDialog,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QWidget,
)

MAX_LABEL = 40

SIGNALS = {
    QPushButton: ("clicked()", "clicked(bool)", "pressed()", "released()", "toggled(bool)"),
    QCheckBox: ("clicked()", "clicked(bool)", "toggled(bool)", "stateChanged(int)", "checkStateChanged(Qt::CheckState)"),
    QComboBox: ("currentIndexChanged(int)", "currentTextChanged(QString)", "activated(int)", "textActivated(QString)"),
    QAbstractSpinBox: ("valueChanged(int)", "valueChanged(double)", "editingFinished()", "textChanged(QString)"),
    QLineEdit: ("returnPressed()", "textChanged(QString)", "editingFinished()", "textEdited(QString)"),
    QTreeWidget: (
        "itemClicked(QTreeWidgetItem*,int)",
        "itemDoubleClicked(QTreeWidgetItem*,int)",
        "currentItemChanged(QTreeWidgetItem*,QTreeWidgetItem*)",
        "itemSelectionChanged()",
        "itemChanged(QTreeWidgetItem*,int)",
        "customContextMenuRequested(QPoint)",
        "itemEntered(QTreeWidgetItem*,int)",
    ),
    QAction: ("triggered()", "triggered(bool)", "toggled(bool)"),
}
INPUT_TYPES = (QComboBox, QAbstractSpinBox, QLineEdit, QCheckBox)


def receivers(obj) -> int:
    total = 0
    for cls, sigs in SIGNALS.items():
        if isinstance(obj, cls):
            for sig in sigs:
                try:
                    total += obj.receivers(SIGNAL(sig))
                except (RuntimeError, TypeError):
                    pass
    return total


def label_of(obj) -> str:
    if isinstance(obj, (QPushButton, QCheckBox, QAction)):
        return obj.text().replace("&", "").strip()
    return ""


def describe(obj) -> str:
    name = obj.objectName() or ""
    text = label_of(obj)
    if isinstance(obj, QLineEdit):
        text = text or obj.placeholderText()
    parent = obj.parent()
    pname = type(parent).__name__ if parent is not None else "-"
    return f"{type(obj).__name__}[{name or text or '?'}] in {pname}"


def collect(window) -> list:
    # only controls of this window, not of dialogs it opened earlier (they stay as children)
    widgets = [w for w in window.findChildren(QWidget) if isinstance(w, tuple(SIGNALS)) and w.window() is window]
    actions = [a for a in window.findChildren(QAction) if not a.isSeparator() and a.text()]
    return widgets + actions


def attribute_ids(window) -> set[int]:
    ids = set()
    for value in vars(window).values():
        if isinstance(value, (QWidget, QAction)):
            ids.add(id(value))
        elif isinstance(value, dict):
            ids.update(id(v) for v in value.values() if isinstance(v, (QWidget, QAction)))
        elif isinstance(value, (list, tuple)):
            ids.update(id(v) for v in value if isinstance(v, (QWidget, QAction)))
    return ids


notes: list[tuple[str, str]] = []

# Reviewed findings that are intentional.
JUSTIFIED = {
    # Display and Import unit toggles both show the current unit; each has its own label beside it.
    ("duplicate-text", "QPushButton[mm] in QFrame"),
    ("duplicate-text", "QPushButton[in] in QFrame"),
}
# v4 Block 10: same label on one screen, different jobs (reviewed): the view toolbar's Grid shows the
# grid; the sketch Snap group's Grid snaps to it. Display / Import units each show the current unit.
SCREEN_JUSTIFIED = {"grid", "mm", "in"}


def _norm_label(text: str) -> str:
    """'Home ($H)' and 'Home', 'Limit-switch test...' and 'Limit-switch test' do the same job."""
    import re

    text = re.sub(r"\(.*?\)", "", text.replace("&", ""))
    return text.replace("…", "").replace("...", "").strip().rstrip(":").casefold()


def _tab_path(widget, window) -> dict[int, int]:
    from PySide6.QtWidgets import QStackedWidget, QTabWidget

    path: dict[int, int] = {}
    w = widget
    while w is not None and w is not window:
        parent = w.parentWidget()
        if isinstance(parent, QStackedWidget) and isinstance(parent.parentWidget(), QTabWidget):
            path[id(parent.parentWidget())] = parent.parentWidget().indexOf(w)
        w = parent
    return path


def _shown(widget, window) -> bool:
    """Visible on its screen (hidden tab pages count as their own screen, hidden tabs never)."""
    from PySide6.QtWidgets import QStackedWidget, QTabWidget

    w = widget
    while w is not None and w is not window:
        parent = w.parentWidget()
        page = isinstance(parent, QStackedWidget) and isinstance(parent.parentWidget(), QTabWidget)
        if page:
            if not parent.parentWidget().isTabVisible(parent.parentWidget().indexOf(w)):
                return False
        elif w.isHidden():
            return False
        w = parent
    return True


def screen_duplicates(window) -> list[tuple[str, str]]:
    """v4 Block 10: two visible controls on one screen that do the same job (same label once
    brackets and dots are ignored) and can be on screen together. A menu item plus one button is
    the convention and is not counted; keyboard shortcuts are not controls."""
    from PySide6.QtWidgets import QCheckBox, QToolButton

    items = []
    for cls in (QPushButton, QToolButton, QCheckBox):
        for widget in window.findChildren(cls):
            if widget.window() is not window or not widget.text().strip() or not _shown(widget, window):
                continue
            label = _norm_label(widget.text())
            if label and label not in SCREEN_JUSTIFIED:
                # v6: the group box title is part of the label ("Feed: 100 %" is not "Spindle: 100 %")
                from PySide6.QtWidgets import QGroupBox

                group = widget.parentWidget()
                while group is not None and not isinstance(group, QGroupBox):
                    group = group.parentWidget()
                if group is not None and group.title().strip():
                    label = f"{_norm_label(group.title())}: {label}"
                items.append((label, widget, _tab_path(widget, window)))
    found = []
    for i, (label, widget, path) in enumerate(items):
        for label2, widget2, path2 in items[i + 1:]:
            if label == label2 and all(path2[k] == v for k, v in path.items() if k in path2):
                found.append(("duplicate-control", f"'{label}': {describe(widget)} and {describe(widget2)}"))
    return found


def why_disabled(widget) -> bool:
    """v12 Block 4: a disabled control, or the disabled box around it, says why (its own tip changes, or a
    banner or label beside it does)."""
    from basicam.ui_tips import disabled_reason

    return bool(disabled_reason(widget))


def static_checks(window) -> list[tuple[str, str]]:
    report: list[tuple[str, str]] = []
    stored = attribute_ids(window)
    seen_text: dict[tuple[int, str], int] = {}
    for obj in collect(window):
        if isinstance(obj, QAction) and obj.menu() is not None:
            continue
        text = label_of(obj)
        wired = receivers(obj) > 0
        checkable = isinstance(obj, QPushButton) and obj.isCheckable()
        if (isinstance(obj, INPUT_TYPES) or checkable) and id(obj) in stored:
            wired = True  # state read on demand by the window
        if isinstance(obj, QLineEdit) and isinstance(obj.parent(), (QComboBox, QAbstractSpinBox)):
            continue  # internal editor of a combo/spin box
        if not wired:
            report.append(("unwired", describe(obj)))
        tip = obj.toolTip().strip()
        if not tip and not isinstance(obj, QAction):  # v12 Block 4: every control has one
            report.append(("no-tooltip", describe(obj)))
        if isinstance(obj, QWidget) and not obj.isEnabled() and not why_disabled(obj):
            report.append(("no-reason", f"{describe(obj)}: disabled without saying why"))
        if text and tip and tip.casefold() == text.casefold() and not isinstance(obj, QAction):
            report.append(("tooltip-equals-label", describe(obj)))
        if len(text) > MAX_LABEL:
            report.append(("long-label", f"{describe(obj)}: {len(text)} chars"))
        if text and isinstance(obj, QWidget) and obj.parent() is not None:
            key = (id(obj.parent()), text.casefold())
            seen_text[key] = seen_text.get(key, 0) + 1
            if seen_text[key] == 2:
                report.append(("duplicate-text", describe(obj)))
    return [item for item in report if item not in JUSTIFIED]


def fire_checks(window) -> list[tuple[str, str]]:
    report: list[tuple[str, str]] = []
    errors: list[str] = []

    def hook(exc_type, exc, tb):
        errors.append("".join(traceback.format_exception_only(exc_type, exc)).strip())

    cancel = QMessageBox.StandardButton.Cancel
    patches = [
        mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No),
        mock.patch.object(QMessageBox, "warning", return_value=cancel),
        mock.patch.object(QMessageBox, "critical", return_value=cancel),
        mock.patch.object(QMessageBox, "information", return_value=QMessageBox.StandardButton.Ok),
        mock.patch.object(QMessageBox, "about", return_value=None),
        mock.patch.object(QMessageBox, "exec", return_value=int(cancel)),
        mock.patch.object(QDialog, "exec", return_value=0),
        mock.patch("PySide6.QtPrintSupport.QPrintDialog.exec", return_value=0),  # has its own exec: opens the real one
        mock.patch.object(QMenu, "exec", return_value=None),
        mock.patch.object(QFileDialog, "getOpenFileName", return_value=("", "")),
        mock.patch("PySide6.QtWidgets.QColorDialog.getColor", return_value=QColor()),
        mock.patch.object(QFileDialog, "getOpenFileNames", return_value=([], "")),
        mock.patch.object(QFileDialog, "getSaveFileName", return_value=("", "")),
        mock.patch.object(QFileDialog, "getExistingDirectory", return_value=""),
        mock.patch.object(QInputDialog, "getText", return_value=("", False)),
        mock.patch.object(QInputDialog, "getDouble", return_value=(0.0, False)),
        mock.patch.object(QInputDialog, "getInt", return_value=(0, False)),
        mock.patch.object(QInputDialog, "getItem", return_value=("", False)),
        mock.patch("PySide6.QtGui.QDesktopServices.openUrl", return_value=True),
    ]
    skip = {"quit", "exit", "close"}
    for p in patches:
        p.start()
    old_hook = sys.excepthook
    sys.excepthook = hook
    try:
        targets = [o for o in collect(window) if isinstance(o, (QPushButton, QAction))]
        for obj in targets:
            text = label_of(obj).casefold()
            if any(word in text for word in skip) or not obj.isEnabled():
                continue
            if isinstance(obj, QAction) and obj.menu() is not None:
                continue
            errors.clear()
            try:
                if isinstance(obj, QAction):
                    obj.trigger()
                    if obj.isCheckable():
                        obj.trigger()
                else:
                    obj.click()
                    if obj.isCheckable():
                        obj.click()
                QApplication.processEvents()
            except Exception as error:  # noqa: BLE001
                errors.append(f"{type(error).__name__}: {error}")
            for message in errors:
                report.append(("handler-raises", f"{describe(obj)}: {message}"))
    finally:
        sys.excepthook = old_hook
        for p in reversed(patches):
            p.stop()
    return report


# v3 Block 5 / 11: the visible commands change with the machine, so each type is audited in turn.
MACHINE_TYPES = (
    ("mill", dict(name="Audit mill", process="mill", layout="gantry3")),
    ("laser", dict(name="Audit laser", process="laser", layout="gantry3")),
    ("lathe", dict(name="Audit lathe", process="lathe", layout="lathe2", controller="grblHAL")),
    ("rotary laser", dict(name="Audit rotary laser", process="rotary_laser", layout="gantry3_rotary", controller="grblHAL")),
)


def load_machine(window, **kw) -> None:
    from basicam.machine_profiles import MachineProfile

    machine = MachineProfile(**kw)
    window.machine_store.save(machine)
    with mock.patch.object(window, "_maybe_ask_job_type"):
        window._set_current_machine(machine.machine_id, load_state=False)
        QApplication.processEvents()


def extra_windows(window) -> list:
    """Windows that are not children until opened: ports, preflight (with its pad), limit-switch test."""
    from basicam.limit_test import LimitSwitchTestDialog
    from basicam.machine_profiles import PreflightDialog
    from basicam.ports_dialog import PortsDialog

    ports = PortsDialog(window, details=lambda: [], test=lambda d, b: "", connect=lambda d, b: None,
                        use_for_machine=lambda d, b: "")
    ports.timer.stop()
    pad = window.make_jog_pad()
    actions = {"home": lambda: None, "unlock": lambda: None, "hold": lambda: None, "kill": lambda: None}
    preflight = PreflightDialog(None, "XYZ", window, pad=pad, actions=actions)
    limits = LimitSwitchTestDialog(window, axes="XYZ", settings={5: 0}, firmware="grbl", send_setting=lambda line: None)
    from basicam.ui_tips import fill_tips

    for dialog in (ports, preflight, limits):
        fill_tips(dialog)  # what the application-wide filter does when a window opens
    return [ports, preflight, limits]


def run(fire: bool = False) -> list[tuple[str, str]]:
    app = QApplication.instance() or QApplication([])
    import pyvista as pv

    pv.OFF_SCREEN = True
    from basicam import app as app_module

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        path = str(Path(tmp) / "settings.ini")

        def factory(*_a, **_k):
            return QSettings(path, QSettings.Format.IniFormat)

        # The audit never touches real hardware: no serial ports are listed and none can be opened.
        def no_port(*_a, **_k):
            raise OSError("ui_audit: serial ports are disabled")

        with mock.patch.object(app_module, "QSettings", side_effect=factory), mock.patch.dict(
            os.environ, {"LOCALAPPDATA": tmp}
        ), mock.patch("basicam.machine.list_ports.comports", return_value=[]),                 mock.patch("basicam.machine.serial.Serial", side_effect=no_port), \
                mock.patch("basicam.app.open_controller", side_effect=no_port), \
                mock.patch("basicam.connection_keeper.open_controller", side_effect=no_port):
            report: list[tuple[str, str]] = []
            # each pass gets a fresh window: firing changes the workspace (adds setups, deletes operations)
            for label, kw in (("", None),) + MACHINE_TYPES:
                window = app_module.BasiCAMWindow()
                try:
                    if kw is not None:
                        load_machine(window, **kw)
                    found = static_checks(window)
                    for mode in ("design", "machine"):  # v4 Block 10: every screen in both modes
                        window.set_ui_mode(mode)
                        found += [(kind, f"[{mode} mode] {detail}") for kind, detail in screen_duplicates(window)]
                    window.set_ui_mode("design")
                    found += setup_mode_checks(window)  # v5 Block 4
                    if kw is None:  # v4 Block 12: the light theme too
                        window.theme_toggle.setChecked(True)
                        found += [(kind, f"[light] {detail}") for kind, detail in static_checks(window)]
                        window.theme_toggle.setChecked(False)
                        from PySide6.QtCore import QCoreApplication, QEvent

                        def flush():  # rebuilt rows: let the replaced widgets go before counting
                            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

                        for vision in ("deuteranopia", "protanopia"):  # v6 Block 5: accessibility passes
                            window.set_vision_mode(vision)
                            flush()
                            found += [(kind, f"[{vision}] {detail}") for kind, detail in static_checks(window)]
                        window.set_vision_mode("normal")
                        window.large_text_action.setChecked(True)
                        flush()
                        found += [(kind, f"[large text] {detail}") for kind, detail in static_checks(window)]
                        window.large_text_action.setChecked(False)
                    if fire:
                        found += fire_checks(window)
                    if kw is None:
                        for dialog in extra_windows(window):
                            found += [(kind, f"[{dialog.windowTitle()}] {detail}")
                                      for kind, detail in static_checks(dialog) + screen_duplicates(dialog)]
                            if fire:
                                found += [(kind, f"[{dialog.windowTitle()}] {detail}") for kind, detail in fire_checks(dialog)]
                            dialog.close()
                    report += [(kind, f"[{label}] {detail}" if label else detail) for kind, detail in found]
                finally:
                    window.terminal_core.close()
                    window.plotter.close()
                    window.close()
                    app.processEvents()
    return report


def setup_mode_checks(window) -> list[tuple[str, str]]:
    """v5 Block 4: Setup mode shows no KILL, no terminal and no machine command; with a job running in
    the background it shows the KILL and the terminal (and still no machine command)."""
    from basicam import ui_visibility

    found: list[tuple[str, str]] = []

    def machine_commands_visible() -> list[str]:
        return [name for name, action in window.command_actions.items()
                if action.isVisible() and ui_visibility.command_mode(name) == "machine"]

    if not window.kill_dock.isHidden():
        found.append(("setup-mode", "KILL is visible in Setup mode with no job running"))
    if not window.terminal.isHidden():
        found.append(("setup-mode", "the terminal is visible in Setup mode with no job running"))
    for name in machine_commands_visible():
        found.append(("setup-mode", f"machine command '{name}' is visible in Setup mode"))
    window.background_job, window.program_running = True, True
    try:
        window._show_kill_and_terminal_for_mode()
        if window.kill_dock.isHidden() or window.terminal.isHidden():
            found.append(("setup-mode", "KILL / terminal hidden while a job runs in the background"))
        for name in machine_commands_visible():
            found.append(("setup-mode", f"machine command '{name}' is visible with a background job"))
    finally:
        window.background_job, window.program_running = False, False
        window._show_kill_and_terminal_for_mode()
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--fire", action="store_true", help="fire every button and action with dialogs stubbed")
    parser.add_argument("--notes", action="store_true", help="also list controls without a tool tip")
    args = parser.parse_args()
    report = run(fire=args.fire)
    counts: dict[str, int] = {}
    for kind, detail in report:
        counts[kind] = counts.get(kind, 0) + 1
        print(f"{kind:<22} {detail}")
    print("-" * 60)
    print("clean" if not report else ", ".join(f"{k}: {v}" for k, v in sorted(counts.items())))
    if notes:
        print(f"note: {len(notes)} controls have no tool tip (fine if self-explanatory; --notes lists them)")
        if "--notes" in sys.argv:
            for kind, detail in notes:
                print(f"{kind:<22} {detail}")
    return 1 if report else 0


if __name__ == "__main__":
    raise SystemExit(main())
