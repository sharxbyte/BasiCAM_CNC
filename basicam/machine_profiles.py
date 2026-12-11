"""Machine inventory, soft/hard limits, keep-out zones, bed-fit report and the related dialogs.

All coordinates are GRBL machine coordinates (MPos) in millimetres. The Z hard
minimum is recorded with the longest tool mounted; other tools are compensated
by their stick-out difference (stick-out = overall length - 12 mm in the collet).
"""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field, fields
from typing import Any, Iterable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QGridLayout,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from basicam.cam_envelope_stock_removal import MachineKinematicsProfile
from basicam.auxiliaries import AuxOutput
from basicam.bar_feed import BarFeed
from basicam.window_fit import scrollable
from basicam.rotary_devices import DEVICE_KINDS, MOUNTS, RotaryDevice
from basicam.tool_changer import CHANGER_LABELS, ToolChanger, ToolTable
from basicam.machine_presets import DIALECTS, POSTS, preset_of
from basicam.machine_types import (
    CONTROLLERS,
    LAYOUT_LABELS,
    PROCESSES,
    AxisSpec,
    Head,
    axis_problems,
    default_axes,
)
from basicam.tooling import COLLET_GRIP_MM

AXES = ("X", "Y", "Z")
DEFAULT_SOFT_MARGIN_MM = 20.0
MIN_SOFT_MARGIN_MM = 5.0


class LimitPolicyError(ValueError):
    """A soft-limit change that needs the `release_soft_limits` gate."""


@dataclass
class SoftLimit:
    """Per axis, per direction: hard limit (endstop), soft margin, Limited or Released."""

    hard_min: float | None = None
    hard_max: float | None = None
    margin_min: float = DEFAULT_SOFT_MARGIN_MM
    margin_max: float = DEFAULT_SOFT_MARGIN_MM
    released_min: bool = False
    released_max: bool = False

    @property
    def soft_min(self) -> float | None:
        return None if self.hard_min is None else self.hard_min + self.margin_min

    @property
    def soft_max(self) -> float | None:
        return None if self.hard_max is None else self.hard_max - self.margin_max

    def is_set(self) -> bool:
        return self.hard_min is not None or self.hard_max is not None

    @classmethod
    def from_dict(cls, data: dict) -> "SoftLimit":
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in dict(data or {}).items() if k in known})


def set_soft_margin(limit: SoftLimit, side: str, margin_mm: float, gate_allows: bool) -> None:
    """Margin defaults to 20 mm; under 5 mm needs the release gate."""
    if margin_mm < MIN_SOFT_MARGIN_MM and not gate_allows:
        raise LimitPolicyError(f"A soft-limit margin under {MIN_SOFT_MARGIN_MM:g} mm needs 'release_soft_limits'.")
    margin_mm = max(0.0, float(margin_mm))
    if side == "min":
        limit.margin_min = margin_mm
    else:
        limit.margin_max = margin_mm


def set_released(limit: SoftLimit, side: str, released: bool, gate_allows: bool) -> None:
    if released and not gate_allows:
        raise LimitPolicyError("Releasing a soft limit needs 'release_soft_limits'.")
    if side == "min":
        limit.released_min = bool(released)
    else:
        limit.released_max = bool(released)


def ends_from_homing(home_mpos: dict, settings: dict, travel_mm, axes: str = "XYZ") -> dict[str, tuple[float, float, str]]:
    """Both ends of each axis from a finished homing cycle (v4 Block 2).

    ``home_mpos``: machine position of each axis right after homing; ``settings``: the controller's
    $$ values ($23 homing direction mask: a set bit homes that axis to its negative end; $27 pull-off;
    $130-$132 max travel). Works whatever origin the firmware sets at home (GRBL: 0 at the positive
    end; grblHAL / FluidNC may set it at the switch). Returns {axis: (min end, max end, "min"|"max")}."""
    mask = int(settings.get(23, 0) or 0)
    pulloff = float(settings.get(27, 1.0) or 0.0)
    out: dict[str, tuple[float, float, str]] = {}
    for index, axis in enumerate(axes):
        if axis not in home_mpos or index > 2:
            continue
        travel = float(settings.get(130 + index, 0.0) or 0.0) or float(travel_mm[index])
        home = float(home_mpos[axis])
        if mask & (1 << index):  # homed to the negative (min) end: the switch is pull-off below home
            lo = home - pulloff
            out[axis] = (lo, lo + travel, "min")
        else:
            hi = home + pulloff
            out[axis] = (hi - travel, hi, "max")
    return out


def tool_stick_out(tool) -> float:
    if tool is None:
        return 0.0
    measured = float(getattr(tool, "stick_out_set_mm", 0.0) or 0.0)  # v10 Block 4
    if measured > 0.0:
        return measured
    return max(0.0, float(getattr(tool, "overall_length_mm", 0.0)) - COLLET_GRIP_MM)


def z_min_for_tool(z_min_longest: float, longest_stick_out: float, tool_stick_out_mm: float) -> float:
    """A shorter tool may go lower by the stick-out difference."""
    return z_min_longest - max(0.0, longest_stick_out - tool_stick_out_mm)


@dataclass
class KeepOutZone:
    name: str
    min_xyz: tuple[float, float, float]
    max_xyz: tuple[float, float, float]

    def normalized(self) -> "KeepOutZone":
        lo = tuple(min(a, b) for a, b in zip(self.min_xyz, self.max_xyz))
        hi = tuple(max(a, b) for a, b in zip(self.min_xyz, self.max_xyz))
        return KeepOutZone(self.name, lo, hi)

    @classmethod
    def from_dict(cls, data: dict) -> "KeepOutZone":
        return cls(
            str(data.get("name", "Keep-out")),
            tuple(float(v) for v in data.get("min_xyz", (0, 0, 0))),
            tuple(float(v) for v in data.get("max_xyz", (0, 0, 0))),
        ).normalized()


