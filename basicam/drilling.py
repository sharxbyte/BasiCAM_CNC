"""v10 Block 8: drilling (no Qt).

- Peck drilling is an explicit toggle per operation: on = G83 with the peck depth (default 1x the drill
  diameter), off = G81, one plunge. GRBL 1.1 has no canned cycles, so programs for it keep the cycle
  expanded into G0/G1 moves; ``drill_cycle_lines(canned=True)`` writes the canned form for controllers
  that have it (grblHAL).
- Default tools for a hole: a centre / spot drill, then a drill of the hole size; when no drill fits (or
  the hole is smaller than any drill), the largest end mill smaller than the hole (circular
  interpolation); nothing when nothing fits. Only tools the machine's holder can clamp are used.
- Tap and ream need an earlier drill operation on the same hole, unless "Hole already drilled" is ticked.
"""

from __future__ import annotations

HOLE_KINDS = ("Drill", "Ream", "Tap")
CENTRE_TYPES = ("Spot drill", "Centre drill", "Center drill")
DRILL_MATCH_MM = 0.05  # a drill this close to the hole diameter is "the hole size"
MIN_INTERPOLATE_RATIO = 0.3  # an end mill below 30 % of the hole is not a sensible choice
CANNED_FIRMWARE = ("grblhal",)
PILOT_FROM_MM = 8.0  # without a centre drill, holes from 8 mm get a pilot drill of at most half the size


def default_peck_mm(diameter_mm: float) -> float:
    return round(max(float(diameter_mm or 0.0), 0.1), 3)


def peck_for(operation) -> float:
    """The peck depth the toolpath uses: 0 (one plunge) unless Peck drilling is on."""
    if not bool(getattr(operation, "peck", False)):
        return 0.0
    return max(0.0, float(getattr(operation, "peck_mm", 0.0) or 0.0))


def has_canned_cycles(firmware: str) -> bool:
    return str(firmware or "").casefold() in CANNED_FIRMWARE


def _n(value: float) -> str:
    text = f"{float(value):.4f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def drill_cycle_lines(points, depth_mm: float, top_z: float, retract_z: float, feed_mm_min: float,
                      peck_mm: float = 0.0, canned: bool = True) -> list[str]:
    """Drill every (x, y): canned G83 (peck) / G81 (one plunge), or the same cycle expanded to G0/G1."""
    bottom = float(top_z) - abs(float(depth_mm))
    peck = max(0.0, float(peck_mm))
    lines: list[str] = []
    if canned:
        lines.append("G98")
        for index, (x, y) in enumerate(points):
            words = f"X{_n(x)} Y{_n(y)}"
            if index == 0:
                cycle = (f"G83 {words} Z{_n(bottom)} R{_n(retract_z)} Q{_n(peck)} F{_n(feed_mm_min)}" if peck > 0
                         else f"G81 {words} Z{_n(bottom)} R{_n(retract_z)} F{_n(feed_mm_min)}")
                lines.append(cycle)
            else:
                lines.append(words)
        lines.append("G80")
        return lines
    lines.append(f"(G83 peck drilling, Q{_n(peck)}, expanded)" if peck > 0 else "(G81 drilling, expanded)")
    for x, y in points:
        lines.append(f"G0 X{_n(x)} Y{_n(y)}")
        lines.append(f"G0 Z{_n(retract_z)}")
        reached = 0.0
        depth = abs(float(depth_mm))
        while reached < depth - 1e-9:
            target = min(depth, reached + peck) if peck > 0 else depth
            if reached > 0:
                lines.append(f"G0 Z{_n(float(top_z) - max(0.0, reached - 0.5))}")
            lines.append(f"G1 Z{_n(float(top_z) - target)} F{_n(feed_mm_min)}")
            lines.append(f"G0 Z{_n(retract_z)}")
            reached = target
    return lines


def _fits(tool, holder_ok, depth_mm: float | None) -> bool:
    if holder_ok is not None and not holder_ok(tool):
        return False
    if depth_mm:
        reach = float(getattr(tool, "cutting_length_mm", 0.0) or getattr(tool, "flute_length_mm", 0.0) or 0.0)
        if reach and reach < abs(float(depth_mm)):
            return False
    return True


def hole_tool_plan(hole_diameter_mm: float, tools, holder_ok=None, depth_mm: float | None = None) -> list[tuple[str, object]]:
    """[(role, tool)]: ("centre", spot drill), ("drill", drill); or [("interpolate", end mill)]; or []."""
    hole = float(hole_diameter_mm)
    usable = [t for t in tools or [] if _fits(t, holder_ok, depth_mm)]
    drills = [t for t in usable if t.tool_type == "Drill" and abs(float(t.diameter_mm) - hole) <= DRILL_MATCH_MM]
    if drills:
        drill = min(drills, key=lambda t: abs(float(t.diameter_mm) - hole))
        centres = [t for t in usable if t.tool_type in CENTRE_TYPES or t.tool_type == "Countersink"]
        plan = []
        if centres:
            plan.append(("centre", min(centres, key=lambda t: float(t.diameter_mm))))
        elif hole >= PILOT_FROM_MM:
            pilots = [t for t in usable if t.tool_type == "Drill" and float(t.diameter_mm) <= hole * 0.5]
            if pilots:
                plan.append(("pilot", max(pilots, key=lambda t: float(t.diameter_mm))))
        plan.append(("drill", drill))
        return plan
    mills = [t for t in usable if t.tool_type in ("End mill", "Router bit", "Spiral flute cutter")
             and MIN_INTERPOLATE_RATIO * hole <= float(t.diameter_mm) < hole]
    if mills:
        return [("interpolate", max(mills, key=lambda t: float(t.diameter_mm)))]
    return []


def tap_ream_check(operations: list, operation) -> tuple[bool, str]:
    """Tap / ream only after a drill on the same hole earlier in the stack (or with Hole already drilled)."""
    kind = str(getattr(operation, "kind", ""))
    if kind not in ("Tap", "Ream") or bool(getattr(operation, "hole_predrilled", False)):
        return True, ""
    target = getattr(operation, "target", "")
    for op in operations:
        if op is operation:
            break
        if str(getattr(op, "kind", "")) == "Drill" and getattr(op, "target", "") == target:
            return True, ""
    verb = "Tapping" if kind == "Tap" else "Reaming"
    return False, (f"{verb} {target} needs a drill operation on the same hole earlier in the stack. Add the drill "
                   "first, or tick \"Hole already drilled / second operation\".")
