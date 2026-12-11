# BasiCAM CNC feature outline

Current state of the program after roadmap v1 (13 blocks), roadmap v2 (23 blocks), roadmap v3
(11 pre-release fixes), roadmap v4 (12 machine-operation fixes), roadmap v5 (Setup / Machine split, background
jobs, machine auxiliaries), roadmap v6 (tabbed machine panel, preflight tab, DRO, accessibility) and roadmap
v7 (the owner's 1.3.0 review: setup on connect, billet and positioning, SOLIDWORKS-like sketching, tool shapes,
connection, axis and light-mode colors), roadmaps v8 to v11, and roadmap
v12 (1.8.0: experience modes, text tool, Rust expansion, language packs, installers) and v13 (1.8.1:
G-code formats as data, machine libraries, check before export), and the safety boundaries it keeps.

## Safety boundaries (never weakened)

- Hard limits and keep-out zones cannot be overridden by any setting, code path, console, editor or manual control. This includes the lathe's moving keep-outs (chuck, jaws, collet, tailstock, steady rest) and rotary swings into keep-outs.
- Soft limits are enforced everywhere; only a per-axis Released switch, with the `release_soft_limits` gate on, bypasses them.
- No tool assignment and no G-code from under-defined or broken (non-construction) sketch geometry, or from a sketch that fails Check Sketch (gaps, overlaps, zero-length or self-crossing entities).
- Before the position is verified, preflight jogs (Preflight tab only) are capped at 5 mm and 300 mm/min; outside the tab nothing moves until the preflight is complete.
- Every "allow breaking this rule" switch (Settings > Advanced) starts off and needs its warning acknowledged; Beginner mode forces them all off. This includes `laser_test_fire`.
- A running program cannot be edited until the machine and spindle are stopped; it is re-checked before resuming. The tool table and manual auxiliaries cannot be changed while it runs.
- Console and editor input that would collide, cross a hard limit or enter a keep-out zone is refused.
- Laser, plasma and waterjet: the beam / arc / jet is never on during a rapid or a gated traverse, and only over the stock.
- Lathes: the chuck only opens with the spindle stopped.
- One readiness gate decides every send to the controller (buttons, menu, pad, keyboard, console, preflight, programs); refusals always give the reason.
- BasiCAM never turns the controller's hard or soft limits off: the console refuses `$21=0` and `$20=0`; `$5` (limit-pin inversion) changes only through the guided limit-switch test, which then proves every switch again.
- At a limit, a move may stay there or move away; it may never move further into the limit (hard and soft).
- One KILL per window that can move the machine, large and red at its bottom right, never hidden (on the main window beside the terminal, under the right-hand panel). Setup mode cannot move the machine (the gate refuses every motion, spindle, stream and auxiliary request there) and so shows no KILL, except while a job runs in the background or a pause is not yet confirmed stopped and lifted; those windows are non-modal and Ctrl+Shift+K works from every window.
- Each axis's two ends come from homing ($23 / $27 / $130-$132 and the home position); a move is refused only toward the end it would reach, and only moves away are allowed while a limit switch reads pressed.
- The manual cut tab checks every typed move live with the motion guard and sends one simultaneous G1 move; it cannot override limits or keep-outs.

## Modules

