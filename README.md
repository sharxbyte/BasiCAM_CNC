# BasiCAM CNC

Desktop CAD/CAM with GRBL, grblHAL, and FluidNC machine control for Windows and Linux.

* **Repository:** <https://github.com/sharxbyte/BasiCAM_CNC>
* **License:** GNU General Public License v3.0 or later (free for hobby and commercial use, at your own risk). See [Terms of Use](TERMS_OF_USE.md) and [License](LICENSE).

---

## Development & Hardware Verification Status

* **Current Version:** 1.8.1 (Roadmaps v1–v13 complete)
* **Hardware Status:** **Actively testing on a Genmitsu PROVER 3018 v1.2 (3-axis GRBL 1.1).** Core 2.5-axis routing/milling and serial control workflows are under active physical verification, while multi-axis, lathe, laser/EDM, and non-GRBL features remain unverified on hardware. Follow `docs/hardware_test.md` for your first live session and verify all generated G-code independently before cutting.

### Feature Maturity Matrix

To keep expectations clear, capabilities in BasiCAM CNC fall into three tiers:

1. **Actively Testing on Hardware (Genmitsu PROVER 3018 v1.2 — 3-Axis GRBL 1.1)**
   * USB serial connection, baud auto-detection, persistent COM port reconnect, and Windows USB selective-suspend management.
   * Preflight checklist, limit-switch diagnostics, homing (`$H`), manual position verification, and separate Machine Zero / Part Zero (`G54`–`G59`) tracking.
   * 2.5-axis milling/routing operations (Profile, Pocket, Drill with expanded `G0`/`G1` peck cycles, Engrave, and Text lettering), tool offset/stick-out checks, interactive Z touch-off/probe tool changes, and single-block execution.
   * Beginner, Standard, and Advanced experience modes, Virtual Machine ghost preview, and hard motion-guard safety interlocks.

2. **Implemented in Software — Not Yet Verified on Physical Hardware**
   * *These features exist in the codebase and pass automated unit/UI tests, but have not been run against real machines and may contain bugs or post-processor edge cases:*
   * 4th-axis wrapped/indexed rotary (`G93`) and 3+2 face positioning.
   * Lathe and mill-turn workflows (`G18`, diameter mode, `G96`/`G95`, facing, roughing, nose-radius finishing, grooving, parting, threading, and moving chuck/tailstock keep-outs).
   * Laser, plasma, waterjet, and wire EDM workflows (cut charts, kerf compensation, lead-in/out clearance, pierce-off-contour, laser flash cutting, and gated laser test fire).
   * grblHAL and FluidNC multi-axis streaming, LinuxCNC/industrial offline post-processors, and real-time spindle-load (`Ld:`/`SL:`) or encoder RPM (`FS:`) broken-tool detection.
   * Hierarchical machine presets outside the Genmitsu 3018 series and true-shape multi-material sheet nesting.

3. **Planned / Future Roadmap (Not Yet Implemented)**
   * Automatic 3D B-rep feature recognition (holes, pockets, slots) with reusable machining rule templates.
   * Solid remaining-stock (rest material) and gouge/deviation voxel simulation.
   * Probed surface height-map / auto-leveling (for PCBs and uneven stock).
   * Job material/time cost estimation on setup sheets.

---

## Experience Modes (Beginner, Standard, Advanced)

Select your workflow level in the first-run setup wizard (**Help > Run first-time setup again...**) or under **Options > Preferences**:

* **Beginner Mode (Guided 2.5-Axis Routing):** Simplifies the interface to a guided 4-step workflow (*Import/Sketch/Text → Tool & Depth → Ghost Preview → Connect & Run*), locks operations to simple 2.5-axis routing/milling, automatically populates safe material/tool feeds and stepdowns, and hides complex multi-axis or override controls.
* **Standard Mode (Default):** Unlocks the full CAD/CAM feature set, parametric sketching, tool offset tables, nesting, and machine controls while keeping hazardous overrides locked behind safety gates.
* **Advanced Mode:** Unlocks **Options > Settings > Advanced...** overrides (speed multipliers above `200%`, oversized bounding-box export, safety margins under `5 mm`, and direct **Advanced G-code** editing) after explicit warning acknowledgment. **Hard limits, keep-out zones, undercut Z-lift lockouts, and under-defined sketch blocks can never be disabled.**

