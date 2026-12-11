"""Tool holding (v8 Block 6): ER collets, split router collets, drill chucks and a custom holder.

A machine records its holding system and the collet sizes the owner has; the tool form offers only those
holders, fills the holder envelope (nut diameter and length, used by the motion guard) and refuses a shank
the holder cannot clamp, with the reason.

Sources (nominal catalogue values; check your own holder):
* ER collets: DIN 6499 / ISO 15488 clamping ranges; each collet closes down 0.5 mm (ER8 / ER11) or 1 mm
  (ER16 and up) below its nominal size. Hex "A" clamping nuts (Rego-Fix / Techniks catalogues): outside
  diameter and length of the nut, rounded to 0.5 mm.
* Split router collets: one nominal shank each (Bosch / Makita / DeWalt trim-router collets); the nut
  envelope is that of a typical trim / CNC router nut.
* Drill chucks: Jacobs / Albrecht keyless and keyed chuck ranges, with the body diameter and length.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

INCH = 25.4


@dataclass(frozen=True)
class Holder:
    """One holder the tool sits in: a collet of a system, a split collet, a chuck or a custom holder."""

    system: str  # "ER11", "Split", "Chuck 1-13", "Custom"...
    label: str  # shown in the dropdown, e.g. "ER11 6 mm (5.5-6 mm)"
    min_mm: float  # smallest shank it clamps
    max_mm: float  # largest shank it clamps
    nut_diameter_mm: float  # envelope for the motion guard
    nut_length_mm: float
    nominal_mm: float = 0.0  # a collet's nominal bore (0 for chucks)

    def holds(self, shank_mm: float) -> bool:
        return self.min_mm - 1e-6 <= float(shank_mm) <= self.max_mm + 1e-6


# system -> (clamping min, clamping max, collet step (range of one collet), nut diameter, nut length)
ER_SYSTEMS = {
    "ER8": (0.5, 5.0, 0.5, 12.0, 10.0),
    "ER11": (0.5, 7.0, 0.5, 19.0, 11.5),
    "ER16": (0.5, 10.0, 1.0, 28.0, 17.5),
    "ER20": (1.0, 13.0, 1.0, 34.0, 19.0),
    "ER25": (1.0, 16.0, 1.0, 42.0, 20.0),
    "ER32": (2.0, 20.0, 1.0, 50.0, 22.5),
    "ER40": (3.0, 26.0, 1.0, 63.0, 25.5),
}
# holders that go into a spindle taper, with an ER collet in the end: the same ranges, with the holder's own
# envelope (nut or body, whichever is wider, and the length that stands out of the spindle)
ER_SYSTEMS.update({
    "ISO20": (0.5, 10.0, 1.0, 28.0, 35.0),  # ER16 chucks
    "BT30": (1.0, 20.0, 1.0, 50.0, 60.0),  # ER20 / ER32 chucks
    "CAT40": (1.0, 20.0, 1.0, 63.0, 70.0),  # ER32 chucks
    "BT40": (1.0, 20.0, 1.0, 63.0, 70.0),  # ER32 chucks
})
# split router collets: label -> (shank mm, nut diameter, nut length)
SPLIT_COLLETS = {
    '1/8"': (INCH / 8, 22.0, 18.0),
    '1/4"': (INCH / 4, 22.0, 18.0),
    '1/2"': (INCH / 2, 30.0, 22.0),
    "3 mm": (3.0, 22.0, 18.0),
    "6 mm": (6.0, 22.0, 18.0),
    "8 mm": (8.0, 26.0, 20.0),
    "12 mm": (12.0, 30.0, 22.0),
}
# R8 collets: one nominal shank each, drawn up into the spindle; the envelope is the spindle nose below it
R8_COLLETS = {label: (size, 50.0, 20.0) for label, size in (
    ('1/8"', INCH / 8), ('3/16"', 3 * INCH / 16), ('1/4"', INCH / 4), ('5/16"', 5 * INCH / 16), ('3/8"', 3 * INCH / 8), ('1/2"', INCH / 2),
    ('5/8"', 5 * INCH / 8), ('3/4"', 3 * INCH / 4), ("6 mm", 6.0), ("8 mm", 8.0), ("10 mm", 10.0), ("12 mm", 12.0), ("16 mm", 16.0))}
FIXED_COLLETS = {"Split": SPLIT_COLLETS, "R8": R8_COLLETS}
FIXED_NAMES = {"Split": "Split collet", "R8": "R8 collet"}
# drill chucks: system -> (min, max, body diameter, body length)
CHUCKS = {
    "Chuck 0.5-6.5": (0.5, 6.5, 30.0, 50.0),
    "Chuck 1-10": (1.0, 10.0, 35.0, 60.0),
    "Chuck 1-13": (1.0, 13.0, 42.0, 75.0),
    "Chuck 3-16": (3.0, 16.0, 50.0, 85.0),
}
SYSTEMS = tuple(ER_SYSTEMS) + tuple(FIXED_COLLETS) + tuple(CHUCKS) + ("Custom",)
DEFAULT_SYSTEM = "ER11"  # a machine with no holding set: a small, safe ER11-class set
SPLIT_TOLERANCE_MM = 0.05


def _fmt(mm: float) -> str:
    for inches, text in ((INCH / 8, '1/8"'), (INCH / 4, '1/4"'), (INCH / 2, '1/2"'), (3 * INCH / 8, '3/8"')):
        if abs(mm - inches) < 1e-6:
            return text
    return f"{mm:g} mm"


def er_collet_sizes(system: str) -> list[float]:
    """Nominal collet sizes of an ER system: metric steps plus the common inch sizes in range."""
    lo, hi, step, _d, _l = ER_SYSTEMS[system]
    sizes = []
    # the smallest collet closes down to the system's minimum (ER20: the 2 mm collet holds 1-2 mm)
    size = math.floor(lo) + step if step >= 1.0 else lo + step
    while size <= hi + 1e-9:
        sizes.append(round(size, 3))
        size += step
    for inches in (INCH / 8, INCH / 4, 3 * INCH / 8, INCH / 2, 5 * INCH / 8, 3 * INCH / 4):
        if lo <= inches <= hi:
            sizes.append(round(inches, 4))
    return sorted(set(sizes))


def all_sizes(system: str) -> list[float]:
    """Every size of a system the owner could have (collets, split collets; chucks have one)."""
    if system in ER_SYSTEMS:
        return er_collet_sizes(system)
    if system in FIXED_COLLETS:
        return [round(v[0], 4) for v in FIXED_COLLETS[system].values()]
    return []


def default_holding(system: str = DEFAULT_SYSTEM) -> dict:
    return {"system": system, "sizes": all_sizes(system), "custom": {}}


def normalise(holding: dict | None) -> dict:
    """A machine's holding with defaults filled in (no holding set: ER11 with every collet)."""
    data = dict(holding or {})
    system = str(data.get("system") or DEFAULT_SYSTEM)
    if system not in SYSTEMS:
        system = DEFAULT_SYSTEM
    sizes = data.get("sizes")
    if sizes is None:
        sizes = all_sizes(system)
    return {"system": system, "sizes": [float(s) for s in sizes], "custom": dict(data.get("custom") or {})}


