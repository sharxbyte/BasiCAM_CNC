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


def _m(name, family, density, conductive=False, no=(), aliases=()):
    processes = {p: p not in no for p in PROCESSES}
    return Material(name, family, density, processes, conductive, aliases=list(aliases))


def _steel(name, density, machinability, sfm, chip, aliases=(), notes=""):
    """Factory-annealed (soft, as delivered) high-carbon and tool steels. Hardened stock cannot be cut with
    these values. Speeds are for high-speed-steel cutters, dry or with light coolant."""
    processes = {p: True for p in PROCESSES}
    return Material(name, "metal", density, processes, True, notes, machinability, sfm, chip,
                    [name.split()[0], *aliases])


ANNEALED_STEELS: list[Material] = [
    _steel("1075 high-carbon steel (annealed)", 7.85, 48, 75, 0.90, ("AISI 1075", "C75", "1.1248")),
    _steel("1084 high-carbon steel (annealed)", 7.85, 45, 70, 0.90, ("AISI 1084",)),
    _steel("1095 high-carbon steel (annealed)", 7.85, 42, 65, 0.85, ("AISI 1095", "C100", "1.1274")),
    _steel("W2 tool steel (annealed)", 7.84, 45, 70, 0.85, ("AISI W2", "water-hardening tool steel", "1.2833")),
    _steel("O1 tool steel (annealed)", 7.83, 42, 65, 0.85, ("AISI O1", "oil-hardening tool steel", "1.2510", "gauge plate")),
    _steel("15N20 nickel alloy steel (annealed)", 7.85, 40, 60, 0.85, ("75Ni8", "1.5634")),
    _steel("80CrV2 alloy steel (annealed)", 7.85, 40, 60, 0.85, ("10CrV2", "1080+", "1.2235")),
    _steel("5160 spring steel (annealed)", 7.85, 55, 85, 0.90, ("AISI 5160", "60Cr3", "1.7177")),
    _steel("HSS M2 high-speed steel (annealed)", 8.16, 35, 50, 0.75, ("M2", "AISI M2", "high speed steel", "HS6-5-2", "1.3343"),
           "Use carbide or cobalt cutters."),
]


DEFAULT_MATERIALS: list[Material] = [
    _m("Unspecified", "other", 1.0),
    _m("Aluminum", "metal", 2.70, True),
    _m("Brass", "metal", 8.50, True),
    _m("Bronze", "metal", 8.80, True),
    _m("Copper", "metal", 8.96, True),
    _m("Mild steel", "metal", 7.85, True),
    *ANNEALED_STEELS,
    _m("Stainless steel", "metal", 8.00, True),
    _m("Titanium", "metal", 4.43, True),
    _m("Plastic", "plastic", 1.20, no=("plasma", "wire_edm")),
    _m("Acrylic (PMMA)", "plastic", 1.18, no=("plasma", "wire_edm")),
    _m("Polycarbonate", "plastic", 1.20, no=("plasma", "wire_edm", "laser")),  # laser: fumes/poor edge
    _m("PVC", "plastic", 1.40, no=("plasma", "wire_edm", "laser")),  # laser: releases chlorine gas
    _m("Wood (soft)", "wood", 0.45, no=("plasma", "wire_edm")),
    _m("Wood (hard)", "wood", 0.75, no=("plasma", "wire_edm")),
    _m("Plywood", "wood", 0.60, no=("plasma", "wire_edm")),
    _m("MDF", "wood", 0.75, no=("plasma", "wire_edm")),
    _m("Carbon fiber", "composite", 1.60, no=("plasma", "wire_edm"), aliases=("Carbon fibre",)),
    _m("Foam", "foam", 0.05, no=("plasma", "wire_edm", "waterjet")),
    _m("Glass", "glass", 2.50, no=("plasma", "wire_edm", "mill", "lathe")),
    _m("Stone", "stone", 2.70, no=("plasma", "wire_edm", "laser")),
    _m("Other", "other", 1.0),
]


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
