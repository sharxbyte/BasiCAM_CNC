"""Language packs (v11 Block 7). The built-in texts are American English (en-US) and are their own keys.

A pack is a ``.json`` or ``.qm`` file in ``locales/`` beside the program or in the user's own ``locales`` folder.
JSON packs::

    {"locale": "de-DE", "name": "Deutsch", "rtl": false,
     "strings": {"Options": "Optionen", "Step {0} of {1}": "Schritt {0} von {1}"},
     "words": {"color": "colour"}}

``strings`` replaces whole texts ({0}, {1} stand for the changing parts), ``words`` single words (spelling
variants). A text a pack does not have stays in en-US.

The program is full of logic that reads a button's or a combo box's text, so a pack changes only what is shown:
with a pack active, the Qt setters show the translated text and the getters still return the en-US source.
Without a pack nothing is installed at all.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_LOCALE = "en-US"
LANGUAGE_KEY = "view/language"
CODE = re.compile(r"[A-Za-z]{2,3}(?:[-_][A-Za-z0-9]{2,8})*")
MAXIMUM_BYTES = 16 * 1024 * 1024
_SOURCE, _SHOWN = "_i18n_source", "_i18n_shown"


class PackError(ValueError):
    """The file is not a usable language pack."""


@dataclass
class LanguagePack:
    locale: str
    name: str
    path: Path | None = None
    strings: dict[str, str] = field(default_factory=dict)
    words: dict[str, str] = field(default_factory=dict)
    rtl: bool = False


# ------------------------------------------------------------------ finding and installing packs
def program_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "locales"


def user_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "BasiCAM CNC" / "locales"


def _text_map(data, name: str) -> dict[str, str]:
    values = data.get(name, {})
    if not isinstance(values, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in values.items()):
        raise PackError(f'"{name}" must be a list of "text": "translation" pairs.')
    return {k: v for k, v in values.items() if k and v}  # an empty translation is a missing one


def read_pack(path: str | Path) -> LanguagePack:
    path = Path(path)
    if not path.is_file():
        raise PackError("The file does not exist.")
    if path.stat().st_size > MAXIMUM_BYTES:
        raise PackError("The file is too large for a language pack.")
    if path.suffix.casefold() == ".qm":
        from PySide6.QtCore import QLocale, QTranslator

        if not QTranslator().load(str(path)):
            raise PackError("Qt cannot read this .qm file.")
        found = CODE.search(path.stem.split("_", 1)[-1] if "_" in path.stem and len(path.stem.split("_", 1)[0]) > 3 else path.stem)
        code = (found.group(0) if found else path.stem).replace("_", "-")
        return LanguagePack(code, QLocale(code).nativeLanguageName() or code, path)
    if path.suffix.casefold() != ".json":
        raise PackError("A language pack is a .json or .qm file.")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise PackError(f"The file is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise PackError("The file does not hold a language pack.")
    code = str(data.get("locale", path.stem)).replace("_", "-")
    if not CODE.fullmatch(code):
        raise PackError(f'"{code}" is not a language code such as de-DE.')
    return LanguagePack(code, str(data.get("name") or code), path, _text_map(data, "strings"), _text_map(data, "words"), bool(data.get("rtl")))


def available() -> list[LanguagePack]:
    """en-US first, then every readable pack; a pack the user installed wins over the program's own."""
    found: dict[str, LanguagePack] = {}
    for folder in (program_dir(), user_dir()):
        for path in sorted(folder.glob("*")) if folder.is_dir() else ():
            if path.suffix.casefold() in (".json", ".qm"):
                try:
                    pack = read_pack(path)
                except PackError:
                    continue
                if pack.locale != DEFAULT_LOCALE:
                    found[pack.locale] = pack
    return [LanguagePack(DEFAULT_LOCALE, "English (US)"), *sorted(found.values(), key=lambda p: p.name.casefold())]


