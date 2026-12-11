"""Material library (no Qt): names, family, density and which processes can cut them.

Stored as JSON in QSettings (``materials/library``) like the machine inventory. The cut charts
of later blocks key on ``Material.name``.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field

FAMILIES = ("metal", "wood", "plastic", "composite", "foam", "stone", "glass", "other")
PROCESSES = ("mill", "laser", "plasma", "waterjet", "wire_edm", "lathe")


def _squash(text: str) -> str:
    """Lower case letters and digits only, so "80 CrV2", "80CRV2" and "80crv2" are the same."""
    return "".join(c for c in str(text).casefold() if c.isalnum())


@dataclass
class Material:
    name: str
    family: str = "other"
    density_g_cm3: float = 1.0
    processes: dict[str, bool] = field(default_factory=lambda: {p: True for p in PROCESSES})
    conductive: bool = False  # plasma and wire EDM need a conductive material
    notes: str = ""
    # v11 Block 5: cutting data of materials outside the built-in table (0 = use the built-in table)
    machinability_pct: float = 0.0  # AISI B1112 = 100 %
    surface_speed_sfm: float = 0.0  # roughing with a high-speed-steel end mill; carbide runs 2 to 3 times faster
    chip_load_factor: float = 1.0  # times the mild-steel chip load
    aliases: list[str] = field(default_factory=list)  # other names it is found by

    @property
    def surface_speed_m_min(self) -> float:
        return self.surface_speed_sfm * 0.3048

    def matches(self, text: str) -> bool:
        wanted = _squash(text)
        return any(wanted in _squash(name) for name in (self.name, *self.aliases))

    def suits(self, process: str) -> bool:
        if process in ("plasma", "wire_edm") and not self.conductive:
            return False
        return bool(self.processes.get(process, True))

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Material":
        data = dict(data or {})
        processes = {p: True for p in PROCESSES}
        processes.update({str(k): bool(v) for k, v in dict(data.get("processes", {}) or {}).items()})
        family = str(data.get("family", "other"))
        return cls(
            name=str(data.get("name", "Unnamed")),
            family=family if family in FAMILIES else "other",
            density_g_cm3=float(data.get("density_g_cm3", 1.0) or 1.0),
            processes=processes,
            conductive=bool(data.get("conductive", False)),
            notes=str(data.get("notes", "")),
            machinability_pct=float(data.get("machinability_pct", 0.0) or 0.0),
            surface_speed_sfm=float(data.get("surface_speed_sfm", 0.0) or 0.0),
            chip_load_factor=float(data.get("chip_load_factor", 1.0) or 1.0),
            aliases=[str(a) for a in data.get("aliases", []) or []],
        )


def _shipped() -> list[tuple[Material, str]]:
    """``data/materials.json``, checked: each material with the release it was added in."""
    from basicam.data import DataError, check, is_number, is_texts, load

    rules = {
        "name": lambda v: isinstance(v, str) and bool(v), "family": lambda v: v in FAMILIES,
        "density_g_cm3": lambda v: is_number(v) and v > 0, "conductive": lambda v: isinstance(v, bool),
        "not_for": lambda v: is_texts(v) and set(v) <= set(PROCESSES), "why_not": lambda v: isinstance(v, str),
        "machinability_pct": lambda v: is_number(v) and v > 0, "surface_speed_sfm": lambda v: is_number(v) and v > 0,
        "chip_load_factor": lambda v: is_number(v) and 0 < v <= 3, "aliases": is_texts,
        "notes": lambda v: isinstance(v, str), "added_in": lambda v: isinstance(v, str),
    }
    out = []
    for row in load("materials.json")["materials"]:
        name = row.get("name", "?") if isinstance(row, dict) else "?"
        check(f"materials.json: {name}", row, rules, required=("name", "family", "density_g_cm3"))
        if any(m.name == name for m, _added in out):
            raise DataError(f"materials.json: {name} is listed twice")
        out.append((Material.from_dict({**row, "processes": {p: False for p in row.get("not_for", ())}}), row.get("added_in", "")))
    return out


_SHIPPED = _shipped()
DEFAULT_MATERIALS: list[Material] = [m for m, _added in _SHIPPED]
# Factory-annealed (soft, as delivered) high-carbon and tool steels. Hardened stock cannot be cut with these
# values. Speeds are for high-speed-steel cutters, dry or with light coolant.
ANNEALED_STEELS: list[Material] = [m for m, added in _SHIPPED if added == "v11"]


_library: dict[str, Material] = {m.name: m for m in DEFAULT_MATERIALS}  # the library as last read or saved


def cutting_material(name: str) -> Material | None:
    """The library's entry when it carries its own cutting data."""
    found = _library.get(name)
    if found is None:
        wanted = _squash(name)
        found = next((m for m in _library.values() if wanted and wanted in [_squash(n) for n in (m.name, *m.aliases)]), None)
    return found if found is not None and found.surface_speed_sfm > 0.0 else None


def is_hard(name: str) -> bool:
    """Cut like a tough steel: light passes, more overlap (below 60 % machinability)."""
    material = cutting_material(name)
    return material is not None and 0.0 < material.machinability_pct < 60.0


class MaterialStore:
    KEY = "materials/library"
    ADDED_KEY = "materials/added"  # defaults of later releases already offered to a saved library

    def __init__(self, settings) -> None:
        self.settings = settings

    def list(self) -> list[Material]:
        raw = self.settings.value(self.KEY, "") if self.settings is not None else ""
        try:
            items = json.loads(raw) if isinstance(raw, str) and raw else list(raw or [])
        except (TypeError, ValueError):
            items = []
        materials = [Material.from_dict(item) for item in items if isinstance(item, dict)]
        if not materials:
            materials = [Material.from_dict(m.to_dict()) for m in DEFAULT_MATERIALS]
        elif "v11" not in str(self.settings.value(self.ADDED_KEY, "") or ""):
            # a library saved before v11 gets the new steels once; deleting one afterwards lasts
            have = {_squash(m.name) for m in materials}
            materials += [Material.from_dict(m.to_dict()) for m in ANNEALED_STEELS if _squash(m.name) not in have]
        for material in materials:
            if material.name == "Carbon fibre":  # the spelling before v11
                material.name, material.aliases = "Carbon fiber", ["Carbon fibre"]
        _library.clear()
        _library.update({m.name: m for m in materials})
        return materials

    def names(self) -> list[str]:
        return [m.name for m in self.list()]

    def get(self, name: str) -> Material | None:
        """By name, else by another name it is known by ("10crv2" finds 80CrV2)."""
        materials = self.list()
        exact = next((m for m in materials if m.name == name), None)
        wanted = _squash(name)
        return exact or next((m for m in materials if wanted and wanted in [_squash(n) for n in (m.name, *m.aliases)]), None)

    def save_all(self, materials: list[Material]) -> None:
        self.settings.setValue(self.KEY, json.dumps([m.to_dict() for m in materials]))
        self.settings.setValue(self.ADDED_KEY, "v11")
        _library.clear()
        _library.update({m.name: m for m in materials})

    def save(self, material: Material) -> None:
        materials = [m for m in self.list() if m.name != material.name]
        materials.append(material)
        self.save_all(materials)

    def delete(self, name: str) -> None:
        self.save_all([m for m in self.list() if m.name != name])


__all__ = ["ANNEALED_STEELS", "DEFAULT_MATERIALS", "FAMILIES", "PROCESSES", "Material", "MaterialStore",
           "cutting_material", "is_hard"]
