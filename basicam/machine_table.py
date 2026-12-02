"""The machine table (v8 Block 7): its size, position and T-slots, clamps placed in the slots, and parts
or stock resting on the table or on a fixture.

The table is optional and belongs to the machine (``MachineProfile.table``, empty = no table); placed
clamps belong to the job (saved in the project). Everything here is in machine coordinates (mm) and free
of Qt; the window converts to the view's work coordinates.

T-slot sizes follow DIN 650 (opening a, head width b, head height c, total depth h, nominal middle of the
tolerance ranges). Hobby tables with "T6" slots follow no standard: the T6 preset holds common
proportions (6 mm opening, about 11 mm head) and every value can be adjusted to the owner's table.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, fields

# preset: opening a, head width b, head height c, total depth h (mm)
SLOT_PRESETS = {
    "T6": (6.0, 11.0, 4.0, 11.0),  # loose hobby size: check and adjust to your table
    "T8": (8.0, 14.5, 6.0, 16.5),
    "T10": (10.0, 17.0, 7.0, 19.0),
    "T12": (12.0, 20.0, 8.0, 22.5),
    "T14": (14.0, 24.0, 9.0, 25.5),
}
PRESET_NAMES = tuple(SLOT_PRESETS) + ("Custom",)

# clamp presets for a T8 slot (length across, width, height above the table, incl. stud and nut), scaled
# to the slot opening for other sizes
CLAMP_PRESETS = {
    "Step clamp": (60.0, 16.0, 38.0),
    "Strap clamp": (80.0, 20.0, 32.0),
    "Toe clamp": (32.0, 20.0, 14.0),
    "Cam clamp": (45.0, 30.0, 26.0),
    "Box": (30.0, 30.0, 30.0),
}


@dataclass
class TableSpec:
    length_mm: float = 300.0  # along X
    width_mm: float = 200.0  # along Y
    thickness_mm: float = 15.0
    x_mm: float = 0.0  # the table's front-left corner in machine coordinates
    y_mm: float = 0.0
    top_z_mm: float = -80.0  # the table top in machine Z
    slot_count: int = 4
    slot_direction: str = "X"  # the slots run along X (or Y)
    slot_pitch_mm: float = 50.0  # between slot centres
    slot_offset_mm: float = 25.0  # first slot centre from the table edge
    slot_preset: str = "T6"
    slot_opening_mm: float = 6.0
    slot_head_width_mm: float = 11.0
    slot_head_height_mm: float = 4.0
    slot_depth_mm: float = 11.0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict | None) -> "TableSpec | None":
        """None for an empty dict: no table defined."""
        if not data:
            return None
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in dict(data).items() if k in known})

    def apply_preset(self, name: str) -> None:
        self.slot_preset = name
        if name in SLOT_PRESETS:
            self.slot_opening_mm, self.slot_head_width_mm, self.slot_head_height_mm, self.slot_depth_mm = SLOT_PRESETS[name]

    # --- slots --------------------------------------------------------------------------------
    def slot_offsets(self) -> list[float]:
        """Slot centre positions across the slots (Y for slots along X), machine coordinates."""
        base = self.y_mm if self.slot_direction == "X" else self.x_mm
        span = self.width_mm if self.slot_direction == "X" else self.length_mm
        out = []
        for i in range(max(int(self.slot_count), 0)):
            c = base + self.slot_offset_mm + i * self.slot_pitch_mm
            if base + self.slot_opening_mm / 2.0 <= c <= base + span - self.slot_opening_mm / 2.0:
                out.append(c)
        return out

    def slot_segments(self) -> list[tuple[tuple[float, float, float], tuple[float, float, float]]]:
        """Each slot's centre line on the table top."""
        z = self.top_z_mm
        if self.slot_direction == "X":
            return [((self.x_mm, c, z), (self.x_mm + self.length_mm, c, z)) for c in self.slot_offsets()]
        return [((c, self.y_mm, z), (c, self.y_mm + self.width_mm, z)) for c in self.slot_offsets()]

    def nearest_slot(self, x: float, y: float) -> tuple[int, tuple[float, float, float]] | None:
        """(slot index, the point on its centre line nearest (x, y), clamped to the table)."""
        offsets = self.slot_offsets()
        if not offsets:
            return None
        across = y if self.slot_direction == "X" else x
        index = min(range(len(offsets)), key=lambda i: abs(offsets[i] - across))
        if self.slot_direction == "X":
            along = min(max(x, self.x_mm), self.x_mm + self.length_mm)
            return index, (along, offsets[index], self.top_z_mm)
        along = min(max(y, self.y_mm), self.y_mm + self.width_mm)
        return index, (offsets[index], along, self.top_z_mm)

    def bounds(self) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        lo = (self.x_mm, self.y_mm, self.top_z_mm - self.thickness_mm)
        hi = (self.x_mm + self.length_mm, self.y_mm + self.width_mm, self.top_z_mm)
        return lo, hi

    def solid_boxes(self) -> list[tuple[float, float, float, float, float, float]]:
        """The table as boxes (xmin, xmax, ymin, ymax, zmin, zmax): the slab under the slots and the strips
        between slot openings (the openings are recesses)."""
        (x0, y0, z0), (x1, y1, z1) = self.bounds()
        depth = min(max(self.slot_depth_mm, 0.0), self.thickness_mm)
        boxes = [(x0, x1, y0, y1, z0, z1 - depth)] if depth < self.thickness_mm else []
        half = self.slot_opening_mm / 2.0
        cuts = sorted(self.slot_offsets())
        lo_edge = y0 if self.slot_direction == "X" else x0
        hi_edge = y1 if self.slot_direction == "X" else x1
        edges = [lo_edge] + [v for c in cuts for v in (c - half, c + half)] + [hi_edge]
        for a, b in zip(edges[0::2], edges[1::2]):
            if b - a <= 1e-6:
                continue
            if self.slot_direction == "X":
                boxes.append((x0, x1, a, b, z1 - depth, z1))
            else:
                boxes.append((a, b, y0, y1, z1 - depth, z1))
        return boxes


