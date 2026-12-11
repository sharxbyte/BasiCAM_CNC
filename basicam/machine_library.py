"""Machine libraries: machines and G-code formats added without a new program (v13 Block 3). No Qt here.

A library is one JSON file with ``formats``, ``upgrades`` and ``brands`` (docs/machine_library.md). The program's own come
from ``basicam/data``; the files in the user's library folder are read over them, in the order of their names. A damaged
file, or one for a newer program, is skipped with its reason and never stops the program.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

from basicam.data import DataError, load
from basicam.gcode_formats import FILE as FORMATS_FILE
from basicam.gcode_formats import FORMATS, Format, read_formats, set_formats

KIND = "basicam-machine-library"
SCHEMA = 1
MAX_BYTES = 32 * 1024 * 1024
TOP_KEYS = {"kind", "schema", "date", "name", "formats", "upgrades", "brands"}


def user_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "BasiCAM CNC" / "machine library"


def read_library(path: Path) -> dict:
    """The file's content with its frame checked; the entries are checked by ``_merge``."""
    path = Path(path)
    try:
        if path.stat().st_size > MAX_BYTES:
            raise DataError(f"{path.name} is too large for a machine library.")
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, RecursionError) as exc:
        if isinstance(exc, DataError):
            raise
        raise DataError(f"{path.name} could not be read: {exc}") from exc
    if not isinstance(data, dict) or data.get("kind") != KIND:
        raise DataError(f"{path.name} is not a BasiCAM machine library.")
    schema = data.get("schema")
    if isinstance(schema, int) and schema > SCHEMA:
        raise DataError(f"{path.name} was made for a newer BasiCAM CNC. Update the program to use it.")
    if schema != SCHEMA:
        raise DataError(f"{path.name}: expected schema {SCHEMA}.")
    unknown = set(data) - TOP_KEYS
    if unknown:
        raise DataError(f"{path.name}: unknown key '{sorted(unknown)[0]}'")
    for key in ("formats", "upgrades", "brands"):
        if not isinstance(data.setdefault(key, {}), dict):
            raise DataError(f"{path.name}: '{key}' must be an object")
    if not data["formats"] and not data["brands"]:
        raise DataError(f"{path.name} holds no machines and no formats.")
    return data


def _merge(formats: dict[str, Format], upgrades: dict, machines: dict, data: dict, where: str) -> tuple[dict, dict, dict]:
    """All three with the library's entries over them. Nothing is changed when an entry is wrong."""
    from basicam.machine_preset_data import read_presets, read_upgrades

    formats = {**formats, **read_formats(data["formats"], where)}
    upgrades = {**upgrades, **read_upgrades(data["upgrades"], formats, where)}
    found = read_presets({"upgrades": {}, "brands": data["brands"]}, formats, upgrades, where)
    return formats, upgrades, {**machines, **{(p.brand, p.model, p.version): p for p in found}}


def _shipped() -> tuple[dict, dict, dict]:
    from basicam.machine_preset_data import FILE, read_upgrades

    formats = read_formats(load(FORMATS_FILE)["formats"])
    own = load(FILE)
    return _merge(formats, read_upgrades(own["upgrades"], formats, FILE), {}, {"formats": {}, "upgrades": {}, "brands": own["brands"]}, FILE)


def _with_user_files(folder: Path | None, skip: str = "") -> tuple[tuple[dict, dict, dict], list[str]]:
    state, problems = _shipped(), []
    folder = Path(folder) if folder is not None else user_dir()
    try:
        files = sorted(p for p in folder.glob("*.json") if p.is_file())
    except OSError as exc:
        return state, [f"The machine library folder could not be read: {exc}"]
    for path in files:
        if path.name == skip:
            continue
        try:
            state = _merge(*state, read_library(path), path.name)
        except DataError as exc:
            problems.append(f"Machine library skipped. {exc}")
        except Exception as exc:  # whatever is in the file, the program starts
            problems.append(f"Machine library skipped. {path.name}: {exc}")
    return state, problems


def _use(state: tuple[dict, dict, dict]) -> None:
    from basicam import machine_preset_data

    set_formats(state[0])
    machine_preset_data.PRESETS = tuple(state[2].values())


def reload(folder: Path | None = None) -> list[str]:
    """Read the program's own machines and the user's libraries again. Returns why files were skipped."""
    state, problems = _with_user_files(folder)
    _use(state)
    return problems


def add_library(path: Path, folder: Path | None = None) -> str:
    """Check a library, copy it to the user's folder and use it. Returns what it holds; raises ``DataError``."""
    path, folder = Path(path), Path(folder) if folder is not None else user_dir()
    data = read_library(path)
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", path.stem).strip(" .") or "library"
    state, _problems = _with_user_files(folder, skip=f"{name}.json")
    try:
        _merge(*state, data, path.name)
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{name}.json"
        part = target.with_suffix(".part")
        part.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(part, target)
    except OSError as exc:
        raise DataError(f"The library could not be saved in {folder}: {exc}") from exc
    reload(folder)
    machines = sum(len(v) for models in data["brands"].values() for v in models.values())
    return f"{machines} machines and {len(data['formats'])} G-code formats"


def build_library(date: str) -> dict:
    """The program's own machines and formats as one library file (packaging/make_machine_library.py)."""
    from basicam.machine_preset_data import FILE

    own = load(FILE)
    return {"kind": KIND, "schema": SCHEMA, "date": date, "name": "BasiCAM CNC machine library", "formats": load(FORMATS_FILE)["formats"],
            "upgrades": own["upgrades"], "brands": own["brands"]}


__all__ = ["FORMATS", "KIND", "SCHEMA", "add_library", "build_library", "read_library", "reload", "user_dir"]
