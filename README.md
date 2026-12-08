# BasiCAM CNC

Desktop CAD/CAM with GRBL machine control, for Windows and Linux.

Source: <https://github.com/sharxbyte/BasiCAM_CNC>

Free software under the GNU General Public License v3.0 or later: free for hobby and commercial use,
at your own risk. See [Terms of use](TERMS_OF_USE.md) and [License](LICENSE).

## Development status

- Version: 1.6.1 (2026-12-08). Roadmaps v1 (13 blocks), v2 (23), v3 (11), v4 (12), v5 (4), v6 (5), v7 (10), v8 (8: owner's 1.4.0 review), v9 (4) and v10 (11) complete.
- Last change (1.6.1): the broken-tool alarm now stops feed and spindle (feed hold, then spindle stop at Hold:0, soft reset if not confirmed within 1.5 s; Z never lifted) and also trips on a load spike (bound or overloaded tool). 1.6.0: the COM port stays connected (auto-reconnect, reopen without a board reset, Windows USB selective suspend off while connected); sketch dimensions export to DXF as construction, never as geometry; machine zero and part (work) zero are tracked separately (G54-G59, edge finder); a tool offset table (diameter wear, length / stick-out, indexed holders); a Z offset at every tool change (Set Z here with a shim, Probe Z, jog panel); a tool-change run sequence with fewer tool changes and a printable setup sheet; single-block run; drilling with a peck toggle, default hole tools and tap / ream only after a drill; climb / conventional / climb-finish-only, a separate approach feed, overtravel and undercut tools that never lift Z inside material; a broken-tool alarm from spindle load where the controller reports it; and a first-run setup wizard. v9: tools default from the machine's holder, Smart Dimension single-pick rules for circles / curves / polygons, polygon guide circles, and one machine-control flow with a free preflight and the standard controls on every tab. 1.5.0: holder-aware tooling and sketch refinements.
- Open items: none from the roadmap. Quarantined: none.
- **Not yet run against a real machine.** Use `docs/hardware_test.md` for the first session and verify all generated G-code independently.

## What it does

- **Import**: STEP and IGES (exact B-rep), STL (converted to solids when watertight; flat areas grouped into faces), DXF and DWG linework, SLDPRT on Windows with SolidWorks installed. The first part goes to 0,0,0 at its bounding-box corner (**Keep file coordinates** keeps the file's position); later parts are placed beside the existing ones. Several parts can be opened at once, with one material and thickness for all or a list per part. Box selection takes whole faces. **File > Export part...** writes STL or STEP. Sketch DXF export puts construction lines, guide circles, centrelines and dimensions (dimension lines and values) only on the `CONSTRUCTION` layer (left out when construction is hidden); they are never cut geometry, never part of contour or feature detection, and never in toolpaths.
- **Stock and materials**: block, sheet, plate, bar and tube stock (**Stock...**); a material library (Tool inventory > Materials). **Tools > Nest parts on the stock...** nests parts true-shape on sheets (part-in-hole, spacing 2 x kerf by default, rotation off unless allowed, grain lock, separate stocks per material).
- **Windows**: the main window opens maximised and always fits above the taskbar (also at 125 % / 150 % scaling); every window fits the screen it opens on, can be resized (long forms scroll, Save / OK stay visible) and remembers its size.
- **Sessions**: file dialogs open in the folder you last used for that kind of file, kept across versions. The first start of a new version uses the new default window layout instead of an older saved one. `BasiCAM CNC.exe --fresh-session` (or `python -m basicam --fresh-session`) also starts without the saved mode and crash-recovery cache; remembered folders, machines, tools and settings stay.
- **View**: Shaded, Unshaded solid, Transparent shaded, Hidden lines and Wireframe; **Lighting...**; colour-blind palette. Red is reserved for errors and keep-out geometry (jaws, chuck faces).
- **Sketch** (see `docs/sketching.md`): SolidWorks-style drawing with rubber-band previews, line chaining, typed lengths and screen-distance snapping; snapping to a model vertex, edge, midpoint, centre or the origin defines the point there, while drawing and when dragging (Ctrl: no snap). Geometry is defined only by its relations and dimensions; hovering shows what is still free. Point, line, rectangle, circle, arc, spline, slot (round or square ends, corner radius, from a selected line), polygon, centerline. Relations panel with glyphs, drag to explore, **Smart Dimension (D)**: the dimension follows the mouse (horizontal / vertical / aligned) until a click locks it, then the Modify box (arrows / wheel, Rebuild, Reverse direction, Esc restores); driven dimensions in grey brackets. Also Trim, Extend, Offset, Mirror, Fillet, Chamfer, Convert Entities, Move/Copy and Fully Define.
- **Operations**: tools only on fully defined sketches that pass Check Sketch. Pocket (around islands), Profile (inside / outside / on), Trace, Drill (pecks), Engrave, and **Assign tool...** on a surface, which builds a toolpath sketch outside the surface (stepover 60% of the tool, rounded away from the material, rough then 3-axis finish). **Drilling**: **Peck drilling** is a toggle on drill operations (on: G83 with a peck depth starting at 1x the drill diameter; off: G81, one plunge); programs for GRBL keep the cycle expanded to G0/G1 because GRBL has no canned cycles. Choosing a circle sketch as the target picks its tools: a centre drill (or, for holes from 8 mm, a pilot drill) and then a drill of the hole size; with no drill of that size, the largest end mill smaller than the hole (circular interpolation); with nothing that fits, the tool stays blank. Only tools the machine's holder clamps and long enough for the depth are used. Tap and ream need a drill operation on the same hole earlier in the stack unless **Hole already drilled / second operation** is ticked; otherwise the reason is shown.
- **Cut direction and entry**: each operation is **Conventional**, **Climb** or **Climb finish only** (conventional roughing passes, then a climb finishing pass); profile and pocket paths run the right way round for the side the material is on. The tool comes down at the **approach feed** (default: the machine's max Z rate) to the **approach clearance** above the material face (1 mm by default, per operation), then at the plunge feed into material; neither is faster than the machine's max Z rate. **Overtravel** runs the tool on past the end of the path so it clears the edge before Z lifts. **Undercut tools** (T-slot and dovetail cutters, or any tool marked "Undercut" in the tool editor) enter and leave sideways past the part edge, and pockets, inside profiles, ramps and drilling are refused for them. While one is loaded (the running program's tool, or the one chosen after a tool change), KILL, Pause and alarms stop motion and the spindle without lifting Z, and the message says to back the tool out sideways by jogging.
- **Tool inventory** (Ctrl+T): tools are defined by catalogue dimensions measured from the tip (cutting diameter, shank, cutting length, flute length, neck and reach, overall length, corner radius, taper, flutes / teeth / inserts and helix); each tool sits in a **Holder / collet** from the machine's Tool holding (ER8-ER40, split router collets, drill chucks, custom), which sets the holder envelope and refuses a shank it cannot clamp; the default tools are common catalogue tools that fit the machine's holder; the preview shows the flutes with cutting edges in orange and can show where each size is measured. One list of tools is used everywhere (operations, Tools & Speeds, tool table); every Add / update and Remove is saved at once; a project that uses a tool this computer does not have offers to add it.
- **Machine inventory** (Tool inventory > Machines): edits are never lost silently (Save / Discard / Cancel), Enter never adds or removes a machine, and each machine keeps its port and baud rate with a **Connect** button.
- **Only what applies**: menus, commands, panels and operation types follow the loaded machine (Turning only for lathes, Laser test fire only for lasers, and so on); **Options > Preferences > Show options for all machine types** shows everything. Operations of another machine type in a project are kept and marked.
- **Machines**: mill / router, laser, plasma, waterjet, wire EDM, lathe, mill-turn, rotary laser and laser lathe; 3-axis, 4th-axis, 5-axis (3+2), lathe and U/V layouts with an axis table and kinematics; tool changers with a tool table; auxiliaries (air, gas, coolant, cutting fluid, water, vacuum, dust, fumes); usage and maintenance counters per machine and per job.
- **Cutting**: cut charts per process, material and thickness; kerf compensation; leads placed for the most clearance from other parts and features (never closer than half the kerf plus a margin) and always over the stock; tabs and micro-joints (2 x kerf by default); pierces off the contour; flash cutting for lasers with fast beam gating; inside-first cut order; taper compensation. The beam is never on during a rapid or outside the stock. **Laser test fire** needs its safety switch.
- **Rotary and lathe**: rotary axis setup (headstock, throw, chuck / collet / rollers, jaws, tailstock, steady rest, speed control); flat / round / on-a-3D-object prompt; wrapped and indexed rotary work (G93 feeds); 3+2 positioning to a face; turning setup with off-centre turning and a side view; facing, roughing, nose-radius-compensated finishing, grooving, parting, drilling and threading (where supported); lathe post (G18, diameter mode, G96 / G95); moving keep-outs for chuck, jaws, tailstock and steady rest; bar feeders with production runs.
- **Position**: translate, rotate, align, work origin and axes; arrow keys nudge the selected part. **Batch pattern**: rectangular (spacing and fill set with the mouse, typed counts, last row / column, capped by the blank or table), circular and polygon patterns of parts (their operations follow every copy) and of sketch features (holes keep the source size; slots radiate, turn or are trimmed); Delete on copies asks Break the pattern or Turn off selected, and switched-off positions are empty space.
- **Machine table** (optional, Machine settings and Machine setup > Table): size, position and T-slots (T6 to T14, adjustable); the table top is a hard floor. **Place clamp** snaps into the nearest slot and slides along it; clamps are keep-out bodies. Fixtures are drawn transparent yellow; a part can sit on a fixture or be inset into it, and **Lock to fixture** keeps it moving with the fixture.
- **Motion guard**: every jog, keyboard move (including the rotary axis), console line, generated program and stream is checked: travel limits on the axis position, rotary limits, and the tool (cutter, shank and holder) as a moving body that may never enter a keep-out zone or fixture; only its cutting length may cut stock, and only on feed moves. Hard limits and keep-outs can never be overridden.
- **Run**: live cycle-time estimate (tool changes, rotary moves), speed multiplier, keyboard machine control, the **Advanced G-code** editor.
- **Run sequence and setup sheet** (CAM dock > Setup Sheet): **Run sequence** lists every step in order: set-ups (reposition, flip, re-clamp), part re-zero (axes and work offset), each tool to insert (number, type, diameter, stick-out), Z touch-off reminders, and each operation with RPM, feeds and estimated time. **Fewer tool changes** regroups each setup's operations by tool without changing the order on any one target (drill before tap, rough before finish); **Keep my order** locks it (saved in the project). **Export sheet...** writes HTML or PDF (a header with part, material, stock and part zero, numbered steps with check boxes, and a picture of the current view) and **Print sheet...** prints it.
- **Projects**: `.bcam` bundles with undo/redo, autosave and crash recovery; one shared terminal log.

## Supported machines and controllers

Streamed over USB serial: GRBL 1.1 (3 axes), grblHAL and FluidNC (up to 6 axes; grblHAL lathe mode). Other controllers (LinuxCNC, industrial laser, waterjet and EDM controllers) get G-code files to run on their own software. A machine whose axes do not match the controller is refused.

## Requirements

- Python 3.11 or newer.
- `requirements.txt`: PySide6, pyvista, pyvistaqt, vtk, numpy, trimesh, ezdxf, cadquery-ocp, python-solvespace, shapely, pyserial, pyvista-cad; pywin32 on Windows; Nuitka (with ordered-set and zstandard) to build the Windows program.
- `python-solvespace` is GPLv3, which is one reason BasiCAM CNC as a whole is GPL-3.0-or-later. Other components and their licenses: `THIRD_PARTY_NOTICES.md`.
- DWG import needs the free ODA File Converter; set its path in **Options > Preferences > DWG converter**.

## Run from source

Windows (PowerShell):

```powershell
cd "BasiCAM CNC"
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m basicam
```

Linux:

```bash
cd "BasiCAM CNC"
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m basicam
```

## Build the Windows program

Nuitka compiles the program to C and builds it with Microsoft Visual C++ (install Visual Studio or the
Build Tools with "Desktop development with C++"). From PowerShell in the project folder:

```powershell
.uild_windows.ps1          # dist\BasiCAM CNC\BasiCAM CNC.exe and its files, in one folder
.uild_windows.ps1 -Zip     # also dist\BasiCAM-CNC-<version>-windows-x64.zip for a release
.uild_windows.ps1 -Diagnostic   # with a console window that shows start-up errors
```

The program is a folder, not a single exe: keep `BasiCAM CNC.exe` together with the files beside it
(copy or zip the whole `BasiCAM CNC` folder). The first build takes a long time (often an hour or more);
later builds reuse Nuitka's cache. GitHub Actions builds the same folder with `build_nuitka.py`
(`.github/workflows/build.yml`).

## Safety switches and Beginner mode

At first start-up a short setup wizard asks three things: **light or dark mode** (applied as soon as you pick it); whether to **turn on the safety rules** (Beginner mode: every warning and confirmation is on, all safety switches are off, and Settings > Advanced and Advanced G-code are unavailable; machine control stays available); and whether to **set up your primary machine** now (Machine setup: model, features and auxiliaries, work area, tool holder and tools, hard and soft limits, indexed holders). Machine setup can be skipped and done later. The wizard is shown once; **Help > Run first-time setup again...** shows it again. Turn Beginner mode off or on in **Options > Preferences**. Installs that already answered the old "new user" question keep their answer.

**Options > Settings > Advanced...** holds the switches that allow a rule to be broken: speed multiplier above 200%, G-code for a part larger than the machine in all three dimensions, releasing soft limits or margins under 5 mm, and Advanced G-code mode. Each starts off and needs its warning acknowledged. Hard limits, keep-out zones, collision alarms and code from under-defined sketches can never be overridden.

## First workflow

1. **File > Open part** (or Import part), then create or import stock under the stock setup.
2. Choose your machine in the Machine dock (add it under **Tool inventory > Machines** first).
3. In **Sketch**, start a sketch on a plane or face, draw the profiles, then dimension and anchor them until nothing is yellow.
4. In **Operations**, pick a tool, set depth and entry, select the sketch as the target and **Add operation to stack**. Use **Trace curved face...** for 3-axis surfaces.
5. Set the work offset and heights in **Setup & Export**, then open the **G-code checklist**.
6. **Generate G-code...** (or the operation row's **G-code** button for one operation). Mark sketches you will tool later as Future operation when asked.
7. To run: connect, complete the preflight check, set soft limits, home or verify position, then stream from the Advanced G-code editor (gate required) or your own sender.

## Machine control

Slide the **Setup / Machine** switch (top of the window) to **Machine**: the machine panel sits on the right, the terminal at the bottom and the large preview in the middle; **Setup** brings back the project, sketch and operation panels. Setup mode cannot control the machine: it has no KILL, terminal, jogging, machine commands or Run, and the menus show only what belongs to the current mode. Opening a part or file switches to Setup mode.

**Background jobs**: switching to Setup while a program runs asks whether to **keep it running in the background** (monitor the machine closely), **pause** it, or stay. While it runs in the background, Setup mode shows the KILL and the console at the bottom right and a status button that returns to Machine mode; the running job cannot be edited. **Pause** holds the feed, stops the spindle and lifts the tool by the machine's **Pause retract** (5 mm by default, never above the Z limit); **Resume** (Machine mode) turns the spindle back on, returns over the paused point, plunges and continues from the exact line. Controllers that do not report the executing line (`Ln:`) pause with the spindle stopped but without the lift, so the line is never guessed. Programs stream on their own thread, so a long import never starves the controller.

**Opening files during a job** asks: **New workflow in a new viewport tab** (its own parts, setups, file and autosave; Machine mode always shows the running job) or **Add to the current setup table (new instance)**: a new setup in which the running job is a locked **KEEP OUT** at its place on the machine (machine coordinates) and the new parts are placed beside it. The KEEP OUT stays until you remove it, since the stock may still be on the bed. Connect, wait for identification, home (or confirm the position), then complete the preflight. The header shows Disconnected / Connected - not homed / Connected - ready / RUNNING / ALARM n; alarms and errors are logged with timestamps and a plain-language description. A soft reset is not an emergency stop: use the machine's physical E-stop.


**Machine menu**: Machine inventory, Load last machine, Connect / Disconnect, **Ports...** (lists every serial port with its USB chip, VID:PID and serial number and refreshes when a board is plugged in; Test, Use for this machine, Connect), **Test connection** (identifies the firmware, options, axes, state and limit pins without sending motion), **Reset connection** (closes and reopens the port; the position must be verified again) and **Manual controller**. Jog, home, hold and resume stay disabled until a controller is connected and identified.

**Connecting**: the **Baud rate** is the serial speed set in the controller firmware (GRBL and grblHAL usually 115200); **Auto** tries 115200, 250000, 230400, 57600, 38400, 19200 and 9600 and keeps the one that answers. BasiCAM waits for the controller's start-up message (boards that reset when the port opens need 1-2 s), then identifies GRBL 1.1, grblHAL or FluidNC. If nothing valid arrives it says why (wrong port or baud, port open in another program, not GRBL firmware, charge-only cable) and shows the bytes received. No status report for 5 s shows **Controller not responding** and holds any running program.

**Alarms and limit switches**: alarms are explained for the identified firmware, with what to do next. The machine panel shows which inputs are active (limits, probe, door...). When every limit reads active with nothing pressed, BasiCAM explains the likely causes (inverted pins, normally-closed switches, floating inputs, noise) and the `$5`, `$21`, `$22` values; the **Limit-switch test** has you press each switch and shows it change, and can invert the limit pins (`$5`) when they all read active at rest, then tests every switch again. The console refuses `$21=0` and `$20=0` (limits off) and `$5` outside the test.

**From connected to moving**: the machine panel's **Ready checklist** shows Connected, Firmware identified, Not in alarm, Preflight done, Position verified and Ready to run programs, and says which control on the panel is the next step (each control appears once). The same check decides every button, menu item, jog, keyboard move, console line and program run, and anything refused says why in the terminal and the status bar. The preflight opens as soon as the controller is identified, and its own jogs and spindle work before homing. Jogs and the spindle in the other tabs need the preflight to be done; programs, console motion and the go-to buttons also need a verified position. An alarm does not cancel a finished preflight: clear it (Reset / Unlock / Home) and carry on. Home works while the controller is in a homing alarm. A machine without homing switches (untick **Homing switches fitted** in the machine inventory) is verified by saying where the tool is (home corner, work zero or typed machine coordinates); the DRO then reads "position set by you" until a reset, alarm or disconnect. Rotary axes the controller reports can be jogged.

**Machine panel**: the **DRO** is pinned at the top of every tab, the axes side by side in one row (it wraps on a narrow panel): large white numbers on black (black on white in light mode), each axis framed in its colour (X red, Y green, Z blue), machine position under it, and the spindle RPM outlined green when on, red when off. Below it, tabs by function; before the preflight is complete every tab can be opened to see what it offers, but its controls stay greyed under a **Preview** banner with **Go to Preflight**:
- **Connect**: machine, port, baud rate, connection status, limit inputs and the limit-switch test, the Ready checklist, position verified, motor hold and soft limits. Nothing here moves the machine.
- **Preflight**: the preflight checklist beside its own jog pad and control strip. Until it is complete, the other tabs are greyed out and this tab is highlighted green.
- **Jog**: the manual controller, **Part zero**: **Zero X / Y / Z / all**, **Edge finder...**, **Go to X0 Y0**, **Raise Z** and keyboard control. Machine zero (homed MPos) and part zero (the setup's work offset, G54 by default, G55-G59 per setup) are kept apart: the DRO shows the work position (MPos - WCO) large and the machine position small, and the machine view marks both zeros. Zeroing sends `G10 L20 P<n>` for the active setup's work offset and stores the part zero with the setup (saved in the `.bcam` file); it needs the preflight, not a verified position. **Edge finder...**: touch one edge, or two opposite edges for centre finding, with optional probe / edge-finder radius compensation; the machine does not move. Programs, exports and Go to X0 Y0 select the setup's work offset first; Manual cut moves are relative and its positions read against the part zero.
- **Run**: **Run program** / **Stop** and the feed, rapid and spindle overrides (off until **Enable overrides** is ticked; unticking returns them to 100 %). **Single block** sends one motion block at a time: **Next block**, Enter on the Run tab or Cycle start / Resume sends the next one, and the box shows the line just sent and the next line with their numbers. It can be switched on or off while a program runs (from the next block); Feed hold, Resume, KILL and Reset work as before. A Manual cut is always one confirmed block.
- **Broken-tool alarm** (Run tab, off by default): with **Watch spindle load** on, BasiCAM learns each operation's spindle load while it cuts. It stops **feed and spindle** when, during a cutting move, the load suddenly drops to near no-load ("Possible broken tool"), spikes well above the baseline ("Possible bound or overloaded tool"), or the actual spindle speed collapses (a stall). A tool that keeps turning while bound can friction-weld its shank into the collet. The stop sequence: feed hold at once; the real-time spindle stop as soon as the hold completes; and a soft reset if feed and spindle are not confirmed stopped within 1.5 s. Z is never lifted. Sensitivity is Low, Medium or High. It needs real feedback from the controller: the actual speed (grblHAL with a spindle encoder or a VFD read over Modbus, reported as the third `FS:` value) or a load field (`Ld:` / `SL:`). Controllers that report neither show "Not supported by this controller" and the alarm stays off.
- **Manual cut**, **Console**, **Auxiliaries & usage** and **Tool table**. The Tool table tab holds the **tool offset table**: T number, diameter and its wear offset (diameter + wear feeds cutter compensation and the toolpath), stick-out (length out of the collet or holder: it feeds the holder and Z-limit checks, and the operation stack warns when it is shorter than the cut depth plus 2 mm) and the measured length offset (Z). **Indexed / preset tool holders** (machine auxiliaries, also on this tab; off by default, on for tool-changer machines saved before 1.6): on, a measured length is reused (`G43 H<n>`); off (router collets), a blank length stays blank, is never written as 0, and is measured at every tool change. Offsets are saved with the tool inventory and in the `.bcam` file.

Every tab that moves the machine (Preflight, Jog, Run, Manual cut) has the same **control strip** in the same place: **Home**, **Unlock**, **Reset**, **Feed hold**, **Resume**, the endstop-lock line, and the spindle (**Spindle ON / OFF** toggle; the speed is edited separately and applied with **Set speed**, live while it runs; lasers get the gated test fire). The tabs lay out in columns that wrap to the panel's width, so they fit without scrolling on a 1920x1080 screen.

**Endstop locks and Reset**: if a limit switch closes while an axis is jogging, that axis is locked in the direction it was moving; the other direction stays free. **Reset** clears the locks; if the controller is in alarm (a hard limit) or moving, it also soft-resets the controller and unlocks it (`$X`), so you can jog off the switch straight away. Switches pressed by hand or during homing lock nothing.

Scrolling over a field never changes it unless you clicked it first; a selected field is highlighted yellow.

**Axis ends and limits**: each axis has a limit switch at both ends. After homing, BasiCAM measures both ends from the controller's homing direction (`$23`), pull-off (`$27`) and travel (`$130`-`$132`) and shows them in the machine panel. A move is refused only if it would reach or cross the end it is heading for; moving away from a switch always works, and while a switch reads pressed only moves away from it are allowed.

**Manual controller** (Machine > Manual controller): square buttons laid out as seen from above with Y0 at the back: Y+ (table toward you) at the bottom, X / Y arrows in a cross (the corners move X and Y together), **X/Y ⌂** in the centre (Z up, then work X0 Y0), Z arrows beside them with **Z ⌂** (raise Z to the top) between; a step for each axis (0.01 to 100 mm, or 0.001 to 1 in) plus **Custom...**, which accepts units (`2.5`, `0.05in`, `1/8"`); **Link X/Y** keeps the X and Y steps equal; XY and Z feeds (500 and 200 mm/min for a new machine, never more than half the controller's max rates); **Hold to move** (release to stop); rows for rotary axes. Steps and feeds are kept per machine; the keyboard arrows follow the pad (Down is Y+; Shift x10, Ctrl /10). Arrows that move the wrong way are flipped in the preflight window or the machine settings. **KILL**: one per machine window, large and red at its bottom right (a tenth of the window each way); Ctrl+Shift+K works from every BasiCAM window.

**Tool changes**: a program stops *before* each tool change that needs a Z offset (every change, unless the machine has indexed / preset holders and the tool has a stored length); the controller goes idle and the **Tool change** window opens with a jog pad, the Z readout, a **Shim / paper** thickness (0.1 mm by default, added to Z) and **Set Z here**, **Probe Z** with a probe or tool setter (G38.2, the plate thickness from Preflight), and **Re-check** for a stored length (warns over 0.05 mm). **Continue** (or Resume) is refused until Z is set; the manual-change `M0` is replaced by the window.

**Manual cut** (Machine mode): pick the tool and material; feed, plunge feed, RPM and depth are calculated, each with an **Override** box. Type how far to move in X, Y and Z from the current position: every edit is checked at once and a move past an end of travel or into a keep-out, fixture or (beyond the cutting length) stock turns red with the reason. **Run move** sends one straight G1 line with all axes together (Z never faster than the plunge feed), starting the spindle first when the controller switches it, or asking **Check spindle** when it is switched by hand. **Relative DRO**, **Zero relative** and **Relative home** measure and return from a point you choose.

**Preflight** (its own tab): starts as soon as the controller is identified and can be started again any time (**Start preflight again**). Its own jog pad and control strip always work once the controller is identified and out of alarm, homed or not: free jogs at the pad's step and feed in any direction (only an endstop hit locks a direction, until **Reset**). Tick each axis once you have jogged it (homing offers them all), the workspace, the spindle once you have switched it on and off, and, if the machine has one, the **Z probe**: set the touch-plate height (in or mm), stop the spindle, touch the plate to the bit tip and lift it; the probe input must turn on and off. **Preflight complete** opens the other tabs.

**Machine setup** (first connect, or Machine > Machine setup...): a window prefilled from what the controller reports (`$I` axes, `$130`-`$132` travel, `$22` / `$23` homing, `$110`-`$112` rates, `$30` / `$31` spindle range) asks for the machine type and layout, workspace, homing, rates, spindle, pause retract, auxiliaries, Z probe, tool change and soft limits, and saves them to that machine. Nothing is sent to the controller from it.

**Staying connected**: a quiet controller is only noted after 5 s; it is "not responding" (position unverified) after 15 s, or 30 s while it runs, and recovers by itself. The Connect tab explains GRBL's motor hold (`$1`: the motors release after each move, which looks like the machine went to sleep) and offers **Keep motors powered** (`$1=255`, asks first). A lost USB port is announced with **Reconnect** (Windows USB power saving can drop it). With **Auto-reconnect if the port drops** (Connect tab, on by default) the same port and baud rate are retried after 1, 2, 4 and 8 s, then every 10 s for about two minutes; the attempts show in the Connect tab and the terminal, and nothing reconnects after you disconnect yourself. The port is first reopened with DTR/RTS held low, so many Arduino/CH340 boards keep running: if the controller then answers `?`, the position and the preflight are kept ("Reconnected, position kept"). After two silent tries (or a start-up banner) it opens normally, the board resets and the position must be verified again. **Options > Keep USB port awake (Windows)** (on by default) turns off USB selective suspend for the current power plan while connected, without administrator rights, and puts the old setting back on disconnect, on exit and after a crash; if Windows refuses, the terminal explains the Device Manager setting once.

**Parts and billet**: an imported billet is assigned to the selected part (or the one it overlaps, or the last imported), shown under **Billet for**, and gets the same placement move as its part, so a part and billet from the same CAD origin overlap exactly; a billet from elsewhere is placed around the part (centred, tops flush). In Position, **Pick points** snaps to real corners (a marker shows them); **Vertex to vertex** moves the model whose corner was picked first onto the second (aligning a part onto its billet no longer drags the billet). **Move by dragging** drags a model in the view, snapping to other models' corners (Esc cancels); the part's billet moves with it unless that is unticked.

**Sketching** works like SOLIDWORKS: with a drawing tool a click never drags existing geometry, it starts there (on a point or model corner, with the coincident relation); Line: click, click chains, a drag draws one line, double-click / Esc / right-click ends, type a length + Enter; dashed inference lines line the cursor up with nearby endpoints (Ctrl turns automatic relations off).

**Tools**: previews colour the cutting edge, the non-cutting flute or neck and the shank (legend below the preview); T-slot and dovetail cutters have a plain neck; fly cutters are round with their inserts; reamers are straight-fluted unless **Spiral flutes** is ticked; the old "Groove cutter" type is now a T-slot cutter.

**Theme**: the **☾ Dark / ☀ Light** switch at the top right changes only the colours (layout, sizes and fonts stay the same) of the whole window, the 3D view and the terminal. **Accessibility** (menu): **Colour vision** Normal / Deuteranopia / Protanopia changes the axis colours and every other colour so they stay apart; **Brightness and contrast** sliders (live, with Reset); **Large text**. **Help** holds the terms of use and license, the GitHub link and **Donate**.
## Tests

`python -m unittest discover tests` runs the suite; Qt tests use `QT_QPA_PLATFORM=offscreen`. `python tools/ui_audit.py --fire` checks UI wiring (not bundled). `docs/hardware_test.md` is the manual hardware checklist.

## Safety note

Generated G-code, previews, simulation, collision checks and feeds/speeds values are aids, not guarantees. Verify toolpaths, tooling, fixturing and machine setup independently before running anything on a machine.

## License and terms of use

BasiCAM CNC is free software: you can redistribute it and/or modify it under the terms of the GNU
General Public License as published by the Free Software Foundation, either version 3 of the License,
or (at your option) any later version. It is distributed in the hope that it will be useful, but
WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR
PURPOSE. See `LICENSE` for the full text.

In plain English (`TERMS_OF_USE.md`): use it for free for hobby or commercial work, sell what you make
with it, copy and change it; if you distribute a changed version, share its source under the same
license. You use it at your own risk.

## Code signing policy

Windows releases are currently **unsigned**; Windows SmartScreen may warn the first time you start
the program (see `ThisIsNotMalware.txt`). Signing through the SignPath Foundation has been prepared;
once approved, releases will carry: *Free code signing provided by [SignPath.io](https://signpath.io),
certificate by [SignPath Foundation](https://signpath.org).*

- Only the program this repository builds (`BasiCAM CNC.exe`) is signed, and only from the GitHub
  Actions build of this public repository; third-party files are never signed by this project.
- Committers and reviewers: [the repository's contributors](https://github.com/sharxbyte/BasiCAM_CNC/graphs/contributors).
- Approvers: [the repository owner](https://github.com/sharxbyte). Every signing request is approved by hand.

Maintainer steps: `docs/code_signing.md`.

## Privacy policy

This program will not transfer any information to other networked systems unless specifically
requested by the user or the person installing or operating it. It talks only to the machine
controller you connect over the serial port; the GitHub and Donate links (Help menu) open in your web browser
only when you click them.
