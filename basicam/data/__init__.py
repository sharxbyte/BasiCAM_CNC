"""Reference data shipped as JSON (v12 Block 2): machine presets, posts and materials. No Qt here.

Every file is checked when it is read. A wrong entry names the file, the place and the reason instead of
turning into a wrong work area or feed later on.
"""
from __future__ import annotations

import json
from pathlib import Path

FOLDER = Path(__file__).resolve().parent
SCHEMA = 1


class DataError(ValueError):
    """A shipped data file is damaged or holds a value the program cannot use."""


def load(name: str) -> dict:
    path = FOLDER / name
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DataError(f"{name} could not be read: {exc}. Reinstall BasiCAM CNC.") from exc
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise DataError(f"{name}: expected schema {SCHEMA}. Reinstall BasiCAM CNC.")
    return data


def is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def is_texts(value) -> bool:
    return isinstance(value, (list, tuple)) and all(isinstance(v, str) for v in value)


def check(where: str, entry, rules: dict, required=()) -> dict:
    """``rules``: key -> test. Unknown keys, missing keys and values that fail their test are errors."""
    if not isinstance(entry, dict):
        raise DataError(f"{where}: expected an object")
    for key in required:
        if key not in entry:
            raise DataError(f"{where}: '{key}' is missing")
    for key, value in entry.items():
        if key not in rules:
            raise DataError(f"{where}: unknown key '{key}'")
        if not rules[key](value):
            raise DataError(f"{where}: '{key}' cannot be {value!r}")
    return entry
