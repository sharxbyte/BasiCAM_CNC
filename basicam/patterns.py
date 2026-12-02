"""Patterns (v8 Block 8): rectangular (batch), circular and polygon arrays of parts and of sketch features.

Pure geometry, no Qt. A ``PatternSpec`` is saved with the project and stays editable: changing spacing,
counts or switched-off positions regenerates its copies. Every quantity is a whole number: typed counts are
floored and clamped to what fits (with the reason), spacing is solved from a count, never the reverse.

Positions have stable keys so switched-off ("skipped") positions survive spacing / count changes:
rectangular "r,c" (row along Y, column along X; the optional last row is row ``count_y``, the optional last
column is column ``count_x``), circular "i", polygon "v<i>" for vertices and "c" for the centre.
"""
from __future__ import annotations

import math
import uuid
from dataclasses import asdict, dataclass, field, fields

KINDS = ("rect", "circular", "polygon")


@dataclass
class Placement:
    key: str
    dx: float = 0.0  # translation of the source's reference point (XY, work coordinates)
    dy: float = 0.0
    angle_deg: float = 0.0  # rotation about Z
    pivot: tuple[float, float] = (0.0, 0.0)  # rotation pivot (XY)
    row: int = 0
    col: int = 0


@dataclass
class PatternSpec:
    kind: str = "rect"
    target: str = "part"  # "part" or "feature"
    sources: list[str] = field(default_factory=list)  # part names / sketch feature ids
    pattern_id: str = field(default_factory=lambda: "pat_" + uuid.uuid4().hex[:8])
    # rectangular
    spacing_x: float = 0.0
    spacing_y: float = 0.0
    count_x: int = 1
    count_y: int = 1
    last_row_count: int = 0  # an extra, shorter row after the full rows (0 = none)
    last_col_count: int = 0  # an extra, shorter column after the full columns (0 = none)
    # circular
    centre: tuple[float, float] = (0.0, 0.0)
    count: int = 6
    total_angle_deg: float = 360.0
    rotate_copies: bool = True
    # polygon
    polygon_id: str = ""
    vertex_on: list[bool] = field(default_factory=list)
    centre_on: bool = False
    # slots (feature patterns)
    slot_angle_deg: float = 0.0  # turn each copy about its own centre (they no longer all point at the centre)
    trim: bool = False  # radiating slots: trim where they would meet (else they continue)
    skipped: list[str] = field(default_factory=list)  # switched-off positions (kept as empty space)
    copies: dict = field(default_factory=dict)  # position key -> copy ids (part names / feature ids)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "PatternSpec":
        known = {f.name for f in fields(cls)}
        values = {k: v for k, v in dict(data).items() if k in known}
        for key in ("centre",):
            if key in values:
                values[key] = tuple(float(v) for v in values[key])
        for key in ("count_x", "count_y", "last_row_count", "last_col_count", "count"):
            if key in values:
                values[key] = int(values[key])
        return cls(**values)


