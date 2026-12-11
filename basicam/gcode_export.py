"""Writing BasiCAM's own program as a file for the machine's control (v13 Block 2). No Qt here.

``export_program`` is the only way a program leaves as a file. A code the control does not have, or a file that fails
its check, stops the export with the reason.
"""
from __future__ import annotations

import math
import re
from decimal import ROUND_HALF_EVEN, Decimal

from basicam.gcode_check import check_program
from basicam.gcode_formats import (FORMATS, OFFSETS, POSTS, TOKEN, Format, FormatError, code, codes_of, fill, format_of, lathe_lines, program_lines,
                                   scale_words, split_line, words_of)

MOTION = ("G0", "G1", "G2", "G3")
START_WORDS = {"G17", "G18", "G19", "G20", "G21", "G40", "G49", "G61", "G64", "G80", "G90", "G91", "G91.1", "G94", "G95", *OFFSETS}
END_WORDS = {"M5", "M9", "M2", "M30", "G17", "G40", "G49", "G80", "G90", "G94", *OFFSETS}
KEPT_AT_START = ("G18", "G19", "G91", "G91.1", "G95", "G61", "G64")
INCH = 1.0 / 25.4
ASCII = {0xB7: "-", 0xD7: "x", 0xD8: "D", 0xF8: "d", 0x2013: "-", 0x2014: "-", 0xB0: " deg"}


def export_program(program: str, machine=None, file_name: str = "") -> str:
    """``program`` (BasiCAM's own) as a file for ``machine``. Raises ``FormatError`` when its control cannot run it.
    ``file_name`` (without folder and ending) gives the program number or name where the control wants one."""
    post = {**POSTS["grbl"], **(getattr(machine, "post", None) or {})}
    style = format_of(post)
    text = program if style.as_is else _Writer(style, post, machine, file_name).write(program)
    faults = check_program(text, style, post)
    if faults:
        raise FormatError(f"The program is not valid for {style.label} and is not exported:\n" + "\n".join(str(f) for f in faults[:10]))
    return text


def gcode_filter(machine=None) -> str:
    """The file types for a save dialog, the one of the machine's format first."""
    own = FORMATS.get(str((getattr(machine, "post", None) or {}).get("dialect") or "grbl"))
    first = "" if own is None or own.extension in ("nc", "gcode", "tap") and own.as_is else f"{own.label} (*.{own.extension});;"
    return first + "G-code (*.nc *.gcode *.tap);;All files (*.*)"


def _number(text: str, places: int) -> str:
    value = Decimal(text).quantize(Decimal(1).scaleb(-places), ROUND_HALF_EVEN)
    return f"{value if value else abs(value):.{places}f}"


def _seconds(value: float) -> str:
    text = f"{value:.3f}".rstrip("0")
    return text + "0" if text.endswith(".") else text


