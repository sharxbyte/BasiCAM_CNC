"""Motion guard: one set of checks for every motion source.

Results:
  HARD      envelope would reach or cross a hard limit      -> always refused
  KEEPOUT   envelope would enter a keep-out zone            -> always refused
  COLLISION other predicted collision (fixture, or rapid through part/stock) -> alarm
  SOFT      envelope would cross a soft limit               -> refused unless that axis
            direction is Released and the `release_soft_limits` gate is on

Coordinates are machine coordinates (GRBL MPos) of the tool tip, in mm. The tool
envelope is a cylinder of radius diameter/2 + 5 mm from 5 mm below the tip up the
stick-out length. Programs are interpreted with GrblModalState (G90/G91, G20/G21,
G0-G3, G53, G54-G59); work coordinates are converted with the work offset (WCO).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Iterable, Sequence

from basicam import accel
from basicam.cam_features import WCS_CODES, GrblModalState
from basicam.machine_model import AXES, MachineProfile, tool_stick_out

ENVELOPE_CLEARANCE_MM = 5.0
INCH_MM = 25.4
SCREEN_FROM_LINES = 50  # shorter programs (jogs, console lines) are checked sooner than they are handed over

Vec = tuple[float, float, float]


class ViolationKind(str, Enum):
    HARD = "HARD"
    KEEPOUT = "KEEPOUT"
    COLLISION = "COLLISION"
    SOFT = "SOFT"


BLOCKING_ALWAYS = frozenset({ViolationKind.HARD, ViolationKind.KEEPOUT})


@dataclass(frozen=True)
class Violation:
    kind: ViolationKind
    message: str
    axis: str | None = None
    line: int | None = None

    def text(self) -> str:
        where = f" (line {self.line})" if self.line is not None else ""
        return f"{self.kind.value}{where}: {self.message}"


@dataclass(frozen=True)
class ToolEnvelope:
    """The tool as its own moving body (cutter, shank, holder, plus clearance), carried with the tip.

    It is checked against obstacles, not against the axis travel: no part of it may enter a keep-out
    zone (machine parts) or a fixture (jigs, clamps). Only the cutting zone - the first
    ``cutting_length`` above the tip - may enter stock or part material, and only on a feed move."""

    radius: float
    below_tip: float = ENVELOPE_CLEARANCE_MM
    height: float = 40.0  # stick-out above the tip
    cutting_length: float = 0.0  # cutting zone measured from the tip; above it is shank / holder

    @classmethod
    def from_tool(cls, tool) -> "ToolEnvelope":
        diameter = float(getattr(tool, "diameter_mm", 6.0) or 6.0) if tool is not None else 6.0
        if tool is not None and hasattr(tool, "max_radius_mm"):
            diameter = max(diameter, 2.0 * float(tool.max_radius_mm()))  # shank / neck wider than the cutter
        elif tool is not None:
            diameter = max(diameter, float(getattr(tool, "shank_diameter_mm", 0.0) or 0.0))
        stick = tool_stick_out(tool) if tool is not None else 40.0
        # the holder / collet nut is part of the envelope (Block 11)
        holder = float(getattr(tool, "holder_diameter_mm", 0.0) or 0.0) if tool is not None else 0.0
        holder_length = float(getattr(tool, "holder_length_mm", 0.0) or 0.0) if tool is not None else 0.0
        height = max(stick + holder_length, 1.0)
        cutting = 0.0
        if tool is not None:
            cutting = float(getattr(tool, "cutting_length_mm", 0.0) or getattr(tool, "flute_length_mm", 0.0) or 0.0)
        return cls(radius=max(diameter, holder) / 2.0 + ENVELOPE_CLEARANCE_MM, height=height,
                   cutting_length=min(max(cutting, 0.0), height))

    def body(self) -> "ToolEnvelope":
        """The non-cutting part (shank, holder) as an envelope whose 'tip' is the top of the cutting zone."""
        return ToolEnvelope(self.radius, 0.0, max(self.height - self.cutting_length, 0.0), 0.0)


@dataclass(frozen=True)
class Obstacle:
    """Axis-aligned box in machine coordinates. kind: 'keepout', 'fixture', 'stock' or 'part'."""

    name: str
    min_xyz: Vec
    max_xyz: Vec
    kind: str = "fixture"


@dataclass
class GuardState:
    position: Vec = (0.0, 0.0, 0.0)  # machine coordinates
    modal: GrblModalState = field(default_factory=GrblModalState)
    work_offsets: dict[str, Vec] = field(default_factory=dict)  # per WCS code; G54 is the reported WCO

    def wco(self) -> Vec:
        return self.work_offsets.get(self.modal.wcs, self.work_offsets.get("G54", (0.0, 0.0, 0.0)))


# ---------------------------------------------------------------------- geometry
def _envelope_hits_box(tip: Sequence[float], env: ToolEnvelope, lo: Sequence[float], hi: Sequence[float]) -> bool:
    z0, z1 = tip[2] - env.below_tip, tip[2] + env.height
    if z1 < lo[2] or z0 > hi[2]:
        return False
    dx = max(lo[0] - tip[0], 0.0, tip[0] - hi[0])
    dy = max(lo[1] - tip[1], 0.0, tip[1] - hi[1])
    return dx * dx + dy * dy < env.radius * env.radius


def _samples(start: Sequence[float], end: Sequence[float], step: float) -> list[Vec]:
    length = math.dist(start, end)
    n = max(1, int(math.ceil(length / max(step, 0.1))))
    return [tuple(start[i] + (end[i] - start[i]) * k / n for i in range(3)) for k in range(n + 1)]


def _envelope_hits_stock(tip: Sequence[float], env: ToolEnvelope, lo: Sequence[float], hi: Sequence[float],
                         cutting: bool) -> bool:
    """Stock / part: a rapid may not touch it at all; a feed move may cut with the cutting zone only."""
    if not cutting:
        return _envelope_hits_box(tip, env, lo, hi)
    body_tip = (tip[0], tip[1], tip[2] + env.cutting_length)
    return env.body().height > 0 and _envelope_hits_box(body_tip, env.body(), lo, hi)


def _extents(machine: MachineProfile, tool, env: ToolEnvelope, point: Vec, index: int) -> tuple[float, float, float, float]:
    """(low extent, high extent, min limit, max limit) checked against one axis's travel.

    X / Y travel limits are the axis's own end stops, so they apply to the axis position; the tool's
    outline is a separate body checked against fixtures, keep-outs and stock. Z min stays tool-aware
    (z_min_for: the lowest tip height for this tool's stick-out, with the clearance below the tip)."""
    axis = AXES[index]
    lo, hi = machine.hard_bounds(axis)
    if axis == "Z":
        return point[2] - env.below_tip, point[2], machine.z_min_for(tool), hi
    return point[index], point[index], lo, hi


def _limit_violations(machine: MachineProfile, tool, env: ToolEnvelope, point: Vec, release_allowed: bool,
                      start: Vec | None = None) -> list[Violation]:
    """Hard / soft limit violations of the envelope at ``point``.

    v4 Block 2 (owner's rule): each axis has a limit switch at both ends. With ``start`` (the move's
    start), the distance to each end decides: a move that reduces the distance to an end may not
    reach or cross it; a move that keeps or increases the distance to an end is never refused for
    that end (moving away from a switch, or along another axis, is always allowed)."""
    out: list[Violation] = []
    for index, axis in enumerate(AXES):
        low_extent, high_extent, lo, hi = _extents(machine, tool, env, point, index)
        what = "tool tip" if axis == "Z" else "axis"
        away_from_min = away_from_max = False
        if start is not None:
            away_from_min = point[index] >= start[index] - 1e-9  # distance to the min end not reduced
            away_from_max = point[index] <= start[index] + 1e-9  # distance to the max end not reduced
        if low_extent <= lo and not away_from_min:
            out.append(Violation(ViolationKind.HARD, f"{axis} {what} reaches the {axis} min hard limit ({lo:.2f})", axis))
            continue
        if high_extent >= hi and not away_from_max:
            out.append(Violation(ViolationKind.HARD, f"{axis} {what} reaches the {axis} max hard limit ({hi:.2f})", axis))
            continue
        limit = machine.soft_limits.get(axis)
        margin_min = limit.margin_min if limit else 0.0
        margin_max = limit.margin_max if limit else 0.0
        released_min = bool(limit and limit.released_min and release_allowed)
        released_max = bool(limit and limit.released_max and release_allowed)
        released_min = released_min or away_from_min  # soft limits follow the same distance rule
        released_max = released_max or away_from_max
        if not released_min and low_extent < lo + margin_min:
            out.append(Violation(ViolationKind.SOFT, f"{axis} {what} crosses the {axis} min soft limit ({lo + margin_min:.2f})", axis))
        elif not released_max and high_extent > hi - margin_max:
            out.append(Violation(ViolationKind.SOFT, f"{axis} {what} crosses the {axis} max soft limit ({hi - margin_max:.2f})", axis))
    return out


def check_move(
    machine: MachineProfile | None,
    tool,
    start: Sequence[float],
    end: Sequence[float],
    modal_state: GrblModalState | None = None,
    *,
    obstacles: Iterable[Obstacle] = (),
    release_allowed: bool = False,
    line: int | None = None,
) -> list[Violation]:
    """Check one straight move of the tool tip from start to end (machine coordinates)."""
    env = ToolEnvelope.from_tool(tool)
    cutting = bool(modal_state is not None and modal_state.motion in {"G1", "G2", "G3"})
    obstacles = list(obstacles)
    if machine is not None:
        obstacles += [Obstacle(z.name, tuple(z.min_xyz), tuple(z.max_xyz), "keepout") for z in machine.keep_out_zones]
    found: dict[tuple[ViolationKind, str | None], Violation] = {}
    for point in _samples(start, end, env.radius / 2.0):
        if machine is not None:
            for v in _limit_violations(machine, tool, env, point, release_allowed, start=tuple(start)):
                found.setdefault((v.kind, v.axis), replace(v, line=line))
        for ob in obstacles:
            if ob.kind in ("keepout", "fixture"):
                # machine parts, jigs and clamps: no part of the tool, cutter included, may touch them
                if not _envelope_hits_box(point, env, ob.min_xyz, ob.max_xyz):
                    continue
                if ob.kind == "keepout":
                    found.setdefault((ViolationKind.KEEPOUT, ob.name), Violation(ViolationKind.KEEPOUT, f"enters keep-out zone '{ob.name}'", None, line))
                else:
                    found.setdefault((ViolationKind.COLLISION, ob.name), Violation(ViolationKind.COLLISION, f"collides with fixture '{ob.name}'", None, line))
            elif _envelope_hits_stock(point, env, ob.min_xyz, ob.max_xyz, cutting):
                text = (f"the tool's shank or holder would enter {ob.kind} '{ob.name}' (deeper than its cutting length)"
                        if cutting else f"rapid move through {ob.kind} '{ob.name}'")
                found.setdefault((ViolationKind.COLLISION, ob.name), Violation(ViolationKind.COLLISION, text, None, line))
    # A HARD violation on an axis supersedes SOFT on the same axis.
    hard_axes = {v.axis for v in found.values() if v.kind is ViolationKind.HARD}
    return [v for v in found.values() if not (v.kind is ViolationKind.SOFT and v.axis in hard_axes)]


# ---------------------------------------------------------------------- program interpreter
_WORD = re.compile(r"([A-Z])\s*([-+]?(?:\d+\.?\d*|\.\d+))")


def check_joint_move(
    machine: MachineProfile | None,
    tool,
    start: dict,
    end: dict,
    *,
    obstacles: Iterable[Obstacle] = (),
    rotating_obstacles: Iterable[Obstacle] = (),
    cutting: bool = False,
    release_allowed: bool = False,
    line: int | None = None,
) -> list[Violation]:
    """Multi-axis move (joint values by axis name): sampled along the joint path; each sample is
    checked for rotary limits (degrees), linear limits, and the tool - oriented along its axis
    by forward kinematics - against keep-out boxes in machine coordinates and against
    ``rotating_obstacles`` (fixtures on the rotary table, workpiece coordinates).
    HARD and KEEPOUT stay absolute; the 3-axis check_move is unchanged."""
    import numpy as np

    from basicam.kinematics import KinematicSetup, forward

    if machine is None:
        return []
    env = ToolEnvelope.from_tool(tool)
    setup = KinematicSetup.of(machine)
    specs = {a.name: a for a in machine.axis_specs()}
    names = sorted(set(start) | set(end))
    linear_span = max((abs(float(end.get(n, start.get(n, 0.0))) - float(start.get(n, 0.0)))
                       for n in names if specs.get(n) is None or specs[n].kind == "linear"), default=0.0)
    rotary_span = max((abs(float(end.get(n, start.get(n, 0.0))) - float(start.get(n, 0.0)))
                       for n in names if specs.get(n) is not None and specs[n].kind == "rotary"), default=0.0)
    steps = max(1, int(math.ceil(linear_span / max(env.radius / 2.0, 0.5))), int(math.ceil(rotary_span / 2.0)))
    fixed = list(obstacles) + [Obstacle(z.name, tuple(z.min_xyz), tuple(z.max_xyz), "keepout") for z in machine.keep_out_zones]
    turning = list(rotating_obstacles)
    found: dict[tuple, Violation] = {}
    reach = max(env.height, env.radius)
    for k in range(steps + 1):
        f = k / steps
        joints = {n: float(start.get(n, 0.0)) + (float(end.get(n, start.get(n, 0.0))) - float(start.get(n, 0.0))) * f for n in names}
        for name, value in joints.items():
            spec = specs.get(name)
            if spec is None or spec.kind != "rotary" or spec.continuous:
                continue
            if value < spec.minimum - 1e-9 or value > spec.maximum + 1e-9:
                found.setdefault((ViolationKind.HARD, name), Violation(
                    ViolationKind.HARD, f"{name} {value:.2f}° is beyond its limit ({spec.minimum:g}° to {spec.maximum:g}°)", name, line))
        xyz = (joints.get("X", 0.0), joints.get("Y", 0.0), joints.get("Z", 0.0))
        start_xyz = (float(start.get("X", 0.0)), float(start.get("Y", 0.0)), float(start.get("Z", 0.0)))
        if setup.layout in ("gantry3", "gantry3_rotary", "table_table5"):
            for v in _limit_violations(machine, tool, env, xyz, release_allowed, start=start_xyz):
                found.setdefault((v.kind, v.axis), replace(v, line=line))
        # the tool in machine coordinates: tip and points up its axis
        if setup.layout == "head_table5":
            from basicam.kinematics import _ry

            axis_m = _ry(joints.get("B", 0.0)) @ np.array([0.0, 0.0, 1.0])
        else:
            axis_m = np.array([0.0, 0.0, 1.0])
        tip_m = np.asarray(xyz, dtype=float)
        points_m = [tip_m + axis_m * (reach * i / 3.0) for i in range(4)]
        # above the cutting zone (shank / holder): may not enter stock even while cutting
        body_m = [tip_m + axis_m * (env.cutting_length + (reach - env.cutting_length) * i / 3.0) for i in range(4)] \
            if reach > env.cutting_length else []
        slab = ToolEnvelope(env.radius, env.below_tip, 0.0)
        for ob in fixed:
            hard = ob.kind in ("keepout", "fixture")
            checked = points_m if (hard or not cutting) else body_m
            if any(_envelope_hits_box(p, slab if checked is points_m else ToolEnvelope(env.radius, 0.0, 0.0),
                                      ob.min_xyz, ob.max_xyz) for p in checked):
                key = (ViolationKind.KEEPOUT if ob.kind == "keepout" else ViolationKind.COLLISION, ob.name)
                text = f"enters keep-out zone '{ob.name}'" if ob.kind == "keepout" else f"collides with '{ob.name}'"
                if not hard and cutting:
                    text = f"the tool's shank or holder would enter {ob.kind} '{ob.name}' (deeper than its cutting length)"
                found.setdefault(key, Violation(key[0], text, None, line))
        if turning:
            tip_w, axis_w = forward(setup, joints)
            points_w = [tip_w + axis_w * (reach * i / 3.0) for i in range(4)]
            for ob in turning:
                if any(_envelope_hits_box(p, ToolEnvelope(env.radius, env.below_tip, 0.0), ob.min_xyz, ob.max_xyz) for p in points_w):
                    kind = ViolationKind.KEEPOUT if ob.kind == "keepout" else ViolationKind.COLLISION
                    found.setdefault((kind, ob.name), Violation(kind, f"the rotary move swings the tool into '{ob.name}'", None, line))
    hard_axes = {v.axis for v in found.values() if v.kind is ViolationKind.HARD}
    return [v for v in found.values() if not (v.kind is ViolationKind.SOFT and v.axis in hard_axes)]


def _strip(line: str) -> str:
    line = re.sub(r"\([^)]*\)", "", line)
    return line.split(";", 1)[0].strip().upper()


def _arc_points(start: Vec, end: Vec, words: dict[str, float], clockwise: bool, scale: float) -> list[Vec]:
    sx, sy, sz = start
    ex, ey, ez = end
    if "R" in words:
        r = words["R"] * scale
        dx, dy = ex - sx, ey - sy
        d = math.hypot(dx, dy)
        if d == 0 or abs(r) < d / 2:
            return [end]
        h = math.sqrt(max(r * r - (d / 2) ** 2, 0.0))
        mx, my = (sx + ex) / 2, (sy + ey) / 2
        sign = (-1 if clockwise else 1) * (1 if r > 0 else -1)
        cx, cy = mx - sign * h * dy / d, my + sign * h * dx / d
    else:
        cx, cy = sx + words.get("I", 0.0) * scale, sy + words.get("J", 0.0) * scale
    radius = math.hypot(sx - cx, sy - cy)
    a0, a1 = math.atan2(sy - cy, sx - cx), math.atan2(ey - cy, ex - cx)
    sweep = a1 - a0
    if clockwise and sweep >= 0:
        sweep -= 2 * math.pi
    elif not clockwise and sweep <= 0:
        sweep += 2 * math.pi
    n = max(4, int(abs(sweep) * max(radius, 1.0) / 2.0))
    return [
        (cx + radius * math.cos(a0 + sweep * k / n), cy + radius * math.sin(a0 + sweep * k / n), sz + (ez - sz) * k / n)
        for k in range(1, n + 1)
    ]


def interpret_line(raw: str, state: GuardState) -> tuple[list[Vec], GuardState]:
    """Apply one G-code line; returns the path points (machine coords) after the current position."""
    text = _strip(raw)
    if not text or text.startswith("%"):
        return [], state
    jog = text.startswith("$J=")
    if jog:
        text = text[3:]
    elif text.startswith("$"):
        return [], state  # system commands do not move (homing is handled by the caller)
    words: dict[str, float] = {}
    gcodes: list[str] = []
    for letter, value in _WORD.findall(text):
        if letter == "G":
            num = float(value)
            gcodes.append(f"G{int(num)}" if num.is_integer() else f"G{num:g}")
        elif letter == "M":
            continue
        else:
            words[letter] = float(value)
    modal = replace(state.modal)
    machine_coords = False
    for g in gcodes:
        if g in {"G0", "G1", "G2", "G3"}:
            modal.motion = g
        elif g in {"G90", "G91"}:
            modal.distance = g
        elif g in {"G20", "G21"}:
            modal.units = g
        elif g in WCS_CODES:
            modal.wcs = g
        elif g == "G53":
            machine_coords = True
    if "F" in words:
        modal.feed_rate = words["F"]
    new_state = replace(state, modal=modal)
    if jog:
        modal_for_move = replace(modal, motion="G1")
    else:
        modal_for_move = modal
    if not any(axis in words for axis in AXES) or any(g in {"G28", "G30", "G92", "G10"} for g in gcodes):
        return [], new_state  # no axis words, or homing/offset commands handled elsewhere
    scale = INCH_MM if modal.units == "G20" else 1.0
    wco = new_state.wco()
    target = list(state.position)
    for index, axis in enumerate(AXES):
        if axis not in words:
            continue
        value = words[axis] * scale
        if modal.distance == "G91" and not machine_coords:
            target[index] = state.position[index] + value
        elif machine_coords:
            target[index] = value
        else:
            target[index] = value + wco[index]
    end: Vec = tuple(target)
    if modal_for_move.motion in {"G2", "G3"} and not jog:
        points = _arc_points(state.position, end, words, modal_for_move.motion == "G2", scale)
    else:
        points = [end]
    new_state.position = end
    if jog:
        new_state.modal = replace(state.modal)  # $J= modal words apply to the jog only
    return points, new_state


def check_program(
    machine: MachineProfile | None,
    tool,
    lines: Iterable[str],
    start_state: GuardState | None = None,
    *,
    obstacles: Iterable[Obstacle] = (),
    release_allowed: bool = False,
    stop_after: int = 200,
    tools_by_number: dict | None = None,
    tools_by_name: dict | None = None,
) -> list[Violation]:
    """Full pre-check of a program; returns violations with 1-based line numbers.

    Tool changes in the program (T<n> M6, or M0 (Change tool: name)) switch the envelope to the
    new tool and holder for every later move (Block 11)."""
    state = start_state or GuardState()
    obstacles = list(obstacles)
    lines = list(lines)
    if accel.HAS_RUST_MOTION and len(lines) >= SCREEN_FROM_LINES:
        found = _screened_program(machine, tool, lines, state, obstacles, release_allowed, stop_after,
                                  tools_by_number or {}, tools_by_name or {})
        if found is not None:
            return found
    violations: list[Violation] = []
    for number, raw in enumerate(lines, start=1):
        change = re.search(r"\bT(\d+)\s*M0?6\b", raw.upper())
        if change and tools_by_number:
            tool = tools_by_number.get(int(change.group(1)), tool)
        named = re.search(r"Change tool:\s*([^)]+)\)", raw)
        if named and tools_by_name:
            tool = tools_by_name.get(named.group(1).strip(), tool)
        before = state
        points, state = interpret_line(raw, state)
        prev = before.position
        moving_modal = state.modal if not _strip(raw).startswith("$J=") else replace(state.modal, motion="G1")
        for point in points:
            violations.extend(
                check_move(machine, tool, prev, point, moving_modal, obstacles=obstacles, release_allowed=release_allowed, line=number)
            )
            prev = point
        if len(violations) >= stop_after:
            break
    return violations


def _screened_program(machine, tool, lines, state: GuardState, obstacles, release_allowed, stop_after,
                      tools_by_number, tools_by_name) -> list[Violation] | None:
    """check_program with the Rust screen: it finds the moves that break a rule, and check_move judges and words
    exactly those. None: the program needs the Python reader."""
    tools = [tool]
    number_index, name_index = {}, {}
    for source, index in ((tools_by_number, number_index), (tools_by_name, name_index)):
        for key, other in source.items():
            index[key] = len(tools)
            tools.append(other)
    envelopes, axes = [], None
    for each in tools:
        env = ToolEnvelope.from_tool(each)
        envelopes.append((env.radius, env.below_tip, env.height, env.cutting_length,
                          float(machine.z_min_for(each)) if machine is not None else 0.0))
    solids = [(tuple(map(float, o.min_xyz)), tuple(map(float, o.max_xyz)), o.kind not in ("keepout", "fixture"))
              for o in obstacles]
    if machine is not None:
        solids += [(tuple(map(float, z.min_xyz)), tuple(map(float, z.max_xyz)), False) for z in machine.keep_out_zones]
        axes = []
        for axis in AXES:
            lo, hi = machine.hard_bounds(axis)
            limit = machine.soft_limits.get(axis)
            axes.append((float(lo), float(hi), float(limit.margin_min if limit else 0.0), float(limit.margin_max if limit else 0.0),
                         bool(limit and limit.released_min and release_allowed), bool(limit and limit.released_max and release_allowed)))
    modal = state.modal
    motion = int(modal.motion[1:]) if modal.motion in ("G0", "G1", "G2", "G3") else 0
    offsets = [(float(code[1:]), tuple(map(float, at))) for code, at in state.work_offsets.items()]
    moves = accel.rs.screen_program(
        lines, envelopes, 0, {int(k): v for k, v in number_index.items()}, name_index, axes, solids,
        tuple(map(float, state.position)), offsets,
        (motion, modal.distance == "G91", modal.units == "G20", float(modal.wcs[1:])), int(stop_after))
    if moves is None:
        return None
    violations: list[Violation] = []
    last = None
    for line, start, end, motion, index in moves:
        if line != last and len(violations) >= stop_after:
            break
        last = line
        violations.extend(check_move(machine, tools[index], start, end, replace(modal, motion=f"G{motion}"),
                                     obstacles=obstacles, release_allowed=release_allowed, line=line))
    return violations


def blocking(violations: Iterable[Violation]) -> bool:
    """Every violation must be fixed before proceeding (SOFT is already filtered for released axes)."""
    return any(True for _ in violations)


# ---------------------------------------------------------------------- window adapter
class MotionGuard:
    """Binds the checks to the main window's machine, tool, position, fixtures and gates."""

    def __init__(self, window) -> None:
        self.window = window

    # context ----------------------------------------------------------
    def machine(self) -> MachineProfile | None:
        return getattr(self.window, "current_machine", None)

    def tool(self):
        w = self.window
        index = w.tool_name.currentIndex() if hasattr(w, "tool_name") else -1
        tools = getattr(w, "tools", [])
        return tools[index] if 0 <= index < len(tools) else None

    def release_allowed(self) -> bool:
        return bool(self.window.safety.allows("release_soft_limits"))

    def work_offset(self) -> Vec:
        known = getattr(self.window, "last_wco", None)
        if known is None and getattr(self.window, "grbl_controller", None) is None:
            planned = getattr(self.window, "planned_part_zero", None)  # v11 Block 2: from the import, offline only
            known = planned() if planned is not None else None
        return tuple(known or (0.0, 0.0, 0.0))

    def position(self) -> Vec:
        status = getattr(self.window, "grbl_status", None)
        if status is not None and status.machine_position:
            # machines without homing switches: the position the owner set (v3 Block 8)
            offset = getattr(self.window, "user_position_offset", None) or (0.0, 0.0, 0.0)
            return tuple(float(status.machine_position[i]) + float(offset[i]) for i in range(3))
        if status is not None and status.work_position:
            wco = self.work_offset()
            return tuple(status.work_position[i] + wco[i] for i in range(3))
        tracked = getattr(self.window, "tracked_work_pos", [0.0, 0.0, 0.0])
        wco = self.work_offset()
        return tuple(float(tracked[i]) + wco[i] for i in range(3))

    def obstacles(self) -> list[Obstacle]:
        out: list[Obstacle] = []
        manager = getattr(self.window, "fixture_manager", None)
        wco = self.work_offset()
        for fixture in getattr(manager, "fixtures", []) or []:
            if not getattr(fixture, "enabled", True):
                continue
            px, py, pz = fixture.position_mm
            dx, dy, dz = fixture.dimensions_mm
            # v5 Block 2: a running job's KEEP OUT is stored in machine coordinates (absolute in the workspace)
            off = (0.0, 0.0, 0.0) if getattr(fixture, "machine_absolute", False) else wco
            lo = (px - dx / 2 + off[0], py - dy / 2 + off[1], pz + off[2])
            hi = (px + dx / 2 + off[0], py + dy / 2 + off[1], pz + dz + off[2])
            kind = "keepout" if getattr(fixture, "keep_out", False) else "fixture"
            out.append(Obstacle(fixture.name, lo, hi, kind))
        # v8 Block 7: the machine table (its top a hard floor, slot walls with it) and the clamps placed on it,
        # in machine coordinates: keep-out bodies nothing may override
        from basicam.machine_table import TableSpec, table_obstacle_boxes

        machine = self.machine()
        spec = TableSpec.from_dict(getattr(machine, "table", {}) or {}) if machine is not None else None
        for name, lo, hi in table_obstacle_boxes(spec):
            out.append(Obstacle(name, tuple(lo), tuple(hi), "keepout"))
        direction = spec.slot_direction if spec is not None else "X"
        for clamp in getattr(self.window, "table_clamps", []) or []:
            x0, x1, y0, y1, z0, z1 = clamp.box(direction)
            out.append(Obstacle(clamp.name, (x0, y0, z0), (x1, y1, z1), "keepout"))
        return out

    def start_state(self) -> GuardState:
        modal = getattr(self.window, "grbl_modal_state", None) or GrblModalState()
        return GuardState(position=self.position(), modal=replace(modal), work_offsets={"G54": self.work_offset()})

    def pin_locks(self, start: Vec, end: Vec) -> list[Violation]:
        """v4 Block 2: while an axis's limit input reads pressed (Pn:), the locked direction is toward
        the end the axis is nearer to; every move toward it is refused until the input clears."""
        status = getattr(self.window, "grbl_status", None)
        pins = str(getattr(status, "pins", "") or "").upper()
        machine = self.machine()
        out: list[Violation] = []
        if not pins or machine is None:
            return out
        for index, axis in enumerate(AXES):
            if axis not in pins:
                continue
            lo, hi = machine.hard_bounds(axis)
            toward_min = start[index] - lo <= hi - start[index]
            delta = end[index] - start[index]
            if (toward_min and delta < -1e-9) or (not toward_min and delta > 1e-9):
                side = "min" if toward_min else "max"
                out.append(Violation(ViolationKind.HARD,
                                     f"The {axis} limit switch is pressed (at the {axis} {side} end); "
                                     f"move {axis} away from it first", axis))
        return out

    # checks -----------------------------------------------------------
    def check_jog(self, axis: str, distance: float, tool=None) -> list[Violation]:
        start = self.position()
        end = list(start)
        end[AXES.index(axis)] += float(distance)
        return self.pin_locks(start, tuple(end)) + check_move(
            self.machine(), tool if tool is not None else self.tool(), start, tuple(end),
            replace(GrblModalState(), motion="G1"),
            obstacles=self.obstacles(), release_allowed=self.release_allowed(),
        )

    def check_axis_jog(self, axis: str, distance: float, tool=None) -> list[Violation]:
        """X / Y / Z through check_jog; a rotary or extra axis through the multi-axis joint check."""
        axis = axis.upper()
        if axis in AXES:
            return self.check_jog(axis, distance, tool=tool)
        x, y, z = self.position()
        status = getattr(self.window, "grbl_status", None)
        joints = {"X": x, "Y": y, "Z": z}
        for name, value in getattr(status, "axis_values", ()) or ():
            if name not in "XYZ":
                joints[name] = float(value)
        joints.setdefault(axis, 0.0)
        end = dict(joints)
        end[axis] = joints[axis] + float(distance)
        return check_joint_move(self.machine(), self.tool(), joints, end, obstacles=self.obstacles(),
                                release_allowed=self.release_allowed())

    def check_jog_moves(self, moves: dict, tool=None) -> list[Violation]:
        """One jog moving several axes together (relative distances by axis name). ``tool``: check with
        this tool instead of the active one (the manual cut tab's choice)."""
        moves = {a.upper(): float(d) for a, d in moves.items()}
        if len(moves) == 1:
            axis, distance = next(iter(moves.items()))
            return self.check_axis_jog(axis, distance, tool=tool)
        if all(a in AXES for a in moves):
            start = self.position()
            end = tuple(start[i] + moves.get(AXES[i], 0.0) for i in range(3))
            return self.pin_locks(start, end) + check_move(self.machine(), tool if tool is not None else self.tool(),
                                                           start, end,
                                                           replace(GrblModalState(), motion="G1"),
                              obstacles=self.obstacles(), release_allowed=self.release_allowed())
        x, y, z = self.position()
        status = getattr(self.window, "grbl_status", None)
        joints = {"X": x, "Y": y, "Z": z}
        for name, value in getattr(status, "axis_values", ()) or ():
            if name not in "XYZ":
                joints[name] = float(value)
        end = dict(joints)
        for axis, distance in moves.items():
            end[axis] = joints.get(axis, 0.0) + distance
        return check_joint_move(self.machine(), self.tool(), joints, end, obstacles=self.obstacles(),
                                release_allowed=self.release_allowed())

    def check_line(self, command: str) -> list[Violation]:
        return check_program(
            self.machine(), self.tool(), [command], self.start_state(),
            obstacles=self.obstacles(), release_allowed=self.release_allowed(),
        )

    def work_offset_known(self) -> bool:
        return getattr(self.window, "last_wco", None) is not None

    def check_program_text(self, text: str, start: GuardState | None = None, tools_by_number: dict | None = None,
                           tools_by_name: dict | None = None) -> list[Violation]:
        """Pre-check a whole program. Without a known work offset the machine limits cannot be
        placed, so only fixtures (in work coordinates) are checked; streams re-check when connected."""
        machine = self.machine() if self.work_offset_known() else None
        if start is None:
            wco = self.work_offset()
            start = GuardState(position=wco, work_offsets={"G54": wco})
        return check_program(
            machine, self.tool(), text.splitlines(), start,
            obstacles=self.obstacles(), release_allowed=self.release_allowed(),
            tools_by_number=tools_by_number, tools_by_name=tools_by_name,
        )

    def report(self, violations: list[Violation], title: str, show_dialog: bool = True) -> bool:
        """Log violations and raise an alarm; returns True when the motion may proceed."""
        if not violations:
            return True
        w = self.window
        lines = [v.text() for v in violations[:12]]
        if len(violations) > 12:
            lines.append(f"... and {len(violations) - 12} more")
        for line in lines:
            w.terminal_core.log("error" if violations[0].kind in BLOCKING_ALWAYS else "warning", f"{title}: {line}")
        if any(v.kind is ViolationKind.SOFT for v in violations):
            lines.append("Check that the part fits the work area and that the operation is possible.")
        if show_dialog:
            from PySide6.QtWidgets import QMessageBox

            QMessageBox.critical(w, f"Motion guard · {title}", "Refused; fix this before proceeding:\n\n" + "\n".join(lines))
        return False
