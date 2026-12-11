"""Central colour table.

Rule: red is reserved for the `error`, `keepout` and `kill` tokens. No other default colour (faces,
setup palette, highlights, toolpaths, axes) is in the red hue range.
`color(name)` returns the active colour; `activate(settings)` applies the
light or dark palette (`view/theme`, v4 Block 7), the colour-blind palette and user overrides.
"""

from __future__ import annotations

import colorsys
import re

TOKENS: dict[str, str] = {
    # UI chrome
    "background": "#13191b",
    "panel": "#1c2426",
    "panel_alt": "#222c2e",
    "line": "#344143",
    "text": "#e4e9e5",
    "muted": "#9ba9a4",
    "accent": "#c2df54",
    # viewport
    "viewport_bg": "#161f21",
    "face": "#8a9296",
    "edge": "#9aa7ab",
    "edge_hidden": "#5d6a6d",
    "highlight": "#4cc9f0",
    "selection": "#c2df54",
    "grid": "#405052",
    "grid_label": "#7a8a8c",
    "origin": "#f2f4f3",
    "axis_x": "#ff5252",  # v6: X red, Y green, Z blue (the usual CAD / CNC convention)
    "axis_y": "#3fb950",
    "axis_z": "#4c8dff",
    "toolpath_cut": "#ff9f1c",
    "toolpath_rapid": "#b07cff",
    "sim_marker": "#06d6a0",
    "tool": "#c2df54",
    "reference": "#8c9a9e",
    # states
    "ok": "#3fb950",
    "warning": "#f2c94c",
    "error": "#ff4d4d",
    "keepout": "#ff4d4d",  # jaws, chuck faces, clamps: no-go geometry (red by request)
    "fixture": "#f2c94c",  # v8 Block 7: fixtures, drawn transparent yellow
    "machine_table": "#6b7378",  # v8 Block 7: the machine table (neutral)
    "kill": "#d62828",  # the KILL button: the same red in every palette (v4 Block 3)
    # sketch states
    "sketch_defined": "#e4e9e5",
    "sketch_underdefined": "#f2c94c",
    # v4 Block 7: chrome that was hard-coded in the style sheet, editors and terminal
    "header": "#192123",
    "input": "#141b1d",
    "disabled_text": "#687370",
    "disabled_line": "#30393b",
    "on_accent": "#172019",
    "accent_hover": "#d3eb75",
    "badge_line": "#53633a",
    "selected_row": "#2a3638",
    "gutter": "#1c2426",
    "code_g": "#7fb7ff",
    "code_m": "#c58be8",
    "code_feed": "#e89f54",
    "code_tool": "#5ad2b0",
    "code_mark": "#2a3a20",
    "terminal_command": "#7fb7ff",
    "terminal_response": "#9fd8a8",
    "terminal_text": "#e4e9e5",
    "accent_text": "#c2df54",  # accent used as text colour (must read on the panel colour)
    # v6: DRO, spindle state, selected field, preflight-to-do highlight
    "dro_bg": "#000000",
    "dro_text": "#ffffff",
    "spindle_on": "#3fb950",
    "spindle_off": "#ff5252",
    "focus": "#ffd400",
    "focus_bg": "#3b3500",
    "axis_outline": "#000000",  # v7 Block 8: halo under axis lines and labels
    "triad_label": "#ffffff",  # v11 Block 1: orientation triad letters and their outline
    "triad_label_outline": "#000000",
    # v7 Block 9: one meaning for tool colours everywhere: cutting edge / non-cutting body / shank
    "tool_cutting": "#ff9f1c",
    "tool_body": "#9aa3a6",
    "tool_shank": "#5f686c",
    "vm_envelope": "#5f7f93",  # v11 Block 3: the virtual machine
    "vm_bed": "#4a5459",
    "vm_frame": "#7d8b93",
    "vm_head": "#b8c2c7",
    "vm_aux": "#58a6c7",
    "preflight": "#2e9e44",
    "on_preflight": "#ffffff",
}

