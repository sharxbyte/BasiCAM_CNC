# The Rust expansion (`basicam_rs`)

Optional. Without it the program runs its Python code; results are the same.

| Part | What it does in Rust | Python stand-in |
|---|---|---|
| Serial | Own thread for streaming: character counting, status polling, line numbers, real-time bytes ahead of everything else, feed hold on an `error:` or a load spike | `program_pump.py` |
| Fonts | Reads the system's fonts and their scripts, turns text into outlines | Qt, with a cache on disk |
| Motion guard | Screens programs against limits and keep-outs; only suspicious moves go to the Python check, which decides | `motion_guard.py` |
| Nesting | Finds the position of each part | shapely |
| Mesh | Loads STL, joins vertices, groups flat faces | `importers.py` |

Pocket rings and other polygon offsets stay in shapely (GEOS) in both editions. Serial ports are listed by pySerial.

Letter outlines differ by up to 0.003 of the letter height for a few decorative fonts, because Qt applies the font's own hinting and
Rust does not. Ordinary fonts are identical.

## Building

Needs a Rust toolchain from <https://rustup.rs> and, on Windows, the Visual C++ build tools.

```powershell
.\scripts\build_rust.ps1           # build and install into .venv
.\scripts\build_rust.ps1 -Wheel    # only dist\wheels\basicam_rs-<version>-*.whl
```

```bash
./scripts/build_rust.sh            # Linux; --wheel for the wheel only
```

## Turning it off

Set `BASICAM_DISABLE_RUST=1`. **Help > About** then shows `Engine: Standard Python`. A module that is damaged or made for another
version is not used; the reason is in the log.
