"""Central tool-tip tables. Every interactive control has a tip (v12 Block 4).

Only controls whose tool tip is empty, or equal to their label, are filled in, so tips written next to the
widget code always win. The main window is filled once after it is built; dialogs are filled as they open
(``install``). A field nobody described gets its label, range and unit.
"""

from __future__ import annotations

import re

from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLayout,
    QLineEdit,
    QPlainTextEdit,
    QSlider,
    QTabBar,
    QTextEdit,
    QToolTip,
    QWidget,
)

# Window attribute name -> tool tip.
TIPS_BY_ATTR: dict[str, str] = {
    "setup_sheet_preview": "The setup sheet as it will be exported.",
    "sim_status": "Where the simulation is: move, tool position, feed and time.",
    "fixtures_list": "Clamps and fixtures on the table. Select one to move, resize or remove it.",
    "safety_log": "What the collision and envelope check found.",
    "speeds_readout": "Feed and speed calculated from the tool and material.",
    "view_combo": "Look at the model from this side.",
    "tool_table_widget": "Which tool is in each pocket of the tool changer.",
    "tool_table_tool": "The tool to put in the pocket.",
    "console_output": "What was sent to the controller and what it answered.",
    "note_target": "Part, feature or sketch whose note is shown in the editor below.",
    "operation_kind": "Type of machining operation to add.",
    "pick_feature_button": "Click a sketch feature in the viewport to make it the operation target.",
    "tool_name": "Inventory tool used by the new operation; also updates the tool preview.",
    "tool_diameter": "Cutting diameter used for stepover and feeds.",
    "spindle": "Spindle speed for the new operation.",
    "manual_spindle_box": "Keep the typed spindle speed instead of the recommended one.",
    "warn_2x_box": "Warn before running or exporting with a speed multiplier above 2x.",
    "feed": "Cutting feed rate for the new operation.",
    "stepdown": "Depth removed by each pass.",
    "depth": "Final depth of the operation below the top of stock.",
    "direction": "Climb or conventional milling direction.",
    "setup_orientation_combo": "Which side of the part faces the spindle in the active setup.",
    "post_combo": "Post-processor dialect used for G-code export.",
    "sketch_assign_combo": "Sketch to receive a toolpath.",
    "op_assign_combo": "Operation whose toolpath is assigned to the chosen sketch.",
    "fixture_name_combo": "Fixture type to add to the collision model.",
    "tool_library_combo": "Library cutter to load into the feeds and speeds calculator.",
    "flutes_spin": "Number of cutting flutes used for chip-load calculation.",
    "work_plane": "Plane new sketches are drawn on.",
    "sketch_variant": "Drawing method for the selected sketch tool.",
    "finish_spline_btn": "Close the spline being drawn and add it to the sketch.",
    "dimension_input": "Type a length with units (mm, cm, m, in, ft or fractions) and press Apply.",
    "sketch_visible": "Show or hide all sketch entities in the viewport.",
    "construction_visible": "Show or hide construction geometry in the viewport.",
    "sketch_tree": "Sketches and dimensions; right-click for tool, operation and note actions.",
    "display_mode": "How parts are drawn in the viewport.",
    "measure_button": "Click two points in the viewport to measure the distance.",
    "stock_material": "Stock material; sets feeds, speeds and default overlap.",
    "port_combo": "Serial port of the GRBL controller.",
    "baud_combo": "Serial speed; GRBL 1.1 normally uses 115200.",
    "connect_button": "Open or close the serial connection to the controller.",
    "position_verified_box": "Confirm the machine is homed or its position checked; motion stays off until then.",
    "jog_distance": "Distance of one jog step.",
    "jog_feed": "Feed rate for jog moves.",
    "home_button": "Run the GRBL homing cycle ($H); the machine moves toward its switches.",
    "unlock_button": "Clear a GRBL alarm lock ($X) after the cause has been fixed.",
    "hold_button": "Pause motion with a feed hold (!).",
    "resume_button": "Resume after a feed hold (~).",
    "kill_button": "Stop the spindle and motion, then retract; use the physical E-stop in an emergency.",
    "reset_controller_button": "Soft-reset the controller (Ctrl-X); position may be lost. Not an E-stop.",
    "spindle_rpm": "Spindle speed for Spindle on.",
    "spindle_start_button": "Start the spindle clockwise at the set speed.",
    "spindle_stop_button": "Stop the spindle (M5).",
    "manual_cut_dir": "Axis and direction of the manual cut.",
    "manual_cut_distance": "Length of the manual cut move.",
    "manual_cut_feed": "Feed rate of the manual cut.",
    "manual_cut_rpm": "Spindle speed for the manual cut.",
    "manual_cut_spindle_running_box": "Skip spindle start because it is already running.",
    "export_button": "Generate G-code for every operation and save it to a file.",
    "through_toggle": "When enabled, box selection includes geometry behind the visible surface.",
}