@dataclass
class MachineProfile:
    machine_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    name: str = "New machine"
    controller: str = "GRBL"
    travel_mm: tuple[float, float, float] = (300.0, 300.0, 80.0)
    spindle_min_rpm: int = 0
    spindle_max_rpm: int = 24000
    max_feed_mm_min: tuple[float, float, float] = (3000.0, 3000.0, 1000.0)
    rapid_mm_min: float = 3000.0
    homing_direction: str = "max"  # GRBL default: homes to max, travel negative
    probe_present: bool = False
    probe_plate_mm: float = 0.0  # v6 Block 2: touch plate height (stored in mm)
    probe_unit: str = "mm"  # unit the plate height is shown in ("mm" or "in")
    tool_change_mode: str = "Manual"
    notes: str = ""
    keep_out_zones: list[KeepOutZone] = field(default_factory=list)
    soft_limits: dict[str, SoftLimit] = field(default_factory=lambda: {a: SoftLimit() for a in AXES})
    z_reference_tool: str = ""
    z_reference_stick_out_mm: float = 0.0
    # v2 Block 10: process, kinematic layout, axes, heads (old machines load as a 3-axis mill)
    process: str = "mill"
    layout: str = "gantry3"
    axes: list[AxisSpec] = field(default_factory=list)  # empty: derived from the layout and travel
    heads: list[Head] = field(default_factory=list)
    rotary_axis: str = "A"  # 4th axis: "A" (about X) or "B" (about Y)
    tilt_axis: str = "A"  # trunnion tilt: "A" or "B"
    rotary_centre_mm: tuple[float, float, float] = (0.0, 0.0, 0.0)
    pivot_length_mm: float = 0.0
    diameter_mode: bool = True  # lathes: X reads the diameter
    wire_height_mm: float = 50.0  # wire EDM guide spacing
    # v2 Block 11: tool changer and the tool table (pocket -> tool)
    tool_changer: ToolChanger = field(default_factory=ToolChanger)
    tool_table: ToolTable = field(default_factory=ToolTable)
    # v2 Block 12: auxiliary outputs (air, gas, coolant, fluid, water, vacuum, dust, fumes)
    aux_outputs: list[AuxOutput] = field(default_factory=list)
    indexed_holders: bool = False  # v10 Block 4: preset holders keep their measured length between changes
    # v2 Block 13: lasers with fast beam gating (shutter / fly cut) may flash-cut rows of features
    fast_beam_gating: bool = False
    gate_method: str = "M4 S0"  # "shutter", "fast PWM / gate" or "M4 S0" between features
    min_gate_s: float = 0.002
    # v2 Block 14: rotary devices (one active)
    rotary_devices: list[RotaryDevice] = field(default_factory=list)
    active_rotary: int = 0
    bar_feed: BarFeed = field(default_factory=BarFeed)  # v2 Block 22
    # v3 Block 2: how BasiCAM reaches this machine (auto_connect is reserved; it stays off)
    port: str = ""
    baud: int = 115200
    auto_connect: bool = False
    boot_wait_s: float = 3.0  # v3 Block 7: how long to wait for the controller's start-up message
    has_homing_switches: bool = True  # v3 Block 8: without switches the owner sets the position by hand
    jog_flip_x: bool = False  # v4 Block 4: swap the X jog arrows (pad and keyboard) on this machine
    jog_flip_y: bool = False
    # v4 Block 6: spindle control. spindle_controlled: the controller switches the spindle (M3 / M5);
    # otherwise it is started by hand and BasiCAM asks before cutting
    spindle_controlled: bool = True
    spindle_reverse: bool = False  # M4 allowed
    spindle_spinup_s: float = 2.0  # dwell after M3 before cutting
    pause_retract_mm: float = 5.0  # v5 Block 2: Pause lifts the tool this far (never above the Z limit)
    setup_done: bool = False  # v7 Block 6: Machine setup saved (asked on first connect until then)
    setup_never_ask: bool = False  # "don't ask again for this machine"
    motor_hold: bool = False  # v7 Block 7: the owner chose Keep motors powered ($1=255)
    tool_holding: dict = field(default_factory=dict)  # v8 Block 6: {"system", "sizes", "custom"} (tool_holding.py)
    table: dict = field(default_factory=dict)  # v8 Block 7: the optional table (machine_table.TableSpec); {} = none
    frame: str = ""  # v11 Block 3: what the virtual machine shows: "gantry", "moving_table", "column" ("" = gantry)
    post: dict = field(default_factory=dict)  # v11 Block 6: {"dialect", "header", "footer"}; {} = BasiCAM's own
    preset: dict = field(default_factory=dict)  # v11 Block 6: the preset it came from and its upgrade packages

    def rotary_device(self) -> RotaryDevice | None:
        if not self.rotary_devices:
            return None
        return self.rotary_devices[min(max(self.active_rotary, 0), len(self.rotary_devices) - 1)]

    def aux_output_list(self) -> list[AuxOutput]:
        """The auxiliaries ticked in Machine settings > Auxiliaries, and nothing else (v5 Block 3: not every
        machine has coolant, a dust shoe or fume extraction; nothing is assumed)."""
        return list(self.aux_outputs or [])

    def axis_specs(self) -> list[AxisSpec]:
        if self.axes:
            return list(self.axes)
        axes = default_axes(self.layout, self.travel_mm, self.homing_direction)
        if self.layout == "gantry3_rotary" and self.rotary_axis == "B":
            axes[-1].name = "B"
        if self.layout == "table_table5" and self.tilt_axis == "B":
            axes[3].name = "B"
        return axes

    def axis_names(self) -> list[str]:
        return [a.name for a in self.axis_specs()]

    def controller_problems(self) -> list[str]:
        return axis_problems(self.axis_specs(), self.controller)

    # ---------------------------------------------------------------- limits
    def hard_bounds(self, axis: str) -> tuple[float, float]:
        """Recorded endstop limits, falling back to the travel range from the homing direction."""
        index = AXES.index(axis)
        travel = float(self.travel_mm[index])
        default = (-travel, 0.0) if self.homing_direction == "max" else (0.0, travel)
        limit = self.soft_limits.get(axis, SoftLimit())
        lo = limit.hard_min if limit.hard_min is not None else default[0]
        hi = limit.hard_max if limit.hard_max is not None else default[1]
        return (min(lo, hi), max(lo, hi))

    def apply_measured_ends(self, ends: dict) -> list[str]:
        """Store the ends found by homing as the hard limits; returns log lines (v4 Block 2)."""
        lines: list[str] = []
        directions = set()
        for axis, (lo, hi, side) in ends.items():
            limit = self.soft_limits.setdefault(axis, SoftLimit())
            limit.hard_min, limit.hard_max = float(lo), float(hi)
            if axis in "XY":
                directions.add(side)
            lines.append(f"{axis} ends: {lo:.3f} to {hi:.3f} (homes to its {side} end)")
        if len(directions) == 1:
            side = directions.pop()
            if side != self.homing_direction:
                lines.append(f"Homing direction corrected from '{self.homing_direction}' to '{side}' "
                             "to match the controller ($23).")
                self.homing_direction = side
        return lines

    def soft_bounds(self, axis: str) -> tuple[float | None, float | None]:
        lo, hi = self.hard_bounds(axis)
        limit = self.soft_limits.get(axis, SoftLimit())
        return (lo + limit.margin_min, hi - limit.margin_max)

    def has_soft_limits(self) -> bool:
        return any(limit.is_set() for limit in self.soft_limits.values())

    def z_min_for(self, tool) -> float:
        lo, _hi = self.hard_bounds("Z")
        if self.z_reference_stick_out_mm > 0 and tool is not None:
            return z_min_for_tool(lo, self.z_reference_stick_out_mm, tool_stick_out(tool))
        return lo

    def z_top(self) -> float:
        return self.hard_bounds("Z")[1]

    def kinematics_profile(self) -> MachineKinematicsProfile:
        (x0, x1), (y0, y1), (z0, z1) = (self.hard_bounds(a) for a in AXES)
        return MachineKinematicsProfile(
            name=self.name,
            x_min_mm=x0, x_max_mm=x1, y_min_mm=y0, y_max_mm=y1, z_min_mm=z0, z_max_mm=z1,
            max_feed_mm_min=float(max(self.max_feed_mm_min)),
        )

    # ---------------------------------------------------------------- serialisation
    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["keep_out_zones"] = [asdict(z) for z in self.keep_out_zones]
        data["soft_limits"] = {a: asdict(l) for a, l in self.soft_limits.items()}
        data["tool_changer"] = asdict(self.tool_changer)
        data["tool_table"] = self.tool_table.to_dict()
        data["rotary_devices"] = [r.to_dict() for r in self.rotary_devices]
        data["bar_feed"] = self.bar_feed.to_dict()
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "MachineProfile":
        data = dict(data or {})
        known = {f.name for f in fields(cls)}
        values = {k: v for k, v in data.items() if k in known}
        for key in ("travel_mm", "max_feed_mm_min"):
            if key in values:
                values[key] = tuple(float(v) for v in values[key])
        values["keep_out_zones"] = [KeepOutZone.from_dict(z) for z in data.get("keep_out_zones", [])]
        values["axes"] = [AxisSpec.from_dict(a) for a in data.get("axes", []) or []]
        values["tool_changer"] = ToolChanger.from_dict(data.get("tool_changer"))
        if "indexed_holders" not in data:  # v10 Block 4: an ATC machine saved before v10 keeps its G43
            values["indexed_holders"] = bool(values["tool_changer"].automatic)
        values["aux_outputs"] = [AuxOutput.from_dict(a) for a in data.get("aux_outputs", []) or []]
        values["rotary_devices"] = [RotaryDevice.from_dict(r) for r in data.get("rotary_devices", []) or []]
        values["bar_feed"] = BarFeed.from_dict(data.get("bar_feed"))
        values["tool_table"] = ToolTable.from_dict(data.get("tool_table"))
        values["heads"] = [Head.from_dict(h) for h in data.get("heads", []) or []]
        if "rotary_centre_mm" in values:
            values["rotary_centre_mm"] = tuple(float(v) for v in values["rotary_centre_mm"])
        raw_limits = data.get("soft_limits", {}) or {}
        values["soft_limits"] = {a: SoftLimit.from_dict(raw_limits.get(a, {})) for a in AXES}
        return cls(**values)


def fit_report(part_size: Iterable[float], machine: MachineProfile | None) -> list[str]:
    """Axes on which the part is larger than the machine travel."""
    if machine is None:
        return []
    size = list(part_size)
    return [axis for axis, s, t in zip(AXES, size, machine.travel_mm) if float(s) > float(t) + 1e-9]


def compatible_machines(machines: Iterable[MachineProfile], part_size: Iterable[float]) -> list[MachineProfile]:
    size = list(part_size)
    return [m for m in machines if not fit_report(size, m)]


def generation_fit_rule(part_size: Iterable[float], machine: MachineProfile | None, gate_allows: bool) -> tuple[bool, str]:
    """Exceeding in 1-2 dimensions warns; in all 3 refuses unless `generate_oversize_part` is on."""
    axes = fit_report(part_size, machine)
    if not axes:
        return True, ""
    message = f"Part exceeds the work area in {', '.join(axes)}. Check that it fits and the operation is possible."
    if len(axes) == 3 and not gate_allows:
        return False, message + " G-code is refused (all three dimensions); see Settings > Advanced."
    return True, message


