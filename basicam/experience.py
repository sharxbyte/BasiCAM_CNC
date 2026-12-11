"""Experience modes (v12 Block 3): Beginner, Standard and Advanced. No Qt here.

Beginner shows the few operations a first job needs and slower feeds; Standard shows everything the machine
supports; Advanced lets the safety overrides be switched on without a warning each, after one warning when
the mode itself is chosen. Nothing here can switch off hard limits, keep-out zones, the undercut Z lockout or
the check for under-defined sketches.
"""
from __future__ import annotations

BEGINNER, STANDARD, ADVANCED = MODES = ("beginner", "standard", "advanced")
LABELS = {BEGINNER: "Beginner", STANDARD: "Standard", ADVANCED: "Advanced"}
ABOUT = {
    BEGINNER: "Profile, Pocket, Drill, Engrave and Text with slower feeds and a step-by-step guide. Every warning is "
              "shown and the safety overrides stay off.",
    STANDARD: "Everything your machine supports. Each safety override starts off and has its own warning.",
    ADVANCED: "As Standard, and the safety overrides can be switched on without a warning for each.",
}
ADVANCED_WARNING = (
    "Advanced mode lets you switch on overrides without a warning for each: speeds above 200 %, G-code for oversize "
    "parts, released soft limits, laser test fire and edited G-code. A mistake with these can break tools, damage "
    "the machine or injure someone.\n\nHard limits, keep-out zones, collision alarms and the check for "
    "under-defined sketches stay on. Switch to Advanced?"
)

BEGINNER_KINDS = ("Profile", "Pocket", "Drill", "Engrave")
# Commands a first job does not need. The machine-type rules (ui_visibility) still apply to the rest.
BEGINNER_HIDDEN_COMMANDS = frozenset({
    "advanced_gcode", "advanced_settings", "orient_3p2", "rotary_index", "nest_parts", "turning_setup", "turning_side_view",
    "turning_silhouette", "chuck_open", "production_run", "laser_test_fire", "work_axes", "assign_tool_surface",
})
BEGINNER_HIDDEN_WIDGETS = ("wrap_rotary", "advanced_editor_button")
BEGINNER_HIDDEN_PANELS = frozenset({"Tool table"})
# A beginner on a mill or router sees the mill only. Other machines keep what they need to work at all.
BEGINNER_HIDDEN_TRAITS = frozenset({"rotary", "five_axis", "lathe", "laser", "two_d", "changer", "bar_feed"})
BEGINNER_FEED = 0.6  # times the recommended feed and pass depth


def beginner_traits(traits: set[str]) -> set[str]:
    return set(traits) - BEGINNER_HIDDEN_TRAITS if "mill" in traits else set(traits)


def beginner_kinds(kinds: list[str]) -> list[str]:
    """The machine's operations a beginner sees; all of them when none of the simple ones fits (a lathe)."""
    if "Cut" in kinds and "Pocket" not in kinds:  # laser, plasma, waterjet
        return [k for k in kinds if k in ("Cut", "Engrave")]
    simple = [k for k in BEGINNER_KINDS if k in kinds]
    return simple if len(simple) > 1 else list(kinds)


def feed_factor(mode: str) -> float:
    return BEGINNER_FEED if mode == BEGINNER else 1.0


# ---------------------------------------------------------------- step-by-step guide
STEPS = (
    ("shape", "1. Get a shape", "Import a part, draw a sketch, or add text."),
    ("cut", "2. Tool and depth", "Pick what to cut, the tool and the end depth, then add the operation."),
    ("preview", "3. Preview", "Show the toolpath and check it against the part and the clamps."),
    ("run", "4. Connect and run", "Connect the machine, complete the preflight, set the part zero, then start."),
)


def current_step(has_shape: bool, has_operations: bool, previewed: bool) -> str:
    if not has_shape:
        return "shape"
    if not has_operations:
        return "cut"
    return "run" if previewed else "preview"
