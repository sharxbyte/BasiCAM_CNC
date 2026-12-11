# Manual hardware test checklist

Run this on the real machine before trusting BasiCAM CNC with a job. Keep the physical E-stop in reach for every step. Work through it with the spindle off and no tool or stock unless a step says otherwise. Tick each box and note the date, machine and controller firmware.

Machine: ______________ Controller / firmware: ______________ Date: __________ Tester: __________

## 1. Connection and identification

- [ ] **Machine > Ports...** lists the controller's port (with its USB chip) and adds it within 2 s of plugging it in.
- [ ] **Connect** waits for the start-up message, then shows the firmware and version (`$I`) and the header reads "Connected - not homed".
- [ ] `status` in the console prints only `;` comment lines and sends nothing that moves the machine.
- [ ] The preflight window opens once the position is verified (Home, or Verify position); normal jogs stay disabled until every axis is ticked.
- [ ] After a soft reset or alarm, the preflight window opens again once the position is verified. After a soft-limit stop it does not.

## 2. Limits and keep-out

- [ ] **Soft limits...**: jog each axis to its endstop, press **Record**; the stored values match the controller's machine position.
- [ ] The default margin is 20 mm. Below 5 mm, or **Released**, is refused unless the gate is on.
- [ ] Z: with the longest tool mounted (stick-out = overall length - 12 mm), the lowest Z is recorded; a shorter tool may go lower by the difference.
- [ ] A jog that would put an axis past its soft limit is refused with an alarm; one into the hard zone is refused even with the gate on.
- [ ] An axis can be jogged to within 1 mm of its soft limit (and back there after moving away); the tool outline is not counted against the travel.
- [ ] With a clamp set up as a fixture, a jog that brings the tool within 5 mm of it (cutter included) is refused; a feed move into stock deeper than the tool's cutting length is refused.
- [ ] Add a keep-out zone (machine setup or a fixture marked **Keep out**): jogs into it are refused; jogs over it with clearance are allowed.

## 3. Motion

- [ ] Homing (**Home ($H)**) completes and the header reads "Connected - ready".
- [ ] Each jog-pad arrow moves the right axis in the right direction by that axis's step, at the XY or Z feed (see section 14).
- [ ] Keyboard control, **Virtual** on: arrows move only the ghost and the DRO; nothing is sent (check the console).
- [ ] Keyboard control, Virtual off: X / + / 5 / Enter shows a ghost; the second Enter moves 5 mm; Esc at each step backs out.
- [ ] **End** feed-holds; **Resume** continues; **KILL** (the large red button at the bottom right of the main window, or of the window you are in) stops the spindle and retracts Z without hitting the top stop.

## 4. Speed multiplier

- [ ] The first change above 100% asks once per session.
- [ ] 150%: the controller reports feed override 150% (and spindle 150% unless the spindle speed is manual).
- [ ] Above 200% with the gate off: capped at 200%. With the gate on: streamed F words are scaled and never exceed $110-$112.

## 5. Programs (air cut first, Z raised well above the table)

- [ ] Generate a simple profile from a fully defined, anchored sketch; the program starts with units, G90 and the setup's work offset.
- [ ] Inches display: the program uses G20 with inch values, including the final retract.
- [ ] Advanced G-code (gate on): **Run program** shows the disclaimer, streams one line per `ok`, and logs every line.
- [ ] While running, the editor is read-only. After stopping (spindle off), it becomes editable.
- [ ] Stop part-way, close and reopen the project: a resume is suggested from the last acknowledged line.
- [ ] **Resume code here** on a later line: asks for the tool and home location; the preamble raises to safe Z, moves to XY, then plunges.
- [ ] A program that enters a keep-out zone refuses to start.

## 6. Faults

- [ ] Trigger a limit switch by hand during a slow jog: the header shows "ALARM 1"; the terminal shows a timestamped description.
- [ ] Send an invalid line (`G99`): a timestamped "Error 20" appears in the terminal.

## 7. First real cut

- [ ] Soft stock (wax, foam or MDF), a known tool, conservative feeds; watch the whole program with a hand on the E-stop.
- [ ] Measure the part and compare it with the sketch dimensions.