def holders_for(holding: dict | None) -> list[Holder]:
    """The holders a machine has: one per collet size it owns, its chuck, or its custom holder."""
    data = normalise(holding)
    system = data["system"]
    if system in ER_SYSTEMS:
        lo, _hi, step, nut_d, nut_l = ER_SYSTEMS[system]
        out = []
        for size in sorted(data["sizes"]):
            low = max(lo, size - step)
            out.append(Holder(system, f"{system} {_fmt(size)} ({low:g}-{size:g} mm)", low, size, nut_d, nut_l, size))
        return out
    if system in FIXED_COLLETS:
        out = []
        for label, (shank, nut_d, nut_l) in FIXED_COLLETS[system].items():
            if any(abs(shank - s) < 1e-3 for s in data["sizes"]):
                out.append(Holder(system, f"{FIXED_NAMES[system]} {label}", shank - SPLIT_TOLERANCE_MM, shank + SPLIT_TOLERANCE_MM,
                                  nut_d, nut_l, shank))
        return out
    if system in CHUCKS:
        lo, hi, d, length = CHUCKS[system]
        return [Holder(system, f"Drill chuck {lo:g}-{hi:g} mm", lo, hi, d, length)]
    custom = data["custom"]
    lo, hi = float(custom.get("min_mm", 0.5)), float(custom.get("max_mm", 13.0))
    return [Holder("Custom", f"Custom holder {lo:g}-{hi:g} mm", lo, hi, float(custom.get("nut_diameter_mm", 30.0)),
                   float(custom.get("nut_length_mm", 20.0)))]


