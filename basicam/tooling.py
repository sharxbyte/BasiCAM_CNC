from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
import math

import numpy as np
import pyvista as pv

COLLET_GRIP_MM = 12.0  # length of tool held in the collet


TOOL_TYPES = (
    "End mill",
    "Ball end mill",
    "Drill",
    "Tap",
    "Reamer",
    "Countersink",
    "Fly cutter",
    "Spiral flute cutter",
    "Router bit",
    "T-slot cutter",
    "Dovetail cutter",
    "V-bit",
    "Chamfer mill",
    "Custom",
)
# v7 Block 5 (checked against Harvey / Sandvik style catalogue drawings):
# - "Groove cutter" was not a milling tool type of its own; such tools are T-slot cutters (head + plain neck).
# - Head-type cutters cut only with their head: the neck between head and shank has no flutes and no edge.
# - Straight-fluted by default: reamers (spiral only when chosen), countersinks, V-bits, chamfer mills,
#   T-slot and dovetail cutters; fly cutters have inserts, no flutes. End mills, drills: 30° helix.
HEAD_TYPES = frozenset({"T-slot cutter", "Dovetail cutter", "Fly cutter"})
STRAIGHT_FLUTE_TYPES = frozenset({"Reamer", "Countersink", "V-bit", "Chamfer mill", "T-slot cutter", "Dovetail cutter",
                                  "Fly cutter"})
DEFAULT_HELIX = {"Tap": 35.0}  # a spiral-flute tap; types not listed: 30° unless straight-fluted
LEGACY_TYPES = {"Groove cutter": "T-slot cutter"}
# v8 Block 5: defaults that were replaced by catalogue proportions (updated only if untouched)
OLD_DEFAULTS = {
    "12 mm dovetail": ({"diameter_mm": 12.0, "cutting_length_mm": 6.0, "flute_length_mm": 18.0, "shank_diameter_mm": 8.0,
                        "neck_diameter_mm": 0.0},
                       {"cutting_length_mm": 4.0, "flute_length_mm": 10.0, "shank_diameter_mm": 12.0, "flute_count": 6}),
}
COUNT_LABELS = {"Fly cutter": "Inserts", "T-slot cutter": "Teeth", "Dovetail cutter": "Teeth"}


def count_label(tool_type: str) -> str:
    """What the count field is called for this tool type (v8 Block 5)."""
    return COUNT_LABELS.get(tool_type, "Flutes")


def update_old_defaults(tool) -> bool:
    """A tool still carrying a replaced default gets the catalogue values; returns True if changed."""
    entry = OLD_DEFAULTS.get(tool.name)
    if entry is None:
        return False
    old, new = entry
    if any(abs(float(getattr(tool, k)) - v) > 1e-9 for k, v in old.items()):
        return False  # the owner changed it: keep it
    for key, value in new.items():
        setattr(tool, key, value)
    tool.profile_points = default_profile(tool) if tool.profile_mode != "custom" else tool.profile_points
    return True


def default_helix(tool_type: str) -> float:
    if tool_type in STRAIGHT_FLUTE_TYPES:
        return 0.0
    return DEFAULT_HELIX.get(tool_type, 30.0)


