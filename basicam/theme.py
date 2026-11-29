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
    "axis_x": "#f28c28",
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
    "axis_x": "#d9730d",
    "axis_y": "#2f8f3e",
    "axis_z": "#2f6fd6",
    "toolpath_cut": "#e07b00",
    "toolpath_rapid": "#7b4fd6",
    "sim_marker": "#038a6b",
    "tool": "#1f7fc4",
    "reference": "#7c8a8e",
    "ok": "#2f8f3e",
    "warning": "#a87b00",
    "error": "#d63333",
    "keepout": "#d63333",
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
    "sketch_underdefined": "#F0E442",
    "accent": "#F0E442",
    "accent_text": "#F0E442",
    "tool": "#56B4E9",
}

SETUP_PALETTE_DEFAULT: tuple[str, ...] = ("#c2df54", "#68b5e8", "#e89f54", "#c58be8", "#5ad2b0", "#d6b58a")
SETUP_PALETTE_COLORBLIND: tuple[str, ...] = ("#E69F00", "#56B4E9", "#009E73", "#F0E442", "#0072B2", "#CC79A7")

ERROR_TOKENS = frozenset({"error", "keepout", "kill"})  # the only tokens that may be red (errors, keep-outs, KILL)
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


def palette(settings=None, colorblind: bool | None = None, mode: str | None = None) -> dict[str, str]:
    if colorblind is None:
        colorblind = bool(settings is not None and _as_bool(settings.value("view/colorblind_axes", False)))
    mode = mode or theme_mode(settings)
    base_tokens = LIGHT_TOKENS if mode == "light" else TOKENS
    base = colorblind_variant(base_tokens, mode) if colorblind else dict(base_tokens)
    if mode == "dark":
        base.update(load_overrides(settings))  # colour overrides are made against the dark palette
    return base


def activate(settings=None, colorblind: bool | None = None, mode: str | None = None) -> dict[str, str]:
    ACTIVE.clear()
    ACTIVE.update(palette(settings, colorblind, mode))
    if colorblind is None:
        colorblind = bool(settings is not None and _as_bool(settings.value("view/colorblind_axes", False)))
    ACTIVE_SETUP_PALETTE[:] = list(SETUP_PALETTE_COLORBLIND if colorblind else SETUP_PALETTE_DEFAULT)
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
                                            "terminal_text")},
        }
    )


_sync_legacy()