# ---------------------------------------------------------------- whole-number counts
def whole(value, minimum: int = 0) -> tuple[int, str]:
    """A typed count as a whole number (floored), with a note when it was not one."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return minimum, f"'{value}' is not a number."
    count = max(int(math.floor(number + 1e-9)), minimum)
    note = "" if abs(number - round(number)) < 1e-9 else f"Counts are whole numbers: {number:g} was rounded down to {count}."
    return count, note


def clamp_count(requested: int, maximum: int | None, what: str = "count", where: str = "the blank") -> tuple[int, str]:
    """Clamp a count to the computed maximum, with the reason."""
    requested = int(requested)
    if maximum is None or requested <= maximum:
        return requested, ""
    return int(maximum), f"At most {maximum} fit in {where}: the {what} was limited to {maximum}."


def spacing_from_count(length: float, count: int) -> float:
    """Spacing that spreads ``count`` copies over ``length`` (between the first and the last)."""
    count = int(count)
    return float(length) / (count - 1) if count > 1 else 0.0


# ---------------------------------------------------------------- rectangular
def rect_keys(spec: PatternSpec) -> list[tuple[str, int, int]]:
    cx, cy = max(int(spec.count_x), 1), max(int(spec.count_y), 1)
    keys = [(f"{r},{c}", r, c) for r in range(cy) for c in range(cx)]
    keys += [(f"{cy},{c}", cy, c) for c in range(min(max(int(spec.last_row_count), 0), cx))]
    keys += [(f"{r},{cx}", r, cx) for r in range(min(max(int(spec.last_col_count), 0), cy))]
    return keys


def rect_placements(spec: PatternSpec, include_skipped: bool = False) -> list[Placement]:
    """Grid positions in a sensible cutting order: row by row, alternating direction (shortest travel)."""
    out = []
    for key, r, c in rect_keys(spec):
        if not include_skipped and key in spec.skipped:
            continue
        out.append(Placement(key, c * spec.spacing_x, r * spec.spacing_y, row=r, col=c))
    out.sort(key=lambda p: (p.row, p.col if p.row % 2 == 0 else -p.col))
    return out


def rect_total(spec: PatternSpec) -> int:
    return len([k for k, _r, _c in rect_keys(spec) if k not in spec.skipped])


def max_rect_counts(source: tuple, spacing: tuple[float, float], area: tuple | None) -> tuple[int | None, int | None]:
    """Most copies in X and Y that keep every copy inside ``area`` (xmin, xmax, ymin, ymax); the pattern
    grows from the source toward +X / +Y. None when there is no area to cap by."""
    if area is None:
        return None, None
    sx0, sx1, sy0, sy1 = source
    out = []
    for lo, hi, a_hi, step in ((sx0, sx1, area[1], spacing[0]), (sy0, sy1, area[3], spacing[1])):
        if step <= 1e-9:
            out.append(1)
            continue
        room = a_hi - hi
        out.append(max(int(math.floor(room / step + 1e-9)) + 1, 0) if room >= -1e-9 else 0)
    return out[0], out[1]


def _overlaps(a, b) -> bool:
    return a[0] < b[1] - 1e-9 and b[0] < a[1] - 1e-9 and a[2] < b[3] - 1e-9 and b[2] < a[3] - 1e-9


def fill_rect(spec: PatternSpec, source: tuple, cursor: tuple[float, float], area: tuple | None = None,
              obstacles=()) -> PatternSpec:
    """Fill as far as the cursor: as many whole copies as fit (inside ``area``); positions that would touch
    an obstacle (clamp, keep-out; XY boxes) are switched off."""
    sx0, sx1, sy0, sy1 = source
    counts = []
    for start, step, at in ((sx0, spec.spacing_x, cursor[0]), (sy0, spec.spacing_y, cursor[1])):
        counts.append(max(int(math.floor((at - start) / step + 1e-9)) + 1, 1) if step > 1e-9 else 1)
    max_x, max_y = max_rect_counts(source, (spec.spacing_x, spec.spacing_y), area)
    spec.count_x = min(counts[0], max_x) if max_x is not None else counts[0]
    spec.count_y = min(counts[1], max_y) if max_y is not None else counts[1]
    spec.count_x, spec.count_y = max(spec.count_x, 1), max(spec.count_y, 1)
    blocked = []
    for p in rect_placements(spec, include_skipped=True):
        box = (sx0 + p.dx, sx1 + p.dx, sy0 + p.dy, sy1 + p.dy)
        if any(_overlaps(box, ob) for ob in obstacles):
            blocked.append(p.key)
    spec.skipped = sorted(set(spec.skipped) | set(blocked))
    return spec


# ---------------------------------------------------------------- circular
def circular_placements(spec: PatternSpec, include_skipped: bool = False,
                        source_point: tuple[float, float] = (0.0, 0.0)) -> list[Placement]:
    """Copies around the centre: a full circle spreads ``count`` copies evenly; a part circle puts the
    first and last at its ends. ``rotate_copies`` off: copies orbit without turning."""
    count = max(int(spec.count), 1)
    total = float(spec.total_angle_deg)
    step = total / count if abs(abs(total) - 360.0) < 1e-9 else (total / (count - 1) if count > 1 else 0.0)
    out = []
    for i in range(count):
        key = str(i)
        if not include_skipped and key in spec.skipped:
            continue
        turn = Placement(key, 0.0, 0.0, i * step, tuple(spec.centre), col=i)
        if spec.rotate_copies:
            out.append(turn)
        else:
            x, y = apply_placement(turn, *source_point)
            out.append(Placement(key, x - source_point[0], y - source_point[1], 0.0, tuple(spec.centre), col=i))
    return out


def circular_total(spec: PatternSpec) -> int:
    return len([i for i in range(max(int(spec.count), 1)) if str(i) not in spec.skipped])


# ---------------------------------------------------------------- polygon
def polygon_placements(spec: PatternSpec, centre: tuple[float, float], vertices: list[tuple[float, float]],
                       source_point: tuple[float, float], include_skipped: bool = False) -> list[Placement]:
    """Copies at a construction polygon's vertices (each switchable) and optionally its centre. A copy at a
    vertex turns about the polygon centre by that vertex's angle (slots keep pointing at the centre)."""
    on = list(spec.vertex_on) + [True] * max(len(vertices) - len(spec.vertex_on), 0)
    out = []
    sx, sy = source_point
    base = math.atan2(sy - centre[1], sx - centre[0]) if (sx, sy) != tuple(centre) else 0.0
    for i, (vx, vy) in enumerate(vertices):
        key = f"v{i}"
        if not on[i] or (not include_skipped and key in spec.skipped):
            continue
        if not spec.rotate_copies:  # straight to the vertex, not turned
            out.append(Placement(key, vx - sx, vy - sy, 0.0, tuple(centre), col=i))
            continue
        angle = math.degrees(math.atan2(vy - centre[1], vx - centre[0]) - base)
        r_src = math.hypot(sx - centre[0], sy - centre[1])
        r_v = math.hypot(vx - centre[0], vy - centre[1])
        # rotate about the centre, then move out to the vertex's radius
        scale_shift = r_v - r_src
        ux, uy = math.cos(math.radians(angle) + base), math.sin(math.radians(angle) + base)
        out.append(Placement(key, ux * scale_shift, uy * scale_shift, angle, tuple(centre), col=i))
    if spec.centre_on and (include_skipped or "c" not in spec.skipped):
        out.append(Placement("c", centre[0] - sx, centre[1] - sy, 0.0, tuple(centre), col=len(vertices)))
    return out