def system_range(holding: dict | None) -> tuple[float, float]:
    """Smallest and largest shank the machine's system clamps (with the collets it has)."""
    holders = holders_for(holding)
    if not holders:
        return 0.0, 0.0
    return min(h.min_mm for h in holders), max(h.max_mm for h in holders)


def holder_by_label(holding: dict | None, label: str) -> Holder | None:
    return next((h for h in holders_for(holding) if h.label == label), None)


def holder_for_shank(holding: dict | None, shank_mm: float) -> Holder | None:
    """The tightest-fitting holder the machine has for a shank (None: none clamps it)."""
    fitting = [h for h in holders_for(holding) if h.holds(shank_mm)]
    return min(fitting, key=lambda h: (h.max_mm - h.min_mm, h.max_mm)) if fitting else None


def shank_fits_system(holding: dict | None, shank_mm: float) -> bool:
    """True when the system could clamp the shank with some collet (owned or not)."""
    data = normalise(holding)
    system = data["system"]
    if system in ER_SYSTEMS:
        lo, hi, *_rest = ER_SYSTEMS[system]
        return lo - 1e-6 <= shank_mm <= hi + 1e-6
    if system in FIXED_COLLETS:
        return any(abs(v[0] - shank_mm) <= SPLIT_TOLERANCE_MM for v in FIXED_COLLETS[system].values())
    return holder_for_shank(data, shank_mm) is not None


def holding_problem(holding: dict | None, shank_mm: float, holder_label: str = "") -> str:
    """Why a tool cannot be held (empty when it can): the chosen holder, then the machine's holders."""
    data = normalise(holding)
    system = data["system"]
    shank = float(shank_mm)
    if holder_label:
        holder = holder_by_label(data, holder_label)
        if holder is None:
            return f"This machine has no {holder_label}."
        if not holder.holds(shank):
            return f"The {holder.label} holds {holder.min_mm:g}-{holder.max_mm:g} mm shanks; this shank is {shank:g} mm."
        return ""
    if holder_for_shank(data, shank) is not None:
        return ""
    if system in ER_SYSTEMS:
        lo, hi, *_rest = ER_SYSTEMS[system]
        if not lo - 1e-6 <= shank <= hi + 1e-6:
            return f"{system} holds {lo:g}-{hi:g} mm shanks; this shank is {shank:g} mm."
        return f"No {system} collet on this machine holds a {shank:g} mm shank (add that collet in Tool holding)."
    if system in FIXED_COLLETS:
        have = ", ".join(h.label.replace(f"{FIXED_NAMES[system]} ", "") for h in holders_for(data)) or "none"
        return f"{FIXED_NAMES[system]}s on this machine: {have}; none holds a {shank:g} mm shank."
    lo, hi = system_range(data)
    return f"The {system} holds {lo:g}-{hi:g} mm shanks; this shank is {shank:g} mm."