| Area | Module | What it does |
|---|---|---|
| Safety switches | `safety.py`, `first_run.py`, `experience.py` | Gate registry, Settings > Advanced, first-run wizard; Beginner, Standard and Advanced mode and what each one shows |
| Guidance | `guidance_ui.py`, `ui_tips.py` | Step-by-step panel, empty-workspace hint, a tool tip on every control, the reason a control is off |
| Text | `text_tool.py`, `text_geometry.py`, `stroke_font.py`, `font_index.py` | Text as an editable sketch entity with open counters; built-in single-line font; fonts listed in the background |
| Rust expansion | `accel.py`, `rust_serial.py`, `rust/basicam_rs` | Optional native engine with the same results; see `docs/rust_accelerator.md` |
| Shipped data | `data/` | Machine presets, materials and post-processors as JSON, checked when loaded |
| Installers | `packaging/`, `self_test.py` | Windows setup, Linux `.run`, source zip; `--self-test` checks an installed build without a window; see `docs/installing.md` |
| Terminal | `terminal.py` | Shared log (rotating file), command validation, paste and history rules |
| Operation stack | `operation_stack.py` | Drag-to-reorder widgets and renumbering |
| Colors | `theme.py`, `ui_tips.py` | Color tokens (red only for errors and keep-out geometry), color-blind palette, overrides; tool-tip table |
| Display | `display_modes.py` | Five display modes, dashed hidden edges, lighting parameters |
| Import / export | `importers.py`, `exporters.py` | STEP, IGES, STL (planar faces grouped), DXF, DWG (ODA), SLDPRT; placement at the origin / beside parts; STL/STEP export |
| Selection | `face_selection.py` | Box selection by whole faces, vectorized projection |
| Materials and stock | `materials.py`, `stock.py`, `part_materials_dialog.py` | Material library, block / sheet / plate / bar / tube stock, per-part material and thickness |
| Sketch solving | `sketch_solver.py`, `sketch_dialogs.py` | python-solvespace wrapper, relations (incl. collinear, symmetric, on-edge, on-curve, equal radius), dimensions, drag to explore, last good state |
| Sketch drawing | `sketch_interaction.py` | Rubber-band previews, cursor readouts, chaining, relation inference, typed values |
| Smart Dimension | `sketch_dimensions.py`, `dimension_modify.py` | Type inference with the live horizontal / vertical / aligned rule and dead band, angle quadrant, arc length / angle, circle min / max, line angle, slot width and corner radius; safe arithmetic parser; label geometry with arrows; the Modify box (step, Rebuild, Reverse direction) |
| Sketch tools | `sketch_tools.py` | Trim, extend, offset, mirror, fillet, chamfer, convert entities, move / copy, fully define |
| Contours | `contours.py` | Regions with islands, open chains, drill points, Check Sketch, pocket rings, compensated profiles |
| Toolpath sketches | `toolpath_sketch.py`, `surfacing.py` | Assign tool on a surface: envelope outside the surface (flat, ball, bull, V-bit), rounding away from the material, shortest-rapid ordering, rough + finish |
| Machines | `machine_model.py`, `machine_profiles.py`, `machine_types.py` | Inventory (unsaved-edit tracking, port and baud), processes, axis layouts, controllers, limits, keep-outs, preflight window, bed fit |
| Windows | `window_fit.py` | Fit every window to its screen, scrolling long forms, remembered sizes, maximized main window |
| Machine-type UI | `ui_visibility.py` | Which commands, panels and operation types show for the loaded machine |
| Connection | `grbl_handshake.py`, `ports_dialog.py`, `limit_test.py` | Boot-banner handshake with retries and diagnostics, firmware detection (GRBL / grblHAL / FluidNC), Auto baud, Test connection, ports window, limit diagnostics and the guided limit-switch test |
| Readiness | `machine_readiness.py` | The single gate and the Ready checklist (connect, identify, alarm, verify, preflight, ready) |
| Machine screen | `kill_button.py`, `manual_cut.py`, `toggle_switch.py`, `flow_layout.py`, `dro_widget.py`, `highlight_tabs.py`, `wheel_guard.py` | The pinned high-contrast DRO; machine tabs (Preflight highlighted green until done, the others greyed); no wheel edits on unselected fields; the one KILL per machine window; Setup / Machine and Dark / Light slide switches; the wrapping header row; Machine mode's Manual cut tab (tool / material feeds with overrides, live guard check, relative DRO) |
| Manual controller | `jog_pad.py` | Jog pad: X/Y cross with diagonals, Z column, per-axis steps with Custom, Link X/Y, feeds, hold to move, rotary rows, KILL |
| Kinematics | `kinematics.py` | Forward / inverse kinematics for 3-axis, 4th axis, table-table, head-table, lathe, live tooling, U/V taper; 3+2 frames |
| Motion guard | `motion_guard.py` | Tool-envelope checks for moves and programs (HARD / KEEPOUT / COLLISION / SOFT), multi-axis joint moves, tool changes |
| Tool changers | `tool_changer.py` | Changer types, pockets, tool table, change blocks (T/M6 + G43 or M0) |
| Auxiliaries and usage | `auxiliaries.py`, `aux_editor.py`, `usage_tracking.py` | Air, gas, coolant, fluid, water, vacuum, dust, fumes, set per machine (only those ticked in Machine settings exist anywhere); consumable counters and maintenance thresholds |
| Machine setup | `machine_setup.py` | First-connect Machine setup window prefilled from `$$` / `$I`, saved to the machine |
| Color vision | `color_vision.py` | Deuteranopia / protanopia simulation, color difference and contrast checks for the palettes |
| Background jobs | `background_job.py`, `program_pump.py` | Keep running in the background / pause with retract and exact-line resume; streaming on its own thread; workflow tabs; running-job KEEP OUT instance |
| 2D cutting | `process_params.py`, `cut_features.py` | Cut charts, kerf compensation, safe leads, tabs / micro-joints, pierces, flash cutting, cut order, taper, beam checks |
| Rotary | `rotary_devices.py`, `wrapping.py`, `job_type.py` | Rotary devices, wrapped and indexed work, flat / round / on a 3D object |
| Nesting | `nesting.py` | True-shape bottom-left nesting with part-in-hole, rotation toggle, grain lock, groups |
| Lathe | `turning_setup.py`, `machine_bodies.py`, `turning.py`, `lathe_tools.py`, `bar_feed.py` | Turning setup (off-center), moving keep-outs, turning operations and lathe post, bar feeders |
| Positioning | `transforms.py` | Translate, rotate, align, work frame (new geometry, exact undo) |
| View axes | `scene_axes.py` | Origin axes with depth offsets so the outline and the grid never cover the color |
| Tool holding | `tool_holding.py`, `tool_holding_ui.py` | ER8-ER40, split collets, drill chucks and custom holders: clamping ranges, nut envelope, the reason a shank cannot be held; machine setting editor |
| Machine table | `machine_table.py`, `machine_table_ui.py` | Optional table with T-slots (T6-T14 presets), slot snapping, clamp presets, the table floor for the motion guard, parts on fixtures |
| Patterns | `patterns.py` | Rectangular (last row / column, fill-to-area, caps), circular and polygon placements with whole-number counts and switched-off positions |
| Tools | `tooling.py`, `tooling_ui.py` | Tool model measured from the tip (cutting / flute length, neck and reach, corner radius, taper, helix), generated profiles, preview with flutes and dimensions, inventory saved on every change |
| Tool assignment | `assignments.py` | Assignment rules and memory, sketch status, generation gate |
| Cycle time | `cycle_time.py` | Live estimate, multiplier rules, GRBL overrides, F-word scaling, tool-change time, rotary surface distance |
| Keyboard control | `keyboard_control.py` | Keyboard machine-control state machine ([ / ] rotary) |
| Advanced G-code | `gcode_viewer.py`, `gcode_dialogs.py` | Parser, highlighter, editor, resume preamble, section setup sheet |
| Projects | `project_bundle.py` | `.bcam` bundles with `extras.json`, autosave, crash recovery |
| Origins | `origins.py`, `axis_labels.py` | Grid at machine zero, part zero chosen on import (center or a corner, for the active G54-G59), outlined axis letters |
| Background import | `import_worker.py`, `mesh_solid.py` | Large CAD files load in a second process with a percentage and Cancel; meshes become solids within 0.0001 in (finer in Settings > Advanced) |
| Virtual machine | `virtual_machine.py`, `virtual_machine_ui.py` | Simple bodies of the loaded machine that follow the simulation or the ghost tool; collisions turn red |
| Machine presets | `machine_presets.py`, `machine_preset_data.py`, `machine_presets_ui.py` | Brand, model, version and upgrade packages, control boards, G-code header, footer and format per machine |
| Languages | `localization.py`, `locales/` | American English built in; UK English and six partial packs (de, es, fr, it, pt-BR, ja) shipped; `.json` / `.qm` packs; see `docs/localization.md` |