class _Writer:
    def __init__(self, style: Format, post: dict, machine, file_name: str) -> None:
        self.style, self.post, self.machine, self.file_name = style, post, machine, file_name
        self.out: list[str] = []
        self.units, self.offset = "G21", "G54"
        self.length_tool: int | None = None  # its length offset still has to be written
        self.offset_due = ""  # the offset word for the next move
        self.changed = False  # no XYZ move since the tool change
        self.held: dict[str, str] = {}
        self.at: dict[str, str] = {}  # X and Y since the last tool change
        self.motion = ""
        self.tool = 0
        self.coolant = self.lathe = False

    # ---------------------------------------------------------------- small parts
    def fill(self, line: str, **values) -> str:
        offset = self._offset(self.offset) if "{offset}" in line and not self.style.offset_on_move else ""
        return fill(line, units=self._units() if "{units}" in line else "", offset=offset, **values)

    def _units(self) -> str:
        if self.units not in self.style.units:
            raise FormatError(f"{self.style.label} works in {'inches' if 'G20' in self.style.units else 'millimeters'} only. Change the program's units.")
        return self.style.units[self.units]

    def _offset(self, name: str) -> str:
        if name not in self.style.work_offsets:
            raise FormatError(f"{self.style.label} has no work offset {name}. Use G54 in the setup.")
        return self.style.work_offsets[name]

    def _clean(self, text: str) -> str:
        if self.style.ascii:
            text = text.translate(ASCII).encode("ascii", "replace").decode("ascii")
        return (text.upper() if self.style.upper else text).strip()

    def put(self, line: str, comment: str = "") -> None:
        """One block, with its comment in the control's own form."""
        style, comment, line = self.style, self._clean(comment), line.strip()
        if not style.spaces:
            line = line.replace(" ", "")
        if comment and style.comments == "text_event":
            self.out.append("(T)" + re.sub(r"[()$]", "", comment) + "$")
        note = {"parentheses": "(" + comment.replace("(", "[").replace(")", "]") + ")", "semicolon": "; " + comment}.get(style.comments, "")
        text = f"{line} {note if comment else ''}".strip()
        if text:
            self.out.append(text)

    def _file_lines(self, lines) -> list[str]:
        """The start or end of the file, with the program number or name taken from the file's name."""
        found = re.fullmatch(r"[Oo]?(\d{1,8})", self.file_name.strip())
        number = max(1, int(found.group(1))) if found else 1
        name = re.sub(r"[^A-Za-z0-9]", "", self._clean(self.file_name)) or "BASICAM"
        out = []
        for line in lines:
            width = max((int(w) for token, w in TOKEN.findall(line) if token == "number" and w), default=8)
            out.append(self.fill(line, number=number if len(str(number)) <= width else 1, name=name))
        return out

    # ---------------------------------------------------------------- start and end of BasiCAM's own program
    def _own(self) -> tuple[list[str], list[str]]:
        return lathe_lines(self.post) if self.lathe else program_lines(self.post, self.offset, self.units)

    def _take_start(self, lines: list[str]) -> tuple[list[str], list[str], list[str]]:
        """(comments, codes the header has to keep, the rest)"""
        comments, codes, i = [], [], 0
        while i < len(lines):
            body, comment = split_line(lines[i])
            words = words_of(body)
            if words is None or not all(code(a, n) in START_WORDS for a, n in words) or (not words and comment.startswith("Operation:")):
                break
            comments += [comment] if comment else []
            codes += [code(a, n) for a, n in words]
            i += 1
        for c in codes:
            self.units = c if c in ("G20", "G21") else self.units
            self.offset = c if c in OFFSETS else self.offset
        rest, own = lines[i:], self._own()[0]
        while rest and rest[0] in own:  # the machine's header can hold more, such as a retract
            rest = rest[1:]
        return comments, [c for c in dict.fromkeys(codes) if c in KEPT_AT_START], rest

    def _take_end(self, lines: list[str]) -> list[str]:
        """The program without its closing lines; the format's come instead."""
        tail = self._own()[1]
        tail = [scale_words(line, INCH, 5) for line in tail] if self.units == "G20" else tail
        if tail and lines[-len(tail):] == tail:
            return lines[:-len(tail)]
        while lines:
            body, comment = split_line(lines[-1])
            words = words_of(body)
            if comment or words is None or not all(code(a, n) in END_WORDS for a, n in words):
                break
            lines = lines[:-1]
        return lines

    # ---------------------------------------------------------------- the whole file
    def write(self, program: str) -> str:
        style = self.style
        lines = [line for line in (line.strip() for line in program.splitlines()) if line and line != "%"]
        if lines and re.match(r"[Oo:]\s*\d+", lines[0]):  # a file written for such a control before
            lines = lines[1:]
        mode = next((line for line in lines[:12] if line in ("G7", "G8")), "")  # a lathe program measures X in one of these
        if mode and not style.lathe:
            raise FormatError(f"{style.label} has no lathe form in BasiCAM yet. Choose another G-code format for this lathe.")
        self.lathe = bool(mode)
        native = bool(mode) and bool(style.lathe.get("native"))
        if mode == "G8" and not native:
            raise FormatError(f"{style.label} measures X as a diameter. Switch the machine to diameter mode.")
        header, footer = list(self.post["header"]), list(self.post["footer"])
        if mode:
            lines = [line for line in lines if line != mode]
            if native:
                header, footer = lathe_lines(self.post)
                header = ["G18", mode, *header]
            elif {"G17", "G94"} & {c for line in header for c in codes_of(line)}:  # the header is still a mill's
                header, footer = list(style.lathe["header"]), list(style.lathe["footer"])
        comments, extra, body = self._take_start(lines)
        body = self._take_end(body)
        self.out += self._file_lines(style.start)
        for comment in comments:
            self.put("", comment)
        self._header(header, [] if mode else extra, lathe=bool(mode))
        for line in body:
            (self._lathe_line if mode and not native else self._line)(line)
        if self.coolant and "M9" not in style.drop and not any("M9" in codes_of(line) for line in footer):
            self.put("M9")
        for line in footer:
            line = self.fill(line)
            self.put(scale_words(line, INCH, 5) if self.units == "G20" else line)
        self.out += self._file_lines(style.end)
        return "\n".join(self.out) + "\n"

    def _header(self, header: list[str], extra: list[str], lathe: bool) -> None:
        """The machine's header. Units, absolute mode, work offset and plane it does not name come before it."""
        style, text = self.style, " ".join(header)
        have, first = {c for line in header for c in codes_of(line)}, []
        if "{units}" not in text and not {"G20", "G21", *style.units.values()} & have:
            first.append(self._units())
        if "G90" not in have:
            first.append("" if lathe and style.lathe.get("header") else "G90")  # such lathes tell absolute from X and U
        if style.offset_on_move:
            self.offset_due = self._offset(self.offset)
        elif "{offset}" not in text and not {*OFFSETS, *style.work_offsets.values()} & have:
            first.append(self._offset(self.offset))
        if not lathe and not {"G17", "G18", "G19"} & {*have, *extra}:
            first.append("G17")
        for line in first:
            self.put("" if line in style.drop else line)
        for line in header:
            self.put(self.fill(line))
        for line in extra:
            self.put("" if line in have else line)

    # ---------------------------------------------------------------- one block
    def _line(self, line: str) -> None:
        style = self.style
        body, comment = split_line(line)
        words = words_of(body)
        if not words:
            self.put(body, comment)  # a comment, or a line of the owner's own that the check will read
            return
        codes = [code(a, n) for a, n in words if a in "GM"]
        values = {a: n for a, n in words if a not in "GM"}
        self.tool = int(float(values["T"])) if "T" in values else self.tool
        if "G53" in codes and "Z" in values and not float(values["Z"]) and not {"X", "Y"} & set(values):
            for text in style.retract:
                self.put(self.fill(text))
        elif "M6" in codes:
            self._change(comment)
        elif "M0" in codes and not {"X", "Y", "Z"} & set(values):
            self.put(style.pause, comment)
            self.changed, self.at = False, {}
        elif "G4" in codes:
            if "G4" not in style.drop:
                seconds = float(values.get("P", values.get("S", 0.0)))
                self.put(fill(style.dwell, s=_seconds(seconds), whole_s=math.ceil(seconds), ms=max(1, round(seconds * 1000)), cs=max(1, round(seconds * 100))), comment)
        elif {"M3", "M4"} & set(codes) and "S" in values and len(words) == 2:
            self._spindle(codes[0], int(round(float(values["S"]))), comment)
        else:
            self._codes(words, codes, values, comment)

    def _spindle(self, start: str, rpm: int, comment: str) -> None:
        percent = ""
        if "{percent}" in self.style.spindle:
            top = float(getattr(self.machine, "spindle_max_rpm", 0) or 0)
            if top <= 0:
                raise FormatError(f"{self.style.label} takes the spindle speed in percent: enter the machine's highest spindle speed first.")
            percent = f"{min(100.0, rpm * 100.0 / top):.1f}"
        self.put(fill(self.style.spindle, m=start, rpm=rpm, percent=percent), comment)

    def _codes(self, words, codes: list[str], values: dict[str, str], comment: str) -> None:
        """Moves and everything else: units, offsets and the length offset go their own way."""
        style, kept = self.style, []
        if "G43" in codes and style.length_offset == "own_line":
            self.put(fill(style.length_word, tool=int(float(values.get("H", self.tool)))))
        if {"M7", "M8"} & set(codes):
            self.coolant = True
        elif "M9" in codes:
            self.coolant = False
        for a, n in words:
            c = code(a, n) if a in "GM" else ""
            if c in ("G20", "G21"):
                if c != self.units:
                    raise FormatError("The program changes its units halfway. Export it in one unit.")
            elif c in OFFSETS:
                self.offset = c
                if style.offset_on_move:
                    self.offset_due = self._offset(c)
                else:
                    self.put(self._offset(c))
            elif not (c in style.drop or c in ("G43", "G49") or (a == "H" and "G43" in codes)):
                kept.append((a, n))
        if kept:
            self._block(kept, comment)
        else:
            self.put("", comment)

    def _change(self, comment: str) -> None:
        style = self.style
        if style.tool_change is None:
            raise FormatError(f"{style.label} has no automatic tool change. Set the machine's tool change to manual.")
        if self.tool <= 0:
            raise FormatError("A tool change names no tool (T).")
        for text in (*style.before_change, *style.tool_change):
            self.put(self.fill(text, tool=self.tool), comment)
            comment = ""
        if style.length_offset == "next_z" and getattr(getattr(self.machine, "tool_changer", None), "length_offsets", True):
            self.length_tool = self.tool
        if style.offset_on_move:
            self.offset_due = self._offset(self.offset)
        self.changed, self.at, self.held = True, {}, {}

    def _block(self, words, comment: str) -> None:
        """A move or a modal code: decimals, the tool length and the work offset where the control wants them."""
        style = self.style
        places = style.decimals[self.units == "G20"] if style.decimals else 0
        codes = [code(a, n) for a, n in words if a in "GM"]
        values: dict[str, str] = {}
        for a, n in words:
            if a in "XYZABCUVWIJKRQF":
                values[a] = _number(n, places) if places and a != "F" else n if "." in n else n + ".0"
            elif a not in "GM":
                values[a] = n
        self.motion = next((c for c in codes if c in MOTION), self.motion)
        if {"X", "Y", "Z"} & set(values) and not {"G10", "G28", "G30", "G53", "G92"} & set(codes):
            if self.changed and style.first_move_xyz:
                self.held.update(values)
                if "Z" not in values:
                    return  # the control wants all three axes in one block: with the next move
                order = [*(a for a in "XYZ" if a in self.held), *(a for a in self.held if a not in "XYZ")]
                values, self.changed = {a: self.held[a] for a in order}, False
            if self.length_tool is not None and "Z" in values:
                codes = codes or [self.motion]
                if self.motion not in ("G0", "G1"):
                    raise FormatError("The first Z move after a tool change must be a straight one: the tool length is set with it.")
                if all(values.get(a, self.at.get(a)) == self.at.get(a) for a in "XY"):
                    values = {a: n for a, n in values.items() if a not in "XY"}
                for word in fill(style.length_word, tool=self.length_tool).split():
                    if word[0] in "GM":
                        codes.append(word)
                    else:
                        values[word[0]] = word[1:]
                self.length_tool = None
            if self.offset_due:
                values[self.offset_due[0]] = self.offset_due[1:]
                self.offset_due = ""
            self.at.update({a: n for a, n in values.items() if a in "XY"})
        if style.one_code_per_block and len(codes) > 1:
            for c in codes[:-1]:
                self.put(c)
            codes = codes[-1:]
        self.put(" ".join([*codes, *(a + n for a, n in values.items())]), comment)

    # ---------------------------------------------------------------- lathes that do not read BasiCAM's own words
    def _lathe_line(self, line: str) -> None:
        lathe = self.style.lathe
        body, comment = split_line(line)
        words = words_of(body) or []
        codes, values = [code(a, n) for a, n in words if a in "GM"], {a: n for a, n in words if a not in "GM"}
        if "G96" in codes or "G97" in codes:
            speed = int(round(float(values.get("S", 0))))
            for text in lathe["css" if "G96" in codes else "rpm"]:
                self.put(fill(text, max=int(round(float(values.get("D", 0)))), css=speed, rpm=speed))
        elif "G76" in codes:
            raise FormatError(f"Threads are written for grblHAL and LinuxCNC only; {self.style.label} has a cycle of its own.")
        elif "G53" in codes:
            for text in lathe.get("retract", ()) if "X" in values else ():  # X first; its Z comes with it
                self.put(text)
        elif "M6" in codes and lathe.get("tool"):
            for text in lathe["tool"]:
                self.put(fill(text, tool=int(float(values["T"]))), comment)
        elif words:
            swap = {"G94": lathe["feed_min"], "G95": lathe["feed_rev"]}
            self._line(" ".join(swap.get(code(a, n), a + n) for a, n in words) + (f" ;{comment}" if comment else ""))
        else:
            self._line(line)


__all__ = ["export_program", "gcode_filter"]