# v4 Block 7: the light palette (same token names). Red only for error, keepout and kill.
LIGHT_TOKENS: dict[str, str] = {
    "background": "#f3f5f2",
    "panel": "#ffffff",
    "panel_alt": "#e8ece7",
    "line": "#c3cbc6",
    "text": "#1c2422",
    "muted": "#5d6966",
    "accent": "#8ecdf2",
    "viewport_bg": "#eef1ee",
    "face": "#9aa3a6",
    "edge": "#4f5a5d",
    "edge_hidden": "#a8b1b3",
    "highlight": "#00968f",
    "selection": "#1f7fc4",
    "grid": "#c9d1cd",
    "grid_label": "#6b7775",
    "origin": "#1c2422",
    "axis_x": "#e8000b",  # v7 Block 8: vivid, not darkened (4.2:1 on the light viewport)
    "axis_y": "#009b30",  # 3.2:1
    "axis_z": "#0050ff",  # 5.1:1
    "toolpath_cut": "#e07b00",
    "toolpath_rapid": "#7b4fd6",
    "sim_marker": "#038a6b",
    "tool": "#1f7fc4",
    "reference": "#7c8a8e",
    "ok": "#2f8f3e",
    "warning": "#a87b00",
    "error": "#d63333",
    "keepout": "#d63333",
    "fixture": "#d4a500",
    "machine_table": "#9aa2a7",
    "kill": "#ff1a1a",  # brighter on the light background
    "sketch_defined": "#1c2422",
    "sketch_underdefined": "#a87b00",
    "header": "#e4e9e3",
    "input": "#ffffff",
    "disabled_text": "#9aa4a1",
    "disabled_line": "#d3d9d5",
    "on_accent": "#0b2a3d",
    "accent_hover": "#a9dcf7",
    "badge_line": "#6fb3db",
    "selected_row": "#d9eefb",
    "gutter": "#e8ece7",
    "code_g": "#1f5fbf",
    "code_m": "#7b3fa8",
    "code_feed": "#b35c00",
    "code_tool": "#0b7f66",
    "code_mark": "#d9eefb",
    "terminal_command": "#000000",
    "terminal_response": "#000000",
    "terminal_text": "#000000",  # console text is black in light mode
    "accent_text": "#14659e",
    "dro_bg": "#ffffff",
    "dro_text": "#000000",
    "spindle_on": "#2e7d32",
    "spindle_off": "#d32f2f",
    "focus": "#c9a400",
    "focus_bg": "#fff3b0",
    "axis_outline": "#111111",
    "triad_label": "#000000",
    "triad_label_outline": "#ffffff",
    "tool_cutting": "#d35400",
    "tool_body": "#8c959b",
    "tool_shank": "#4f575e",
    "vm_envelope": "#6f8ea3",  # v11 Block 3: the virtual machine
    "vm_bed": "#b9c1c6",
    "vm_frame": "#8b979e",
    "vm_head": "#5d6a72",
    "vm_aux": "#2f7fa3",
    "preflight": "#2e7d32",
    "on_preflight": "#ffffff",
}
# Colour-blind light variant: Okabe-Ito, with the yellow replaced where it would vanish on white.
COLORBLIND_LIGHT_TOKENS: dict[str, str] = {
    "selection": "#0072B2",
    "warning": "#8a6d00",
    "sketch_underdefined": "#8a6d00",
    "accent": "#0072B2",
    "accent_hover": "#1683c4",
    "on_accent": "#ffffff",
    "accent_text": "#0072B2",
}
THEMES = ("dark", "light")

COLORBLIND_TOKENS: dict[str, str] = {
    # Okabe-Ito palette
    "axis_x": "#E69F00",
    "axis_y": "#0072B2",
    "axis_z": "#CC79A7",
    "highlight": "#56B4E9",
    "selection": "#F0E442",
    "toolpath_cut": "#E69F00",
    "toolpath_rapid": "#56B4E9",
    "sim_marker": "#009E73",
    "ok": "#009E73",
    "warning": "#F0E442",
    "error": "#D55E00",
    "keepout": "#D55E00",
    "fixture": "#F0E442",
    "sketch_underdefined": "#F0E442",
    "accent": "#F0E442",
    "accent_text": "#F0E442",
    "tool": "#56B4E9",
}