---

## Core Features

### CAD, Import & Nesting
* **Supported Formats:** STEP and IGES (exact B-rep), STL (converted to solids when watertight with planar face grouping), DXF and DWG linework, and SLDPRT (Windows with SolidWorks installed). Heavy imports run on background worker threads to keep the UI responsive.
* **Coordinate Placement:** Gridspace `(0,0,0)` always represents Machine Zero (X red left-to-right, Y green back-to-front, Z blue up, with a front-right default isometric camera). Importing a part prompts you to place Part Zero at the bounding-box **center** or any of the **four corners** (or keeps original coordinates via **Keep file coordinates**).
* **Stock & Nesting:** Define block, sheet, plate, bar, or tube stock (**Stock...**) and assign materials from the built-in library (including aluminum, plastics, woods, and factory-annealed tool/high-carbon steels: `1075`, `1084`, `1095`, `W2`, `O1`, `15N20`, `80CrV2`, `5160`, `HSS`). **Tools > Nest parts on the stock...** performs true-shape sheet nesting with part-in-hole placement, `2x` kerf spacing, grain lock, and per-material stock grouping.
* **Export:** Export parts as STL or STEP (**File > Export part...**). Sketch DXF exports place construction lines, guide circles, centerlines, and dimensions strictly on the `CONSTRUCTION` layer.

### Text & Font Tool
* **Optimized for Large Font Libraries:** Uses asynchronous background font indexing and a virtualized font list designed to browse **3,000+ installed system fonts** without UI freezes.
* **Search, Script Filtering & Live Preview:** Filter fonts instantaneously by name or writing script (`Latin`, `Cyrillic`, `Greek`, `Arabic`, `Hebrew`, `CJK`, `Indic`, `Symbols`, `Monospace`, `Serif/Sans`), preview your exact text at a large readable scale below the selector with Bold/Italic/spacing controls, and convert glyphs into clean vector paths with proper island/hole winding for **Engrave**, **Pocket**, or **Profile** toolpaths.

### Parametric Sketching
* SolidWorks-style constraint solver (`docs/sketching.md`) with rubber-band previews, line chaining, typed lengths, inference guides, and vertex/edge/midpoint/center snapping (`Ctrl` disables snapping).
* **Entities & Tools:** Point, line, rectangle, circle, arc, spline, slot (round or square ends, corner radius, or from a selected line), polygon, centerline, Trim, Extend, Offset, Mirror, Fillet, Chamfer, Convert Entities, Move/Copy, and Fully Define.
* **Smart Dimension (`D`):** Dynamically previews horizontal, vertical, or aligned dimensions until clicked, followed by live value editing and grey bracketed driven dimensions.

### CAM Operations & Tooling
* **Milling & Routing:** Pocket (with island avoidance), Profile (inside/outside/on), Trace, Drill (standard `G81` or peck `G83`, expanded to `G0`/`G1` for GRBL), Engrave, Text lettering, and 3-axis surface surfacing (**Assign tool...**). Circle targets automatically select center/pilot drills, matching drill sizes, or helical end-mill interpolation where supported.
* **Cut Strategies & Safety:** Conventional, Climb, and Climb-finish-only passes; dedicated approach feed and clearance height (`1 mm` default); path overtravel; automatic sideways entry/exit and Z-lift lockout for undercut cutters (T-slot, dovetail).
* **Tool Inventory (`Ctrl+T`):** Catalog-accurate tool dimensions paired with holder/collet envelopes (`ER8`–`ER40`, split router collets, drill chucks, custom). Enforces shank compatibility and stick-out reach limits.

### Machine Presets, Simulation & Setup Sheets
* **Machine & Controller Library:** Organized by **Brand → Model → Version → Upgrade Packages** with pre-filled work envelopes, G-code headers, tool holders, and auxiliaries for common production machines, plus generic templates for common DIY controller boards. More machines and G-code formats can be added from a library file (`docs/machine_library.md`).
* **Virtual Machine & Motion Guard:** Preview toolpaths in Ghost Mode with a 3D virtual machine showing the bed, T-slot table, clamps, fixtures, rotary axes, and spindle assembly. Every jog, keyboard move, console line, and G-code block is validated against travel limits, rotary limits, and keep-out zones.
* **Setup Sheets & Projects:** Generate step-by-step run sequences with optional tool-change grouping (**Fewer tool changes**), work offsets, and printable HTML/PDF setup sheets (**CAM dock > Setup Sheet**). Projects save as `.bcam` bundles with undo/redo, autosave, and crash recovery.

