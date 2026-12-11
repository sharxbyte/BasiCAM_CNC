"""Installed fonts for the text tool, read off the GUI thread (v12 Blocks 5 and 6).

With the Rust module every font file is read directly (about 25 ms for 1,500 fonts). Otherwise Qt lists the
families at once and a worker looks at one font after another for its scripts and style; the result is kept on
disk, so that happens once.
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import time
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QObject, QThread, Signal

from basicam import stroke_font
from basicam.text_geometry import FontFace

SCRIPTS = ("Latin", "Cyrillic", "Greek", "Arabic", "Hebrew", "CJK", "Indic")
KINDS = ("Sans", "Serif", "Script", "Monospace", "Symbols", "Single line")
CACHE_VERSION = 1


@dataclass
class FontFamily:
    name: str
    faces: list[FontFace] = field(default_factory=list)
    scripts: frozenset[str] = frozenset()
    kind: str = ""  # "" = not known (yet)


BUILT_IN = FontFamily(stroke_font.FAMILY, [FontFace(stroke_font.FAMILY)], frozenset({"Latin"}), "Single line")


def cache_file() -> Path:
    root = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(root) / "BasiCAM CNC" / "fonts.json"


def from_rust(dirs=None) -> list[FontFamily]:
    from basicam import accel

    families: dict[str, FontFamily] = {}
    for family, style, path, index, weight, italic, scripts, kind in accel.rs.scan_fonts(dirs):
        entry = families.setdefault(family, FontFamily(family, kind=kind))
        entry.faces.append(FontFace(family, style, path, index, weight, italic))
        entry.scripts = entry.scripts | frozenset(scripts)
        entry.kind = entry.kind or kind
    return list(families.values())


def _kind_from_os2(table: bytes, fixed: bool, symbols: bool) -> str:
    """The same rule as ``fonts.rs``: PANOSE and family class of the OS/2 table."""
    panose = table[32:42] if len(table) >= 42 else bytes(10)
    family_class = struct.unpack(">h", table[30:32])[0] >> 8 if len(table) >= 32 else 0
    if symbols or panose[0] == 5 or family_class == 12:
        return "Symbols"
    if fixed or (panose[0] == 2 and panose[3] == 9):
        return "Monospace"
    if panose[0] == 3 or family_class == 10:
        return "Script"
    if (panose[0] == 2 and 11 <= panose[1] <= 15) or family_class == 8:
        return "Sans"
    if (panose[0] == 2 and 2 <= panose[1] <= 10) or 1 <= family_class <= 7:
        return "Serif"
    return ""


def describe_qt(name: str) -> FontFamily:
    """One family as Qt knows it."""
    from PySide6.QtGui import QFontDatabase, QRawFont

    systems = {s.name for s in QFontDatabase.writingSystems(name)}
    groups = {"Latin": "Latin", "Cyrillic": "Cyrillic", "Greek": "Greek", "Arabic": "Arabic", "Hebrew": "Hebrew",
              "SimplifiedChinese": "CJK", "TraditionalChinese": "CJK", "Japanese": "CJK", "Korean": "CJK",
              "Devanagari": "Indic", "Bengali": "Indic", "Tamil": "Indic", "Telugu": "Indic"}
    scripts = frozenset(groups[s] for s in systems if s in groups)
    faces = [FontFace(name, style, "", 0, int(QFontDatabase.weight(name, style)), bool(QFontDatabase.italic(name, style)))
             for style in QFontDatabase.styles(name)] or [FontFace(name)]
    table = b""
    raw = QRawFont.fromFont(QFontDatabase.font(name, faces[0].style, 12))
    if raw.isValid():
        table = bytes(raw.fontTable("OS/2").data())
    return FontFamily(name, faces, scripts, _kind_from_os2(table, QFontDatabase.isFixedPitch(name), not scripts))


class _Worker(QThread):
    """``found`` carries a part of the list; ``failed`` a reason. Never touches a widget."""

    found = Signal(list)
    failed = Signal(str)

    def __init__(self, names: list[str], parent=None) -> None:
        super().__init__(parent)
        self.names = names

    def run(self) -> None:
        from basicam import accel

        if accel.HAS_RUST_FONTS:
            try:
                self.found.emit(from_rust())
                return
            except Exception as error:  # noqa: BLE001 - the Qt list still works
                self.failed.emit(str(error))
        part: list[FontFamily] = []
        shown = time.monotonic()
        for name in self.names:
            if self.isInterruptionRequested():
                return
            try:
                part.append(describe_qt(name))
            except Exception:  # noqa: BLE001 - one damaged font file must not hide the others
                part.append(FontFamily(name, [FontFace(name)]))
            if time.monotonic() - shown > 0.25:
                self.found.emit(part)
                part, shown = [], time.monotonic()
            self.msleep(0)
        self.found.emit(part)


class FontIndex(QObject):
    """The families by name; ``changed`` after every part that arrives, ``done`` once all are in."""

    changed = Signal()
    done = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.families: dict[str, FontFamily] = {BUILT_IN.name: BUILT_IN}
        self.total = 0
        self.ready = False
        self._worker: _Worker | None = None
        self._stamp = ""
        self._seen = 0

    def start(self) -> None:
        """Idempotent. Returns at once; the list fills in the background."""
        if self._worker is not None or self.ready:
            return
        from PySide6.QtGui import QFontDatabase

        from basicam import accel

        names = [] if accel.HAS_RUST_FONTS else [n for n in QFontDatabase.families() if not n.startswith("@")]
        self.total = len(names)
        self._stamp = hashlib.sha1("\n".join(names).encode("utf-8", "replace")).hexdigest()
        if names:
            if self._read_cache():
                self._finish()
                return
            for name in names:  # usable straight away, before the details are known
                self.families.setdefault(name, FontFamily(name))
            self.changed.emit()
        self._worker = _Worker(names, self)
        self._worker.found.connect(self._add)
        self._worker.finished.connect(self._worker_finished)
        self._worker.start()

    def faces(self, family: str) -> list[FontFace]:
        entry = self.families.get(family)
        if entry is None:
            return []
        if not entry.faces:  # picked before the worker got to it
            self.families[family] = entry = describe_qt(family)
        return entry.faces

    def status(self) -> str:
        if self.ready:
            return f"{len(self.families)} fonts"
        return f"Reading fonts: {self._seen} of {self.total}" if self.total else "Reading fonts..."

    def stop(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.requestInterruption()
            self._worker.wait(3000)

    def _add(self, part: list) -> None:
        self._seen += len(part)
        self.families.update({f.name: f for f in part})
        self.changed.emit()

    def _worker_finished(self) -> None:
        if self._worker is not None and self._worker.isInterruptionRequested():
            return
        if self.total:
            self._write_cache()
        self._finish()

    def _finish(self) -> None:
        self.ready = True
        self.changed.emit()
        self.done.emit()

    def _read_cache(self) -> bool:
        try:
            data = json.loads(cache_file().read_text(encoding="utf-8"))
            if data.get("version") != CACHE_VERSION or data.get("stamp") != self._stamp:
                return False
            for name, scripts, kind, faces in data["fonts"]:
                self.families[name] = FontFamily(name, [FontFace(name, *f) for f in faces], frozenset(scripts), kind)
            return True
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return False

    def _write_cache(self) -> None:
        fonts = [[f.name, sorted(f.scripts), f.kind, [[a.style, a.path, a.index, a.weight, a.italic] for a in f.faces]]
                 for f in self.families.values() if f.name != BUILT_IN.name]
        try:
            path = cache_file()
            path.parent.mkdir(parents=True, exist_ok=True)
            part = path.with_suffix(".part")
            part.write_text(json.dumps({"version": CACHE_VERSION, "stamp": self._stamp, "fonts": fonts}), encoding="utf-8")
            part.replace(path)
        except OSError:
            pass  # read again next time


_index: FontIndex | None = None


def shared_index() -> FontIndex:
    """One list for the whole program; stopped before Qt goes away."""
    global _index
    if _index is None:
        from PySide6.QtWidgets import QApplication

        _index = FontIndex()
        QApplication.instance().aboutToQuit.connect(_index.stop)
    return _index


__all__ = ["BUILT_IN", "FontFamily", "FontIndex", "KINDS", "SCRIPTS", "shared_index"]
