"""v10 Block 9: cut direction, approach feed, overtravel and undercut tools (no Qt).

- Direction per operation: Climb, Conventional, or Climb finish only (conventional roughing passes and a climb
  finishing pass). With a clockwise spindle, climb runs clockwise round material that is inside the path
  (outside profiles) and counter-clockwise round material outside it (pockets, inside profiles).
- Approach: the tool comes down at the approach feed to a clearance height above the material face (1 mm by
  default), then at the plunge feed into material; neither faster than the machine's max Z rate.
- Overtravel: the tool runs on past the end of the path so it fully clears the edge before any Z retract.
- Undercut tools (T-slot, dovetail, keyseat: the head is wider than the neck / shank) must enter and leave
  sideways past the part edge. They refuse pockets, inside profiles and drilling. While one is loaded, alarms,
  feed hold and KILL stop motion and the spindle in place and never retract Z.
"""

from __future__ import annotations

import math

DIRECTIONS = ("Conventional", "Climb", "Climb finish only")
UNDERCUT_TYPES = frozenset({"T-slot cutter", "Dovetail cutter", "Keyseat cutter"})
DEFAULT_APPROACH_CLEARANCE_MM = 1.0
UNDERCUT_EXIT_CLEARANCE_MM = 2.0
UNDERCUT_BACK_OUT = ("Undercut tool loaded: Z was not retracted. Back the tool out sideways by jogging X / Y "
                     "until the head is clear of the part, then raise Z.")


def normalise_direction(value: str) -> str:
    text = str(value or "").strip().casefold()
    if "finish" in text:
        return "Climb finish only"
    if text.startswith("climb"):
        return "Climb"
    return "Conventional"


def pass_is_climb(direction: str, pass_index: int, pass_count: int) -> bool:
    """pass_index is 1-based; with Climb finish only, only the last pass climbs."""
    mode = normalise_direction(direction)
    if mode == "Climb finish only":
        return int(pass_index) >= int(pass_count)
    return mode == "Climb"


def material_inside(operation) -> bool:
    """True when the material to keep is inside the path (outside profile, on-line profile, facing)."""
    kind = str(getattr(operation, "kind", ""))
    if kind == "Pocket":
        return False
    if kind == "Profile" and str(getattr(operation, "profile_side", "Outside")) == "Inside":
        return False
    return True


def signed_area(path) -> float:
    pts = list(path)
    if len(pts) < 3:
        return 0.0
    if math.dist(pts[0], pts[-1]) > 1e-9:
        pts = pts + [pts[0]]
    return 0.5 * sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts[:-1], pts[1:]))


def is_closed(path) -> bool:
    return len(path) > 2 and math.dist(path[0], path[-1]) <= 1e-6


def orient_path(path, climb: bool, inside: bool = True):
    """Closed paths run clockwise when climbing round material inside them (and when conventional milling
    material outside them); open paths keep their order."""
    pts = [tuple(p) for p in path]
    if not is_closed(pts):
        return pts  # an open path (trace) cuts on the line: there is no side to climb against
    want_clockwise = bool(climb) == bool(inside)
    area = signed_area(pts)
    if (want_clockwise and area > 0) or (not want_clockwise and area < 0):
        pts = pts[::-1]
    return pts


def approach_feed(operation, machine_default: float, max_z_feed: float, rapid_feed: float) -> float:
    wanted = float(getattr(operation, "approach_feed_mm_min", 0.0) or 0.0) or float(machine_default or 0.0) or rapid_feed
    if max_z_feed and max_z_feed > 0:
        wanted = min(wanted, float(max_z_feed))
    return max(1.0, wanted)


def approach_clearance(operation) -> float:
    return max(0.0, float(getattr(operation, "approach_clearance_mm", DEFAULT_APPROACH_CLEARANCE_MM)))


def overtravel_path(path, distance: float):
    """The points travelled after the path end: along the loop start for closed paths (overlap), straight on
    along the last segment for open ones."""
    distance = max(0.0, float(distance))
    if distance <= 0 or len(path) < 2:
        return []
    if is_closed(path):
        out, left = [], distance
        for a, b in zip(path[:-1], path[1:]):
            length = math.dist(a, b)
            if length <= 1e-12:
                continue
            if length >= left:
                t = left / length
                out.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
                return out
            out.append(tuple(b))
            left -= length
        return out
    a, b = path[-2], path[-1]
    length = max(math.dist(a, b), 1e-12)
    return [(b[0] + (b[0] - a[0]) / length * distance, b[1] + (b[1] - a[1]) / length * distance)]


def outward_normal(path, point_index: int = 0, inside: bool = True):
    """Unit normal at a segment of a closed path pointing away from the material (out of the loop when the
    material is inside)."""
    a, b = path[point_index], path[point_index + 1]
    length = max(math.dist(a, b), 1e-12)
    dx, dy = (b[0] - a[0]) / length, (b[1] - a[1]) / length
    ccw = signed_area(path) > 0
    out = (dy, -dx) if ccw else (-dy, dx)  # right of travel for CCW loops, left for CW
    return out if inside else (-out[0], -out[1])


def is_undercut_tool(tool) -> bool:
    if tool is None:
        return False
    if bool(getattr(tool, "undercut", False)):
        return True
    return str(getattr(tool, "tool_type", "")) in UNDERCUT_TYPES


def undercut_problem(operation) -> str:
    """Why an undercut tool cannot do this operation ("" when it can)."""
    kind = str(getattr(operation, "kind", ""))
    if kind in ("Drill", "Ream", "Tap", "Bore"):
        return f"An undercut tool cannot {kind.lower()}: it would plunge into material."
    if kind == "Pocket":
        return "An undercut tool cannot cut a pocket: it cannot enter or leave a closed pocket sideways."
    if kind == "Profile" and str(getattr(operation, "profile_side", "Outside")) == "Inside":
        return "An undercut tool cannot cut an inside profile: it cannot leave sideways past the part edge."
    if str(getattr(operation, "ramp_mode", "Plunge")) != "Plunge":
        return "An undercut tool cannot ramp into material: it enters sideways from outside the part."
    return ""