def table_obstacle_boxes(spec: TableSpec | None) -> list[tuple[str, tuple[float, float, float], tuple[float, float, float]]]:
    """Machine bodies for the motion guard: the table up to its top (a hard floor; a slot is below the top
    too, so slot walls are guarded with it)."""
    if spec is None:
        return []
    lo, hi = spec.bounds()
    return [("table", lo, hi)]


# ---------------------------------------------------------------- clamps placed for a job
@dataclass
class PlacedClamp:
    name: str
    preset: str = "Step clamp"
    x_mm: float = 0.0  # the stud in the slot, machine coordinates
    y_mm: float = 0.0
    z_mm: float = 0.0  # the table top under it
    length_mm: float = 60.0  # across the slot (towards the work)
    width_mm: float = 16.0  # along the slot
    height_mm: float = 38.0
    slot_index: int = -1  # -1: placed free
    facing: float = 1.0  # +1 / -1: which side of the slot the clamp reaches to

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "PlacedClamp":
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in dict(data).items() if k in known})

    def box(self, slot_direction: str = "X") -> tuple[float, float, float, float, float, float]:
        """(xmin, xmax, ymin, ymax, zmin, zmax): reaching ``length`` across the slot from a short way behind
        the stud, ``width`` along the slot."""
        back = min(self.length_mm * 0.25, 12.0)
        a, b = sorted((-back * self.facing, (self.length_mm - back) * self.facing))
        w = self.width_mm / 2.0
        if slot_direction == "X":  # across the slot = Y
            return (self.x_mm - w, self.x_mm + w, self.y_mm + a, self.y_mm + b, self.z_mm, self.z_mm + self.height_mm)
        return (self.x_mm + a, self.x_mm + b, self.y_mm - w, self.y_mm + w, self.z_mm, self.z_mm + self.height_mm)


def clamp_size(preset: str, slot_opening_mm: float) -> tuple[float, float, float]:
    """A preset's typical size for a slot (T8 values scaled by the opening)."""
    length, width, height = CLAMP_PRESETS.get(preset, CLAMP_PRESETS["Box"])
    scale = max(float(slot_opening_mm), 1.0) / 8.0 if preset != "Box" else 1.0
    return length * scale, width * scale, height * scale


def snap_clamp(spec: TableSpec | None, clamp: PlacedClamp, x: float, y: float) -> PlacedClamp:
    """Follow the mouse: the stud snaps into the nearest slot and slides along it; the clamp reaches
    toward the side the mouse is on. Without a table it stays where the mouse is."""
    if spec is None:
        clamp.x_mm, clamp.y_mm, clamp.slot_index = float(x), float(y), -1
        return clamp
    hit = spec.nearest_slot(x, y)
    if hit is None:
        clamp.x_mm, clamp.y_mm, clamp.z_mm, clamp.slot_index = float(x), float(y), spec.top_z_mm, -1
        return clamp
    index, (sx, sy, sz) = hit
    across = (y - sy) if spec.slot_direction == "X" else (x - sx)
    clamp.x_mm, clamp.y_mm, clamp.z_mm, clamp.slot_index = sx, sy, sz, index
    clamp.facing = 1.0 if across >= 0 else -1.0
    return clamp


# ---------------------------------------------------------------- parts on fixtures / the table
def rest_offset(part_lo_z: float, part_hi_z: float, support_top_z: float, mode: str = "top", depth: float = 0.0) -> float:
    """Z shift that puts a part on a support: "top" = its bottom on the support's top; "inset" = its top
    ``depth`` above the support's top (the part sits down into the fixture by the rest)."""
    if mode == "inset":
        return (support_top_z + float(depth)) - part_hi_z
    return support_top_z - part_lo_z


def centre_over(part_lo, part_hi, support_lo, support_hi) -> tuple[float, float]:
    """XY shift that puts a part's centre over the support when its centre is outside it (else none)."""
    cx, cy = (part_lo[0] + part_hi[0]) / 2.0, (part_lo[1] + part_hi[1]) / 2.0
    if support_lo[0] <= cx <= support_hi[0] and support_lo[1] <= cy <= support_hi[1]:
        return 0.0, 0.0
    return (support_lo[0] + support_hi[0]) / 2.0 - cx, (support_lo[1] + support_hi[1]) / 2.0 - cy


def distance(a, b) -> float:
    return math.dist(tuple(a), tuple(b))


__all__ = [
    "CLAMP_PRESETS", "PRESET_NAMES", "PlacedClamp", "SLOT_PRESETS", "TableSpec", "centre_over", "clamp_size",
    "rest_offset", "snap_clamp", "table_obstacle_boxes",
]
