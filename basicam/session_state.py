"""What carries over between runs and versions, and what starts fresh.

Kept for good (any version, any fresh start): the folders files were last opened from or saved to
(``paths/<kind>``), plus the user's own choices (machines, tools, safety switches, keys, theme).

Started fresh:
- on the first start of a new version: the saved window and dock layouts (``window/*``), because an
  older layout can put panels where the new version does not expect them;
- on a fresh-session start (``--fresh-session`` or ``BASICAM_FRESH_SESSION=1``, used for test
  launches): the layouts, the UI mode and the crash-recovery / autosave cache as well.
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

LAYOUT_PREFIX = "window/"
PATHS_PREFIX = "paths/"
VERSION_KEY = "app/layout_version"
FRESH_ENV = "BASICAM_FRESH_SESSION"
FRESH_FLAG = "--fresh-session"
FRESH_KEYS = ("ui/mode",)

# dialog kinds: one remembered folder each
KINDS = ("project", "part", "stock", "export_part", "gcode", "dxf", "cam_package", "program")


def fresh_session_requested(argv=None, environ=None) -> bool:
    argv = sys.argv if argv is None else argv
    environ = os.environ if environ is None else environ
    return FRESH_FLAG in argv or str(environ.get(FRESH_ENV, "")).strip().lower() in {"1", "true", "yes", "on"}


def _layout_keys(settings) -> list[str]:
    return [key for key in settings.allKeys() if key.startswith(LAYOUT_PREFIX)]


def reset_for_version(settings, version: str) -> bool:
    """First start of ``version``: drop older window layouts. Returns True if anything was dropped."""
    if settings is None or str(settings.value(VERSION_KEY, "")) == version:
        return False
    dropped = False
    for key in _layout_keys(settings):
        settings.remove(key)
        dropped = True
    settings.setValue(VERSION_KEY, version)
    return dropped


def reset_for_fresh_session(settings, cache_dir: Path | None = None) -> None:
    """A new session: no saved layout, mode or recovery cache. ``paths/*`` and user choices stay."""
    if settings is None:
        return
    for key in _layout_keys(settings) + [key for key in FRESH_KEYS if settings.contains(key)]:
        settings.remove(key)
    if cache_dir is not None and cache_dir.is_dir():
        shutil.rmtree(cache_dir, ignore_errors=True)  # only the session cache folder BasiCAM owns


def start_dir(settings, kind: str, filename: str = "") -> str:
    """Where a file dialog of ``kind`` opens: the last folder used for it (or for any kind), else home."""
    folder = ""
    if settings is not None:
        folder = str(settings.value(f"{PATHS_PREFIX}{kind}", "") or settings.value(f"{PATHS_PREFIX}last", "") or "")
    if not folder or not Path(folder).is_dir():
        folder = str(Path.home())
    return str(Path(folder) / filename) if filename else folder


def remember(settings, kind: str, path) -> None:
    """Store the folder of ``path`` (a file, or a folder for folder dialogs) for ``kind``."""
    if settings is None or not path:
        return
    target = Path(str(path))
    folder = target if target.is_dir() else target.parent
    settings.setValue(f"{PATHS_PREFIX}{kind}", str(folder))
    settings.setValue(f"{PATHS_PREFIX}last", str(folder))