# Visible label text -> tool tip (for controls not stored on the window).
TIPS_BY_TEXT: dict[str, str] = {
    "Show / refresh 3D toolpath preview": "Draw the toolpaths of all operations in the viewport.",
    "Clear 3D toolpath preview": "Remove toolpath lines from the viewport.",
    "Play / pause simulation": "Start or pause the toolpath simulation.",
    "Preview tool in scene": "Show the current tool at the simulation position.",
    "G-code checklist…": "List the setup data still missing before G-code can be generated.",
    "+ New setup": "Add a machining setup with its own orientation and operations.",
    "Estimate Stock Removal & Features": "Estimate removed volume and recognized features from part and stock.",
    "Export CAM Package (.nc + Sheets)": "Write the G-code, setup sheet and tool list to a folder.",
    "Set Post-Processor": "Use the selected post-processor for export.",
    "Reset": "Return the simulation to the first segment.",
    "Play / Pause Sim": "Start or pause the toolpath simulation.",
    "Show / Refresh 3D Toolpath Preview": "Draw the toolpaths of all operations in the viewport.",
    "Clear 3D Toolpath Preview": "Remove toolpath lines from the viewport.",
    "Assign Toolpath to Sketch": "Link the chosen operation's toolpath to the chosen sketch.",
    "Add Fixture": "Add a fixture box of this size to the collision model.",
    "Check Collisions & Envelope": "Check toolpaths against fixtures and the machine travel.",
    "Load Selected Tool": "Copy the library tool's data into the calculator.",
    "Calculate Feeds & Speeds": "Calculate spindle speed and feed for the tool and material.",
    "Preview Tool Cylinder in Scene": "Show the current tool at the simulation position.",
    "Point": "Place sketch points (P).",
    "Line": "Draw sketch lines (L).",
    "Rectangle": "Draw a rectangle (R).",
    "Circle": "Draw a circle (C).",
    "Curve": "Draw an arc (A).",
    "Spline": "Draw a spline through clicked points.",
    "Grid": "Snap to the grid.",
    "Endpoint": "Snap to entity endpoints.",
    "Midpoint": "Snap to entity midpoints.",
    "Center": "Snap to circle and arc centers.",
    "Intersection": "Snap to intersections between entities.",
    "On surface": "Snap onto the picked model surface.",
    "Apply": "Apply the typed dimension to the selected entity.",
    "Open part": "Open a part in a new, empty workspace.",
    "Tool inventory": "Edit the tool and machine inventory.",
    "Donate": "Open the project's donation page in your browser.",
    "＋  Import part": "Add a part to the current workspace.",
    "Create box": "Create box stock from the X/Y/Z sizes.",
    "Import billet": "Import a shape to use as stock.",
    "Zero work (G10)": "Set the current position as work zero (G10 L20).",
    "Run cut": "Run the manual cut move after confirmation.",
    "Step -1": "Go back one move in the simulation.",
    "Step +1": "Go forward one move in the simulation.",
    "Refresh": "Look again for connected serial ports.",
    "\u221210 %": "Lower the override by 10 % of the programmed value.",
    "+10 %": "Raise the override by 10 % of the programmed value.",
    "100 %": "Back to the programmed value.",
    "Grip from the inside (a bore)": "On: the chuck opens into a bore. Off: it closes on the outside.",
    "Allow rotation to fit more parts": "Nesting may turn the parts to fit more of them on the stock.",
    "Save thresholds": "Save when a wear part is reported as due.",
    "Unload": "Mark this pocket of the tool changer as empty.",
    "Place fixture": "Click the table in the viewport to put this fixture there.",
    "Place on fixture": "Set the selected part on the fixture it overlaps.",
    "Rest on table": "Move the selected part down, or up, until it rests on the table.",
    "Confirm": "Use the values shown.",
    "Cancel": "Close without changing anything.",
    "Set spacing and fill with the mouse": "Drag in the viewport: the first copy sets the spacing, the drag fills the area.",
    "Fit to blank": "Use as many copies as fit on the stock.",
    "A copy at the center": "Also put a copy at the middle of the polygon.",
    "Turn the copies": "Each copy turns with its position around the center.",
    "Switch positions on / off": "Click a position in the viewport to leave it out or bring it back.",
    "Go to Preflight": "Open the preflight checks these controls wait for.",
    "Orthographic projection": "On: no perspective, parallel edges stay parallel.",
    "Browse...": "Choose the file or folder.",
    "Fit": "Show the whole model in the viewport (F).",
    "Selected entities only": "List only the relations of the selected sketch entities.",
    "Delete": "Delete the selected entry. Undo brings it back.",
    "Move the part's billet with it": "The stock assigned to the part moves along.",
    "Preview alignment": "Show where the part would go, without moving it.",
    "Reverse X": "Turn the X axis around; Y follows so the axes stay right-handed.",
    "Preview axes": "Show the new work axes without applying them.",
    "Save note": "Store this note with the project.",
    "Reset lighting": "Back to the standard brightness, contrast and direction.",
    "\u2191": "Run this operation earlier.",
    "\u2193": "Run this operation later.",
    "\u00d7": "Remove this operation. Undo brings it back.",
    "Close": "Close this window.",
    "OK": "Accept and close.",
    "Save": "Save the changes and close.",
    "Discard": "Close without saving the changes.",
    "Yes": "Go ahead.",
    "No": "Do not do it.",
    "Required: a program does not start unless its feedback input is active":
        "On: the program waits until the machine reports that this output is running.",
    "Keep running in the background": "The job keeps running while you work on something else. KILL stays on screen.",
    "New workflow in a new viewport tab": "Open the file beside the running job, in its own tab.",
    "Dark": "Light text on a dark background.",
    "Light": "Dark text on a light background, easier to read in a bright shop.",
    "Set it up now": "Opens Machine setup when you press Finish.",
    "Later": "Nothing is set up; open Machine > Machine setup when you are ready.",
    "Back": "Go back one page.",
    "Next": "Save this page and go on.",
    "Finish": "Save the answers and start.",
    "I have read this and accept full responsibility": "Needed before the program can start.",
    "Same as last used": "Keep the part zero of the last run.",
    "Set a new home location (opens the machine controls)": "Set the part zero again before the program starts.",
    "I accept full responsibility for resuming this program": "Needed before the program can resume.",
    "Go to line": "Scroll to this line number.",
    "Start again": "Run the test from the first switch.",
    "New machine": "Add a machine to the list.",
    "Flip X arrows": "Swap the left and right jog arrows. The machine's own directions do not change.",
    "Flip Y arrows": "Swap the up and down jog arrows. The machine's own directions do not change.",
    "Spindle may run in reverse (M4)": "Needed for left-hand tools and some taps. Leave off when the collet nut could loosen.",
    "May run in reverse (M4)": "Needed for left-hand tools and some taps. Leave off when the collet nut could loosen.",
    "Probe present": "The machine has a Z probe or touch plate wired to its probe input.",
    "Z probe / touch plate present": "The machine has a Z probe or touch plate wired to its probe input.",
    "Add keep-out zone": "Add a box the tool may never enter, such as a clamp or the dust shoe's reach.",
    "Remove keep-out zone": "Remove the selected zone. The tool may enter that space again.",
    "Save machine": "Store this machine's values.",
    "Workspace is clear": "Tick once clamps, tools and hands are out of the machine's way.",
    "Tailstock": "The machine has a tailstock for long work.",
    "Steady rest": "The machine has a steady rest for long or thin work.",
    "Can turn continuously (turning / wrapping)": "On: the axis may turn without end. Off: it only indexes to an angle.",
    "Homing switches": "The machine finds its position with switches ($H).",
    "The controller switches the spindle (M3 / M5)": "Off: you switch the spindle by hand and are asked to before a program.",
    "Set up soft limits next": "Opens the soft limit setup after this page.",
    "Save to this machine": "Store these values for the loaded machine.",
    "Skip for now": "Asks again the next time this machine connects.",
    "Don't ask again for this machine": "Machine setup stays in the Machine menu.",
    "Zero relative": "Count the relative position from here.",
    "Run move": "Make this move after a confirmation.",
    "Add": "Add an entry to the list.",
    "Save material": "Store this material's values.",
    "Remove bulk first, then 3-axis contour": "Rough the surface in layers before the finishing pass.",
    "Add point": "Add a point to the profile.",
    "Remove point": "Remove the selected point from the profile.",
    "Duplicate": "Make a copy of the selected entry.",
    "Remove": "Remove the selected entry.",
    "Apply size / position": "Use the sizes and position above for the selected entry.",
    "Run preflight": "Open the checks that unlock the machine controls.",
    "Connect": "Open the serial connection to the controller.",
    "Disconnect": "Close the serial connection.",
    "Home": "Run the GRBL homing cycle ($H); the machine moves toward its switches.",
    "Unlock": "Clear a GRBL alarm lock ($X) after the cause has been fixed.",
    "Test connection": "Open the port, wait for the controller's answer and close it again.",
    "Slot": "Draw a slot from its two centers.",
    "Polygon": "Draw a regular polygon from its center.",
    "Centerline": "Draw a construction line for mirroring and centering.",
}