## 8. Laser, plasma, waterjet and wire EDM (air run first, beam / arc / jet disabled at the source)

- [ ] **Laser test fire** is refused until Settings > Advanced > Allow laser Test fire is on; with it on, the beam fires at 1% for 0.1 s with safety glasses on and the enclosure closed.
- [ ] A cut program: the console shows the beam command (M3 / M4 S...) only after the pierce position is reached, and M5 before every rapid. No G0 line ever appears between a beam-on and the following M5.
- [ ] Plasma: pierce height, pierce delay (G4) and cut height match the cut chart; torch-height control switches as configured.
- [ ] Waterjet / EDM (export only): the exported file runs in the machine's own software in a dry run.
- [ ] Tabs / micro-joints hold the parts; lead-ins never touch a neighboring part; inner contours are cut before the outline.
- [ ] Flash cutting (only if the laser has fast beam gating): a hole grid runs in rows without stopping at each hole.

## 9. Rotary axis (4th axis or rotary laser)

- [ ] **Rotary axis setup** matches the device (headstock diameter, throw, mount, tailstock); the view shows its chuck and jaws in red.
- [ ] `[` and `]` turn the rotary axis by the step; a turn beyond a non-continuous limit is refused.
- [ ] A wrapped square on known-diameter stock measures the sketch size along the surface.
- [ ] Indexed setups at 0 / 90 / 180 / 270 degrees index before their passes at safe Z.

## 10. Lathe

- [ ] The controller is in lathe mode (grblHAL `$32=2`) and X reads the diameter (G7).
- [ ] A jog of the tool towards the jaws is refused; facing the free end is allowed.
- [ ] Threading is offered only when the controller supports G76.
- [ ] A manual-speed headstock pauses with the RPM prompt.
- [ ] **Open chuck** is refused while the spindle turns.
- [ ] Bar feed: a production run of 3 parts parts off, stops the spindle, opens the chuck, advances the bar to the stop, closes the chuck and continues; the job report shows 3 parts and the bar used.

## 11. Connection: firmware and baud rate (each controller you use)

Machine: ______________ Firmware: GRBL / grblHAL / FluidNC ______ Baud set in the firmware: ______

- [ ] At the firmware's baud rate, **Connect** identifies the firmware within the boot wait (3 s by default) on a board that resets when the port opens (Arduino-based GRBL).
- [ ] At a wrong baud rate, the panel says "wrong baud rate?" (or "No reply") and lists the likely causes; nothing is enabled.
- [ ] **Baud rate: Auto** finds the firmware's rate and stores it on the machine.
- [ ] With the port open in another program, the error says so and nothing hangs.
- [ ] **Test connection** shows firmware, version, options, axes, state, inputs and the round-trip time, and moves nothing.
- [ ] Unplugging the cable while connected shows "Controller not responding" within about 5 s; a running program is feed-held.
- [ ] grblHAL and FluidNC: the header shows the right firmware name; Home, jog and the console behave as with GRBL.

## 12. From connected to moving (step by step; write down what the terminal shows)

Follow the machine panel's **Ready checklist** from the top. At each step note the checklist item highlighted and the last terminal line.

1. Connected: ______________________________________________
2. Firmware identified: ____________________________________
3. Not in alarm (Unlock or Home, as offered): _______________
4. Position verified (Home, or Verify position for a machine without switches): ______
5. Preflight done (preflight window: each axis jogged a short way, workspace clear, spindle test, all ticked): ______
6. Ready: one pad jog of 1 mm on each axis moves exactly 1 mm: ______

- [ ] Every disabled button shows why in its tool tip, and every refused click writes the reason in the terminal and status bar.
- [ ] A controller that starts in alarm with homing enabled offers **Home** (not only Unlock), and homing clears it.
- [ ] Machine without homing switches: **Verify position** asks where the tool is; the DRO reads "position set by you"; a jog beyond the travel is refused.

## 13. Alarms and the limit-switch test