def install_pack(path: str | Path) -> LanguagePack:
    """Check the file and copy it into the user's locales folder."""
    pack = read_pack(path)
    if pack.locale == DEFAULT_LOCALE:
        raise PackError("English (US) is built in and cannot be replaced.")
    folder = user_dir()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{pack.locale}{Path(path).suffix.casefold()}"
    if Path(path).resolve() != target.resolve():
        shutil.copyfile(path, target)
    pack.path = target
    return pack


# ------------------------------------------------------------------ translating
class Translator:
    def __init__(self, pack: LanguagePack) -> None:
        self.pack = pack
        self.qt = None
        if pack.path is not None and pack.path.suffix.casefold() == ".qm":
            from PySide6.QtCore import QTranslator

            self.qt = QTranslator()
            self.qt.load(str(pack.path))
        self.patterns = [(self._pattern(k), v) for k, v in pack.strings.items() if re.search(r"\{\d+\}", k)]
        words = {k.casefold(): v for k, v in pack.words.items()}
        self.words = words
        # whole words only, and never inside a file name or path
        self.word_re = re.compile(r"(?<![\w./\\])(" + "|".join(sorted(map(re.escape, words), key=len, reverse=True)) + r")(?![\w/\\]|\.\w)",
                                  re.IGNORECASE) if words else None
        self.cache: dict[str, str] = {}
        self.sources: dict[str, str] = {}

    @staticmethod
    def _pattern(key: str) -> re.Pattern:
        parts = re.split(r"\{(\d+)\}", key)
        return re.compile("".join(re.escape(p) if i % 2 == 0 else f"(?P<g{p}>.+?)" if f"{{{p}}}" not in "".join(
            f"{{{q}}}" for q in parts[1:i:2]) else f"(?P=g{p})" for i, p in enumerate(parts)), re.DOTALL)

    def _spelled(self, match: re.Match) -> str:
        word, new = match.group(0), self.words[match.group(0).casefold()]
        return new.upper() if word.isupper() and len(word) > 1 else new[0].upper() + new[1:] if word[0].isupper() else new

    def _translate(self, text: str) -> str:
        new = self.pack.strings.get(text)
        if new:
            return new
        if self.qt is not None:
            new = self.qt.translate("BasiCAM", text) or self.qt.translate("", text)
            if new:
                return new
        for pattern, target in self.patterns:
            match = pattern.fullmatch(text)
            if match:
                return re.sub(r"\{(\d+)\}", lambda m: match.groupdict().get(f"g{m.group(1)}") or "", target)
        return self.word_re.sub(self._spelled, text) if self.word_re is not None else text

    def __call__(self, text: str) -> str:
        if not text:
            return text
        new = self.cache.get(text)
        if new is None:
            new = self._translate(text)
            if len(self.cache) > 20000:  # changing read-outs
                self.cache.clear()
            self.cache[text] = new
            if new != text:
                self.sources[new] = text
        return new


_active: Translator | None = None


def tr(text: str) -> str:
    """The text in the active language (itself when the pack does not have it)."""
    return _active(text) if _active is not None else text


def source_text(text: str) -> str:
    """The en-US text behind a shown one: for slots that receive a combo box's shown text from Qt."""
    return _active.sources.get(text, text) if _active is not None else text


def active_locale() -> str:
    return _active.pack.locale if _active is not None else DEFAULT_LOCALE


# ------------------------------------------------------------------ Qt display layer
_undo: list = []
_filter = None


def _patch(cls, name: str, make) -> None:
    original = getattr(cls, name)
    own = name in cls.__dict__
    setattr(cls, name, make(original))
    _undo.append((cls, name, original, own))


def _text_pair(cls, getter: str, setter: str) -> None:
    """The setter shows the translation, the getter keeps returning the source."""
    source_key, shown_key = f"{_SOURCE}_{getter}", f"{_SHOWN}_{getter}"
    get = getattr(cls, getter)

    def make_setter(original):
        def set_text(self, text, *args):
            shown = tr(text) if isinstance(text, str) else text
            original(self, shown, *args)
            if shown != text:
                self.setProperty(source_key, text)
                self.setProperty(shown_key, get(self))
        return set_text

    def make_getter(original):
        def text(self):
            now = original(self)
            return self.property(source_key) if now and self.property(shown_key) == now else now
        return text

    _patch(cls, setter, make_setter)
    _patch(cls, getter, make_getter)


