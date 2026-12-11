"""G-code formats as data (v13 Block 2). No Qt here.

``data/gcode_formats.json`` holds everything in which the controls differ: how a file starts and ends, its comments, the
words for units and work offsets, the retract and the tool change, the length offset and the dwell. A machine names its
format in ``machine.post["dialect"]`` and keeps its own header and footer.

The program BasiCAM shows, checks and streams is always its own plain one; ``gcode_export`` writes it in the machine's
format when a file is saved.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from basicam.data import DataError, check, is_texts, load

FILE = "gcode_formats.json"
OFFSETS = ("G54", "G55", "G56", "G57", "G58", "G59")
NEUTRAL_HEADER = ["G90", "G94"]
NEUTRAL_FOOTER = ["M5", "M9", "M30"]


class FormatError(ValueError):
    """The program cannot be written in the machine's format; the text says why."""


@dataclass(frozen=True)
class Format:
    """One control's way of writing a program. ``{...}`` stands for a value (see docs/machine_library.md)."""

    key: str
    label: str
    header: tuple[str, ...]
    footer: tuple[str, ...]
    source: str = ""
    note: str = ""
    as_is: bool = False  # the file is BasiCAM's own program, unchanged
    start: tuple[str, ...] = ()  # before everything: file mark, program number or name
    end: tuple[str, ...] = ()  # after the footer
    open_end: bool = False  # the program has no end code (M2 / M30)
    comments: str = "semicolon"
    ascii: bool = False
    upper: bool = False
    units: dict = field(default_factory=lambda: {"G21": "G21", "G20": "G20"})
    work_offsets: dict = field(default_factory=lambda: {g: g for g in OFFSETS})
    offset_on_move: bool = False  # the offset word goes on the first move after a tool change
    before_change: tuple[str, ...] = ()
    retract: tuple[str, ...] = ("G53 G0 Z0",)
    tool_change: tuple[str, ...] | None = ("T{tool} M6",)  # None: no automatic tool changer
    pause: str = "M0"
    length_offset: str = "none"  # "next_z": on the next Z move; "own_line"; "none"
    length_word: str = "G43 H{tool}"
    first_move_xyz: bool = False  # the first move after a tool change names all three axes
    dwell: str = "G4 P{s}"
    spindle: str = "{m} S{rpm}"
    one_code_per_block: bool = False
    spaces: bool = True
    decimals: tuple[int, int] | None = None  # millimeters, inches
    drop: tuple[str, ...] = ()  # codes the control does without
    unknown: tuple[str, ...] = ()  # codes the control does not have
    codes: tuple[str, ...] = ()  # the only codes it has, when the list is known
    keywords: tuple[str, ...] = ()  # words of several letters it knows
    lathe: dict | None = None
    extension: str = "nc"


# ------------------------------------------------------------------ reading
def _is_text(v) -> bool:
    return isinstance(v, str)


def _flag(v) -> bool:
    return isinstance(v, bool)


def _lines(v) -> bool:
    return is_texts(v) and all(line.strip() and "\n" not in line and "\r" not in line for line in v)


def _word_map(v) -> bool:
    return isinstance(v, dict) and all(_is_text(a) and _is_text(b) for a, b in v.items())


LATHE_RULES = {"native": _flag, "header": _lines, "footer": _lines, "retract": _lines, "tool": _lines, "css": _lines, "rpm": _lines,
               "feed_min": _is_text, "feed_rev": _is_text}
RULES = {
    "label": lambda v: _is_text(v) and bool(v.strip()), "header": _lines, "footer": _lines, "source": lambda v: _is_text(v) and bool(v.strip()),
    "note": _is_text, "as_is": _flag, "start": _lines, "end": _lines, "open_end": _flag,
    "comments": lambda v: v in ("semicolon", "parentheses", "text_event", "none"), "ascii": _flag, "upper": _flag,
    "units": lambda v: _word_map(v) and bool(v) and set(v) <= {"G20", "G21"},
    "work_offsets": lambda v: _word_map(v) and set(v) <= set(OFFSETS), "offset_on_move": _flag, "before_change": _lines, "retract": _lines,
    "tool_change": lambda v: v is None or (_lines(v) and "{tool" in " ".join(v)), "pause": lambda v: _is_text(v) and bool(v.strip()),
    "length_offset": lambda v: v in ("next_z", "own_line", "none"), "length_word": _is_text, "first_move_xyz": _flag,
    "dwell": lambda v: _is_text(v) and bool(re.search(r"\{(s|whole_s|ms|cs)\}", v)), "spindle": lambda v: _is_text(v) and bool(re.search(r"\{(rpm|percent)\}", v)),
    "one_code_per_block": _flag, "spaces": _flag,
    "decimals": lambda v: isinstance(v, list) and len(v) == 2 and all(type(n) is int and 1 <= n <= 6 for n in v),
    "drop": is_texts, "unknown": is_texts, "codes": is_texts, "keywords": is_texts, "lathe": lambda v: isinstance(v, dict),
    "extension": lambda v: _is_text(v) and bool(re.fullmatch(r"[A-Za-z0-9]{1,8}", v)),
}
TOKENS = {"units", "offset", "number", "name", "tool", "ms", "s", "whole_s", "cs", "rpm", "percent", "m", "max", "css"}
TOKEN = re.compile(r"\{(\w+)(?::(\d{1,2}))?\}")