- [ ] The inputs line in the machine panel shows each limit as you press it by hand.
- [ ] **Limit-switch test**: press and release every limit switch; each row turns ON then off and shows "works".
- [ ] If every limit reads ON with nothing pressed: the panel explains it (inverted pins, normally-closed switches, floating inputs, noise) and shows `$5`, `$21`, `$22`. **Invert limit pins ($5)** sends the change, then the test starts again: press every switch again and confirm each one works. FluidNC: the test says to change `config.yaml` instead.
- [ ] `$21=0`, `$20=0` and `$5=...` typed in the console are refused.
- [ ] An alarm shows its meaning for the identified firmware and what to do next.

## 14. Jog pad: directions and steps

- [ ] Seen from above with Y0 at the back, the bottom arrow (Y+) moves the table toward you and X+ moves right; if an axis moves the other way, **Flip X arrows** / **Flip Y arrows** in the preflight window (or the machine settings) fixes it and is remembered for this machine, for the pad and the keyboard.
- [ ] The corner arrows move X and Y together in one move.
- [ ] Each step (0.01, 0.1, 1, 10, 100 mm, or the inch steps) moves exactly that far; measure 10 mm and 100 mm with a rule or indicator.
- [ ] **Custom...** `0.05in` moves 1.27 mm and stays in the list after restarting BasiCAM.
- [ ] **Link X/Y** on: changing the X step changes the Y step; off: they are separate. Z always has its own step.
- [ ] **Hold to move**: the axis moves while the arrow is held and stops at once on release.
- [ ] **X/Y ⌂** asks first, raises Z to a safe height (never above the Z soft limit), then goes to work X0 Y0 at the jog feeds.
- [ ] **Z ⌂** raises Z to the top of its travel (or its soft limit); it never moves Z down.
- [ ] Rotary machine: the A (or B / C) row turns by its step in degrees.
- [ ] Keyboard arrows use the pad's steps (Shift x10, Ctrl /10).

## 15. Preflight jogs

- [ ] Before the position is verified the preflight window offers only Home and Unlock (and its KILL at the bottom right).
- [ ] After verifying, the pad in the preflight window jogs each axis; a jog into a keep-out or past a limit is refused and nothing moves.
- [ ] Right after homing every tick is offered (the spindle tick after the spindle test); normal jogs work only after every item is ticked.
- [ ] The console and DRO stay usable while the preflight window is open.

## 16. After a real home (v4)

- [ ] Home from power-on (controller in alarm). While it homes, no "Controller not responding" appears, even if homing takes longer than 5 s.
- [ ] When homing ends the preflight window opens with its arrows and ticks enabled at once.
- [ ] The machine panel shows "Axis ends (from homing)" for X, Y and Z, and they match the machine (both switches of each axis).
- [ ] At the switch an axis homed to, a jog toward the switch is refused and a jog away from it moves. Repeat at the other end of each axis after jogging there.
- [ ] With a limit switch held pressed by hand, jogs toward that end are refused, jogs away work.

## 17. KILL, jog feeds and spindle (v4)

- [ ] There is exactly one KILL on each window that can move the machine, at its bottom right, red. On the main window it sits under the right-hand panel (same width) and beside the terminal (same height); the terminal and the panel above reach it, nothing else uses a whole row. On the other windows it is about a tenth of the window across and down; it follows a resize.
- [ ] With the preflight window or the soft-limit wizard open, the main window's KILL can still be clicked, and Ctrl+Shift+K works from any BasiCAM window.
- [ ] A new machine's pad shows XY 500 mm/min and Z 200 mm/min (or less, if the controller's `$110`-`$112` are low).
- [ ] Spindle On / Off, the RPM is held to the controller's `$30`; the override buttons change the spindle speed in the status. Reverse only where the machine allows it.
- [ ] Preflight **Spindle test** runs the spindle slowly for 3 s and stops it. Laser: the gated test fire instead.

## 18. Machine mode and manual cut (air cut first)

