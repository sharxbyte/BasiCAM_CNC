"""Safety gate registry, Settings > Advanced dialog and the first-run dialog.

`SafetyGates.allows(key)` is the only way code asks whether a rule may be broken.
Every gate defaults OFF. Hard limits, keep-out zones, collision alarms and
generation from under-defined sketches are not gates: `allows` is always False
for them, whatever is stored in the settings.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from basicam.experience import ADVANCED, BEGINNER, MODES, STANDARD
from basicam.mesh_solid import MESH_TOLERANCE_MM


@dataclass(frozen=True)
class SafetyRule:
    key: str
    title: str
    warning: str


SAFETY_RULES: tuple[SafetyRule, ...] = (
    SafetyRule(
        "speed_multiplier_over_limit",
        "Allow speed multiplier above 200%",
        "Scales feed words beyond GRBL's own 200% override, up to 10x, clamped to the machine's "
        "maximum rate. Faster than tested feeds can break tools, ruin the part or injure the operator.",
    ),
    SafetyRule(
        "generate_oversize_part",
        "Allow G-code for a part larger than the workspace",
        "Generates code for a part that exceeds the machine travel in all three dimensions. "
        "Moves may run into the frame or limit switches.",
    ),
    SafetyRule(
        "release_soft_limits",
        "Allow releasing soft limits or margins under 5 mm",
        "Lets an axis soft limit be switched off or set closer than 5 mm to the hard limit. "
        "The machine can then reach its mechanical end stops.",
    ),
    SafetyRule(
        "laser_test_fire",
        "Allow laser Test fire",
        "Fires the laser for a moment at low power to check alignment. Wear the correct laser safety "
        "glasses, close the enclosure and keep hands and reflective objects out of the beam.",
    ),
    SafetyRule(
        "advanced_gcode_mode",
        "Enable Advanced G-code mode",
        "Enables the Advanced G-code editor, resume-from-line and live edits. Edited code is "
        "your responsibility; a wrong edit can crash the machine.",
    ),
)

RULES_BY_KEY: dict[str, SafetyRule] = {rule.key: rule for rule in SAFETY_RULES}

# Not gates: nothing may switch these off.
NEVER_OVERRIDABLE: frozenset[str] = frozenset(
    {"hard_limits", "keep_out_zones", "collision_alarms", "generate_from_underdefined_sketch"}
)

MODE_KEY = "ui/experience_mode"
BEGINNER_KEY = "ui/beginner_mode"  # up to 1.7: read once, then kept in step for older versions
MESH_TOLERANCE_KEY = "import/mesh_tolerance_mm"
FIRST_RUN_DONT_ASK_KEY = "first_run/dont_ask_again"


def _as_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


class SafetyGates:
    """Reads and writes gate state in QSettings under `safety/<key>`."""

    def __init__(self, settings) -> None:
        self.settings = settings

    # --- experience mode -------------------------------------------------
    @property
    def mode(self) -> str:
        """'beginner', 'standard' or 'advanced'; installs up to 1.7 only know beginner mode on or off."""
        mode = str(self.settings.value(MODE_KEY, "") or "").casefold()
        if mode in MODES:
            return mode
        return BEGINNER if _as_bool(self.settings.value(BEGINNER_KEY, False)) else STANDARD

    def set_mode(self, mode: str, acknowledged: bool = False) -> str:
        """Advanced needs its warning acknowledged. Leaving Advanced, or choosing Beginner, switches every
        override off: the ones set in Advanced never had their own warning read. Returns the mode now set."""
        mode = mode if mode in MODES else STANDARD
        previous = self.mode
        if mode == ADVANCED and previous != ADVANCED and not acknowledged:
            return previous
        if mode == BEGINNER or (previous == ADVANCED and mode != ADVANCED):
            self.reset_all()
        self.settings.setValue(MODE_KEY, mode)
        self.settings.setValue(BEGINNER_KEY, mode == BEGINNER)
        return mode

    @property
    def beginner_mode(self) -> bool:
        return self.mode == BEGINNER

    @property
    def advanced_mode(self) -> bool:
        return self.mode == ADVANCED

    def set_beginner_mode(self, enabled: bool) -> None:
        if enabled != self.beginner_mode or not enabled:
            self.set_mode(BEGINNER if enabled else (STANDARD if self.beginner_mode else self.mode))
        elif enabled:
            self.reset_all()

    # --- gates -----------------------------------------------------------
    def allows(self, key: str) -> bool:
        """True only for a known gate that the user switched on (never in Beginner mode)."""
        if key in NEVER_OVERRIDABLE or key not in RULES_BY_KEY:
            return False
        if self.beginner_mode:
            return False
        return _as_bool(self.settings.value(f"safety/{key}", False))

    def set_allowed(self, key: str, enabled: bool, acknowledged: bool = False) -> bool:
        """Switch a gate. Turning one on needs its warning acknowledged (in Advanced mode the warning of the
        mode covers it); returns the new state."""
        if key in NEVER_OVERRIDABLE or key not in RULES_BY_KEY:
            return False
        if enabled and (self.beginner_mode or not (acknowledged or self.advanced_mode)):
            return self.allows(key)
        self.settings.setValue(f"safety/{key}", bool(enabled))
        return self.allows(key)

    def reset_all(self) -> None:
        for rule in SAFETY_RULES:
            self.settings.setValue(f"safety/{rule.key}", False)

    def states(self) -> dict[str, bool]:
        return {rule.key: self.allows(rule.key) for rule in SAFETY_RULES}


def should_show_first_run(settings) -> bool:
    return not _as_bool(settings.value(FIRST_RUN_DONT_ASK_KEY, False))


def apply_first_run_answer(settings, new_user: bool, dont_ask_again: bool) -> None:
    SafetyGates(settings).set_beginner_mode(bool(new_user))
    if dont_ask_again:
        settings.setValue(FIRST_RUN_DONT_ASK_KEY, True)


def mesh_tolerance_setting(settings) -> float:
    """How far a solid made from an STL may be from the mesh (mm)."""
    try:
        value = float(settings.value(MESH_TOLERANCE_KEY, MESH_TOLERANCE_MM))
    except (TypeError, ValueError):
        return MESH_TOLERANCE_MM
    return min(max(value, 0.0), MESH_TOLERANCE_MM)


class AdvancedSettingsDialog(QDialog):
    """One checkbox per gate, each with its warning and an acknowledgement box."""

    def __init__(self, gates: SafetyGates, parent=None) -> None:
        super().__init__(parent)
        self.gates = gates
        self.setWindowTitle("Settings > Advanced")
        self.gate_boxes: dict[str, QCheckBox] = {}
        self.ack_boxes: dict[str, QCheckBox] = {}
        layout = QVBoxLayout(self)
        intro = QLabel("These switches allow rules to be broken. Each starts off" + (
            "." if gates.advanced_mode else " and needs its warning acknowledged."))
        intro.setWordWrap(True)
        layout.addWidget(intro)
        for rule in SAFETY_RULES:
            group = QGroupBox(rule.title)
            box_layout = QVBoxLayout(group)
            warning = QLabel(rule.warning)
            warning.setWordWrap(True)
            box_layout.addWidget(warning)
            ack = QCheckBox("I have read this warning and accept the risk")
            ack.setToolTip("Required before this override can be switched on.")
            gate = QCheckBox("Enable")
            gate.setToolTip(rule.warning)
            on = gates.allows(rule.key)
            ack.setChecked(on)
            gate.setChecked(on)
            gate.setEnabled(on or gates.advanced_mode)
            ack.setVisible(not gates.advanced_mode)
            ack.toggled.connect(lambda checked, g=gate: self._ack_changed(g, checked))
            box_layout.addWidget(ack)
            box_layout.addWidget(gate)
            self.gate_boxes[rule.key] = gate
            self.ack_boxes[rule.key] = ack
            layout.addWidget(group)
        not_gates = QLabel(
            "Never overridable: hard limits, keep-out zones, collision alarms, and code from under-defined sketches."
        )
        not_gates.setWordWrap(True)
        layout.addWidget(not_gates)
        precision = QGroupBox("Mesh to solid precision")
        form = QFormLayout(precision)
        self.mesh_tolerance = QDoubleSpinBox()
        self.mesh_tolerance.setDecimals(5)
        self.mesh_tolerance.setSingleStep(0.0005)
        self.mesh_tolerance.setRange(0.0, MESH_TOLERANCE_MM)
        self.mesh_tolerance.setSuffix(" mm")
        self.mesh_tolerance.setSpecialValueText("Exact")
        self.mesh_tolerance.setValue(mesh_tolerance_setting(gates.settings))
        self.mesh_tolerance.setToolTip("How far a solid made from an STL may be from the mesh. A smaller value keeps more "
                                       "facets and takes longer; the largest is 0.00254 mm (0.0001 in).")
        form.addRow("Largest deviation", self.mesh_tolerance)
        layout.addWidget(precision)
        self.reset_button = QPushButton("Reset all to safe")
        self.reset_button.setToolTip("Switch every override off and clear the acknowledgements.")
        self.reset_button.clicked.connect(self.reset_to_safe)
        layout.addWidget(self.reset_button)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @staticmethod
    def _ack_changed(gate: QCheckBox, checked: bool) -> None:
        gate.setEnabled(checked)
        if not checked:
            gate.setChecked(False)

    def reset_to_safe(self) -> None:
        for key in self.gate_boxes:
            self.ack_boxes[key].setChecked(False)
            self.gate_boxes[key].setChecked(False)
        self.gates.reset_all()

    def apply(self) -> None:
        for key, gate in self.gate_boxes.items():
            self.gates.set_allowed(key, gate.isChecked(), acknowledged=self.ack_boxes[key].isChecked())
        self.gates.settings.setValue(MESH_TOLERANCE_KEY, self.mesh_tolerance.value())

    def _save(self) -> None:
        self.apply()
        self.accept()
