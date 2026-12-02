"""Which commands, panels and fields apply to the loaded machine (roadmap v3 Block 5).

Options that only some machines can use are hidden, not just disabled, when the loaded machine
cannot use them. A rule is a trait name, "!trait" (the machine must not have it), or a tuple of
rules of which any may match. With no machine loaded the mill / router set shows.
"""

from __future__ import annotations

from basicam.machine_types import LATHE_PROCESSES, TWO_D_PROCESSES

ROTARY_LAYOUTS = ("gantry3_rotary", "table_table5", "head_table5", "lathe_live")
FIVE_AXIS_LAYOUTS = ("table_table5", "head_table5")
LATHE_LAYOUTS = ("lathe2", "lathe_live")
LASER_PROCESSES = ("laser", "rotary_laser", "laser_lathe")

# Commands registered with _add_command (by name).
COMMAND_RULES: dict[str, object] = {
    "laser_test_fire": "laser",
    "rotary_index": "rotary",
    "orient_3p2": "five_axis",
    "nest_parts": ("two_d", "sheet"),
    "turning_setup": "lathe",
    "turning_side_view": "lathe",
    "turning_silhouette": "lathe",
    "chuck_open": "lathe",
    "production_run": "bar_feed",
}
MENU_RULES: dict[str, object] = {"Turning": "lathe"}
# Machine dock tabs (by title).
PANEL_RULES: dict[str, object] = {"Tool table": "changer"}
# Window attributes (widgets) shown only when the rule matches.
WIDGET_RULES: dict[str, object] = {
    "wrap_rotary": "rotary",
    "spindle_toggle_button": "spindle",  # v6: the one Spindle On / Off toggle
    # v4 Block 6: spindle controls for spindle machines; the gated test fire for lasers
    "spindle_rpm": "spindle",
    "spindle_direction": "spindle",
    "spindle_override_down": "spindle",
    "spindle_override_reset": "spindle",
    "spindle_override_up": "spindle",
    "spindle_state_label": "spindle",
    "laser_test_button": "laser",
}
# Never hidden, whatever the machine (KILL, which also stops the spindle / beam, and feed hold).
NEVER_HIDDEN = ("kill_button", "hold_button")

MILL_KINDS = ("Rough", "Finish", "Pocket", "Profile", "Trace", "Drill", "Ream", "Tap", "Engrave")
CUT_KINDS = ("Cut", "Engrave", "Trace")
LATHE_KINDS = ("Face", "Rough turn", "Finish turn", "Groove", "Part off", "Centre drill", "Thread", "Drill")
ALL_KINDS = MILL_KINDS + tuple(k for k in CUT_KINDS + LATHE_KINDS if k not in MILL_KINDS)

TRAIT_NAMES = {
    "mill": "mill or router",
    "two_d": "laser, plasma, waterjet or EDM",
    "laser": "laser",
    "lathe": "lathe",
    "rotary": "rotary axis",
    "five_axis": "5-axis",
    "changer": "tool changer",
    "bar_feed": "bar feeder",
    "sheet": "sheet or plate stock",
    "spindle": "spindle",
}


def machine_traits(machine, stock_kind: str = "") -> set[str]:
    """What the loaded machine (and stock) can do."""
    traits: set[str] = set()
    if str(stock_kind) in ("sheet", "plate"):
        traits.add("sheet")
    if machine is None:
        return traits | {"mill", "spindle"}
    process = str(getattr(machine, "process", "mill") or "mill")
    layout = str(getattr(machine, "layout", "gantry3") or "gantry3")
    if process in ("mill", "mill_turn"):
        traits.add("mill")
    if process in TWO_D_PROCESSES or process == "rotary_laser":
        traits.add("two_d")
    if process in LASER_PROCESSES:
        traits.add("laser")
    if process in LATHE_PROCESSES or layout in LATHE_LAYOUTS:
        traits.add("lathe")
    if layout in ROTARY_LAYOUTS or process == "rotary_laser" or getattr(machine, "rotary_devices", None):
        traits.add("rotary")
    if layout in FIVE_AXIS_LAYOUTS:
        traits.add("five_axis")
    changer = getattr(machine, "tool_changer", None)
    if changer is not None and str(getattr(changer, "kind", "none")) not in ("none", "manual", ""):
        traits.add("changer")
    feed = getattr(machine, "bar_feed", None)
    if feed is not None and str(getattr(feed, "kind", "none")) not in ("none", ""):
        traits.add("bar_feed")
    if "two_d" not in traits or "lathe" in traits:
        traits.add("spindle")
    return traits


def visible(rule, traits: set[str]) -> bool:
    if rule is None:
        return True
    if isinstance(rule, tuple):
        return any(visible(r, traits) for r in rule)
    rule = str(rule)
    if rule.startswith("!"):
        return rule[1:] not in traits
    return rule in traits


def operation_kinds(traits: set[str]) -> list[str]:
    """Operation types the machine can run, in menu order."""
    kinds: list[str] = []
    if "mill" in traits:
        kinds += MILL_KINDS
    if "two_d" in traits:
        kinds += CUT_KINDS
    if "lathe" in traits:
        kinds += LATHE_KINDS
    if not kinds:
        kinds = list(MILL_KINDS)
    ordered = [k for k in ALL_KINDS if k in kinds]
    return ordered


def needs_text(kind: str) -> str:
    """'needs a lathe machine' for an operation the loaded machine cannot run."""
    if kind in LATHE_KINDS and kind not in MILL_KINDS:
        return "needs a lathe machine"
    if kind == "Cut":
        return "needs a laser, plasma, waterjet or EDM machine"
    return "needs a mill or router"


# v5 Block 1: menus follow the Setup / Machine mode. A command that is not listed belongs to both.
# "setup": parts, sketches, operations, setups and G-code generation (hidden in Machine mode).
# "machine": anything that talks to or moves the machine (hidden in Setup mode, which cannot control it).
SETUP_ONLY = ("export_part", "readiness", "export_dxf", "cut", "copy", "paste", "delete", "copy_note", "paste_note",
              "position_part", "work_axes", "assign_tool_surface", "orient_3p2", "rotary_index", "nest_parts",
              "turning_setup", "turning_side_view", "turning_silhouette")
MACHINE_ONLY = ("laser_test_fire", "chuck_open", "production_run", "machine_connect", "machine_ports", "machine_test",
                "machine_reset_connection", "machine_manual", "machine_home", "machine_hold", "machine_resume",
                "machine_soft_limits") + tuple(f"machine_jog_{a}{s}" for a in "xyz" for s in "pm")
COMMAND_MODES: dict[str, str] = {**{name: "setup" for name in SETUP_ONLY}, **{name: "machine" for name in MACHINE_ONLY}}
# sketch commands are generated by prefix: every "sketch_*" command is Setup only
SETUP_PREFIXES = ("sketch_",)
# actions that are not registered commands (attribute names on the window)
ACTION_MODES: dict[str, str] = {"generate_action": "setup", "keyboard_machine_action": "machine",
                                "terminal_collapse_action": "machine"}


def command_mode(name: str) -> str:
    """'setup', 'machine' or 'both' for a registered command."""
    if name in COMMAND_MODES:
        return COMMAND_MODES[name]
    if name.startswith(SETUP_PREFIXES):
        return "setup"
    return "both"


def shown_in_mode(mode_rule: str, ui_mode: str) -> bool:
    """``ui_mode`` is the window's mode key: 'design' (shown as Setup) or 'machine'."""
    if mode_rule == "both":
        return True
    return (mode_rule == "machine") == (ui_mode == "machine")
