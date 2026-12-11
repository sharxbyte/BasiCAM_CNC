"""Write the shipped language packs from tools/locale_table.tsv (not bundled).

    python tools/build_locales.py

One row per text: en-US, de-DE, es-ES, fr-FR, it-IT, pt-BR, ja-JP, separated by "|". Safety warnings are left out on
purpose: they stay in English until a native speaker has checked them.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKS = (("de-DE", "Deutsch"), ("es-ES", "Español"), ("fr-FR", "Français"), ("it-IT", "Italiano"),
         ("pt-BR", "Português (Brasil)"), ("ja-JP", "日本語"))


def rows() -> list[list[str]]:
    out, seen = [], set()
    for number, line in enumerate((ROOT / "tools" / "locale_table.tsv").read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        cells = line.split("|")
        if len(cells) != 1 + len(PACKS) or not all(c.strip() for c in cells) or cells[0] in seen:
            raise SystemExit(f"locale_table.tsv line {number}: {line}")
        seen.add(cells[0])
        out.append(cells)
    return out


def main() -> int:
    table = rows()
    for column, (code, name) in enumerate(PACKS, 1):
        strings = {row[0]: row[column] for row in sorted(table)}
        shown: dict[str, str] = {}
        for source, text in strings.items():
            # the shown text leads back to its source (localization.source_text), so two sources may not share one
            if shown.setdefault(text, source) != source:
                print(f"{code}: {source!r} and {shown[text]!r} are both {text!r}")
        pack = {"locale": code, "name": name, "rtl": False, "strings": strings, "words": {}}
        (ROOT / "locales" / f"{code}.json").write_text(json.dumps(pack, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(table)} texts in {len(PACKS)} packs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