def _arguments(*positions):
    """Translate these positional arguments of a method that only shows text."""
    def make(original):
        def call(*args, **kwargs):
            args = [tr(a) if i in positions and isinstance(a, str) else a for i, a in enumerate(args)]
            return original(*args, **{k: tr(v) if k in ("text", "title", "caption", "label") and isinstance(v, str) else v
                                      for k, v in kwargs.items()})
        return call
    return make


def _patch_combo() -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QComboBox

    role = Qt.ItemDataRole.UserRole + 7411  # the item's en-US text
    raw = {name: getattr(QComboBox, name) for name in ("itemText", "setItemText", "findText", "currentText", "setCurrentText", "addItem",
                                                       "addItems", "insertItem", "insertItems")}

    def localize(combo) -> None:
        for index in range(combo.count()):
            text = raw["itemText"](combo, index)
            if combo.itemData(index, role) is None:
                shown = tr(text)
                if shown != text:
                    combo.setItemData(index, text, role)
                    raw["setItemText"](combo, index, shown)

    def after(name):
        def call(self, *args, **kwargs):
            result = raw[name](self, *args, **kwargs)
            localize(self)
            return result
        return call

    def item_text(self, index):
        return self.itemData(index, role) or raw["itemText"](self, index)

    def set_item_text(self, index, text):
        self.setItemData(index, None, role)
        raw["setItemText"](self, index, text)
        localize(self)

    def find_text(self, text, *flags):
        if not flags:
            exact = next((i for i in range(self.count()) if item_text(self, i) == text), None)
            if exact is not None:
                return exact
        return raw["findText"](self, text, *flags)

    def current_text(self):
        shown = raw["currentText"](self)
        index = self.currentIndex()
        if index >= 0 and raw["itemText"](self, index) == shown:
            return item_text(self, index)
        index = raw["findText"](self, shown) if self.isEditable() else -1
        return item_text(self, index) if index >= 0 else shown

    def set_current_text(self, text):
        index = find_text(self, text)
        if index >= 0:
            self.setCurrentIndex(index)
        elif self.isEditable():
            raw["setCurrentText"](self, text)

    new = {"itemText": item_text, "setItemText": set_item_text, "findText": find_text, "currentText": current_text,
           "setCurrentText": set_current_text, **{n: after(n) for n in ("addItem", "addItems", "insertItem", "insertItems")}}
    for name, function in new.items():
        _patch(QComboBox, name, lambda _original, f=function: f)