def _texts_of(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for v in value.values():
            yield from _texts_of(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _texts_of(v)


def read_formats(data: dict, where: str = FILE) -> dict[str, Format]:
    """Every format in ``data`` (id -> entry), checked. Raises ``DataError`` naming the entry that is wrong."""
    if not isinstance(data, dict):
        raise DataError(f"{where}: 'formats' must be an object")
    out = {}
    for key, entry in data.items():
        at = f"{where}: {key}"
        if not re.fullmatch(r"[a-z0-9_]{1,40}", key):
            raise DataError(f"{at}: a format's id is lower-case letters, numbers and _")
        check(at, entry, RULES, required=("label", "header", "footer", "source"))
        if "lathe" in entry:
            check(f"{at}, lathe", entry["lathe"], LATHE_RULES)
            if not entry["lathe"].get("native"):
                for name in ("header", "footer", "css", "rpm", "feed_min", "feed_rev"):
                    if not entry["lathe"].get(name):
                        raise DataError(f"{at}, lathe: '{name}' is missing")
        for text in _texts_of({k: v for k, v in entry.items() if k not in ("label", "source", "note")}):
            for name in re.findall(r"\{([^}]*)\}?", text):
                if not TOKEN.fullmatch("{" + name + "}") or name.partition(":")[0] not in TOKENS:
                    raise DataError(f"{at}: unknown value {{{name}}}")
        footer = {c for line in entry["footer"] for c in codes_of(line)}
        if "M5" not in footer:
            raise DataError(f"{at}: the footer must stop the spindle (M5)")
        if not entry.get("open_end") and not {"M2", "M30"} & footer:
            raise DataError(f"{at}: the footer must end the program (M2 or M30)")
        out[key] = Format(key, **{k: tuple(v) if isinstance(v, list) else v for k, v in entry.items()})
    return out


# ------------------------------------------------------------------ the formats in use
FORMATS: dict[str, Format] = {}
POSTS: dict[str, dict] = {}  # format -> {"dialect", "header", "footer"}: what a machine starts with
DIALECTS: dict[str, str] = {}  # format -> its name


def set_formats(formats: dict[str, Format]) -> None:
    """Replace the formats in use; the dicts themselves stay, so every module sees the change."""
    for shared, values in ((FORMATS, formats), (DIALECTS, {k: f.label for k, f in formats.items()}),
                           (POSTS, {k: {"dialect": k, "header": list(f.header), "footer": list(f.footer)} for k, f in formats.items()})):
        shared.clear()
        shared.update(values)


def post_for(key: str, lathe: bool = False) -> dict:
    """The header and footer a machine of this format starts with."""
    turning = (FORMATS[key].lathe or {}) if lathe else {}
    entry = turning if turning.get("header") else POSTS[key]
    return {"dialect": key, "header": list(entry["header"]), "footer": list(entry["footer"])}


def format_of(post: dict | None) -> Format:
    key = str((post or {}).get("dialect") or "grbl")
    if key not in FORMATS:
        raise FormatError(f"This machine uses the G-code format “{key}”, which is not installed. Add its machine library, "
                          "or choose another format in the machine's settings.")
    return FORMATS[key]


# ------------------------------------------------------------------ words
WORD = re.compile(r"([A-Za-z])\s*([-+]?(?:\d+\.?\d*|\.\d+))")
PLAIN = {"G0", "G1", "G17", "G18", "G19", "G20", "G21", "G40", "G49", "G53", "G61", "G64", "G80", "G90", "G94", "G98", "M3", "M4", "M5", "M7", "M8", "M9",
         "M2", "M30", *OFFSETS}


def code(letter: str, number: str) -> str:
    """``g``, ``01.`` -> ``G1``"""
    whole, _dot, rest = number.lstrip("+").partition(".")
    rest = rest.rstrip("0")
    return letter.upper() + (whole.lstrip("0") or "0") + (f".{rest}" if rest else "")


def split_line(line: str) -> tuple[str, str]:
    """(code, comment): comments after ``;`` and in ``( )``."""
    body, _mark, tail = line.partition(";")
    if "(" not in body:
        return body.strip(), tail.strip()
    found = []
    body = re.sub(r"\(([^)]*)\)?", lambda m: found.append(m.group(1)) or " ", line)
    body, _mark, tail = body.partition(";")
    return body.strip(), " ".join(t.strip() for t in (*found, tail) if t.strip())


def words_of(body: str) -> list[tuple[str, str]] | None:
    """[(letter, number), ...]; None when something in it is not a word."""
    return None if WORD.sub("", body).strip() else [(a.upper(), n) for a, n in WORD.findall(body)]


def codes_of(line: str) -> list[str]:
    """The G and M codes of a line, written short (G1, M5)."""
    return [code(a, n) for a, n in WORD.findall(TOKEN.sub(" ", split_line(line)[0])) if a.upper() in "GM"]


def scale_words(line: str, scale: float, digits: int) -> str:
    """X/Y/Z/F written in millimeters (header and footer) in the program's units; zero stays as written."""
    def change(m):
        value = float(m.group(2))
        return f"{m.group(1)}{value * scale:.{digits}f}" if value else m.group(0)

    return re.sub(r"([XYZF])([-+]?(?:\d+\.?\d*|\.\d+))", change, line)


def fill(text: str, **values) -> str:
    """``{tool}``, ``{number:4}`` (filled with zeros) and ``{name:8}`` (cut to the length)."""
    def put(m):
        value, width = values.get(m.group(1), ""), int(m.group(2) or 0)
        return value[:width or None] if isinstance(value, str) else str(value).zfill(width)

    return re.sub(r" {2,}", " ", TOKEN.sub(put, text)).strip()


# ------------------------------------------------------------------ BasiCAM's own program
def _is_plain(line: str) -> bool:
    words = words_of(split_line(TOKEN.sub("", line))[0])
    if words is None or any(a not in "GMXYZFS" for a, _n in words):
        return False
    codes = {code(a, n) for a, n in words if a in "GM"}
    return codes <= PLAIN and not ("G53" in codes and not any(a in "XYZ" for a, _n in words))


def program_lines(post: dict | None, offset: str = "G54", units: str = "G21") -> tuple[list[str], list[str]]:
    """(header, footer) for the program BasiCAM shows, checks and streams: the machine's own when every line is plain
    G-code the checks understand, neutral ones otherwise (the machine's come in when the file is exported)."""
    post = {**POSTS["grbl"], **(post or {})}
    if not all(_is_plain(line) for line in (*post["header"], *post["footer"])):
        return list(NEUTRAL_HEADER), list(NEUTRAL_FOOTER)
    header, footer = ([t for t in (fill(line, offset=offset, units=units) for line in post[part]) if t] for part in ("header", "footer"))
    return header, footer


def lathe_lines(post: dict | None) -> tuple[list[str], list[str]]:
    """(header, footer) for BasiCAM's own lathe program: without the mill's plane, the codes it always starts with, and
    moves in part coordinates at the end (Z is the part's axis there). A control with its own lathe words gets its header
    and footer when the file is exported."""
    style = FORMATS.get(str((post or {}).get("dialect") or "grbl"))
    if style is not None and not style.as_is and not (style.lathe or {}).get("native"):
        return [], ["M5", "M30"]
    header, footer = program_lines(post)

    def without(lines: list[str], *codes: str) -> list[str]:
        kept = (" ".join(a + n for a, n in words_of(split_line(line)[0]) or [] if code(a, n) not in codes) for line in lines)
        return [line for line in kept if line]

    def moves(line: str) -> bool:
        return any(a in "XYZ" for a, _n in words_of(split_line(line)[0]) or []) and "G53" not in codes_of(line)

    return without(header, "G17", "G18", "G20", "G21", "G90"), without([line for line in footer if not moves(line)], "G17")


set_formats(read_formats(load(FILE)["formats"]))  # the program's own; machine_library adds the user's

__all__ = ["DIALECTS", "FORMATS", "Format", "FormatError", "OFFSETS", "POSTS", "codes_of", "fill", "format_of", "lathe_lines", "post_for",
           "program_lines", "read_formats", "scale_words", "set_formats", "split_line", "words_of"]