# Action text -> tool tip.
ACTION_TIPS: dict[str, str] = {
    "Save Project (.bcam)": "Save the workspace, geometry and settings to a .bcam file.",
    "Save Project As (.bcam)…": "Save the workspace to a new .bcam file.",
    "Open Project (.bcam)…": "Open a saved .bcam workspace.",
    "CAM Workflows": "Show or hide the CAM workflow tabs.",
    "Machine & Console": "Show or hide the machine controls and console.",
    "Terminal": "Show or hide the bottom terminal.",
    "GitHub Repository": "Open the project's source page in your browser.",
    "Delete": "Delete the selection, layer by layer.",
    "Cancel / back out": "Cancel the current tool or selection.",
    "New sketch / finish sketch": "Start a sketch on the work plane, or finish the active one.",
    "Line": "Draw sketch lines.",
    "Circle (center point)": "Draw a circle from its center.",
    "Rectangle (corner)": "Draw a rectangle from two corners.",
    "Point": "Place sketch points.",
    "Arc (3 point)": "Draw an arc through three points.",
    "Normal to selected": "Look straight at the selected face or curve.",
    "Color-blind friendly axes": "Use a color-blind safe palette for the axes.",
    "Toggle tool tips": "Show or hide tool tips everywhere.",
}


def _label(obj) -> str:
    # "&&" is a literal "&"; a single "&" only marks the mnemonic
    return re.sub("&(&?)", r"\1", obj.text()).strip() if hasattr(obj, "text") else ""


