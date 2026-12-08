"""v10 Block 5: the Z offset at every tool change (no Qt).

A program stops *before* each tool change that needs a Z offset (the stream holds; the controller goes
Idle, so the tool can be jogged and touched off). The stop is lifted only after the Z offset is set:
"Set Z here" on a paper slip / shim, or "Probe Z" with a probe or tool setter. A tool with a stored
length offset skips the stop only when the machine has indexed / preset holders (Block 4).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from basicam.tooling import length_offset_for_change
from basicam.work_zero import set_zero_command

DEFAULT_SHIM_MM = 0.1
RECHECK_TOLERANCE_MM = 0.05
PROBE_DISTANCE_MM = 25.0
PROBE_FEED_MM_MIN = 100.0
PROBE_RETRACT_MM = 3.0

_MANUAL = re.compile(r"\bM0?0\b[^(]*\(\s*Change tool:\s*(?P<name>[^)]*)\)", re.IGNORECASE)
_ATC = re.compile(r"\bT(?P<number>\d+)\s*M0?6\b", re.IGNORECASE)


@dataclass
class ToolChangeStop:
    index: int  # program line index of the change (M0 or T<n> M6)
    tool: str
    manual: bool  # M0 manual change: the M0 line is replaced by the dialog (not sent)


def tool_change_at(raw_line: str, numbers: dict | None = None) -> tuple[str, bool] | None:
    """(tool name, manual) when ``raw_line`` is a tool change, else None."""
    text = str(raw_line or "")
    match = _MANUAL.search(text)
    if match:
        return match.group("name").strip(), True
    match = _ATC.search(text.split(";", 1)[0])
    if match:
        number = int(match.group("number"))
        return str((numbers or {}).get(number, f"T{number}")), False
    return None


def needs_z_offset(tool, indexed_holders: bool) -> bool:
    """True unless indexed holders keep a measured length for this tool."""
    return length_offset_for_change(tool, indexed_holders) is None


def tool_change_stops(lines: list[str], tools_by_name: dict, indexed_holders: bool,
                      numbers: dict | None = None) -> list[ToolChangeStop]:
    """Every tool change in ``lines`` that must stop for a Z offset (the first tool, already in the
    spindle, has no change line: its Z is set before the program starts)."""
    stops = []
    for index, raw in enumerate(lines):
        found = tool_change_at(raw, numbers)
        if found is None:
            continue
        name, manual = found
        if needs_z_offset(tools_by_name.get(name), indexed_holders):
            stops.append(ToolChangeStop(index, name, manual))
    return stops


def set_z_command(shim_mm: float = DEFAULT_SHIM_MM, wcs: str = "G54") -> str:
    """The tool tip rests on a shim / paper slip of ``shim_mm`` on the part top: Z reads +shim there."""
    return set_zero_command("Z", wcs, {"Z": max(0.0, float(shim_mm))})


def probe_z_lines(plate_mm: float, wcs: str = "G54", distance_mm: float = PROBE_DISTANCE_MM,
                  feed_mm_min: float = PROBE_FEED_MM_MIN, retract_mm: float = PROBE_RETRACT_MM) -> list[str]:
    """Probe down onto a plate / tool setter (G38.2), set Z = plate thickness there, lift off."""
    return [
        f"G91 G38.2 Z-{abs(float(distance_mm)):.3f} F{float(feed_mm_min):.0f}",
        "G90",
        set_zero_command("Z", wcs, {"Z": max(0.0, float(plate_mm))}),
        f"G91 G0 Z{abs(float(retract_mm)):.3f}",
        "G90",
    ]


def recheck(stored_mm: float | None, measured_mm: float, tolerance: float = RECHECK_TOLERANCE_MM) -> tuple[bool, float]:
    """(within tolerance, difference) when a stored length is touched off again."""
    if stored_mm is None:
        return False, 0.0
    diff = float(measured_mm) - float(stored_mm)
    return abs(diff) <= float(tolerance), diff