class MachineStore:
    """Machine inventory and per-machine state in QSettings (JSON)."""

    INVENTORY_KEY = "machines/inventory"
    DEFAULT_KEY = "machines/default_id"

    def __init__(self, settings) -> None:
        self.settings = settings

    def list(self) -> list[MachineProfile]:
        raw = self.settings.value(self.INVENTORY_KEY, "[]")
        try:
            items = json.loads(raw) if isinstance(raw, str) else list(raw or [])
        except (TypeError, ValueError):
            items = []
        return [MachineProfile.from_dict(item) for item in items if isinstance(item, dict)]

    def _write(self, machines: list[MachineProfile]) -> None:
        self.settings.setValue(self.INVENTORY_KEY, json.dumps([m.to_dict() for m in machines]))

    def get(self, machine_id: str | None) -> MachineProfile | None:
        return next((m for m in self.list() if m.machine_id == machine_id), None) if machine_id else None

    def save(self, machine: MachineProfile) -> None:
        machines = [m for m in self.list() if m.machine_id != machine.machine_id]
        machines.append(machine)
        self._write(machines)

    def delete(self, machine_id: str) -> None:
        self._write([m for m in self.list() if m.machine_id != machine_id])
        if self.default_id == machine_id:
            self.default_id = None

    @property
    def default_id(self) -> str | None:
        value = self.settings.value(self.DEFAULT_KEY, "")
        return str(value) if value else None

    @default_id.setter
    def default_id(self, machine_id: str | None) -> None:
        self.settings.setValue(self.DEFAULT_KEY, machine_id or "")

    def load_state(self, machine_id: str) -> dict[str, Any]:
        raw = self.settings.value(f"machines/{machine_id}/state", "{}")
        try:
            data = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
        except (TypeError, ValueError):
            data = {}
        return data if isinstance(data, dict) else {}

    def save_state(self, machine_id: str, state: dict[str, Any]) -> None:
        self.settings.setValue(f"machines/{machine_id}/state", json.dumps(state))


# ====================================================================== Qt widgets
BAUD_RATES = ("115200", "250000", "230400", "57600", "38400", "19200", "9600")