def _needs_tip(obj) -> bool:
    tip = obj.toolTip().strip()
    return not tip or tip.casefold() == _label(obj).casefold()


FIELDS = (QAbstractSpinBox, QComboBox, QLineEdit, QSlider, QPlainTextEdit, QTextEdit, QAbstractItemView)
INTERACTIVE = (QAbstractButton, *FIELDS)


def _part_of_other(widget) -> bool:
    """The editor inside a spin or combo box, a list's scroll corner, a dock's own buttons: no tip of their own."""
    parent = widget.parent()
    while parent is not None and not isinstance(parent, QDialogButtonBox):
        if isinstance(parent, (QAbstractSpinBox, QComboBox, QTabBar)) or type(parent).__name__ in ("QComboBoxPrivateContainer", "QHeaderView"):
            return True
        parent = parent.parent()
    return widget.objectName().startswith("qt_") or type(widget).__name__ in ("QHeaderView", "QTabBar", "QDockWidgetTitleButton", "CloseButton")


def _form_label(layout, child) -> str:
    """The label of ``child`` in a form, also when it shares its row with other fields."""
    for target in [child, *(sub for sub in layout.children() if isinstance(sub, QLayout) and sub.indexOf(child) >= 0)]:
        label = layout.labelForField(target)
        if isinstance(label, QLabel) and label.text().strip():
            return label.text()
    return ""


def field_name(widget) -> str:
    """What a field is called on screen: its form label, the label before it, or its group.

    Layout items (``itemAt``) are not touched: PySide keeps their wrappers after Qt deleted the items, and a later
    object at the same address is then taken for a layout item.
    """
    child, parent = widget, widget.parentWidget()
    for _level in range(3):
        if parent is None:
            break
        layouts = [parent.layout(), *parent.findChildren(QFormLayout)] if parent.layout() is not None else []
        for layout in layouts:
            if isinstance(layout, QFormLayout):
                found = _form_label(layout, child)
                if found:
                    return found
        siblings = [w for w in parent.children() if isinstance(w, QWidget)]
        at = siblings.index(child) if child in siblings else 0
        before = siblings[at - 1] if at else None
        if isinstance(before, QLabel) and 0 < len(before.text().strip()) <= 60:
            return before.text()
        if isinstance(parent, QGroupBox) and parent.title().strip():
            return parent.title()
        child, parent = parent, parent.parentWidget()
    return widget.accessibleName() or (widget.placeholderText() if hasattr(widget, "placeholderText") else "")


def _number(value) -> str:
    return f"{value:g}" if abs(value) < 1e6 else f"{value:.0f}"


