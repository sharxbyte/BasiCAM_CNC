"""Machine profiles without any window (v12 Block 2): limits, keep-out zones, part fit and the machine store.

All coordinates are GRBL machine coordinates (MPos) in millimeters. The Z hard minimum is recorded with the longest tool
mounted; other tools are compensated by their stick-out difference (stick-out = overall length - 12 mm in the collet).
"""

from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field, fields
from typing import Any, Iterable

from basicam.auxiliaries import AuxOutput
from basicam.bar_feed import BarFeed
from basicam.cam_envelope_stock_removal import MachineKinematicsProfile
from basicam.machine_types import AxisSpec, Head, axis_problems, default_axes
from basicam.rotary_devices import RotaryDevice
from basicam.tool_changer import ToolChanger, ToolTable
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


BAUD_RATES = ("115200", "250000", "230400", "57600", "38400", "19200", "9600")