### Viewport, Accessibility & Localization
* **Views & Accessibility:** Shaded, Unshaded solid, Transparent shaded, Hidden lines, and Wireframe modes; **Lighting...** controls; Dark/Light theme toggle; color-vision palettes (Normal, Deuteranopia, Protanopia); live brightness/contrast sliders; and Large Text mode.
* **Localization:** Defaults to **English (US)** with built-in **English (UK / International)** partial packs for **Deutsch, Español, Français, Italiano, Português (Brasil), and 日本語**, and support for installable language packs under **Options > Language / Localization**.

---

## Supported Controllers

* **Live USB Serial Streaming:** GRBL 1.1 (3-axis), grblHAL, and FluidNC (up to 6 axes, including grblHAL lathe mode).
* **Offline G-Code Export:** Post-processing for LinuxCNC and industrial mill, router, laser, waterjet, and wire EDM controllers. Each machine uses its own control's format (Haas, Fanuc, Siemens, Mitsubishi, Fadal, Hurco, Centroid, Mach3 and others), and the file is checked against it before it is saved.

---
## Optional Rust Accelerator (`basicam_rs`)

BasiCAM CNC can run its heaviest compute- and latency-sensitive tasks through an optional native Rust extension (`basicam_rs`) while keeping the Qt UI, PyVista/VTK viewport, and high-level workflow in Python.

- **Optional & Non-Breaking:** Standard pure-Python installs and builds work without Rust. When `basicam_rs` is installed, BasiCAM automatically uses it; setting `BASICAM_DISABLE_RUST=1` forces pure-Python fallback for testing or troubleshooting.
- **What Runs in Rust:**
  - Real-time USB serial streaming and protocol handling (character-counting buffer flow, status polling, line tracking, and low-latency `KILL` / feed-hold / spindle-load trips).
  - System font indexing and glyph vectorization for large font libraries (3,000+ fonts) and script filtering.
  - Swept-tool, holder, fixture, and keep-out collision checking.
  - Multi-part sheet nesting (polygon offsetting stays in shapely).
  - Fast STL loading, vertex welding, and planar face grouping.
- **What Stays in Python:** PySide6 interface and dialogs, PyVista/VTK rendering and CAD B-rep/constraint kernels, machine/material libraries, setup sheets, and `.bcam` project files.
---

## Installation & Running from Source