def describe_field(widget) -> str:
    """Label, range and unit of a field without a tip of its own."""
    name = re.sub("&(&?)", r"\1", field_name(widget)).strip().rstrip(":")
    if isinstance(widget, QAbstractSpinBox) and hasattr(widget, "minimum"):
        unit = widget.suffix().rstrip() if hasattr(widget, "suffix") else ""
        return f"{name or 'Value'}: {_number(widget.minimum())} to {_number(widget.maximum())}{unit}"
    if isinstance(widget, QSlider):
        return f"{name or 'Value'}: drag to change."
    if isinstance(widget, QComboBox):
        return f"{name}: choose from the list." if name else "Choose from the list."
    if isinstance(widget, QAbstractItemView):
        return f"{name}: select an entry." if name else "Select an entry."
    if isinstance(widget, (QPlainTextEdit, QTextEdit)) and widget.isReadOnly():
        return f"{name}: read only." if name else "Read only: select text to copy it."
    return f"{name}." if name else "Type here."


def tip_for(widget) -> str:
    if isinstance(widget, QAbstractButton):
        label = _label(widget)
        tip = TIPS_BY_TEXT.get(label, "")
        if tip:
            return tip
        group = field_name(widget) if not label else ""
        return group and f"{group}: press to use it."
    return describe_field(widget)


def gate(control, on: bool, why: str = "") -> None:
    """Enable or disable a control; while it is off its tool tip also says why and how to turn it on."""
    if control.toolTip() != control.property("gateTip"):
        control.setProperty("baseTip", control.toolTip())  # someone gave it a new tip
    base = control.property("baseTip") or ""
    why = "" if on else why
    from basicam.localization import tr  # tr() works on whole texts, so each part is translated by itself

    tip = f"{tr(base)}\n{tr(why)}".strip() if why and why not in base else base
    control.setProperty("whyDisabled", why)
    control.setProperty("gateTip", tip)
    if control.toolTip() != tip:
        control.setToolTip(tip)
    control.setEnabled(bool(on))


def disabled_reason(widget) -> str:
    """Why a control is off: its own reason, or that of the page or group it sits in."""
    while widget is not None and not widget.isEnabled():
        why = widget.property("whyDisabled")
        if why:
            return str(why)
        if widget.isWindow():
            break
        widget = widget.parentWidget()
    return ""


def fill_tips(root: QWidget) -> int:
    """Give every interactive control under ``root`` that has no tip one; returns how many were set."""
    count = 0
    for widget in [root, *root.findChildren(QWidget)]:
        if isinstance(widget, INTERACTIVE) and _needs_tip(widget) and not _part_of_other(widget):
            tip = tip_for(widget)
            if tip:
                widget.setToolTip(tip)
                count += 1
    return count


def apply_tooltips(window) -> int:
    """Fill missing tool tips; returns how many were set."""
    count = 0
    for name, tip in TIPS_BY_ATTR.items():
        obj = getattr(window, name, None)
        if isinstance(obj, (QWidget, QAction)) and _needs_tip(obj):
            obj.setToolTip(tip)
            count += 1
    for action in window.findChildren(QAction):
        tip = ACTION_TIPS.get(_label(action))
        if tip and _needs_tip(action):
            action.setToolTip(tip)
            count += 1
    return count + fill_tips(window)


class _TipFilter(QObject):
    """Fills in a dialog's tips when it opens, and those of rows built later."""

    def __init__(self, app, enabled) -> None:
        super().__init__(app)
        self.enabled = enabled

    def eventFilter(self, watched, event) -> bool:  # noqa: N802 (Qt API)
        kind = event.type()
        if kind == QEvent.Type.ToolTip and isinstance(watched, QWidget):
            if not self.enabled():
                return True
            if not watched.isEnabled() and watched.toolTip():
                why = disabled_reason(watched)
                if why and why not in watched.toolTip():
                    QToolTip.showText(event.globalPos(), f"{watched.toolTip()}\n{why}", watched)
                    return True
        if kind == QEvent.Type.Show and isinstance(watched, QWidget):
            if watched.isWindow():
                fill_tips(watched)
            elif isinstance(watched, INTERACTIVE) and _needs_tip(watched) and not _part_of_other(watched):
                tip = tip_for(watched)
                if tip:
                    watched.setToolTip(tip)
        return False


_filter: _TipFilter | None = None


def install(enabled) -> None:
    """One application-wide filter; ``enabled()`` is False while tool tips are switched off."""
    global _filter
    app = QApplication.instance()
    if app is None:
        return
    if _filter is None:
        _filter = _TipFilter(app, enabled)
        app.installEventFilter(_filter)
    _filter.enabled = enabled