- [ ] The **Setup / Machine** switch set to **Machine** (top of the window) shows the machine panel on the right, the terminal at the bottom and the large preview; the project, workflow and setup panels are gone. **Setup** brings them back. Switching does not disconnect.
- [ ] Manual cut: pick a tool and material; feed, plunge and RPM fill in; Override lets you type your own.
- [ ] Type X 10, Y 5, Z -1: X, Y and Z move together in one straight line (not one after another), and Z never goes down faster than the plunge feed.
- [ ] A move that would pass an end of travel or enter a keep-out turns that field red with the reason, before you click anything; Run move stays greyed out.
- [ ] Spindle switched by the controller: it starts by itself before the cut. Spindle switched by hand: **Check spindle** asks first, and Cancel sends nothing.
- [ ] **Zero relative**, a few moves, then **Relative home** returns in one move; the relative DRO reads 0 and the absolute position stays shown.

## 19. Window and theme

- [ ] On this PC (including at 125 % / 150 % display scaling) the main window opens maximized, and its bottom edge, status bar and KILL sit above the taskbar.
- [ ] The **☾ Dark / ☀ Light** switch (top right) changes the whole window, the status bar, the 3D view buttons and the terminal (black text in light mode), only in color, and is remembered. In light mode the accent is baby blue and the KILL a brighter red.
- [ ] At this PC's normal and 125 % / 150 % scaling no header text, button or label is cut off or covered; on a narrow window the header controls move to a second row.

## 20. Setup mode, background jobs and pause (v5, air cut first)

- [ ] In Setup mode there is no KILL, no terminal, no Machine menu commands, no keyboard jogging and no Run in the Advanced G-code editor; the workflow tabs reach the bottom of the window.
- [ ] File > Open part from Machine mode switches to Setup mode.
- [ ] Start a program, then slide to Setup: the pop-up warns to monitor the machine and offers Keep running / Pause / Cancel; Enter chooses Cancel.
- [ ] Keep running: the program continues; KILL and the console stay at the bottom right of Setup mode; the status button shows the job and returns to Machine mode; the running job's setup and operations refuse edits. When the job ends, KILL and the console hide.
- [ ] Pause: the machine stops, the spindle stops, then Z lifts by the Pause retract (Machine settings, default 5 mm), never above the Z limit. Resume in Machine mode turns the spindle on, returns over the point, plunges at the plunge feed and continues from the same line. On a controller without `Ln:` the pause stops the spindle without lifting.
- [ ] During a background job, open a part: "new viewport tab" opens a separate workflow; "new instance" adds a setup with a red KEEP OUT box where the running job is and places the new part beside it; the motion guard refuses a toolpath into the KEEP OUT.
- [ ] Opening and importing during a job does not pause or slow the running program.

## 21. Auxiliaries per machine

- [ ] Machine settings > Auxiliaries lists every auxiliary; only ticked ones appear in the Auxiliaries tab, in operations and in the G-code. A machine with none shows the hint and the program has no M7 / M8 / M10.
- [ ] Manual auxiliary buttons are refused when disconnected, while a program runs and in Setup mode.

## 22. Machine tabs, preflight tab and DRO (v6)

- [ ] The DRO sits above every machine tab: white on black (dark) / black on white (light), X red, Y green, Z blue frames; the spindle cell shows the RPM, outlined red when off and green when on.
- [ ] After connecting, the Preflight tab opens highlighted green and every other machine tab is greyed out; KILL stays usable.
- [ ] Before homing, the Preflight tab's arrows jog each axis at most 5 mm at 300 mm/min (check each axis has power); Home, Unlock and Soft reset work there; nothing moves from other tabs or the keyboard.
- [ ] Leave the Preflight tab and come back, or press Start preflight again: the preflight can always be run again.
- [ ] Z probe: tick "Z probe / touch plate present", set the plate height (switch in / mm), stop the spindle, touch the plate to the bit tip: the probe input reads ON; lift it: OFF; the probe tick is then offered.
- [ ] Preflight complete: the other tabs open; Controller has the Spindle On / Off toggle (M3 / M5), Home, Unlock, Soft reset, zeroing and the program row; Jog has the pad.
- [ ] Overrides do nothing until Enable overrides is ticked; unticking returns feed, rapid and spindle to 100 %.
- [ ] Scrolling over a field you have not clicked scrolls the page; click the field (yellow outline) and the wheel changes it.

