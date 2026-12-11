"""Write the program's machines and G-code formats as one library file for users of an installed version (v13 Block 3).

    python packaging/make_machine_library.py [YYYY-MM-DD]

Result: dist/release/BasiCAM-CNC-machine-library-<date>.json. Needs BasiCAM CNC 1.8.1 or newer.
"""
from __future__ import annotations

import datetime
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from basicam.machine_library import add_library, build_library  # noqa: E402


def main() -> int:
    date = datetime.date.fromisoformat(sys.argv[1] if len(sys.argv) > 1 else datetime.date.today().isoformat()).isoformat()
    target = ROOT / "dist" / "release" / f"BasiCAM-CNC-machine-library-{date}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(build_library(date), ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    with tempfile.TemporaryDirectory() as folder:
        print(f"{target}: {add_library(target, Path(folder))}")  # as a user's program reads it
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
