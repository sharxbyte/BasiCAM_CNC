"""Colour-vision helpers (v7 Block 8): simulate deuteranopia / protanopia (Machado, Oliveira and Fernandes
2009, severity 1.0), CIE76 colour difference and WCAG contrast. Used to check that the axis colours stay
apart and readable for each colour-vision mode."""
from __future__ import annotations

import numpy as np

MACHADO = {
    "protanopia": np.array([[0.152286, 1.052583, -0.204868],
                            [0.114503, 0.786281, 0.099216],
                            [-0.003882, -0.048116, 1.051998]]),
    "deuteranopia": np.array([[0.367322, 0.860646, -0.227968],
                              [0.280085, 0.672501, 0.047413],
                              [-0.011820, 0.042940, 0.968881]]),
}


def _rgb(hex_color: str) -> np.ndarray:
    value = hex_color.lstrip("#")
    return np.array([int(value[i:i + 2], 16) / 255.0 for i in (0, 2, 4)])


def _to_linear(c: np.ndarray) -> np.ndarray:
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _to_srgb(c: np.ndarray) -> np.ndarray:
    c = np.clip(c, 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)


def simulate(hex_color: str, vision: str) -> str:
    """How ``hex_color`` looks with ``vision`` ("normal", "deuteranopia" or "protanopia")."""
    if vision not in MACHADO:
        return hex_color
    linear = MACHADO[vision] @ _to_linear(_rgb(hex_color))
    srgb = _to_srgb(linear)
    return "#" + "".join(f"{round(float(v) * 255):02x}" for v in srgb)


def _lab(hex_color: str) -> np.ndarray:
    r, g, b = _to_linear(_rgb(hex_color))
    x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047
    y = 0.2126 * r + 0.7152 * g + 0.0722 * b
    z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883

    def f(t):
        return t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116

    fx, fy, fz = f(x), f(y), f(z)
    return np.array([116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)])


def delta_e(a: str, b: str) -> float:
    return float(np.linalg.norm(_lab(a) - _lab(b)))


def luminance(hex_color: str) -> float:
    r, g, b = _to_linear(_rgb(hex_color))
    return float(0.2126 * r + 0.7152 * g + 0.0722 * b)


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)