@dataclass
class ToolDefinition:
    name: str
    tool_type: str
    diameter_mm: float = 6.0
    tip_diameter_mm: float = 0.0
    included_angle_deg: float = 118.0
    flute_count: int = 2
    overall_length_mm: float = 60.0
    flute_length_mm: float = 20.0
    shank_diameter_mm: float = 6.0
    cutting_length_mm: float = 18.0
    profile_points: list[tuple[float, float]] = field(default_factory=list)
    corner_radius_mm: float = 0.0  # bull nose end mills (0 = sharp corner)
    holder_diameter_mm: float = 0.0  # tool holder / collet nut: part of the collision envelope
    holder_length_mm: float = 0.0
    holder: str = ""  # v8 Block 6: the holder / collet it sits in (from the machine's Tool holding)
    # lathe tools (v2 Block 21); lathe_kind "" = a milling tool
    lathe_kind: str = ""  # "turning", "boring", "grooving", "parting", "threading", "drill"
    insert_shape: str = "C"  # C D V W T R S
    nose_radius_mm: float = 0.4
    holder_angle_deg: float = 95.0
    orientation: str = "OD"  # "OD", "ID" or "face"
    groove_width_mm: float = 0.0
    thread_pitch_min_mm: float = 0.0
    thread_pitch_max_mm: float = 0.0
    min_bore_mm: float = 0.0
    station: int = 0  # turret station (0 = any)
    # v3 Block 4: every length is measured from the tip (Z = 0) upward.
    # cutting_length_mm = end of the cutting edge; flute_length_mm = end of the flute (>= cutting);
    # reach_mm = end of a reduced neck (0 = no neck); taper_angle_deg is per side.
    neck_diameter_mm: float = 0.0
    reach_mm: float = 0.0
    taper_angle_deg: float = 0.0
    helix_angle_deg: float = 30.0
    profile_mode: str = "generated"  # "generated" from the dimensions, or "custom" (edited points)
    spiral_flutes: bool = False  # v7 Block 5: reamers are straight-fluted unless this is on
    # v10 Block 4: the tool offset table
    tool_number: int = 0  # T / H number (0 = not numbered)
    wear_offset_mm: float = 0.0  # diameter wear: added to the diameter for cutter compensation and toolpaths
    stick_out_set_mm: float = 0.0  # measured length out of the collet / holder (0 = overall length - grip)
    length_offset_mm: float | None = None  # measured Z length offset; None = blank, measure at the tool change
    undercut: bool = False  # v10 Block 9: head wider than the neck / shank (keyseat...): exits sideways only

    def __post_init__(self) -> None:
        if self.tool_type == "Custom":
            self.profile_mode = "custom"
        if self.profile_mode != "custom" or not self.profile_points:
            self.profile_points = default_profile(self)

    def max_radius_mm(self) -> float:
        """Widest radius of the tool body (cutting edge, neck or shank), for the collision envelope."""
        radii = [float(r) for r, _z in self.profile_points] or [self.diameter_mm / 2.0]
        return max(max(radii), float(self.shank_diameter_mm) / 2.0, float(self.diameter_mm) / 2.0)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> ToolDefinition:
        known = {f.name for f in fields(cls)}
        values = {key: value for key, value in dict(data).items() if key in known}
        values.setdefault("name", "Tool")
        values.setdefault("tool_type", "End mill")
        values["tool_type"] = LEGACY_TYPES.get(values["tool_type"], values["tool_type"])  # v7 Block 5
        values["profile_points"] = [tuple(point) for point in values.get("profile_points", [])]
        values["length_offset_mm"] = parse_length_offset(values.get("length_offset_mm"))
        if "profile_mode" not in values and values["profile_points"]:
            # Tools saved before v3: a profile the owner edited stays as a custom profile; an
            # untouched default profile is regenerated from the dimensions.
            probe = cls(**{**values, "profile_points": [], "profile_mode": "generated"})
            legacy = legacy_default_profile(probe)
            stored = values["profile_points"]
            same = len(stored) == len(legacy) and all(
                abs(a[0] - b[0]) < 1e-6 and abs(a[1] - b[1]) < 1e-6 for a, b in zip(stored, legacy)
            )
            values["profile_mode"] = "generated" if same else "custom"
        return cls(**values)

    @property
    def stick_out_mm(self) -> float:
        """Length out of the collet: the measured stick-out when set (v10 Block 4), else the overall length
        minus the 12 mm held in the collet."""
        if float(self.stick_out_set_mm or 0.0) > 0.0:
            return float(self.stick_out_set_mm)
        return max(0.0, float(self.overall_length_mm) - COLLET_GRIP_MM)

    @property
    def is_undercut(self) -> bool:
        """T-slot / dovetail cutters, or any tool marked undercut: it cannot retract inside material."""
        from basicam.cut_direction import is_undercut_tool

        return is_undercut_tool(self)

    @property
    def effective_diameter_mm(self) -> float:
        """Diameter plus its wear offset: what cutter compensation and the toolpath radius use."""
        return max(0.0, float(self.diameter_mm) + float(self.wear_offset_mm or 0.0))


def parse_length_offset(value) -> float | None:
    """A blank length offset stays blank (None): it is never turned into 0."""
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return float(text)
        except ValueError:
            return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def length_offset_for_change(tool, indexed_holders: bool) -> float | None:
    """The length offset a tool change may reuse: only with indexed / preset holders and a measured value.
    None means the Z offset must be set at this tool change (v10 Blocks 4-5)."""
    if not indexed_holders or tool is None:
        return None
    return parse_length_offset(getattr(tool, "length_offset_mm", None))


def stick_out_warning(tool, depth_mm: float, clearance_mm: float = 2.0) -> str:
    """'' when the tool sticks out far enough for the cut depth plus clearance, else why not."""
    if tool is None:
        return ""
    stick = float(getattr(tool, "stick_out_mm", 0.0) or 0.0)
    need = float(depth_mm or 0.0) + float(clearance_mm)
    if stick <= 0.0 or depth_mm <= 0.0 or stick >= need:
        return ""
    return (f"{tool.name}: sticks out {stick:.1f} mm, less than the cut depth {float(depth_mm):.1f} mm plus "
            f"{float(clearance_mm):.1f} mm clearance: the holder would hit the work.")