### Installers (Windows & Linux)
Download `BasiCAM-CNC-<version>-windows-x64-setup.exe` or `BasiCAM-CNC-<version>-linux-x64.run` from the [releases page](https://github.com/sharxbyte/BasiCAM_CNC/releases). Pick a language, install folder, edition (**Standard (Python)** or **Rust expansion**), and shortcuts; nothing is installed until you confirm the summary. See `docs/installing.md`. To run uncompiled, unpack `BasiCAM-CNC-<version>-source.zip` and continue below.

### Prerequisites
* **Python 3.11** or newer.
* Dependencies (`requirements.txt`): `PySide6`, `pyvista`, `pyvistaqt`, `vtk`, `numpy`, `trimesh`, `ezdxf`, `cadquery-ocp`, `python-solvespace`, `shapely`, `pyserial`, `pyvista-cad` (plus `pywin32` on Windows; `Nuitka`, `ordered-set`, and `zstandard` for building Windows releases).
* *Optional:* Install the free **ODA File Converter** and set its path in **Options > Preferences > DWG converter** to enable `.dwg` import.

### Windows (PowerShell)
```powershell
git clone https://github.com/sharxbyte/BasiCAM_CNC.git
cd BasiCAM_CNC
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m basicam
```

### Linux
```bash
git clone https://github.com/sharxbyte/BasiCAM_CNC.git
cd BasiCAM_CNC
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m basicam
```

### CLI Flags
* `--fresh-session`: Launches with the default window layout and clears crash-recovery state while preserving saved machines, tools, folders, and preferences.

---

## Building the Windows Executable

Releases are compiled to native C via **Nuitka** using Microsoft Visual C++ (*Desktop development with C++* workload in Visual Studio or Build Tools). The first build compiles dependencies from scratch; subsequent builds reuse Nuitka's cache. GitHub Actions automates this via `.github/workflows/build.yml` and `build_nuitka.py`.

```powershell
.\build_windows.ps1              # Outputs standalone folder: dist\BasiCAM CNC\
.\build_windows.ps1 -Zip         # Also packages dist\BasiCAM-CNC-<version>-windows-x64.zip
.\build_windows.ps1 -Diagnostic  # Builds with a console window for startup diagnostics
.\build_windows.ps1 -Installer   # Also builds the Rust expansion and dist\release\BasiCAM-CNC-<version>-windows-x64-setup.exe
```

> **Note:** Distribute or move the entire `dist\BasiCAM CNC` directory together; `BasiCAM CNC.exe` depends on the bundled libraries alongside it.

---

## Machine Control & Safety Architecture

Slide the top **Setup / Machine** toggle to switch between CAD/CAM editing and live machine control. Setup mode isolates all motion commands to prevent accidental movement while editing. If a job is running when you switch to Setup mode, it can continue in the background with a persistent **KILL** button and status bar, while newly opened parts are isolated from the active job's `KEEP OUT` zone.

### Connection, Preflight & Zeroing
* **Connect & Auto-Reconnect:** Select your machine, serial port (**Ports...** lists USB chip info, VID:PID, and serial numbers), and baud rate (**Auto** scans common rates). On Windows, USB selective suspend is temporarily disabled while connected (**Options > Keep USB port awake**), and dropped ports attempt DTR/RTS-safe reconnection without resetting the board when supported.
* **Preflight & Limit Diagnostics:** Before unlocking **Jog**, **Run**, and **Manual Cut**, complete the Preflight checklist (axis jog directions, workspace bounds, spindle toggle, and Z-probe continuity). The **Limit-switch test** diagnoses inverted or stuck pins (`$5`, `$21`, `$22`), and endstop hits lock motion only toward the triggered switch until **Reset**.
* **Zeroing, Tool Changes & Manual Cut:** Home the machine (`$H`) or verify manual position, set part work zero (`G54`–`G59`) via touch-off or **Edge finder...**, and follow the interactive **Tool change** dialog (with shim offset or `G38.2` tool-setter probing) between operations. **Manual cut** validates single-block `G1` moves in real time against stock depth, fixtures, keep-outs, and axis limits.

### Emergency Stop & Safety Disclaimer
* **Emergency Stop:** `Ctrl+Shift+K` or the red **KILL** button halts streaming immediately. Always keep a physical hardware E-stop within reach—a software soft-reset is not a substitute for an emergency stop.

> **Safety Note:** Generated G-code, previews, simulation, collision checks, and feeds/speeds values are aids, not guarantees. Verify toolpaths, tooling, fixturing, and machine setup independently before running anything on a machine.

---

## Testing & Verification

```bash
# Run the automated test suite (use QT_QPA_PLATFORM=offscreen on headless Linux)
python -m unittest discover tests

# Audit UI signal/slot wiring (development only, not bundled in releases)
python tools/ui_audit.py --fire
```

Use `docs/hardware_test.md` as the manual checklist for hardware validation sessions.

---

## License, Code Signing & Privacy

* **License:** Distributed under **GPL-3.0-or-later** (`python-solvespace` is GPLv3). You may use, modify, and distribute this software for hobby or commercial purposes under the terms of `LICENSE` and `TERMS_OF_USE.md`. Third-party licenses are listed in `THIRD_PARTY_NOTICES.md`.
* **Code Signing:** Windows releases are currently **unsigned**; Windows SmartScreen may warn on first launch (see `ThisIsNotMalware.txt`). Code signing via the SignPath Foundation is configured in `docs/code_signing.md` (only `BasiCAM CNC.exe` built from GitHub Actions in this repository will be signed upon approval).
* **Privacy:** BasiCAM CNC transmits no telemetry or user data over the network. It communicates strictly with the connected serial machine controller, and external links in the **Help** menu (GitHub, Donate) open in your default browser only when clicked.