SETUP_PALETTE_DEFAULT: tuple[str, ...] = ("#c2df54", "#68b5e8", "#e89f54", "#c58be8", "#5ad2b0", "#d6b58a")
SETUP_PALETTE_COLORBLIND: tuple[str, ...] = ("#E69F00", "#56B4E9", "#009E73", "#F0E442", "#0072B2", "#CC79A7")
# v7 Block 9: light mode: strong, saturated, at least 3:1 on white, no yellow-green and no red
SETUP_PALETTE_LIGHT: tuple[str, ...] = ("#1f6fd1", "#d35400", "#7b3fc4", "#00796b", "#b0186a", "#8d5a2b")
SETUP_PALETTE_COLORBLIND_LIGHT: tuple[str, ...] = ("#0072B2", "#B35C00", "#A0407A", "#007A5A", "#5B3A9A", "#7A5F00")
KNOWN_SETUP_PALETTES = (SETUP_PALETTE_DEFAULT, SETUP_PALETTE_COLORBLIND, SETUP_PALETTE_LIGHT,
                        SETUP_PALETTE_COLORBLIND_LIGHT)


def setup_palette_index(hex_color: str) -> int | None:
    """Slot of a palette colour in any of BasiCAM's setup palettes (None: the owner picked it)."""
    value = str(hex_color or "").lower()
    for palette_ in KNOWN_SETUP_PALETTES:
        lowered = [c.lower() for c in palette_]
        if value in lowered:
            return lowered.index(value)
    return None


def setup_palette_for(mode: str, vision: str) -> tuple[str, ...]:
    if mode == "light":
        return SETUP_PALETTE_LIGHT if vision == "normal" else SETUP_PALETTE_COLORBLIND_LIGHT
    return SETUP_PALETTE_DEFAULT if vision == "normal" else SETUP_PALETTE_COLORBLIND

# the only tokens that may be red: errors, keep-outs, KILL, and (owner, v6) the X axis and spindle-off outline
ERROR_TOKENS = frozenset({"error", "keepout", "kill", "axis_x", "spindle_off"})
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")

ACTIVE: dict[str, str] = dict(TOKENS)
ACTIVE_SETUP_PALETTE: list[str] = list(SETUP_PALETTE_DEFAULT)


def is_red(hex_color: str) -> bool:
    """True if the colour is in the red hue range (hue <= 15 or >= 340 deg, saturated, not dark)."""
    value = hex_color.lstrip("#")
    r, g, b = (int(value[i : i + 2], 16) / 255.0 for i in (0, 2, 4))
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    hue = h * 360.0
    return (hue <= 15.0 or hue >= 340.0) and s >= 0.35 and v >= 0.35


def colorblind_variant(tokens: dict[str, str] | None = None, mode: str = "dark") -> dict[str, str]:
    result = dict(tokens or (LIGHT_TOKENS if mode == "light" else TOKENS))
    result.update(COLORBLIND_TOKENS)
    if mode == "light":
        result.update(COLORBLIND_LIGHT_TOKENS)
    return result


# ---------------------------------------------------------------- accessibility (v6 Block 4)
VISION_MODES = ("normal", "deuteranopia", "protanopia")
VISION_LABELS = {"normal": "Normal", "deuteranopia": "Deuteranopia (red-green, most common)",
                 "protanopia": "Protanopia (red-green, red weak)"}
# Deuteranopia: the Okabe-Ito palette above (COLORBLIND_TOKENS), plus the v6 state colours.
DEUTERANOPIA_EXTRA = {"axis_x": "#ffa31a", "axis_y": "#4db8ff", "axis_z": "#e070c0",  # v7 Block 8: brighter
                      "spindle_on": "#56B4E9", "spindle_off": "#E69F00", "preflight": "#0072B2"}
