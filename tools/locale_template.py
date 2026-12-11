"""Write a language pack template with the program's user-facing texts (not bundled).

    python tools/locale_template.py de-DE [output.json]

Texts are collected from the arguments of the calls that show text (labels, buttons, menus, tool tips, messages).
An f-string becomes one entry with {0}, {1}... for its changing parts. See docs/localization.md.
"""
from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CALLS = re.compile(r"^(Q(Label|PushButton|CheckBox|RadioButton|GroupBox|Action|ToolButton)|set(Text|Title|ToolTip|WindowTitle|PlaceholderText|"
                   r"InformativeText|LabelText|SpecialValueText|PlainText|HorizontalHeaderLabels)|add(Row|Tab|Menu|Action|Item|Items|Button)|"
                   r"showMessage|information|question|warning|critical|get(Text|Double|Int|Item|OpenFileName|SaveFileName|ExistingDirectory)|"
                   r"_add_command|_section_label|_refuse)$")
TABLES = re.compile(r"(LABELS|TIPS|KINDS|TITLES|NAMES)$")


def texts(node) -> list[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, ast.JoinedStr):
        parts, count = [], 0
        for value in node.values:
            if isinstance(value, ast.Constant):
                parts.append(str(value.value))
            else:
                parts.append(f"{{{count}}}")
                count += 1
        return ["".join(parts)]
    if isinstance(node, (ast.List, ast.Tuple)):
        return [t for item in node.elts for t in texts(item)]
    if isinstance(node, ast.Dict):
        return [t for item in node.values for t in texts(item)]
    if isinstance(node, ast.IfExp):
        return texts(node.body) + texts(node.orelse)
    return []


def collect() -> list[str]:
    found: set[str] = set()
    for path in sorted((ROOT / "basicam").glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                if CALLS.match(name):
                    for argument in node.args:
                        found.update(texts(argument))
            elif isinstance(node, ast.Assign) and any(TABLES.search(getattr(t, "id", "")) for t in node.targets):
                found.update(texts(node.value))
    return sorted(t for t in found if re.search(r"[A-Za-z]{2}", re.sub(r"\{\d+\}", "", t)) and not re.fullmatch(r"[a-z0-9_./]+", t))


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    code = sys.argv[1]
    target = Path(sys.argv[2] if len(sys.argv) > 2 else f"{code}.json")
    if target.exists():
        print(f"{target} exists; nothing written.")
        return 1
    strings = {text: "" for text in collect()}
    target.write_text(json.dumps({"locale": code, "name": code, "rtl": False, "strings": strings, "words": {}}, ensure_ascii=False, indent=1),
                      encoding="utf-8", newline="\n")
    print(f"{len(strings)} texts written to {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
