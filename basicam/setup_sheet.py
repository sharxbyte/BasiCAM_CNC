"""v10 Block 6: the run sequence and a printable setup sheet.

``run_sequence`` turns the operation stack into the steps an operator follows: set-ups (reposition,
flip, re-clamp), part re-zero, tool changes with the tool to insert, Z touch-off reminders and each
operation with its speeds, feeds and estimated time. ``minimise_tool_changes`` reorders operations to
group tools without changing the order of the operations on any one target (drill before tap, rough
before finish). ``render_html`` / ``export_pdf`` make the sheet (PDF through Qt's printer).
"""

from __future__ import annotations

import base64
import html
from dataclasses import dataclass, field
from pathlib import Path

from basicam.tooling import length_offset_for_change


@dataclass
class RunStep:
    kind: str  # "setup", "re-zero", "tool change", "touch-off", "operation"
    text: str
    details: dict = field(default_factory=dict)
    est_s: float = 0.0


def minimise_tool_changes(operations: list) -> list:
    """Group operations by tool. An operation never moves ahead of an earlier one on the same target,
    so drill -> tap and rough -> finish stay in order. Returns a new list."""
    remaining = list(operations)
    ordered: list = []
    current = None
    while remaining:
        def ready(op) -> bool:
            target = getattr(op, "target", "")
            before = remaining[: remaining.index(op)]
            return not any(getattr(o, "target", "") == target for o in before)

        candidates = [op for op in remaining if ready(op)]
        pick = next((op for op in candidates if getattr(op, "tool", None) == current), candidates[0])
        remaining.remove(pick)
        ordered.append(pick)
        current = getattr(pick, "tool", None)
    return ordered


def tool_switches(operations: list, start_tool: str | None = None) -> int:
    """How many tool changes running ``operations`` in order needs."""
    count, current = 0, start_tool
    for op in operations:
        tool = getattr(op, "tool", None)
        if current is not None and tool != current:
            count += 1
        current = tool
    return count