DEUTERANOPIA_LIGHT_EXTRA = {"axis_x": "#d95f00", "axis_y": "#0066ff", "axis_z": "#cc0099",  # vivid + dark outline
                            "spindle_on": "#0066ff", "spindle_off": "#d95f00", "preflight": "#0060A0"}
# Protanopia (reds look dark): amber / blue / magenta axes (IBM colour-blind safe set), orange errors.
PROTANOPIA_TOKENS: dict[str, str] = {
    "axis_x": "#ffbb22",  # v7 Block 8: brighter
    "axis_y": "#7aa0ff",
    "axis_z": "#ff4da6",
    "highlight": "#785EF0",
    "selection": "#FFB000",
    "toolpath_cut": "#FE6100",
    "toolpath_rapid": "#648FFF",
    "sim_marker": "#785EF0",
    "ok": "#648FFF",
    "warning": "#FFB000",
    "error": "#FE6100",
    "keepout": "#FE6100",
    "sketch_underdefined": "#FFB000",
    "accent": "#FFB000",
    "accent_text": "#FFB000",
    "tool": "#648FFF",
    "spindle_on": "#648FFF",
    "spindle_off": "#FE6100",
    "preflight": "#3A63D8",
}
PROTANOPIA_LIGHT_TOKENS: dict[str, str] = {
    "axis_x": "#b87d00",  # v7 Block 8: vivid + dark outline (each at least 3:1 after simulation)
    "axis_y": "#2a5cff",
    "axis_z": "#d4008a",
    "selection": "#3A63D8",
    "warning": "#8a6d00",
    "sketch_underdefined": "#8a6d00",
    "accent": "#3A63D8",
    "accent_hover": "#5079E0",
    "on_accent": "#ffffff",
    "accent_text": "#3A63D8",
    "ok": "#3A63D8",
    "spindle_on": "#3A63D8",
    "spindle_off": "#C24A00",
    "error": "#C24A00",
    "keepout": "#C24A00",
    "preflight": "#3A63D8",
}
# chrome tokens brightness / contrast act on (not the semantic colours, not the DRO's black / white)
CHROME_TOKENS = ("background", "panel", "panel_alt", "line", "text", "muted", "header", "input", "disabled_text",
                 "disabled_line", "selected_row", "gutter", "viewport_bg", "grid", "grid_label", "terminal_text")
BASE_FONT_PX = 13
LARGE_FONT_PX = 16
FONT: dict[str, float] = {"scale": 1.0}


def vision_mode(settings=None) -> str:
    """access/vision; the old view/colorblind_axes switch means Deuteranopia."""
    if settings is None:
        return "normal"
    value = str(settings.value("access/vision", "") or "").strip().lower()
    if value in VISION_MODES:
        return value
    return "deuteranopia" if _as_bool(settings.value("view/colorblind_axes", False)) else "normal"


def vision_variant(tokens: dict[str, str], vision: str, mode: str) -> dict[str, str]:
    if vision == "deuteranopia":
        result = colorblind_variant(tokens, mode)
        result.update(DEUTERANOPIA_EXTRA)
        if mode == "light":
            result.update(DEUTERANOPIA_LIGHT_EXTRA)
        return result
    if vision == "protanopia":
        result = dict(tokens)
        result.update(PROTANOPIA_TOKENS)
        if mode == "light":
            result.update(PROTANOPIA_LIGHT_TOKENS)
        return result
    return dict(tokens)


def _int_setting(settings, key: str, default: int = 0) -> int:
    try:
        return int(float(settings.value(key, default))) if settings is not None else default
    except (TypeError, ValueError):
        return default