## Known limits

- Simultaneous 5-axis contouring is not supported (3+2 positional only). Sinker EDM, and image engraving are not in this version.
- Streaming runs over the GRBL protocol (GRBL, grblHAL, FluidNC); other controllers get G-code files to run on their own software.
- Flute helix geometry is not modeled; tool envelopes come from the tool inventory. Holder nut sizes are nominal catalog values.
- Feature patterns hold their spacing in the pattern (editing it remakes the copies), not as sketch dimensions; circles in a pattern keep the source size by an equal-radius relation.
- Clamps are boxes aligned with the table axes; a whole line dropped with its midpoint on a model point moves there but adds no relation (an end dropped on a target does).
- Surfacing works on a height map from above; undercuts cannot be machined in 3 axes.
- The lathe stock-removal simulation is 2D (half-profile); machine bodies are drawn where they stand, not animated along the program.
- Contour hover-highlighting in the view is not implemented: pick targets in the sketch tree or with Pick sketch feature.
- Visible-only box selection uses the OpenGL depth buffer and is only tested on screen, not headless.
- Travel limits (hard and soft) apply to the X / Y axis position, i.e. the end stops. The tool outline (cutter, shank and holder plus 5 mm) is a separate body that moves with the tool: no part of it may enter a keep-out zone (machine parts) or a fixture (jigs, clamps), and only its cutting length may enter stock, on feed moves. Z min stays tool-aware (stick-out and the clearance below the tip).
- Not yet run end to end on a real machine; see `docs/hardware_test.md` (sections 11-15 cover the v3 connection, limit test, jog pad and preflight).