# ---------------------------------------------------------------- applying a placement
def apply_placement(p: Placement, x: float, y: float) -> tuple[float, float]:
    """Where a point of the source goes for this placement: rotate about the pivot, then translate."""
    if abs(p.angle_deg) > 1e-12:
        a = math.radians(p.angle_deg)
        px, py = p.pivot
        x, y = px + (x - px) * math.cos(a) - (y - py) * math.sin(a), py + (x - px) * math.sin(a) + (y - py) * math.cos(a)
    return x + p.dx, y + p.dy


def placement_matrix(p: Placement):
    """4x4 matrix of the placement (rotation about Z through the pivot, then the translation)."""
    import numpy as np

    a = math.radians(p.angle_deg)
    c, s = math.cos(a), math.sin(a)
    px, py = p.pivot
    m = np.eye(4)
    m[:2, :2] = [[c, -s], [s, c]]
    m[0, 3] = px - c * px + s * py + p.dx
    m[1, 3] = py - s * px - c * py + p.dy
    return m


def trimmed_inner_radius(width: float, step_deg: float) -> float:
    """Radiating slots of ``width`` at ``step`` degrees apart stop touching beyond this radius (their centre
    lines are a width apart there): trimming moves each slot's inner end out to it."""
    half = math.radians(abs(step_deg)) / 2.0
    return float(width) / (2.0 * math.sin(half)) if half > 1e-9 else 0.0


def placements(spec: PatternSpec, *, polygon=None, source_point=(0.0, 0.0), include_skipped=False) -> list[Placement]:
    """All placements of a pattern (``polygon`` = (centre, vertices) for polygon patterns)."""
    if spec.kind == "rect":
        return rect_placements(spec, include_skipped)
    if spec.kind == "circular":
        return circular_placements(spec, include_skipped, source_point)
    if polygon is None:
        return []
    return polygon_placements(spec, polygon[0], polygon[1], source_point, include_skipped)


def total(spec: PatternSpec, polygon=None) -> int:
    if spec.kind == "rect":
        return rect_total(spec)
    if spec.kind == "circular":
        return circular_total(spec)
    return len(placements(spec, polygon=polygon))