OFFSET_COLUMNS = ("T", "Tool", "Diameter", "Wear (dia)", "Stick-out", "Length (Z)")


def offset_row(tool) -> list[str]:
    """One offset-table row as text; a blank length stays blank."""
    length = parse_length_offset(getattr(tool, "length_offset_mm", None))
    return [
        str(int(getattr(tool, "tool_number", 0) or 0) or ""),
        str(tool.name),
        f"{float(tool.diameter_mm):.3f}",
        f"{float(getattr(tool, 'wear_offset_mm', 0.0) or 0.0):+.3f}",
        f"{float(tool.stick_out_mm):.2f}",
        "" if length is None else f"{length:.3f}",
    ]


def offsets_dict(tools) -> dict:
    """{tool name: offsets} for the project bundle."""
    return {
        str(t.name): {
            "tool_number": int(getattr(t, "tool_number", 0) or 0),
            "wear_offset_mm": float(getattr(t, "wear_offset_mm", 0.0) or 0.0),
            "stick_out_set_mm": float(getattr(t, "stick_out_set_mm", 0.0) or 0.0),
            "length_offset_mm": parse_length_offset(getattr(t, "length_offset_mm", None)),
        }
        for t in tools or []
    }


def apply_offsets(tools, saved: dict | None) -> int:
    """Put saved offsets back on the inventory tools with the same name; returns how many matched."""
    count = 0
    for tool in tools or []:
        data = (saved or {}).get(str(tool.name))
        if not isinstance(data, dict):
            continue
        tool.tool_number = int(data.get("tool_number", 0) or 0)
        tool.wear_offset_mm = float(data.get("wear_offset_mm", 0.0) or 0.0)
        tool.stick_out_set_mm = float(data.get("stick_out_set_mm", 0.0) or 0.0)
        tool.length_offset_mm = parse_length_offset(data.get("length_offset_mm"))
        count += 1
    return count


SHANK_CHAMFER_DEG = 30.0  # step between neck / flutes and the shank


def _upper_body(tool: ToolDefinition, points: list[tuple[float, float]], radius: float, z: float) -> None:
    """Flute end -> neck -> 30 degree chamfer -> shank up to the overall length."""
    total = max(float(tool.overall_length_mm), z + 0.5)
    shank = max(float(tool.shank_diameter_mm) / 2.0, 0.05)
    neck = float(tool.neck_diameter_mm) / 2.0
    reach = float(tool.reach_mm)
    if neck > 0.0 and reach > z + 1e-6:
        neck = min(neck, radius) if radius > 0 else neck
        if abs(neck - radius) > 1e-9:
            points.append((neck, z))
        points.append((neck, min(reach, total)))
        radius, z = neck, min(reach, total)
    if abs(shank - radius) > 1e-9 and z < total:
        rise = abs(shank - radius) * math.tan(math.radians(SHANK_CHAMFER_DEG))
        z = min(z + rise, total)
        points.append((shank, z))
    if z < total:
        points.append((shank, total))
    elif points[-1] != (shank, total):
        points.append((shank, total))