## 23. Accessibility

- [ ] Accessibility > Color vision: Deuteranopia and Protanopia each change the axis colors in the DRO, the 3D view and the triad, and the three axes stay easy to tell apart for that type.
- [ ] Brightness and contrast sliders change the window live; Reset returns to normal. Large text enlarges the text and the DRO; nothing in the header is cut off.

## 24. v7: preview tabs, DRO, setup on connect, connection

- [ ] Before the preflight, click Controller / Jog / Overrides: each opens, its controls are greyed under the Preview banner, Go to Preflight returns to the Preflight tab.
- [ ] The DRO shows X | Y | Z | spindle side by side.
- [ ] First connect of a new machine: Machine setup opens prefilled with the controller's travel, rates, homing and spindle range; Save stores them; the next connect does not ask.
- [ ] Leave the machine idle for a minute: it stays connected; if the axes go limp after moves, the Controller tab explains `$1`; Keep motors powered (`$1=255`) keeps them holding.
- [ ] Unplug the USB cable: "Connection lost" appears with Reconnect; plug it back in and Reconnect. (On Windows, turn off USB selective suspend in the power plan if the port drops by itself.)

## 25. v7: billet, positioning, sketching, tools

- [ ] Import a part, then its billet from the same CAD file origin: they overlap as designed and Billet for shows the part.
- [ ] Position > Pick points: clicks snap to corners (marker); Vertex to vertex puts the part's corner exactly on the billet's corner, and the billet does not move.
- [ ] Move by dragging: the part follows the mouse and snaps to the billet's corners; Esc cancels.
- [ ] Sketch on a face, Line: click on a model corner starts the line there; click, click chains; a drag draws one line.
- [ ] Tool inventory: T-slot / dovetail necks plain gray, fly cutter round with an insert, reamer straight; the title-bar X closes the window (asks only with unapplied edits).

## 26. v8: dimensions, slots, snapping

- [ ] Sketch two points, Smart Dimension (D), click both: with no further click the dimension follows the mouse; above / below gives the horizontal distance, left / right the vertical, beside the line the true distance; the next click opens the Modify box.
- [ ] In the Modify box, the mouse wheel and the arrows step the value and the sketch follows; Esc puts everything back; Reverse direction moves the other end; Enter keeps it and the tool stays active (Esc twice leaves it).
- [ ] A dimension that over-defines the sketch asks driven / driving; a driven one is gray in brackets.
- [ ] Slot with Square ends and a corner radius; select a line and click Slot: the width follows the mouse and the line becomes the center line.
- [ ] Drag a sketch point onto a model corner: it snaps, and the point turns defined; drag with Ctrl held: no snap.

## 27. v8: tool holding, table, clamps, patterns

- [ ] Machine settings > Tool holding: ER11 with your collets; a 12 mm shank tool is refused with "ER11 holds 0.5-7 mm shanks".
- [ ] Machine setup > Table: leave it empty and finish (nothing asks for it); then set your table and its T6 slots, measured.
- [ ] Place clamp: it snaps into the nearest slot and slides along it; a jog or a program into the clamp is refused.
- [ ] Place fixture, put a part on it, tick Lock to fixture, move the fixture: the part follows.
- [ ] Batch pattern a part 3 x 2 on a blank: every copy has its operations; Delete one copy > Turn off selected leaves its place empty; the G-code skips it.

## 28. v11: origins, virtual machine, presets

- [ ] Import a part, choose a corner as part zero, home, then set that zero on the machine: the grid, the part and the DRO agree, and a short X+ / Y+ jog moves the tool right / away in the view too.
- [ ] Tools > Machines > New from preset...: pick your machine. Compare every value marked "typical, check" with the machine before the first job, then run homing and the soft limits wizard.
- [ ] Preview > Virtual machine: play a program. The travel directions match the real machine; a clamp placed in the path turns red.
- [ ] Export a short air-cut program for the machine's own controller and load it there: the header, footer and comments are accepted.