def adjust(hex_color: str, brightness: int, contrast: int) -> str:
    """Brightness (-50..50) shifts lightness; contrast (-50..50) pushes lightness away from (or toward) mid grey."""
    value = hex_color.lstrip("#")
    r, g, b = (int(value[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    h, lightness, s = colorsys.rgb_to_hls(r, g, b)
    lightness = 0.5 + (lightness - 0.5) * (1.0 + max(-50, min(50, contrast)) / 100.0)
    lightness += max(-50, min(50, brightness)) / 100.0 * 0.3
    lightness = max(0.0, min(1.0, lightness))
    r, g, b = colorsys.hls_to_rgb(h, lightness, s)
    return "#" + "".join(f"{round(c * 255):02x}" for c in (r, g, b))


def apply_brightness_contrast(tokens: dict[str, str], brightness: int, contrast: int) -> dict[str, str]:
    if not brightness and not contrast:
        return tokens
    result = dict(tokens)
    for key in CHROME_TOKENS:
        if key in result:
            result[key] = adjust(result[key], brightness, contrast)
    return result


def font_px(base: float) -> int:
    """A font size scaled by the Large text setting."""
    return int(round(base * FONT["scale"]))


def theme_mode(settings=None) -> str:
    """'dark' (default) or 'light' (v4 Block 7, settings key view/theme)."""
    value = str(settings.value("view/theme", "dark") if settings is not None else "dark").strip().lower()
    return value if value in THEMES else "dark"


def load_overrides(settings) -> dict[str, str]:
    """User colour overrides from QSettings `colors/<token>`; red is refused except for `error`."""
    overrides: dict[str, str] = {}
    if settings is None:
        return overrides
    for key in TOKENS:
        raw = settings.value(f"colors/{key}", "")
        text = str(raw or "").strip()
        if not _HEX.match(text):
            continue
        if key not in ERROR_TOKENS and is_red(text):
            continue
        overrides[key] = text
    return overrides


def palette(settings=None, colorblind: bool | None = None, mode: str | None = None,
            vision: str | None = None) -> dict[str, str]:
    """The active colours: theme (dark / light), colour-vision mode, brightness and contrast (v6 Block 4).
    ``colorblind=True`` is the older switch and means Deuteranopia."""
    if vision is None:
        vision = "deuteranopia" if colorblind else ("normal" if colorblind is False else vision_mode(settings))
    mode = mode or theme_mode(settings)
    base_tokens = LIGHT_TOKENS if mode == "light" else TOKENS
    base = vision_variant(base_tokens, vision, mode)
    if mode == "dark":
        base.update(load_overrides(settings))  # colour overrides are made against the dark palette
    return apply_brightness_contrast(base, _int_setting(settings, "access/brightness"),
                                     _int_setting(settings, "access/contrast"))


def activate(settings=None, colorblind: bool | None = None, mode: str | None = None) -> dict[str, str]:
    ACTIVE.clear()
    vision = "deuteranopia" if colorblind else ("normal" if colorblind is False else vision_mode(settings))
    ACTIVE.update(palette(settings, mode=mode, vision=vision))
    ACTIVE_SETUP_PALETTE[:] = list(setup_palette_for(mode or theme_mode(settings), vision))
    FONT["scale"] = LARGE_FONT_PX / BASE_FONT_PX if (settings is not None and
                                                    _as_bool(settings.value("access/large_text", False))) else 1.0
    _sync_legacy()
    return ACTIVE


def color(name: str) -> str:
    return ACTIVE.get(name, TOKENS.get(name, "#ffffff"))


def _as_bool(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


# Legacy dict used by the stylesheet and older code; kept in sync with ACTIVE.
COLORS: dict[str, str] = {}


def _sync_legacy() -> None:
    COLORS.clear()
    COLORS.update(
        {
            "background": ACTIVE["background"],
            "panel": ACTIVE["panel"],
            "panel_alt": ACTIVE["panel_alt"],
            "line": ACTIVE["line"],
            "text": ACTIVE["text"],
            "muted": ACTIVE["muted"],
            "accent": ACTIVE["accent"],
            "warning": ACTIVE["warning"],
            "red": ACTIVE["error"],
            "error": ACTIVE["error"],
            **{key: ACTIVE[key] for key in ("header", "input", "disabled_text", "disabled_line", "on_accent",
                                            "accent_hover", "badge_line", "selected_row", "accent_text",
                                            "terminal_text", "focus", "focus_bg", "preflight", "on_preflight")},
        }
    )


_sync_legacy()
