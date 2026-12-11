"""The check of a finished G-code file before it is saved (v13 Block 4). No Qt here.

Two parts. ``syntax_faults`` finds blocks that are not made of words (a letter and a number); the Rust edition answers the
same with the ``gcode`` crate. ``check_program`` adds what the format's data says about the control: its comments, the codes
it has, one motion code in a block, and the start and end of the file. Neither knows whether a particular machine has an
option fitted.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from basicam import accel
from basicam.gcode_formats import TOKEN, Format, codes_of

MOTION = {"G0", "G1", "G2", "G3", "G73", "G76", "G81", "G82", "G83", "G84", "G85", "G89"}


@dataclass(frozen=True)
class Fault:
    line: int  # 0: the file as a whole
    text: str

    def __str__(self) -> str:
        return f"Line {self.line}: {self.text}" if self.line else self.text


GAP = r"[ \t\r]*"
SYNTAX_WORD = re.compile(rf"([A-Za-z]){GAP}([-+]?){GAP}([0-9]+(?:\.[0-9]*)?|\.[0-9]+){GAP}")


def _is_block(line: str) -> bool:
    """Words only: G, M and T with a plain number and at most one decimal (G54.1), N and O in front of them."""
    at, command = len(line) - len(line.lstrip(" \t\r")), False
    while at < len(line):
        m = SYNTAX_WORD.match(line, at)
        if m is None:
            return False
        at, letter = m.end(), m.group(1).upper()
        if letter not in "GMTNO":
            continue
        whole, dot, rest = m.group(3).partition(".")
        if m.group(2) or not whole or int(whole) >= 2 ** 32:
            return False
        if letter in "NO":
            if command:
                return False
        elif dot and (not rest or int(rest) > 9):
            return False
        command = command or letter in "GMT"
    return True


def syntax_faults_python(text: str) -> list[int]:
    """Line numbers (from 1) of the lines that are not blocks."""
    return [i for i, line in enumerate(text.split("\n"), 1) if not _is_block(line)]


def syntax_faults(text: str) -> list[int]:
    """As ``syntax_faults_python``, with the Rust module when it is there. ``text`` is free of comments."""
    if accel.HAS_RUST_GCODE:
        return list(accel.rs.gcode_syntax_faults(text))
    return syntax_faults_python(text)


def _comment_free(line: str, style: Format) -> tuple[str, str]:
    """(block, what is wrong with its comment)"""
    if style.comments == "text_event":
        line = re.sub(r"\(T\)[^$]*\$", "", line)
    elif style.comments == "parentheses":
        line = re.sub(r"\([^()]*\)", " ", line)
    elif style.comments == "semicolon":
        line = line.partition(";")[0]
        if style.as_is or style.lathe:  # GRBL and LinuxCNC read both
            line = re.sub(r"\([^()]*\)", " ", line)
    if re.search(r"[();$]", line):
        return re.sub(r"\([^)]*\)?|;.*|\$", " ", line), "this control does not take a comment written like that"
    return line, ""


def _pattern(line: str) -> re.Pattern:
    """A line of the format's data as it looks in the file, with any value for ``{...}``."""
    parts, at = [], 0
    for m in TOKEN.finditer(line):
        parts += [re.escape(line[at:m.start()]), r"[A-Za-z0-9.]*"]
        at = m.end()
    joined = "".join([*parts, re.escape(line[at:])])
    return re.compile(re.sub(r"(?:\\ )+", r"\\s*", joined) + r"\s*")


def _matches(expected, line: str) -> bool:
    return bool(_pattern(expected).fullmatch(line))


def check_program(text: str, style: Format, post: dict | None = None) -> list[Fault]:
    """Everything that is wrong with a finished file for this format; empty when it may be saved."""
    lines = text.splitlines()
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        return [Fault(0, "The program is empty.")]
    faults: list[Fault] = []
    first, last = len(style.start), len(lines) - len(style.end)
    if not (first <= last and all(_matches(e, g) for e, g in zip(style.start, lines))):
        faults.append(Fault(1, f"the file must start with {' / '.join(TOKEN.sub('...', s) for s in style.start)}"))
        first = 0
    if style.end and not all(_matches(e, g) for e, g in zip(style.end, lines[last:])):
        faults.append(Fault(len(lines), f"the file must end with {' / '.join(style.end)}"))
        last = len(lines)
    known = [_pattern(line) for part in (style.retract, style.tool_change or (), style.before_change, (style.lathe or {}).get("retract", ()),
                                         (post or {}).get("header", style.header), (post or {}).get("footer", style.footer),
                                         (style.lathe or {}).get("header", ()), (style.lathe or {}).get("footer", ())) for line in part]
    blocks, codes_seen = [], set()
    for number, line in enumerate(lines[first:last], first + 1):
        if style.ascii and not line.isascii():
            faults.append(Fault(number, "this control reads plain letters only (ASCII)"))
        block, wrong = _comment_free(line, style)
        if wrong:
            faults.append(Fault(number, wrong))
        for word in style.keywords:
            block = re.sub(rf"\b{re.escape(word)}\b", " ", block)
        block = block.strip()
        codes = codes_of(block)
        codes_seen.update(codes)
        blocks.append("" if any(p.fullmatch(line.strip()) for p in known) else block)
        if blocks[-1]:
            if len(MOTION & set(codes)) > 1 or sum(c in MOTION for c in codes) > 1:
                faults.append(Fault(number, f"two motion codes in one block: {line.strip()}"))
            if style.one_code_per_block and sum(c[0] == "G" for c in codes) > 1:
                faults.append(Fault(number, f"this control takes one G code in a block: {line.strip()}"))
            for c in codes:
                if c in style.unknown or (style.codes and c not in style.codes):
                    faults.append(Fault(number, f"this control does not have {c}"))
    for at in syntax_faults("\n".join(blocks)):
        faults.append(Fault(first + at, f"not a G-code block: {lines[first + at - 1].strip()}"))
    if style.as_is:  # sections and programs of the owner's own are saved as they are
        return faults
    turning = [line for part in ("header", "footer") for line in (style.lathe or {}).get(part, ())]
    for part in ("header", "footer"):
        wanted = [c for line in (post or {}).get(part, getattr(style, part)) for c in codes_of(line)]
        missing = [c for c in dict.fromkeys(wanted) if c not in codes_seen and c not in style.units
                   and not (c == "G17" and "G18" in codes_seen)]  # a lathe's plane
        if missing and not (turning and "G18" in codes_seen):
            faults.append(Fault(0, f"The {part} is not complete: {' '.join(missing)} is missing."))
    if "M5" not in codes_seen:
        faults.append(Fault(0, "The program does not stop the spindle (M5)."))
    if not style.open_end and not {"M2", "M30"} & codes_seen:
        faults.append(Fault(0, "The program has no end (M2 or M30)."))
    return sorted(faults, key=lambda f: f.line or len(lines) + 1)


__all__ = ["Fault", "check_program", "syntax_faults", "syntax_faults_python"]
