"""Background jobs (v5 Block 2): the dialogs and the pure helpers behind them.

- Leaving Machine mode while an operation stack runs asks: keep it running in the background (with a
  warning to monitor the machine closely), pause it (spindle off, tool retracted), or stay.
- Opening a file while a job runs in the background asks: open it as a new workflow in another viewport
  tab, or add it to the current setup table as a new instance in which the running job is a locked
  KEEP OUT body (absolute in the workspace) and the new parts are placed relative to it.
"""
from __future__ import annotations

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QPushButton, QVBoxLayout

PAUSE_RETRACT_DEFAULT_MM = 5.0
NEW_PART_GAP_MM = 10.0  # gap between the running job's KEEP OUT and the first new part

BACKGROUND_WARNING = (
    "The machine will keep running the current operation stack while you work in Setup mode.\n\n"
    "Monitor it closely: stay at the machine with the physical E-stop within reach. KILL and the console stay "
    "visible at the bottom right until the job ends."
)


class LeaveMachineModeDialog(QDialog):
    """Keep running in the background / Pause the job / Cancel (the default)."""

    def __init__(self, job_label: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("A job is running")
        self.choice = "cancel"
        layout = QVBoxLayout(self)
        heading = QLabel(f"<b>{job_label or 'A program'} is running.</b>")
        layout.addWidget(heading)
        warning = QLabel(BACKGROUND_WARNING)
        warning.setWordWrap(True)
        warning.setObjectName("warningText")
        layout.addWidget(warning)
        buttons = QDialogButtonBox()
        self.background_button = QPushButton("Keep running in the background")
        self.pause_button = QPushButton("Pause the job")
        self.pause_button.setToolTip("Feed hold, spindle off, then the tool lifts by the machine's pause retract.")
        self.cancel_button = QPushButton("Cancel")
        for button in (self.background_button, self.pause_button):
            button.setAutoDefault(False)
            button.setDefault(False)
        self.cancel_button.setDefault(True)  # Enter never starts an unattended background run
        buttons.addButton(self.background_button, QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(self.pause_button, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(self.cancel_button, QDialogButtonBox.ButtonRole.RejectRole)
        self.background_button.clicked.connect(lambda: self._choose("background"))
        self.pause_button.clicked.connect(lambda: self._choose("pause"))
        self.cancel_button.clicked.connect(lambda: self._choose("cancel"))
        layout.addWidget(buttons)

    def _choose(self, choice: str) -> None:
        self.choice = choice
        (self.reject if choice == "cancel" else self.accept)()


class OpenDuringJobDialog(QDialog):
    """New workflow in a new viewport tab / new instance in the current setup table / Cancel."""

    def __init__(self, file_label: str, instance_allowed: bool = True, instance_reason: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Open while a job runs")
        self.choice = "cancel"
        layout = QVBoxLayout(self)
        text = QLabel(f"A job is running in the background. How should {file_label} be opened?\n"
                      "The running job, its preview and progress are not changed either way.")
        text.setWordWrap(True)
        layout.addWidget(text)
        self.tab_button = QPushButton("New workflow in a new viewport tab")
        self.instance_button = QPushButton("Add to the current setup table (new instance)")
        self.instance_button.setToolTip(
            "A new setup in this workflow: the running job becomes a locked KEEP OUT at its place on the machine, "
            "and the new parts are placed beside it.")
        self.instance_button.setEnabled(instance_allowed)
        self.instance_reason = QLabel(instance_reason)
        self.instance_reason.setObjectName("mutedText")
        self.instance_reason.setWordWrap(True)
        self.instance_reason.setVisible(bool(instance_reason) and not instance_allowed)
        cancel = QPushButton("Cancel")
        for button, choice in ((self.tab_button, "tab"), (self.instance_button, "instance"), (cancel, "cancel")):
            button.setAutoDefault(False)
            button.clicked.connect(lambda _c=False, c=choice: self._choose(c))
            layout.addWidget(button)
            if button is self.instance_button:
                layout.addWidget(self.instance_reason)

    def _choose(self, choice: str) -> None:
        self.choice = choice
        (self.reject if choice == "cancel" else self.accept)()


def bounds_union(bounds_list) -> tuple[float, float, float, float, float, float] | None:
    """Union of pyvista-style bounds (xmin, xmax, ymin, ymax, zmin, zmax)."""
    boxes = [tuple(float(v) for v in b) for b in bounds_list if b is not None]
    if not boxes:
        return None
    return (min(b[0] for b in boxes), max(b[1] for b in boxes), min(b[2] for b in boxes),
            max(b[3] for b in boxes), min(b[4] for b in boxes), max(b[5] for b in boxes))


def placement_beside(keep_out_bounds, new_bounds, travel_xy=None, gap: float = NEW_PART_GAP_MM) -> tuple[float, float]:
    """XY shift that puts ``new_bounds`` beside the KEEP OUT: to its right (+X) if that fits the travel,
    otherwise behind it (+Y); both in the same (work) coordinates."""
    kx0, kx1, ky0, ky1 = keep_out_bounds[0], keep_out_bounds[1], keep_out_bounds[2], keep_out_bounds[3]
    nx0, nx1, ny0, ny1 = new_bounds[0], new_bounds[1], new_bounds[2], new_bounds[3]
    right = (kx1 + gap - nx0, ky0 - ny0)
    if travel_xy is None or kx1 + gap + (nx1 - nx0) <= travel_xy[0]:
        return right
    return (kx0 - nx0, ky1 + gap - ny0)