class MachinesTab(QWidget):
    """Machine inventory editor (a tab in the tool inventory window).

    Edits are tracked: switching machine, New, Remove or closing with unsaved edits asks
    Save / Discard / Cancel. No button is a default button, so Enter never creates or removes
    a machine."""

    machinesChanged = Signal()
    dirtyChanged = Signal(bool)

    def __init__(self, store: MachineStore, parent=None, connect_callback=None, is_connected=None) -> None:
        super().__init__(parent)
        self.store = store
        self.machines = store.list()
        self.connect_callback = connect_callback  # main window: connect to a profile (normal path)
        self.is_connected = is_connected or (lambda _m: False)
        self._dirty = False
        self._loading = False
        self._row = -1
        self._unsaved_new: set[str] = set()  # created here, not yet saved by the owner
        root = QHBoxLayout(self)
        left = QVBoxLayout()
        self.list_widget = QListWidget()
        self.list_widget.currentRowChanged.connect(self._row_changed)
        left.addWidget(self.list_widget, 1)
        row = QHBoxLayout()
        add = QPushButton("New machine")
        add.clicked.connect(self._new)
        remove = QPushButton("Remove")
        remove.setToolTip("Delete this machine from the inventory; projects keep their own copy.")
        remove.clicked.connect(self._remove)
        row.addWidget(add)
        row.addWidget(remove)
        left.addLayout(row)
        preset_row = QHBoxLayout()
        from_preset = QPushButton("New from preset...")
        from_preset.setToolTip("Pick the brand, model and version, or your control board; work area, speeds, holder and G-code format are filled in.")
        from_preset.clicked.connect(self._new_from_preset)
        self.upgrades_button = QPushButton("Upgrades...")
        self.upgrades_button.setToolTip("Change the upgrade packages of a machine made from a preset. Its port, limits and keep-outs stay.")
        self.upgrades_button.clicked.connect(self._edit_preset)
        preset_row.addWidget(from_preset)
        preset_row.addWidget(self.upgrades_button)
        left.addLayout(preset_row)
        root.addLayout(left, 1)

        form = QFormLayout()
        self.name = QLineEdit()
        form.addRow("Name", self.name)
        self.controller = QComboBox()
        self.controller.addItems(list(CONTROLLERS))
        self.controller.setToolTip("GRBL, grblHAL and FluidNC are run from BasiCAM; export-only controllers get a G-code file.")
        form.addRow("Controller", self.controller)
        self.port = QComboBox()
        self.port.setEditable(True)
        self.port.setToolTip("Serial port this machine is plugged into (Machine > Ports... lists them).")
        self._fill_ports()
        form.addRow("Port", self.port)
        self.baud = QComboBox()
        self.baud.setEditable(True)
        self.baud.addItems(list(BAUD_RATES))
        self.baud.setToolTip("Serial speed set in the controller firmware; GRBL and grblHAL usually use 115200.")
        form.addRow("Baud rate", self.baud)
        self.process = QComboBox()
        for key, label in PROCESSES.items():
            self.process.addItem(label, key)
        form.addRow("Process", self.process)
        self.layout_combo = QComboBox()
        for key, label in LAYOUT_LABELS.items():
            self.layout_combo.addItem(label, key)
        self.layout_combo.currentIndexChanged.connect(self._layout_changed)
        form.addRow("Axes layout", self.layout_combo)
        self.axis_table = QTableWidget(0, 5)
        self.axis_table.setHorizontalHeaderLabels(["Axis", "Type", "Min", "Max", "Continuous"])
        self.axis_table.setToolTip("Linear axes in mm, rotary axes in degrees; a continuous rotary axis has no end stops.")
        self.axis_table.setMinimumHeight(120)
        form.addRow(self.axis_table)
        self.changer_kind = QComboBox()
        for key, label in CHANGER_LABELS.items():
            self.changer_kind.addItem(label, key)
        form.addRow("Tool changer", self.changer_kind)
        self.changer_pockets = QSpinBox()
        self.changer_pockets.setRange(0, 200)
        self.changer_pockets.setToolTip("How many tools the changer holds (stations on a turret).")
        form.addRow("Pockets", self.changer_pockets)
        self.changer_time = self._spin(0, 600, 0)
        self.changer_time.setToolTip("Seconds per tool change for the cycle time (0 = 8 s with a changer, 60 s by hand).")
        form.addRow("Tool change time · s", self.changer_time)
        self.travel = [self._spin(0, 5000, 300) for _ in AXES]
        self.max_feed = [self._spin(1, 100000, 3000) for _ in AXES]
        for axis, spin in zip(AXES, self.travel):
            form.addRow(f"Travel {axis} · mm", spin)
        for axis, spin in zip(AXES, self.max_feed):
            form.addRow(f"Max feed {axis} · mm/min", spin)
        self.rapid = self._spin(1, 100000, 3000)
        form.addRow("Rapid rate · mm/min", self.rapid)
        self.rpm_min = QSpinBox()
        self.rpm_min.setRange(0, 100000)
        self.rpm_max = QSpinBox()
        self.rpm_max.setRange(0, 100000)
        form.addRow("Spindle min · rpm", self.rpm_min)
        form.addRow("Spindle max · rpm", self.rpm_max)
        self.homing = QComboBox()
        self.homing.addItems(["max", "min"])
        self.homing.setToolTip("Direction the machine homes; GRBL default is max with negative travel.")
        form.addRow("Homing direction", self.homing)
        self.homing_switches = QCheckBox("Homing switches fitted")
        self.homing_switches.setToolTip("Untick for a machine without homing switches: you then tell BasiCAM where the tool is.")
        form.addRow("", self.homing_switches)
        flips = QHBoxLayout()
        self.flip_x = QCheckBox("Flip X arrows")
        self.flip_y = QCheckBox("Flip Y arrows")
        for box, axis in ((self.flip_x, "X"), (self.flip_y, "Y")):
            box.setToolTip(f"Swap the {axis} jog arrows (pad and keyboard) when {axis}+ moves the other way on this machine.")
            flips.addWidget(box)
        flips.addStretch(1)
        form.addRow("Jog arrows", flips)
        self.spindle_controlled = QCheckBox("Controller switches the spindle (M3 / M5)")
        self.spindle_controlled.setToolTip("Untick for a spindle or router you switch on by hand; BasiCAM then asks before each cut.")
        form.addRow("", self.spindle_controlled)
        self.spindle_reverse = QCheckBox("Spindle may run in reverse (M4)")
        form.addRow("", self.spindle_reverse)
        self.spindle_spinup = QDoubleSpinBox()
        self.spindle_spinup.setRange(0.0, 30.0)
        self.spindle_spinup.setSuffix(" s")
        self.spindle_spinup.setToolTip("Wait this long after switching the spindle on before cutting.")
        form.addRow("Spin-up time", self.spindle_spinup)
        self.pause_retract = QDoubleSpinBox()
        self.pause_retract.setRange(0.0, 50.0)
        self.pause_retract.setSuffix(" mm")
        self.pause_retract.setToolTip("Pausing a job stops the spindle and lifts the tool this far (never above the Z limit).")
        form.addRow("Pause retract", self.pause_retract)
        from basicam.aux_editor import AuxiliariesBox

        self.aux_box = AuxiliariesBox()  # v5 Block 3: only what this machine has
        form.addRow(self.aux_box)
        self.probe = QCheckBox("Probe present")
        form.addRow("", self.probe)
        self.tool_change = QComboBox()
        self.tool_change.addItems(["Manual", "Manual with tool length probe", "Automatic"])
        form.addRow("Tool change", self.tool_change)
        self.dialect = QComboBox()
        for key, label in DIALECTS.items():
            self.dialect.addItem(label, key)
        self.dialect.setToolTip("How exported files are written: Mach and Haas controls need comments in parentheses, Haas also % lines.")
        form.addRow("G-code format", self.dialect)
        self.gcode_header, self.gcode_footer = QTextEdit(), QTextEdit()
        for box, label in ((self.gcode_header, "G-code header"), (self.gcode_footer, "G-code footer")):
            box.setAcceptRichText(False)
            box.setFixedHeight(70)
            form.addRow(label, box)
        self.notes = QTextEdit()
        self.notes.setFixedHeight(60)
        form.addRow("Notes", self.notes)
        self.keep_out_table = QTableWidget(0, 7)
        self.keep_out_table.setHorizontalHeaderLabels(["Name", "X min", "Y min", "Z min", "X max", "Y max", "Z max"])
        self.keep_out_table.setToolTip("Boxes in machine coordinates the tool envelope may never enter.")
        self.keep_out_table.setMaximumHeight(130)
        ko_row = QHBoxLayout()
        add_ko = QPushButton("Add keep-out zone")
        add_ko.clicked.connect(lambda: self._add_keep_out_row(KeepOutZone("Keep-out", (0, 0, 0), (10, 10, 10))))
        del_ko = QPushButton("Remove keep-out zone")
        del_ko.clicked.connect(lambda: self.keep_out_table.removeRow(self.keep_out_table.currentRow()))
        ko_row.addWidget(add_ko)
        ko_row.addWidget(del_ko)
        from basicam.tool_holding_ui import ToolHoldingEditor

        self.holding_editor = ToolHoldingEditor()  # v8 Block 6
        self.holding_editor.changed.connect(self._mark_dirty)
        form.addRow(self.holding_editor)
        from basicam.machine_table_ui import TableEditor

        self.table_editor = TableEditor()  # v8 Block 7: optional
        self.table_editor.changed.connect(self._mark_dirty)
        form.addRow(self.table_editor)
        form.addRow(QLabel("Keep-out zones"))
        form.addRow(self.keep_out_table)
        form.addRow(ko_row)
        rotary = QPushButton("Rotary axis setup...")
        rotary.setToolTip("Headstock, chuck / collet / rollers, jaws, tailstock, steady rest and speed control.")
        rotary.clicked.connect(self._edit_rotary)
        form.addRow(rotary)
        save = QPushButton("Save machine")
        save.setObjectName("primaryButton")
        save.clicked.connect(self._save)
        self.save_button = save
        right = QWidget()
        right.setLayout(form)
        # The form scrolls; Save stays pinned below it so it is always reachable.
        right_column = QVBoxLayout()
        right_column.addWidget(scrollable(right), 1)
        self.dirty_label = QLabel("Unsaved changes")
        self.dirty_label.setObjectName("warningLabel")
        self.dirty_label.setVisible(False)
        bottom = QHBoxLayout()
        bottom.addWidget(self.dirty_label, 1)
        self.connect_button = QPushButton("Connect")
        self.connect_button.setToolTip("Connect to this machine on its port (asks first, like Machine > Connect).")
        self.connect_button.clicked.connect(self._connect_current)
        self.connect_button.setVisible(connect_callback is not None)
        bottom.addWidget(self.connect_button)
        bottom.addWidget(save)
        right_column.addLayout(bottom)
        root.addLayout(right_column, 2)
        for button in self.findChildren(QPushButton):  # Enter never presses New / Remove / Save
            button.setAutoDefault(False)
            button.setDefault(False)
        self._watch_edits(right)
        self._refresh_list()

    # ------------------------------------------------------------ unsaved edits (v3 Block 2)
    def _watch_edits(self, container: QWidget) -> None:
        for widget in container.findChildren(QLineEdit):
            if isinstance(widget.parent(), (QComboBox, QAbstractSpinBox)):
                continue
            widget.textEdited.connect(self._mark_dirty)
        for widget in container.findChildren(QComboBox):
            widget.currentIndexChanged.connect(self._mark_dirty)
            if widget.isEditable():
                widget.editTextChanged.connect(self._mark_dirty)
        for widget in container.findChildren(QAbstractSpinBox):
            widget.valueChanged.connect(self._mark_dirty)
        for widget in container.findChildren(QCheckBox):
            widget.toggled.connect(self._mark_dirty)
        for widget in container.findChildren(QTextEdit):
            widget.textChanged.connect(self._mark_dirty)
        for widget in container.findChildren(QTableWidget):
            widget.itemChanged.connect(self._mark_dirty)
            widget.model().rowsInserted.connect(self._mark_dirty)
            widget.model().rowsRemoved.connect(self._mark_dirty)

    def is_dirty(self) -> bool:
        return self._dirty

    def _mark_dirty(self, *_args) -> None:
        if self._loading or self._dirty or self.current_machine() is None:
            return
        self._set_dirty(True)

    def _set_dirty(self, dirty: bool) -> None:
        self._dirty = dirty
        self.dirty_label.setVisible(dirty)
        row = self._row
        if 0 <= row < self.list_widget.count() and row < len(self.machines):
            self.list_widget.item(row).setText(self._list_text(self.machines[row]) + (" *" if dirty else ""))
        self.dirtyChanged.emit(dirty)

    def maybe_save(self) -> bool:
        """Unsaved edits: ask Save / Discard / Cancel. True means it is fine to move on."""
        if not self._dirty:
            return True
        m = self.current_machine()
        answer = QMessageBox.question(
            self,
            "Unsaved machine",
            f"Save the changes to {m.name if m else 'this machine'}?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if answer == QMessageBox.StandardButton.Save:
            return self._save()
        if answer == QMessageBox.StandardButton.Discard:
            self._select(self._row)  # back to the stored values
            return True
        return False

    def _row_changed(self, index: int) -> None:
        if index == self._row:
            return
        if self._dirty:
            self.list_widget.blockSignals(True)
            self.list_widget.setCurrentRow(self._row)  # stay until the owner decides
            self.list_widget.blockSignals(False)
            target_id = self.machines[index].machine_id if 0 <= index < len(self.machines) else None
            if not self.maybe_save():
                return
            index = next((i for i, m in enumerate(self.machines) if m.machine_id == target_id), -1)
            if index < 0:
                return
            self.list_widget.blockSignals(True)
            self.list_widget.setCurrentRow(index)
            self.list_widget.blockSignals(False)
        self._select(index)

    def _list_text(self, m: "MachineProfile") -> str:
        text = m.name
        if m.port:
            text += f" · {m.port}"
            if self.is_connected(m):
                text += " (connected)"
        return text

    def _fill_ports(self) -> None:
        from basicam.machine import available_serial_ports

        current = self.port.currentText()
        self.port.blockSignals(True)
        self.port.clear()
        self.port.addItem("")
        try:
            for device, _description in available_serial_ports():
                self.port.addItem(device)
        except Exception:  # noqa: BLE001 - a missing port list must not break the editor
            pass
        self.port.setCurrentText(current)
        self.port.blockSignals(False)

    def _connect_current(self) -> None:
        m = self.current_machine()
        if m is None or self.connect_callback is None:
            return
        if self._dirty and not self.maybe_save():
            return
        m = self.current_machine()
        if not m.port:
            QMessageBox.information(self, "Connect", "Set this machine's port first, then save it.")
            return
        self.connect_callback(m)
        self._refresh_list(m.machine_id)

    @staticmethod
    def _spin(lo: float, hi: float, value: float) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(lo, hi)
        spin.setDecimals(1)
        spin.setValue(value)
        return spin

    def _refresh_list(self, select_id: str | None = None) -> None:
        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        for machine in self.machines:
            self.list_widget.addItem(self._list_text(machine))
        if self.machines:
            index = next((i for i, m in enumerate(self.machines) if m.machine_id == select_id), 0)
            self.list_widget.setCurrentRow(index)
            self.list_widget.blockSignals(False)
            self._select(index)
        else:
            self.list_widget.blockSignals(False)
            self._row = -1
            self._set_dirty(False)

    def _add_keep_out_row(self, zone: KeepOutZone) -> None:
        row = self.keep_out_table.rowCount()
        self.keep_out_table.insertRow(row)
        values = [zone.name, *zone.min_xyz, *zone.max_xyz]
        for col, value in enumerate(values):
            self.keep_out_table.setItem(row, col, QTableWidgetItem(str(value)))

    def _select(self, index: int) -> None:
        if not 0 <= index < len(self.machines):
            return
        self._loading = True
        try:
            self._load_fields(index)
        finally:
            self._loading = False
        self._row = index
        self._set_dirty(False)

    def _load_fields(self, index: int) -> None:
        m = self.machines[index]
        self.port.setCurrentText(m.port)
        self.baud.setCurrentText(str(m.baud))
        self.name.setText(m.name)
        self.controller.setCurrentText(m.controller)
        index = self.process.findData(getattr(m, "process", "mill"))
        self.process.setCurrentIndex(max(0, index))
        self.layout_combo.blockSignals(True)
        self.layout_combo.setCurrentIndex(max(0, self.layout_combo.findData(getattr(m, "layout", "gantry3"))))
        self.layout_combo.blockSignals(False)
        self._fill_axes(m.axis_specs())
        self.changer_kind.setCurrentIndex(max(0, self.changer_kind.findData(m.tool_changer.kind)))
        self.changer_pockets.setValue(int(m.tool_changer.pockets))
        self.changer_time.setValue(float(m.tool_changer.change_time_s))
        for spin, value in zip(self.travel, m.travel_mm):
            spin.setValue(value)
        for spin, value in zip(self.max_feed, m.max_feed_mm_min):
            spin.setValue(value)
        self.rapid.setValue(m.rapid_mm_min)
        self.rpm_min.setValue(int(m.spindle_min_rpm))
        self.rpm_max.setValue(int(m.spindle_max_rpm))
        self.homing.setCurrentText(m.homing_direction)
        self.homing_switches.setChecked(bool(getattr(m, "has_homing_switches", True)))
        self.flip_x.setChecked(bool(getattr(m, "jog_flip_x", False)))
        self.flip_y.setChecked(bool(getattr(m, "jog_flip_y", False)))
        self.spindle_controlled.setChecked(bool(getattr(m, "spindle_controlled", True)))
        self.spindle_reverse.setChecked(bool(getattr(m, "spindle_reverse", False)))
        self.spindle_spinup.setValue(float(getattr(m, "spindle_spinup_s", 2.0)))
        self.pause_retract.setValue(float(getattr(m, "pause_retract_mm", 5.0)))
        self.aux_box.load(list(getattr(m, "aux_outputs", []) or []))
        self.aux_box.set_indexed_holders(bool(getattr(m, "indexed_holders", False)))
        self.probe.setChecked(m.probe_present)
        self.tool_change.setCurrentText(m.tool_change_mode)
        post = {**POSTS["grbl"], **(getattr(m, "post", {}) or {})}
        self.dialect.setCurrentIndex(max(0, self.dialect.findData(post["dialect"])))
        self.gcode_header.setPlainText("\n".join(post["header"]))
        self.gcode_footer.setPlainText("\n".join(post["footer"]))
        self.upgrades_button.setEnabled(preset_of(m)[0] is not None)
        self.notes.setPlainText(m.notes)
        self.keep_out_table.setRowCount(0)
        for zone in m.keep_out_zones:
            self._add_keep_out_row(zone)
        self.holding_editor.load(getattr(m, "tool_holding", {}) or {})
        self.table_editor.load(getattr(m, "table", {}) or {})

    def current_machine(self) -> MachineProfile | None:
        index = self.list_widget.currentRow()
        return self.machines[index] if 0 <= index < len(self.machines) else None

    def _read_keep_outs(self) -> list[KeepOutZone]:
        zones = []
        for row in range(self.keep_out_table.rowCount()):
            try:
                cells = [self.keep_out_table.item(row, c).text() for c in range(7)]
                nums = [float(v) for v in cells[1:]]
            except (AttributeError, ValueError):
                continue
            zones.append(KeepOutZone(cells[0] or "Keep-out", tuple(nums[:3]), tuple(nums[3:])).normalized())
        return zones

    def _edit_rotary(self) -> None:
        m = self.current_machine()
        if m is None:
            return
        dialog = RotaryDeviceDialog(m.rotary_device(), self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if m.rotary_devices:
            m.rotary_devices[min(max(m.active_rotary, 0), len(m.rotary_devices) - 1)] = dialog.device
        else:
            m.rotary_devices.append(dialog.device)
            m.active_rotary = 0
        self.store.save(m)
        self.machinesChanged.emit()

    def _layout_changed(self, _index: int = 0) -> None:
        layout = self.layout_combo.currentData() or "gantry3"
        travel = tuple(s.value() for s in self.travel)
        self._fill_axes(default_axes(layout, travel, self.homing.currentText()))

    def _fill_axes(self, axes: list) -> None:
        self.axis_table.setRowCount(0)
        for axis in axes:
            row = self.axis_table.rowCount()
            self.axis_table.insertRow(row)
            for column, value in enumerate((axis.name, axis.kind, f"{axis.minimum:g}", f"{axis.maximum:g}", "yes" if axis.continuous else "no")):
                self.axis_table.setItem(row, column, QTableWidgetItem(value))

    def _read_axes(self) -> list:
        axes = []
        for row in range(self.axis_table.rowCount()):
            cells = [self.axis_table.item(row, c).text().strip() if self.axis_table.item(row, c) else "" for c in range(5)]
            try:
                lo, hi = float(cells[2]), float(cells[3])
            except ValueError:
                lo, hi = 0.0, 0.0
            axes.append(AxisSpec(cells[0] or "X", cells[1] if cells[1] in ("linear", "rotary") else "linear", lo, hi,
                                 continuous=cells[4].casefold() in ("yes", "true", "1")))
        return axes

    def _save(self) -> bool:
        m = self.current_machine()
        if m is None:
            m = MachineProfile()
            self.machines.append(m)
        was_new = m.machine_id in self._unsaved_new
        try:
            baud = int(self.baud.currentText().strip() or 115200)
        except ValueError:
            QMessageBox.warning(self, "Baud rate", "The baud rate must be a whole number, for example 115200.")
            return False
        m.port = self.port.currentText().strip()
        m.baud = baud
        m.name = self.name.text().strip() or "Machine"
        m.controller = self.controller.currentText()
        m.travel_mm = tuple(s.value() for s in self.travel)
        m.max_feed_mm_min = tuple(s.value() for s in self.max_feed)
        m.rapid_mm_min = self.rapid.value()
        m.spindle_min_rpm = self.rpm_min.value()
        m.spindle_max_rpm = self.rpm_max.value()
        m.homing_direction = self.homing.currentText()
        m.has_homing_switches = self.homing_switches.isChecked()
        m.jog_flip_x = self.flip_x.isChecked()
        m.jog_flip_y = self.flip_y.isChecked()
        m.spindle_controlled = self.spindle_controlled.isChecked()
        m.spindle_reverse = self.spindle_reverse.isChecked()
        m.spindle_spinup_s = self.spindle_spinup.value()
        m.pause_retract_mm = self.pause_retract.value()
        m.aux_outputs = self.aux_box.outputs()
        m.indexed_holders = self.aux_box.indexed_holders()
        m.probe_present = self.probe.isChecked()
        m.tool_change_mode = self.tool_change.currentText()
        post = {"dialect": self.dialect.currentData() or "grbl",
                "header": [line.strip() for line in self.gcode_header.toPlainText().splitlines() if line.strip()],
                "footer": [line.strip() for line in self.gcode_footer.toPlainText().splitlines() if line.strip()]}
        m.post = post if m.post or post != POSTS["grbl"] else {}
        m.notes = self.notes.toPlainText()
        m.keep_out_zones = self._read_keep_outs()
        m.tool_holding = self.holding_editor.holding()
        m.table = self.table_editor.table()
        m.process = self.process.currentData() or "mill"
        m.layout = self.layout_combo.currentData() or "gantry3"
        m.axes = self._read_axes()
        m.tool_changer.kind = self.changer_kind.currentData() or "none"
        m.tool_changer.pockets = int(self.changer_pockets.value())
        m.tool_changer.change_time_s = float(self.changer_time.value())
        problems = m.controller_problems()
        if problems:
            QMessageBox.warning(self, "Controller", "\n".join(problems))
            return False
        self.store.save(m)
        self._unsaved_new.discard(m.machine_id)
        self._dirty = False
        self._refresh_list(m.machine_id)
        self.machinesChanged.emit()
        if was_new and m.port and self.connect_callback is not None:
            answer = QMessageBox.question(
                self, "Connect now?", f"{m.name} is saved. Connect to it on {m.port} now?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
            )
            if answer == QMessageBox.StandardButton.Yes:
                self.connect_callback(m)
                self._refresh_list(m.machine_id)
        return True

    def _new(self) -> None:
        if not self.maybe_save():
            return
        m = MachineProfile(name=f"Machine {len(self.machines) + 1}")
        self.machines.append(m)
        self.store.save(m)
        self._unsaved_new.add(m.machine_id)
        self._refresh_list(m.machine_id)
        self.machinesChanged.emit()
        self.name.setFocus()
        self.name.selectAll()

    def _new_from_preset(self) -> None:
        if not self.maybe_save():
            return
        from basicam.machine_presets_ui import MachinePresetDialog

        dialog = MachinePresetDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        m = dialog.apply_to(MachineProfile())
        self.machines.append(m)
        self.store.save(m)
        self._unsaved_new.add(m.machine_id)
        self._refresh_list(m.machine_id)
        self.machinesChanged.emit()

    def _edit_preset(self) -> None:
        m = self.current_machine()
        if m is None or not self.maybe_save():
            return
        from basicam.machine_presets_ui import MachinePresetDialog

        dialog = MachinePresetDialog(self, machine=m)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        dialog.apply_to(m)
        self.store.save(m)
        self._refresh_list(m.machine_id)
        self.machinesChanged.emit()

    def _remove(self) -> None:
        m = self.current_machine()
        if m is None:
            return
        answer = QMessageBox.question(
            self, "Remove machine", f"Remove {m.name} from the inventory? Projects keep their own copy.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._dirty = False
        self.store.delete(m.machine_id)
        self.machines = self.store.list()
        self._refresh_list()
        self.machinesChanged.emit()


class SoftLimitWizard(QDialog):
    """Record hard limits from the current machine position and set soft margins per axis and direction."""

    def __init__(self, machine: MachineProfile, gates, tools: list, position_provider, parent=None,
                 pad=None, kill=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Soft limits · {machine.name}")
        self.pad = pad  # v3 Block 9: the jog pad (same guarded jogs as the machine panel)
        self.machine = machine
        self.gates = gates
        self.tools = tools
        self.position_provider = position_provider  # returns current MPos (x, y, z) or None
        layout = QVBoxLayout(self)
        intro = QLabel(
            "Jog each axis with the controls until its endstop registers, then press Record. "
            "That position is the hard limit; the soft limit sits inside it by the margin (default 20 mm, minimum 5 mm)."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)
        z_box = QGroupBox("Z: mounted tool")
        z_form = QFormLayout(z_box)
        z_note = QLabel(
            "Set the tool to the maximum length it will extend in any job. The longest tool sets the lowest Z; "
            f"stick-out = overall length - {COLLET_GRIP_MM:g} mm in the collet."
        )
        z_note.setWordWrap(True)
        z_form.addRow(z_note)
        self.tool_combo = QComboBox()
        for tool in tools:
            self.tool_combo.addItem(f"{tool.name} · stick-out {tool_stick_out(tool):g} mm")
        z_form.addRow("Mounted tool", self.tool_combo)
        layout.addWidget(z_box)
        self.rows: dict[tuple[str, str], dict[str, Any]] = {}
        grid_box = QGroupBox("Limits (machine coordinates)")
        grid = QFormLayout(grid_box)
        for axis in AXES:
            limit = machine.soft_limits.setdefault(axis, SoftLimit())
            for side in ("min", "max"):
                hard = getattr(limit, f"hard_{side}")
                label = QLabel("not set" if hard is None else f"{hard:.3f}")
                record = QPushButton("Record")
                record.setToolTip(f"Store the current {axis} machine position as the {side} hard limit.")
                record.clicked.connect(lambda _=False, a=axis, s=side: self.record(a, s))
                margin = QDoubleSpinBox()
                margin.setRange(0.0, 500.0)
                margin.setValue(getattr(limit, f"margin_{side}"))
                margin.setSuffix(" mm")
                released = QCheckBox("Released")
                released.setChecked(getattr(limit, f"released_{side}"))
                released.setToolTip("Turn this soft limit off; needs the release gate in Settings > Advanced.")
                row = QHBoxLayout()
                for widget in (label, record, QLabel("margin"), margin, released):
                    row.addWidget(widget)
                grid.addRow(f"{axis} {side}", row)
                self.rows[(axis, side)] = {"label": label, "margin": margin, "released": released}
        layout.addWidget(grid_box)
        if pad is not None:
            layout.addWidget(pad)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        self.kill_button = None
        if kill is not None:  # v4 Block 3: this window's one KILL, bottom right
            from basicam.kill_button import KillButton, add_bottom_right

            self.kill_button = KillButton(kill, host=self)
            add_bottom_right(layout, self.kill_button, buttons)
        else:
            layout.addWidget(buttons)

    def record(self, axis: str, side: str, value: float | None = None) -> None:
        if value is None:
            pos = self.position_provider() if self.position_provider else None
            if pos is None:
                QMessageBox.information(self, "Soft limits", "No machine position available; connect and jog first.")
                return
            value = float(pos[AXES.index(axis)])
        setattr(self.machine.soft_limits[axis], f"hard_{side}", float(value))
        self.rows[(axis, side)]["label"].setText(f"{value:.3f}")
        if axis == "Z" and side == "min" and self.tools:
            tool = self.tools[max(0, self.tool_combo.currentIndex())]
            self.machine.z_reference_tool = tool.name
            self.machine.z_reference_stick_out_mm = tool_stick_out(tool)

    def apply(self) -> None:
        allowed = bool(self.gates and self.gates.allows("release_soft_limits"))
        for (axis, side), row in self.rows.items():
            limit = self.machine.soft_limits[axis]
            set_soft_margin(limit, side, row["margin"].value(), allowed)
            set_released(limit, side, row["released"].isChecked(), allowed)

    def _save(self) -> None:
        try:
            self.apply()
        except LimitPolicyError as error:
            QMessageBox.warning(self, "Soft limits", str(error))
            return
        self.accept()


class PreflightDialog(QDialog):
    """The preflight checklist (v9 Block 4 rewrite). Each item is ticked by the owner once it has been seen
    to work; the jogs, spindle and actions that prove them are the host's control strip and jog pad beside
    this checklist, and they are never blocked by the checklist itself.

    * An axis tick is offered once that axis has been jogged here (or homing proved it moves).
    * The spindle tick is offered once the spindle has been switched on and off again (the toggle),
      a laser's once it has test-fired; a spindle switched by hand is ticked directly.
    * The probe tick once the probe input has been seen on and then off.
    * An alarm does not clear the ticks: Reset / Unlock and carry on.
    """

    def __init__(self, machine: MachineProfile | None, axes: str = "XYZ", parent=None, pad=None,
                 actions: dict | None = None, kill=None, flips: dict | None = None, on_flip=None,
                 spindle_test=None, spindle_kind: str = "", embedded: bool = False, on_complete=None,
                 on_restart=None, on_probe_change=None) -> None:
        """``pad``: the host's preflight jog pad (kept as ``self.pad``; the host lays it out). ``actions`` /
        ``kill`` / ``spindle_test``: accepted for older callers; the host's control strip has them now."""
        super().__init__(parent)
        self.embedded = embedded
        if embedded:
            self.setWindowFlags(Qt.WindowType.Widget)
        self.on_complete = on_complete
        self.on_restart = on_restart
        self.on_probe_change = on_probe_change
        self.completed = False
        self.setWindowTitle("Preflight check")
        self.setObjectName("preflightWindow")
        self.machine = machine
        self.wants_soft_limit_setup = False
        self.pad = pad
        self.gated = bool(embedded or pad is not None)  # ticks wait for proof only when hosted beside controls
        self.verified = False
        self.moved: dict[str, set[int]] = {a: set() for a in axes}
        self.action_buttons: dict[str, QPushButton] = {}
        self.kill_button = None
        self.spindle_test_button = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)
        self.setToolTip("Jog each axis and switch the spindle on and off with the controls beside this list, "
                        "look at the machine, then tick each item.")
        grid = QGridLayout()  # axes on the left, workspace and spindle on the right (short, for the dock)
        grid.setVerticalSpacing(2)
        grid.setHorizontalSpacing(8)
        self.boxes: dict[str, QCheckBox] = {}
        self.position_labels: dict[str, QLabel] = {}
        self.pin_labels: dict[str, QLabel] = {}
        for row, axis in enumerate(axes):
            box = QCheckBox(f"{axis} moves freely")
            box.toggled.connect(self._update)
            self.position_labels[axis] = QLabel("-")
            self.pin_labels[axis] = QLabel("")
            grid.addWidget(box, row, 0)
            grid.addWidget(self.position_labels[axis], row, 1)
            grid.addWidget(self.pin_labels[axis], row, 2)
            self.boxes[axis] = box
        workspace = QCheckBox("Workspace is clear")
        workspace.toggled.connect(self._update)
        grid.addWidget(workspace, 0, 3)
        self.boxes["workspace"] = workspace
        self.spindle_kind = spindle_kind
        self._spindle_tested = spindle_kind == "manual" or not self.gated
        self._spindle_seen_on = False
        if spindle_kind:
            text = {"laser": "Laser test fire works", "manual": "Spindle runs and stops (switched by hand)"}.get(
                spindle_kind, "Spindle runs and stops")
            spindle_box = QCheckBox(text)
            spindle_box.toggled.connect(self._update)
            grid.addWidget(spindle_box, 1, 3)
            self.boxes["spindle"] = spindle_box
        layout.addLayout(grid)
        self._build_probe_section(layout, machine)
        self.flip_boxes: dict[str, QCheckBox] = {}
        flip_row = QHBoxLayout()
        if on_flip is not None:  # v4 Block 4: check the directions here; saved on the machine
            flip_row.addWidget(QLabel("Wrong way?"))
            for axis in ("X", "Y"):
                box = QCheckBox(f"Flip {axis}")
                box.setChecked(bool((flips or {}).get(axis, False)))
                box.setToolTip(f"Swap the {axis} arrows if they move the machine the wrong way (saved on the machine).")
                box.toggled.connect(lambda on, a=axis: on_flip(a, on))
                flip_row.addWidget(box)
                self.flip_boxes[axis] = box
        self.setup_soft = QCheckBox("Then set up soft limits")
        flip_row.addStretch(1)
        flip_row.addWidget(self.setup_soft)
        layout.addLayout(flip_row)
        self.soft_hint = QLabel("")  # the reason, as the check box's tool tip (kept for callers)
        self.soft_hint.hide()
        if machine is None or not machine.has_soft_limits():
            self.soft_hint.setText("No soft limits are set for this machine; setting them is recommended.")
            self.setup_soft.setToolTip(self.soft_hint.text())
            self.setup_soft.setChecked(True)
        else:
            self.setup_soft.hide()
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.accepted.connect(self._accept)
        if embedded:
            self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Preflight complete")
            self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Start over")
            self.buttons.rejected.connect(lambda: self.on_restart() if self.on_restart else None)
        else:
            self.buttons.rejected.connect(self.reject)
        if kill is not None:
            from basicam.kill_button import KillButton, add_bottom_right

            self.kill_button = KillButton(kill, host=self)
            add_bottom_right(layout, self.kill_button, self.buttons)
        else:
            layout.addWidget(self.buttons)
        self._refresh_offers()
        self._update()

    def is_complete(self) -> bool:
        return all(box.isChecked() for key, box in self.boxes.items() if self._required(key))

    def _required(self, key: str) -> bool:
        if key == "probe":
            return bool(self.probe_present.isChecked())
        return True

    # ------------------------------------------------------------ Z probe (v6 Block 2)
    def _build_probe_section(self, layout, machine) -> None:
        box = QGroupBox("Z probe / touch plate")
        form = QGridLayout(box)
        form.setContentsMargins(6, 2, 6, 2)
        form.setVerticalSpacing(2)
        self.probe_present = QCheckBox("Present")
        self.probe_present.setToolTip("Tick if this machine has a Z probe or touch plate.")
        self.probe_present.setChecked(bool(getattr(machine, "probe_present", False)))
        form.addWidget(self.probe_present, 0, 0)
        self.plate_height = QDoubleSpinBox()
        self.plate_height.setDecimals(4)
        self.plate_height.setRange(0.0, 100.0)
        self.plate_height.setToolTip("Plate height")
        form.addWidget(self.plate_height, 0, 1)
        self.plate_unit = QPushButton("mm")
        self.plate_unit.setCheckable(True)
        self.plate_unit.setAutoDefault(False)
        self.plate_unit.setToolTip("Show the plate height in millimeters or inches.")
        form.addWidget(self.plate_unit, 0, 2)
        self.probe_help = QLabel("Stop the spindle, touch the plate to the bit, then lift it.")
        self.probe_help.setWordWrap(True)
        self.probe_help.setObjectName("mutedText")
        form.addWidget(self.probe_help, 1, 0, 1, 3)
        self.probe_state = QLabel("Probe input: off")
        form.addWidget(self.probe_state, 2, 0)
        self.probe_box = QCheckBox("Probe input turns on and off")
        self.probe_box.setEnabled(False)
        self.probe_box.setToolTip("Touch the plate to the bit (input on), then lift it (input off).")
        self.probe_box.toggled.connect(self._update)
        form.addWidget(self.probe_box, 2, 1, 1, 2)
        self.boxes["probe"] = self.probe_box
        layout.addWidget(box)
        self._probe_seen_on = False
        self._probe_seen_off = False
        self._spindle_on = False
        self._plate_mm = float(getattr(machine, "probe_plate_mm", 0.0) or 0.0)
        self.plate_unit.setChecked(str(getattr(machine, "probe_unit", "mm")) == "in")
        self._show_plate()
        self.probe_present.toggled.connect(self._probe_settings_changed)
        self.plate_unit.toggled.connect(lambda *_: (self._show_plate(), self._probe_settings_changed()))
        self.plate_height.valueChanged.connect(self._plate_edited)
        self._probe_settings_changed(notify=False)

    def plate_mm(self) -> float:
        return float(self._plate_mm)

    def _show_plate(self) -> None:
        inches = self.plate_unit.isChecked()
        self.plate_unit.setText("in" if inches else "mm")
        self.plate_height.blockSignals(True)
        self.plate_height.setSuffix(" in" if inches else " mm")
        self.plate_height.setValue(self._plate_mm / 25.4 if inches else self._plate_mm)
        self.plate_height.blockSignals(False)

    def _plate_edited(self, value: float) -> None:
        self._plate_mm = float(value) * (25.4 if self.plate_unit.isChecked() else 1.0)
        self._probe_settings_changed()

    def _probe_settings_changed(self, *_args, notify: bool = True) -> None:
        present = self.probe_present.isChecked()
        for widget in (self.plate_height, self.plate_unit, self.probe_help, self.probe_state, self.probe_box):
            widget.setVisible(present)
        if notify and self.on_probe_change is not None:
            self.on_probe_change(present, self._plate_mm, "in" if self.plate_unit.isChecked() else "mm")
        self._update()

    def _update_probe(self, pins: str, spindle_on: bool) -> None:
        self._spindle_on = bool(spindle_on)
        on = "P" in str(pins or "").upper()
        self.probe_state.setText("Probe input: ON" if on else "Probe input: off")
        if self._spindle_on:
            self.probe_box.setEnabled(False)
            self.probe_box.setToolTip("Stop the spindle before touching the plate to the bit.")
            return
        if on:
            self._probe_seen_on = True
        elif self._probe_seen_on:
            self._probe_seen_off = True
        ready = self._probe_seen_on and self._probe_seen_off
        self.probe_box.setEnabled(ready)
        self.probe_box.setToolTip("" if ready else "Touch the plate to the bit (input on), then lift it (input off).")

    # ------------------------------------------------------------ what the host reports
    def note_move(self, axis: str, sign: int) -> None:
        """A jog of ``axis`` was sent from the preflight controls: its tick is offered."""
        axis = axis.upper()
        if axis in self.moved:
            self.moved[axis].add(1 if sign > 0 else -1)
        self._refresh_offers()

    def note_spindle(self, running: bool) -> None:
        """The spindle state from the controller: on, then off again, offers the spindle tick."""
        if self.spindle_kind != "spindle":
            return
        if running:
            self._spindle_seen_on = True
        elif self._spindle_seen_on and not self._spindle_tested:
            self._spindle_tested = True
            self._refresh_offers()

    def set_verified(self, verified: bool) -> None:
        """Homing (or Verify position) proves every axis moves; losing it later clears nothing."""
        if verified and not self.verified:
            self.verified = True
            self._refresh_offers()

    def spindle_test_done(self) -> None:
        """The spindle ran and stopped, or the laser test-fired."""
        self._spindle_tested = True
        self._refresh_offers()

    def _refresh_offers(self) -> None:
        for key, box in self.boxes.items():
            if key == "probe":
                continue  # offered by the probe test itself
            if key == "workspace" or not self.gated:
                offered, tip = True, ""
            elif key == "spindle":
                offered = self._spindle_tested
                tip = "" if offered else ("Test fire the laser first." if self.spindle_kind == "laser"
                                          else "Switch the spindle on, then off, first.")
            else:
                offered = self.verified or bool(self.moved.get(key))
                tip = "" if offered else f"Jog {key} first (or Home)."
            box.setEnabled(offered)
            box.setToolTip(tip)

    def update_status(self, positions: dict, pins: str = "", enabled: dict | None = None,
                      verified: bool | None = None, connected: bool | None = None, spindle_on: bool = False) -> None:
        """Live machine position and limit inputs per axis, the spindle and probe states."""
        self._update_probe(pins, spindle_on)
        self.note_spindle(spindle_on)
        if connected is not None and self.kill_button is not None:
            self.kill_button.setEnabled(bool(connected))
        if verified:
            self.set_verified(True)
        for axis, label in self.position_labels.items():
            value = positions.get(axis)
            label.setText("-" if value is None else f"{value:.3f}")
        active = str(pins or "").upper()
        for axis, label in self.pin_labels.items():
            label.setText("limit ON" if axis in active else "")
        for key, allowed in (enabled or {}).items():
            button = self.action_buttons.get(key)
            if button is not None:
                button.setEnabled(bool(allowed))

    def _update(self) -> None:
        if hasattr(self, "buttons"):
            self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(self.is_complete() and not self.completed)

    def _accept(self) -> None:
        if self.is_complete():
            self.wants_soft_limit_setup = self.setup_soft.isVisible() and self.setup_soft.isChecked()
            if self.embedded:
                self.completed = True
                self._update()
                if self.on_complete is not None:
                    self.on_complete(self)
            else:
                self.accept()


class BedFitDialog(QDialog):
    """No machine selected: choose a compatible machine, add one, or skip."""

    def __init__(self, compatible: list[MachineProfile], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Choose a machine")
        self.choice: str = "skip"
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("These machines in the inventory are large enough for the part:"))
        self.combo = QComboBox()
        for machine in compatible:
            self.combo.addItem(machine.name, machine.machine_id)
        layout.addWidget(self.combo)
        row = QHBoxLayout()
        for text, choice in (("Use this machine", "use"), ("Add a machine...", "add"), ("Skip", "skip")):
            button = QPushButton(text)
            button.clicked.connect(lambda _=False, c=choice: self._choose(c))
            row.addWidget(button)
        layout.addLayout(row)

    def _choose(self, choice: str) -> None:
        self.choice = choice
        self.accept()

    def selected_id(self) -> str | None:
        return self.combo.currentData()


class RotaryDeviceDialog(QDialog):
    """Rotary device setup: kind, headstock, throw, mount, jaws, tailstock, steady rest, speed."""

    def __init__(self, device: RotaryDevice | None = None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Rotary axis setup")
        self.device = RotaryDevice.from_dict(device.to_dict()) if device is not None else RotaryDevice()
        d = self.device
        form = QFormLayout(self)
        self.name = QLineEdit(d.name)
        form.addRow("Name", self.name)
        self.kind = QComboBox()
        for key, label in DEVICE_KINDS.items():
            self.kind.addItem(label, key)
        self.kind.setCurrentIndex(max(0, self.kind.findData(d.kind)))
        form.addRow("Type", self.kind)
        self.axis = QComboBox()
        self.axis.addItems(["A", "B", "C"])
        self.axis.setCurrentText(d.axis)
        form.addRow("Axis letter", self.axis)
        self.orientation = QComboBox()
        self.orientation.addItems(["X", "Y"])
        self.orientation.setCurrentText(d.orientation)
        form.addRow("Spins about", self.orientation)
        self.centre = [self._spin(-5000, 5000, v) for v in d.centre_mm]
        centre_row = QHBoxLayout()
        for spin in self.centre:
            centre_row.addWidget(spin)
        form.addRow("Face center X / Y / Z · mm", centre_row)
        self.headstock = self._spin(1, 2000, d.headstock_diameter_mm)
        form.addRow("Headstock / chuck diameter · mm", self.headstock)
        self.throw = self._spin(1, 2000, d.throw_mm)
        self.throw.setToolTip("Largest diameter that turns clear of the bed or slide (swing).")
        form.addRow("Throw (swing) · mm", self.throw)
        self.mount = QComboBox()
        self.mount.addItems(list(MOUNTS))
        self.mount.setCurrentText(d.mount)
        form.addRow("Workholding", self.mount)
        self.clamp_min = self._spin(0, 2000, d.clamp_min_mm)
        self.clamp_max = self._spin(0, 2000, d.clamp_max_mm)
        form.addRow("Grips from · mm", self.clamp_min)
        form.addRow("Grips up to · mm", self.clamp_max)
        self.jaw_width = self._spin(0, 500, d.jaw_width_mm)
        self.jaw_height = self._spin(0, 500, d.jaw_height_mm)
        self.jaw_depth = self._spin(0, 500, d.jaw_depth_mm)
        form.addRow("Jaw width · mm", self.jaw_width)
        form.addRow("Jaw height (radial) · mm", self.jaw_height)
        form.addRow("Jaw depth (proud of face) · mm", self.jaw_depth)
        self.tailstock = QCheckBox("Tailstock")
        self.tailstock.setChecked(d.tailstock)
        form.addRow("", self.tailstock)
        self.steady = QCheckBox("Steady rest")
        self.steady.setChecked(d.steady_rest)
        form.addRow("", self.steady)
        self.speed = QComboBox()
        self.speed.addItems(["automatic", "manual"])
        self.speed.setCurrentText(d.speed_control)
        self.speed.setToolTip("Manual: the program pauses and asks for the spindle / rotation speed to be set by hand.")
        form.addRow("Speed control", self.speed)
        self.max_rpm = self._spin(0, 100000, d.max_rpm)
        form.addRow("Max RPM", self.max_rpm)
        self.continuous = QCheckBox("Can turn continuously (turning / wrapping)")
        self.continuous.setChecked(d.continuous)
        form.addRow("", self.continuous)
        self.error = QLabel("")
        self.error.setObjectName("errorText")
        self.error.setWordWrap(True)
        form.addRow(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    @staticmethod
    def _spin(lo: float, hi: float, value: float) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(lo, hi)
        spin.setDecimals(3)
        spin.setValue(float(value))
        return spin

    def result_device(self) -> RotaryDevice:
        d = RotaryDevice.from_dict(self.device.to_dict())
        d.name = self.name.text().strip() or "Rotary"
        d.kind = self.kind.currentData()
        d.axis = self.axis.currentText()
        d.orientation = self.orientation.currentText()
        d.centre_mm = tuple(s.value() for s in self.centre)
        d.headstock_diameter_mm = self.headstock.value()
        d.throw_mm = self.throw.value()
        d.mount = self.mount.currentText()
        d.clamp_min_mm, d.clamp_max_mm = self.clamp_min.value(), self.clamp_max.value()
        d.clamp_diameter_mm = min(max(d.clamp_diameter_mm, d.clamp_min_mm), d.clamp_max_mm)
        d.jaw_width_mm, d.jaw_height_mm, d.jaw_depth_mm = self.jaw_width.value(), self.jaw_height.value(), self.jaw_depth.value()
        d.tailstock, d.steady_rest = self.tailstock.isChecked(), self.steady.isChecked()
        d.speed_control = self.speed.currentText()
        d.max_rpm = self.max_rpm.value()
        d.continuous = self.continuous.isChecked()
        return d

    def _accept(self) -> None:
        problems = self.result_device().problems()
        if problems:
            self.error.setText(" ".join(problems))
            return
        self.device = self.result_device()
        self.accept()


__all__ = [
    "RotaryDeviceDialog",
    "AXES", "SoftLimit", "KeepOutZone", "MachineProfile", "MachineStore", "MachinesTab", "SoftLimitWizard",
    "PreflightDialog", "BedFitDialog", "fit_report", "compatible_machines", "generation_fit_rule",
    "set_soft_margin", "set_released", "tool_stick_out", "z_min_for_tool", "LimitPolicyError",
]