def _install_display_layer(app) -> None:
    global _filter
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import (QAbstractButton, QAbstractSpinBox, QDialog, QDockWidget, QFileDialog, QGroupBox, QInputDialog, QLabel, QLineEdit,
                                   QMenu, QMessageBox, QProgressDialog, QStatusBar, QTableWidget, QTabWidget, QWidget)

    for cls, getter, setter in ((QLabel, "text", "setText"), (QAbstractButton, "text", "setText"), (QAction, "text", "setText"),
                                (QAction, "toolTip", "setToolTip"), (QGroupBox, "title", "setTitle"), (QWidget, "toolTip", "setToolTip"),
                                (QWidget, "windowTitle", "setWindowTitle"), (QLineEdit, "placeholderText", "setPlaceholderText"),
                                (QMessageBox, "text", "setText"), (QMessageBox, "informativeText", "setInformativeText")):
        _text_pair(cls, getter, setter)
    _patch(QMenu, "title", lambda _original: lambda self: self.menuAction().text())
    _patch(QMenu, "setTitle", lambda _original: lambda self, text: self.menuAction().setText(text))
    _patch(QStatusBar, "showMessage", _arguments(1))
    _patch(QProgressDialog, "setLabelText", _arguments(1))
    _patch(QAbstractSpinBox, "setSpecialValueText", _arguments(1))
    _patch(QTableWidget, "setHorizontalHeaderLabels", lambda original: lambda self, labels: original(self, [tr(x) for x in labels]))
    for name in ("information", "question", "warning", "critical", "about"):
        _patch(QMessageBox, name, lambda original, m=_arguments(1, 2): staticmethod(m(original)))
    for name in ("getText", "getDouble", "getInt", "getItem", "getMultiLineText"):
        _patch(QInputDialog, name, lambda original, m=_arguments(1, 2): staticmethod(m(original)))
    for name in ("getOpenFileName", "getOpenFileNames", "getSaveFileName", "getExistingDirectory"):
        _patch(QFileDialog, name, lambda original, m=_arguments(1): staticmethod(m(original)))
    tab_text = QTabWidget.tabText
    set_tab_text = QTabWidget.setTabText

    def localize_tabs(tabs) -> None:
        known = dict(tabs.property("_i18n_tabs") or {})
        for index in range(tabs.count()):
            text = tab_text(tabs, index)
            shown = tr(text)
            if shown != text and text not in known:
                known[shown] = text
                set_tab_text(tabs, index, shown)
        tabs.setProperty("_i18n_tabs", known)

    def after_tabs(original):
        def call(self, *args):
            result = original(self, *args)
            localize_tabs(self)
            return result
        return call

    for name in ("addTab", "insertTab", "setTabText"):
        _patch(QTabWidget, name, after_tabs)
    _patch(QTabWidget, "tabText", lambda original: lambda self, i: (self.property("_i18n_tabs") or {}).get(original(self, i), original(self, i)))
    _patch_combo()

    def localize(widget) -> None:
        """Texts given to a constructor or set by Qt itself: set them again through the setters above."""
        if isinstance(widget, (QLabel, QAbstractButton)):
            if widget.text():
                widget.setText(widget.text())
        elif isinstance(widget, QGroupBox):
            widget.setTitle(widget.title())
        elif isinstance(widget, QTabWidget):
            localize_tabs(widget)
        elif isinstance(widget, QLineEdit) and widget.placeholderText():
            widget.setPlaceholderText(widget.placeholderText())
        if isinstance(widget, (QDialog, QDockWidget)) and widget.windowTitle():
            widget.setWindowTitle(widget.windowTitle())

    class DisplayFilter(QObject):
        def eventFilter(self, target, event):  # noqa: N802 - Qt name
            kind = event.type()
            if kind == QEvent.Type.Show:
                if isinstance(target, QWidget):
                    localize(target)
            elif kind == QEvent.Type.ActionAdded:
                action = event.action()
                if action is not None and action.text():
                    action.setText(action.text())
            return False

    _filter = DisplayFilter(app)
    app.installEventFilter(_filter)


def activate(app, settings=None, locale: str | None = None) -> str:
    """Switch to the chosen pack before the first window is built. An unknown or broken pack means en-US."""
    global _active
    deactivate(app)
    wanted = locale or (str(settings.value(LANGUAGE_KEY, DEFAULT_LOCALE) or DEFAULT_LOCALE) if settings is not None else DEFAULT_LOCALE)
    pack = next((p for p in available() if p.locale == wanted), None)
    if pack is None or pack.locale == DEFAULT_LOCALE:
        return DEFAULT_LOCALE
    _active = Translator(pack)
    if _active.qt is not None:
        app.installTranslator(_active.qt)
    if pack.rtl:
        from PySide6.QtCore import Qt

        app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
    _install_display_layer(app)
    return pack.locale


def deactivate(app) -> None:
    global _active, _filter
    if _filter is not None:
        app.removeEventFilter(_filter)
        _filter = None
    while _undo:
        cls, name, original, own = _undo.pop()
        if own:
            setattr(cls, name, original)
        else:
            delattr(cls, name)
    _active = None


__all__ = ["DEFAULT_LOCALE", "LANGUAGE_KEY", "LanguagePack", "PackError", "Translator", "activate", "active_locale", "available", "deactivate",
           "install_pack", "read_pack", "source_text", "tr", "user_dir"]
