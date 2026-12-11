"""The machines of the preset library, read from ``data/machine_presets.json`` (v12 Block 2). No Qt here.

The file lists brand -> model -> versions; a version holds only what differs from the defaults of ``Preset``.
Upgrade packages several machines share are listed once under ``upgrades`` and named by the versions.
"""
from __future__ import annotations

from dataclasses import fields

from basicam.auxiliaries import AUX_KINDS
from basicam.data import DataError, check, is_number, is_texts, load
from basicam.gcode_formats import FORMATS
from basicam.machine_presets import Preset, Upgrade
from basicam.machine_types import CONTROLLERS, LAYOUT_LABELS, PROCESSES

FILE = "machine_presets.json"


def _numbers(count: int):
    return lambda v: isinstance(v, (list, tuple)) and len(v) == count and all(is_number(n) and n >= 0 for n in v)


def _flag(value) -> bool:
    return isinstance(value, bool)


def _positive(value) -> bool:
    return is_number(value) and value > 0


def _count(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _text(value) -> bool:
    return isinstance(value, str)


_CONTROLLER_NAMES = {c if isinstance(c, str) else c.name for c in CONTROLLERS}
_VALUES = {"travel", "feed", "rapid", "rpm"}
RULES = {
    "travel": _numbers(3), "feed": _numbers(3), "rapid": lambda v: is_number(v) and v >= 0,
    "rpm": lambda v: _numbers(2)(v) and v[0] <= v[1],
    "controller": lambda v: v in _CONTROLLER_NAMES, "post": _text,
    "process": lambda v: v in PROCESSES, "layout": lambda v: v in LAYOUT_LABELS, "frame": _text, "holder": _text,
    "homing": _flag, "home": lambda v: v in ("min", "max"), "probe": _flag, "spindle_controlled": _flag,
    "reverse": _flag, "changer": _count, "baud": _positive,
}
PRESET_RULES = {
    **RULES, "version": _text, "note": _text, "source": _text,
    "aux": lambda v: is_texts(v) and set(v) <= set(AUX_KINDS),
    "check": lambda v: is_texts(v) and set(v) <= _VALUES, "enter": lambda v: is_texts(v) and set(v) <= _VALUES,
    "upgrades": lambda v: isinstance(v, list),
}
SET_RULES = {**RULES, "z": _positive, "laser_head": _flag}
UPGRADE_RULES = {"name": _text, "sets": lambda v: isinstance(v, dict), "adds": PRESET_RULES["aux"], "group": _text,
                 "axes": lambda v: v in (3, 4, 5, 6)}
_TUPLES = {f.name for f in fields(Preset) if str(f.type).startswith("tuple")}


def _frozen(values: dict) -> dict:
    return {k: tuple(v) if isinstance(v, list) else v for k, v in values.items()}


def _known_post(where: str, values: dict, formats) -> None:
    if "post" in values and values["post"] not in formats:
        raise DataError(f"{where}: 'post' names a G-code format that is not there: {values['post']!r}")


def _upgrade(where: str, name: str, entry: dict, formats) -> Upgrade:
    check(where, entry, UPGRADE_RULES)
    sets = check(f"{where} sets", entry.get("sets", {}), SET_RULES)
    _known_post(where, sets, formats)
    return Upgrade(name, _frozen(sets), tuple(entry.get("adds", ())), entry.get("group", ""), entry.get("axes", 3))


def read_upgrades(data: dict, formats=FORMATS, file: str = FILE) -> dict[str, Upgrade]:
    """The upgrade packages several machines share, by name."""
    return {name: _upgrade(f"{file}: upgrade '{name}'", name, entry, formats) for name, entry in data.items()}


def read_presets(data: dict, formats=FORMATS, shared: dict[str, Upgrade] | None = None, file: str = FILE) -> tuple[Preset, ...]:
    """Every machine in the file, checked. Raises ``DataError`` naming the entry that is wrong. ``shared``: packages from
    elsewhere the machines may name as well."""
    shared = {**(shared or {}), **read_upgrades(data["upgrades"], formats, file)}
    out: list[Preset] = []
    seen: set[tuple[str, str, str]] = set()
    for brand, models in data["brands"].items():
        if not isinstance(models, dict) or not all(isinstance(v, list) for v in models.values()):
            raise DataError(f"{file}: {brand}: expected models, each with a list of versions")
        for model, versions in models.items():
            for entry in versions:
                where = f"{file}: {brand} {model} {entry.get('version', '?') if isinstance(entry, dict) else '?'}"
                check(where, entry, PRESET_RULES, required=("version", "travel"))
                _known_post(where, entry, formats)
                key = (brand, model, entry["version"])
                if key in seen:
                    raise DataError(f"{where}: listed twice")
                seen.add(key)
                values = _frozen({k: v for k, v in entry.items() if k != "upgrades"})
                packs = []
                for pack in entry.get("upgrades", ()):
                    if isinstance(pack, str):
                        if pack not in shared:
                            raise DataError(f"{where}: unknown upgrade '{pack}'")
                        packs.append(shared[pack])
                    else:
                        packs.append(_upgrade(f"{where}, upgrade", str(pack.get("name", "")) if isinstance(pack, dict) else "", pack, formats))
                out.append(Preset(brand, model, **values, upgrades=tuple(packs)))
    return tuple(out)


PRESETS: tuple[Preset, ...] = read_presets(load(FILE))