def _dedupe(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for r, z in points:
        point = (round(float(r), 6), round(float(z), 6))
        if not out or out[-1] != point:
            out.append(point)
    return out


def default_profile(tool: ToolDefinition) -> list[tuple[float, float]]:
    """Revolved half-profile (radius, Z from the tip) generated from the tool's dimensions.

    The cutting edge runs from the tip up to the cutting length; the flute continues to the flute
    length; then the optional neck to the reach, a short 30 degree chamfer and the shank."""
    radius = max(tool.diameter_mm / 2.0, 0.05)
    total = max(float(tool.overall_length_mm), 1.0)
    cut = min(max(float(tool.cutting_length_mm), 0.1), total)
    flute = min(max(float(tool.flute_length_mm), cut), total)
    tip_radius = min(max(tool.tip_diameter_mm / 2.0, 0.0), radius)
    taper = math.tan(math.radians(max(0.0, min(float(tool.taper_angle_deg), 30.0))))
    kind = tool.tool_type
    pts: list[tuple[float, float]] = []

    if kind == "Ball end mill":
        pts.append((0.0, 0.0))
        for angle in np.linspace(0.0, math.pi / 2, 9)[1:]:
            pts.append((radius * math.sin(float(angle)), radius * (1 - math.cos(float(angle)))))
        top = radius + max(cut - radius, 0.0) * taper
        pts.append((top, cut))
        if flute > cut:
            pts.append((top, flute))
        _upper_body(tool, pts, top, flute)
        return _dedupe(pts)

    if kind in {"Drill", "V-bit", "Countersink", "Chamfer mill"}:
        angle = math.radians(min(max(tool.included_angle_deg, 10.0), 170.0) / 2)
        cone = (radius - tip_radius) / max(math.tan(angle), 0.05)
        start = tip_radius if kind in {"Countersink", "Chamfer mill"} else 0.0
        if start > 0:
            pts.append((0.0, 0.0))
        pts.append((start, 0.0))
        cone_top = min(cone, flute)
        pts.append((start + (radius - start) * (cone_top / cone if cone > 0 else 1.0), cone_top))
        if flute > cone_top:
            pts.append((radius, flute))
        _upper_body(tool, pts, pts[-1][0], flute)
        return _dedupe(pts)

    if kind in {"T-slot cutter", "Fly cutter"}:
        # the cutting length is the head thickness; a neck joins the head to the shank
        head = cut
        # v8 Block 5: a catalogue T-slot neck is about 0.42 x the head diameter, never under half the shank
        neck_r = float(tool.neck_diameter_mm) / 2.0 or min(max(radius * 0.42, tool.shank_diameter_mm / 4.0), radius * 0.9)
        if kind == "Fly cutter":
            neck_r = max(tool.shank_diameter_mm / 2.0, 0.05)
        pts += [(0.0, 0.0), (radius, 0.0), (radius, head), (min(neck_r, radius), head)]
        z = max(flute, head)
        pts.append((min(neck_r, radius), z))
        _upper_body(tool, pts, min(neck_r, radius), z)
        return _dedupe(pts)

    if kind == "Dovetail cutter":
        side = math.radians(min(max(tool.included_angle_deg, 30.0), 89.0))
        top = max(radius - cut / math.tan(side), 0.05)
        pts += [(0.0, 0.0), (radius, 0.0), (top, cut)]
        # v8 Block 5: neck about 90 % of the head's top diameter, never thinner than half the shank
        generated = min(max(0.9 * top, tool.shank_diameter_mm / 4.0), top)
        neck_r = min(float(tool.neck_diameter_mm) / 2.0 or generated, radius)
        if abs(neck_r - top) > 1e-9:
            pts.append((neck_r, cut))
        if flute > cut:
            pts.append((neck_r, flute))
        _upper_body(tool, pts, neck_r, flute)
        return _dedupe(pts)

    if kind in {"Tap", "Reamer"}:
        lead = min(radius * 0.35, cut * 0.25)
        pts += [(0.0, 0.0), (max(radius - lead, tip_radius), 0.0), (radius, lead), (radius, cut)]
        if flute > cut:
            pts.append((radius, flute))
        _upper_body(tool, pts, radius, flute)
        return _dedupe(pts)

    # End mill, bull nose (corner radius), router bit, spiral flute cutter, tapered end mill
    corner = min(max(float(tool.corner_radius_mm), 0.0), radius)
    pts.append((0.0, 0.0))
    if corner > 0:
        pts.append((radius - corner, 0.0))
        for angle in np.linspace(0.0, math.pi / 2, 6)[1:]:
            pts.append((radius - corner + corner * math.sin(float(angle)), corner * (1 - math.cos(float(angle)))))
    else:
        pts.append((radius, 0.0))
    top = radius + cut * taper
    pts.append((top, cut))
    if flute > cut:
        pts.append((top, flute))
    _upper_body(tool, pts, top, flute)
    return _dedupe(pts)


def validate_tool(tool: ToolDefinition) -> list[str]:
    """Contradictory dimensions, in plain words (empty when the tool is consistent)."""
    problems: list[str] = []
    if tool.diameter_mm <= 0:
        problems.append("The cutting diameter must be more than 0.")
    if tool.cutting_length_mm > tool.flute_length_mm + 1e-9:
        problems.append("The cutting length cannot be longer than the flute length.")
    if tool.flute_length_mm > tool.overall_length_mm + 1e-9:
        problems.append("The flute length cannot be longer than the overall length.")
    if tool.reach_mm > tool.overall_length_mm + 1e-9:
        problems.append("The reach cannot be longer than the overall length.")
    if tool.neck_diameter_mm > 0 and tool.tool_type not in HEAD_TYPES:
        if tool.neck_diameter_mm >= tool.diameter_mm:
            problems.append("A neck must be narrower than the cutting diameter.")
        if 0 < tool.reach_mm <= tool.flute_length_mm:
            problems.append("The reach (end of the neck) must be beyond the flute length.")
    if tool.tip_diameter_mm > tool.diameter_mm + 1e-9:
        problems.append("The tip diameter cannot be larger than the cutting diameter.")
    if tool.corner_radius_mm * 2 > tool.diameter_mm + 1e-9:
        problems.append("The corner radius cannot be more than half the cutting diameter.")
    if tool.shank_diameter_mm <= 0:
        problems.append("The shank diameter must be more than 0.")
    if tool.tool_type == "Dovetail cutter" and tool.neck_diameter_mm > 0:
        side = math.radians(min(max(tool.included_angle_deg, 30.0), 89.0))
        top = max(tool.diameter_mm - 2.0 * tool.cutting_length_mm / math.tan(side), 0.1)
        if tool.neck_diameter_mm < 0.5 * top:
            problems.append("This dovetail neck is thinner than half the head's top: catalogue necks are about 90 %.")
    return problems


def legacy_default_profile(tool: ToolDefinition) -> list[tuple[float, float]]:
    """Profile generator before v3 (used only to recognise untouched old profiles)."""
    radius = max(tool.diameter_mm / 2, 0.05)
    shank_radius = max(tool.shank_diameter_mm / 2, 0.05)
    total = max(tool.overall_length_mm, 1.0)
    flute = min(max(tool.flute_length_mm, 0.5), total * 0.9)
    tip_radius = min(max(tool.tip_diameter_mm / 2, 0.0), radius)

    if tool.tool_type == "Ball end mill":
        profile = [(0.0, 0.0)]
        for angle in np.linspace(0.0, math.pi / 2, 9)[1:]:
            profile.append((radius * math.sin(float(angle)), radius * (1 - math.cos(float(angle)))))
        profile.extend([(radius, flute), (shank_radius, total)])
        return profile

    if tool.tool_type in {"Drill", "V-bit", "Countersink", "Chamfer mill"}:
        angle = math.radians(min(max(tool.included_angle_deg, 10.0), 170.0) / 2)
        cone_height = min(max((radius - tip_radius) / max(math.tan(angle), 0.05), 0.5), flute)
        start_radius = tip_radius if tool.tool_type == "Countersink" else 0.0
        return [(start_radius, 0.0), (radius, cone_height), (radius, flute), (shank_radius, total)]

    if tool.tool_type in {"T-slot cutter", "Groove cutter"}:
        neck_radius = min(shank_radius, radius * 0.35)
        head_height = min(max(tool.cutting_length_mm * 0.35, 1.0), flute * 0.6)
        return [
            (0.0, 0.0),
            (radius, 0.0),
            (radius, head_height),
            (neck_radius, head_height),
            (neck_radius, flute),
            (shank_radius, total),
        ]

    if tool.tool_type == "Dovetail cutter":
        neck_radius = min(shank_radius, radius * 0.35)
        head_height = min(max(tool.cutting_length_mm * 0.4, 1.0), flute * 0.65)
        return [
            (0.0, 0.0),
            (radius, 0.0),
            (radius * 0.85, head_height),
            (neck_radius, head_height + 0.4),
            (neck_radius, flute),
            (shank_radius, total),
        ]

    return [(0.0, 0.0), (radius, 0.0), (radius, flute), (shank_radius, total)]


def tool_envelope_mesh(tool: ToolDefinition, resolution: int = 48) -> pv.PolyData:
    """Revolved envelope of the tool (no flutes): used by the motion guard and the simulation."""
    return _revolve_profile(tool, resolution)


def create_tool_mesh(tool: ToolDefinition, resolution: int = 48) -> pv.PolyData:
    """Alias of tool_envelope_mesh for existing callers."""
    return _revolve_profile(tool, resolution)


def _revolve_profile(tool: ToolDefinition, resolution: int = 48) -> pv.PolyData:
    if len(tool.profile_points) < 2:
        raise ValueError("A tool profile needs at least two radius/length points.")
    if any(radius < 0 or height < 0 for radius, height in tool.profile_points):
        raise ValueError("Tool profile radius and axial length must be non-negative.")

    angular_steps = max(12, resolution)
    angles = np.linspace(0.0, 2 * math.pi, angular_steps, endpoint=False)
    points: list[tuple[float, float, float]] = []
    rings: list[list[int]] = []
    for radius, height in tool.profile_points:
        if radius == 0:
            rings.append([len(points)])
            points.append((0.0, 0.0, height))
        else:
            ring = []
            for angle in angles:
                ring.append(len(points))
                points.append(
                    (radius * float(np.cos(angle)), radius * float(np.sin(angle)), height)
                )
            rings.append(ring)

    faces: list[int] = []
    for first_ring, second_ring in zip(rings, rings[1:]):
        if len(first_ring) == 1:
            apex = first_ring[0]
            for index in range(angular_steps):
                next_index = (index + 1) % angular_steps
                faces.extend((3, apex, second_ring[next_index], second_ring[index]))
        elif len(second_ring) == 1:
            apex = second_ring[0]
            for index in range(angular_steps):
                next_index = (index + 1) % angular_steps
                faces.extend((3, first_ring[index], first_ring[next_index], apex))
        else:
            for index in range(angular_steps):
                next_index = (index + 1) % angular_steps
                faces.extend(
                    (
                        3,
                        first_ring[index],
                        first_ring[next_index],
                        second_ring[next_index],
                    )
                )
                faces.extend(
                    (
                        3,
                        first_ring[index],
                        second_ring[next_index],
                        second_ring[index],
                    )
                )

    return pv.PolyData(np.asarray(points), np.asarray(faces, dtype=np.int64))


# v8 Block 6: default tools are named common catalogue tools (nominal catalogue dimensions); the set
# offered is the part whose shanks the machine's holder clamps. Fields: name, type, diameter, tip diameter,
# angle, flutes / teeth / inserts, overall length, flute length, shank, cutting length.
COMMON_TOOLS = (
    # --- small shanks (ER8 / ER11 class and up)
    ('1/8" 2-flute end mill', "End mill", 3.175, 0, 90, 2, 38.1, 12.7, 3.175, 12.7),  # 1/8 x 1/2 LOC x 1-1/2 OAL (Kodiak / Harvey)
    ('1/4" 3-flute end mill', "End mill", 6.35, 0, 90, 3, 63.5, 19.05, 6.35, 19.05),  # 1/4 x 3/4 x 2-1/2 (Kodiak 3-flute)
    ("3 mm end mill", "End mill", 3, 0, 90, 2, 57, 8, 6, 8),  # DIN 6527 K, 6 mm shank
    ("6 mm end mill", "End mill", 6, 0, 90, 4, 57, 13, 6, 13),  # DIN 6527 K
    ('1/8" ball end mill', "Ball end mill", 3.175, 0, 90, 2, 38.1, 9.525, 3.175, 9.525),  # 1/8 x 3/8 LOC (Harvey)
    ("6 mm ball end", "Ball end mill", 6, 0, 90, 2, 57, 13, 6, 13),  # DIN 6527 K ball nose
    ('1/8" drill', "Drill", 3.175, 0, 118, 2, 65.1, 41.3, 3.175, 41.3),  # ANSI jobber 1/8 (2-9/16 OAL)
    ("6 mm drill", "Drill", 6, 0, 118, 2, 93, 57, 6, 57),  # DIN 338 jobber
    ("M6 spiral tap", "Tap", 6, 4.8, 118, 3, 80, 17, 6, 13),  # DIN 371 M6 spiral flute
    ("6 mm reamer", "Reamer", 6, 0, 90, 6, 93, 26, 6, 26),  # DIN 212 machine reamer H7
    ("6.3 mm countersink", "Countersink", 6.3, 1.5, 90, 3, 45, 3, 5, 2.4),  # DIN 335 C 6.3, 5 mm shank
    ('1" surfacing cutter', "Fly cutter", 25.4, 0, 90, 2, 50, 6, 6.35, 6),  # 1/4" shank spoilboard surfacing bit, 2 inserts
    ("6 mm spiral flute", "Spiral flute cutter", 6, 0, 90, 2, 50, 22, 6, 22),  # 6 x 22 x 50 up-cut (Onsrud / Amana)
    ('1/4" router bit', "Router bit", 6.35, 0, 90, 2, 57.15, 19.05, 6.35, 19.05),  # 1/4 straight, 3/4 CL, 2-1/4 OAL (Whiteside)
    ("10.5 mm Woodruff cutter", "T-slot cutter", 10.5, 0, 90, 8, 50, 10, 6, 2),  # DIN 850 10.5 x 2, 6 mm shank
    ("10 mm dovetail", "Dovetail cutter", 10, 0, 60, 6, 45, 8, 6, 2.5),  # DIN 1833 A style 10 x 2.5, 60 degrees
    ('1/2" 60 degree V-bit', "V-bit", 12.7, 0, 60, 2, 50.8, 11, 6.35, 11),  # 1/2 dia 60 degree V-groove, 1/4 shank
    ('1/4" 90 degree chamfer', "Chamfer mill", 6.35, 0, 90, 3, 50.8, 6, 6.35, 3.175),  # 1/4 x 90 degree chamfer (Harvey)
    # --- larger shanks (ER16 / ER20 / ER25 / ER32 / ER40)
    ("10 mm end mill", "End mill", 10, 0, 90, 4, 72, 22, 10, 22),  # DIN 6527 K
    ("12 mm end mill", "End mill", 12, 0, 90, 4, 83, 26, 12, 26),  # DIN 6527 K
    ("16 mm end mill", "End mill", 16, 0, 90, 4, 92, 32, 16, 32),  # DIN 6527 K
    ("20 mm end mill", "End mill", 20, 0, 90, 4, 104, 38, 20, 38),  # DIN 6527 K
    ("12 mm drill", "Drill", 12, 0, 118, 2, 151, 101, 12, 101),  # DIN 338 jobber
    ("M10 spiral tap", "Tap", 10, 8.2, 118, 3, 90, 24, 10, 20),  # DIN 371 M10
    ("12 mm countersink", "Countersink", 12, 3, 90, 3, 55, 12, 10, 10),  # DIN 335 C 12.4 class, 10 mm shank
    ("50 mm fly cutter", "Fly cutter", 50, 0, 90, 1, 80, 8, 12, 8),  # 50 mm single-insert fly cutter, 12 mm shank
    ("12 mm T-slot", "T-slot cutter", 12, 0, 90, 3, 60, 16, 8, 5),  # DIN 851 style 12 x 5, 8 mm shank
    ("12 mm dovetail", "Dovetail cutter", 12, 0, 60, 6, 60, 10, 12, 4),  # 12 mm 60 degree (Harvey / Sandvik proportions)
    ("60 degree V-bit", "V-bit", 12, 0, 60, 2, 55, 16, 8, 12),  # 12 mm 60 degree engraving / V-groove, 8 mm shank
    ("90 degree chamfer", "Chamfer mill", 10, 0, 90, 3, 55, 14, 8, 10),  # 10 mm 90 degree chamfer, 8 mm shank
)


def default_tool_inventory(holding: dict | None = None) -> list[ToolDefinition]:
    """The common catalogue tools whose shanks the machine's holder clamps (v8 Block 6). No holding set: no
    default tools (the owner defines the holder in Machine setup, which offers its set). Each tool notes its
    holder and takes its envelope (nut size)."""
    from basicam.tool_holding import holder_for_shank

    if not holding:
        return []
    tools = []
    for name, tool_type, diameter, tip, angle, flutes, overall, flute_length, shank, cutting in COMMON_TOOLS:
        holder = holder_for_shank(holding, shank)
        if holder is None:
            continue
        tool = ToolDefinition(name, tool_type, diameter, tip, angle, flutes, overall, flute_length, shank, cutting,
                              helix_angle_deg=default_helix(tool_type))
        tool.holder = holder.label
        tool.holder_diameter_mm = holder.nut_diameter_mm
        tool.holder_length_mm = holder.nut_length_mm
        tools.append(tool)
    return tools


# Old "Tools & Speeds" list kinds -> inventory tool types (v3 Block 3 migration).
LIBRARY_KIND_TYPES = {
    "End mill": "End mill",
    "Ball mill": "Ball end mill",
    "Drill": "Drill",
    "Chamfer mill": "Chamfer mill",
    "Face mill": "End mill",
}


def migrate_library_entries(tools: list[ToolDefinition], entries) -> list[ToolDefinition]:
    """Add each old library entry that has no inventory twin (same type and diameter)."""
    result = list(tools)
    for entry in entries:
        tool_type = LIBRARY_KIND_TYPES.get(str(entry.kind), "End mill")
        diameter = float(entry.diameter_mm)
        twin = any(t.tool_type == tool_type and abs(t.diameter_mm - diameter) < 1e-3 for t in result)
        if twin or any(t.name == entry.name for t in result):
            continue
        flute = max(2.0 * diameter, 6.0)
        result.append(
            ToolDefinition(
                name=str(entry.name),
                tool_type=tool_type,
                diameter_mm=diameter,
                flute_count=int(entry.flutes),
                shank_diameter_mm=diameter,
                flute_length_mm=flute,
                cutting_length_mm=flute,
                overall_length_mm=flute + 40.0,
            )
        )
    return result


# ---------------------------------------------------------------------- display mesh with flutes
ZONE_CUTTING, ZONE_FLUTE, ZONE_BODY = 0, 1, 2


def _densify(profile: list[tuple[float, float]], step: float) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for (r0, z0), (r1, z1) in zip(profile, profile[1:]):
        length = math.hypot(r1 - r0, z1 - z0)
        count = max(1, int(math.ceil(length / max(step, 1e-3))))
        for i in range(count):
            f = i / count
            out.append((r0 + (r1 - r0) * f, z0 + (z1 - z0) * f))
    out.append(profile[-1])
    return out


def tool_preview_mesh(tool: ToolDefinition, angular_steps: int = 144) -> pv.PolyData:
    """Display mesh: the revolved body with one helical groove per flute over the flute length.

    Point data "zone": 0 cutting edge (up to the cutting length), 1 flute, 2 neck and shank."""
    profile = [(float(r), float(z)) for r, z in tool.profile_points]
    if len(profile) < 2:
        raise ValueError("A tool profile needs at least two radius/length points.")
    radius = max(tool.diameter_mm / 2.0, 0.05)
    cut = float(tool.cutting_length_mm)
    flute = max(float(tool.flute_length_mm), cut)
    kind = tool.tool_type
    if kind in HEAD_TYPES:
        flute = cut  # v7 Block 5: only the head is cutting; the neck to the shank is plain
    flutes = max(int(tool.flute_count), 0)
    if kind == "Fly cutter":
        flutes = 0  # a round body carrying inserts, not a fluted cutter
    helix_deg = float(tool.helix_angle_deg)
    if kind == "Reamer" and not getattr(tool, "spiral_flutes", False):
        helix_deg = 0.0
    helix = math.tan(math.radians(max(0.0, min(helix_deg, 60.0))))
    step = max(min(flute, max(tool.overall_length_mm, 1.0)) / 60.0, 0.05)
    rows = _densify(profile, step)
    angles = np.linspace(0.0, 2 * math.pi, angular_steps, endpoint=False)
    runout = max(flute * 0.08, 0.5)
    points = []
    zones = []
    for r, z in rows:
        if r <= 1e-9:
            ring = np.zeros((angular_steps, 3))
            ring[:, 2] = z
        else:
            scale = np.ones(angular_steps)
            if flutes > 0 and z <= flute and tool.profile_mode != "custom":
                fade = 1.0 if z <= flute - runout else max(0.0, (flute - z) / runout)
                phase = flutes * (angles - z * helix / max(r, 1e-3))
                groove = ((1.0 + np.cos(phase)) / 2.0) ** 6  # narrow valleys between the cutting edges
                scale = 1.0 - 0.22 * fade * groove
            ring = np.column_stack((r * scale * np.cos(angles), r * scale * np.sin(angles), np.full(angular_steps, z)))
        points.append(ring)
        zone = ZONE_CUTTING if z <= cut + 1e-9 else (ZONE_FLUTE if z <= flute + 1e-9 else ZONE_BODY)
        if kind == "Fly cutter":
            zone = ZONE_BODY  # the inserts are the cutting part
        zones.append(np.full(angular_steps, zone))
    pts = np.vstack(points)
    n = angular_steps
    faces = []
    for row in range(len(rows) - 1):
        a, b = row * n, (row + 1) * n
        for i in range(n):
            j = (i + 1) % n
            faces.extend((3, a + i, a + j, b + j, 3, a + i, b + j, b + i))
    mesh = pv.PolyData(pts, np.asarray(faces, dtype=np.int64))
    mesh.point_data["zone"] = np.concatenate(zones).astype(np.int8)
    mesh = mesh.clean(tolerance=1e-9)
    if kind == "Fly cutter":
        mesh = mesh.merge(fly_cutter_inserts(tool))
    return mesh


def fly_cutter_inserts(tool: ToolDefinition) -> pv.PolyData:
    """The chosen number of inserts (1-8), evenly spaced at the rim of a fly cutter (zone: cutting)."""
    radius = max(tool.diameter_mm / 2.0, 0.05)
    head = max(float(tool.cutting_length_mm), 0.5)
    size = max(tool.diameter_mm * 0.08, 2.0)
    count = min(max(int(tool.flute_count), 1), 8)  # v8 Block 5: the chosen number of inserts
    meshes = []
    for i in range(count):
        box = pv.Box(bounds=(radius - size, radius + size * 0.15, -size / 2, size / 2, -size * 0.1, min(head, size * 1.2)))
        box = box.triangulate().rotate_z(360.0 * i / count, inplace=False)
        box.point_data["zone"] = np.full(box.n_points, ZONE_CUTTING, dtype=np.int8)
        meshes.append(box)
    merged = meshes[0]
    for extra in meshes[1:]:
        merged = merged.merge(extra)
    return merged