def _fmt_time(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    minutes, sec = divmod(int(round(seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{sec:02d}" if hours else f"{minutes}:{sec:02d}"


def run_sequence(setups: list, tools_by_name: dict | None = None, est_by_op: dict | None = None,
                 indexed_holders: bool = False) -> list[RunStep]:
    """The operator's steps, in program order."""
    tools_by_name = tools_by_name or {}
    est_by_op = est_by_op or {}
    steps: list[RunStep] = []
    current_tool = None
    for s_index, setup in enumerate(setups):
        ops = list(getattr(setup, "operations", []) or [])
        if not ops:
            continue
        wcs = str(getattr(setup, "work_offset", "G54") or "G54")
        orientation = str(getattr(setup, "orientation", "Top (+Z)"))
        if s_index == 0 or len(steps) == 0:
            text = f"{setup.name}: clamp the stock, {orientation} facing the spindle."
        else:
            text = f"{setup.name}: reposition / flip / re-clamp the part, {orientation} facing the spindle."
        steps.append(RunStep("setup", text, {"setup": setup.name, "orientation": orientation}))
        how = str(getattr(setup, "part_zero_note", "") or "")
        # a zero only planned at import has no measured machine position to print
        zero = None if getattr(setup, "part_zero_planned", False) else getattr(setup, "part_zero_mpos", None)
        where = f" (last set at machine X{zero[0]:.3f} Y{zero[1]:.3f} Z{zero[2]:.3f})" if zero else ""
        steps.append(RunStep(
            "re-zero",
            f"Set the part zero X, Y and Z in {wcs}" + (f": {how}" if how else ": Jog tab > Part zero or Edge finder")
            + where + ".",
            {"axes": "XYZ", "work_offset": wcs},
        ))
        for op in ops:
            tool_name = getattr(op, "tool", "")
            tool = tools_by_name.get(tool_name)
            if tool_name != current_tool:
                number = int(getattr(tool, "tool_number", 0) or 0) if tool is not None else 0
                tool_type = getattr(tool, "tool_type", "") if tool is not None else ""
                diameter = float(getattr(tool, "diameter_mm", getattr(op, "tool_diameter_mm", 0.0)) or 0.0)
                stick = float(getattr(tool, "stick_out_mm", 0.0) or 0.0) if tool is not None else 0.0
                label = (f"T{number} " if number else "") + tool_name
                parts = [p for p in (tool_type, f"Ø{diameter:g} mm", f"stick-out {stick:.1f} mm" if stick else "") if p]
                steps.append(RunStep("tool change", f"Insert {label} ({', '.join(parts)}).",
                                     {"tool": tool_name, "number": number, "type": tool_type, "diameter_mm": diameter,
                                      "stick_out_mm": stick}))
                if length_offset_for_change(tool, indexed_holders) is None:
                    steps.append(RunStep("touch-off", f"Touch off Z for {tool_name} (paper slip / shim or probe).",
                                         {"tool": tool_name}))
                current_tool = tool_name
            est = float(est_by_op.get(getattr(op, "name", ""), 0.0) or 0.0)
            plunge = getattr(op, "plunge_mm_min", None)
            feeds = f"F{float(op.feed_mm_min):g}" + (f", plunge F{float(plunge):g}" if plunge else "")
            steps.append(RunStep(
                "operation",
                f"{op.name} ({op.kind}) on {getattr(op, 'target', '') or 'the part'}: S{int(op.rpm)}, {feeds} mm/min, "
                f"depth {float(op.depth_mm):g} mm" + (f", about {_fmt_time(est)}" if est else "") + ".",
                {"operation": op.name, "kind": op.kind, "rpm": int(op.rpm), "feed_mm_min": float(op.feed_mm_min)},
                est,
            ))
    return steps


def render_html(header: dict, steps: list[RunStep], image_png: bytes | None = None) -> str:
    """The printable sheet: header, numbered steps with check boxes, a picture with the zero marked."""
    esc = html.escape
    rows = "".join(
        f"<tr><td class='n'>{i}</td><td class='box'>&#9744;</td><td class='k'>{esc(step.kind)}</td>"
        f"<td>{esc(step.text)}</td><td class='t'>{esc(_fmt_time(step.est_s)) if step.est_s else ''}</td></tr>"
        for i, step in enumerate(steps, start=1)
    )
    head = "".join(f"<tr><th>{esc(str(k))}</th><td>{esc(str(v))}</td></tr>" for k, v in header.items())
    total = sum(s.est_s for s in steps)
    picture = ""
    if image_png:
        data = base64.b64encode(image_png).decode("ascii")
        picture = f"<p><img src='data:image/png;base64,{data}' width='480' alt='Part with the zero marked'/></p>"
    return (
        "<!DOCTYPE html><html><head><meta charset='utf-8'><title>Setup sheet</title><style>"
        "body{font-family:sans-serif;font-size:10pt} table{border-collapse:collapse;width:100%}"
        "td,th{border:1px solid #888;padding:3px;vertical-align:top;text-align:left}"
        "td.n,td.box{width:2em;text-align:center} td.k{width:7em} td.t{width:5em}"
        "</style></head><body><h1>Setup sheet</h1>"
        f"<table class='header'>{head}<tr><th>Estimated time</th><td>{esc(_fmt_time(total))}</td></tr></table>"
        f"{picture}<h2>Steps</h2><table class='steps'><tr><th>#</th><th>Done</th><th>Step</th><th>What to do</th>"
        f"<th>Time</th></tr>{rows}</table></body></html>"
    )


def export_html(path: str | Path, text: str) -> Path:
    target = Path(path)
    target.write_text(text, encoding="utf-8")
    return target


def export_pdf(path: str | Path, text: str) -> Path:
    """Render the HTML to PDF with Qt's printer (works offscreen)."""
    from PySide6.QtGui import QPageSize, QTextDocument
    from PySide6.QtPrintSupport import QPrinter

    target = Path(path)
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    printer.setOutputFileName(str(target))
    document = QTextDocument()
    document.setHtml(text)
    document.print_(printer)
    return target
