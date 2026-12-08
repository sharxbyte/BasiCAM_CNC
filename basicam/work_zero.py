"""v10 Block 3: machine zero (homed MPos) and part zero (the work offset, G54-G59) kept apart.

No Qt: the commands and arithmetic behind Set part zero, the edge finder and centre finding.
GRBL: WPos = MPos - WCO. ``G10 L20 P<n> X<v>`` makes the *current* position read ``v`` in work
coordinate system n (G54 = P1 ... G59 = P6), so a zero away from the tool is set with
``v = current - target`` (both in machine coordinates) without moving the machine.
"""

from __future__ import annotations

from dataclasses import dataclass, field

WCS_CODES = ("G54", "G55", "G56", "G57", "G58", "G59")


def normalise_wcs(code: str | None) -> str:
    text = str(code or "").strip().upper()
    return text if text in WCS_CODES else "G54"


def wcs_p_number(code: str | None) -> int:
    """G54 -> 1 ... G59 -> 6 (anything else counts as G54)."""
    return WCS_CODES.index(normalise_wcs(code)) + 1


def set_zero_command(axes: str, wcs: str = "G54", values: dict | None = None) -> str:
    """``G10 L20 P<n> X0 Y0``: the current position becomes ``values`` (default 0) on ``axes``."""
    axes = "".join(a for a in "XYZ" if a in str(axes or "").upper())
    if not axes:
        raise ValueError("No axis to zero.")
    values = values or {}
    words = " ".join(f"{a}{_num(values.get(a, 0.0))}" for a in axes)
    return f"G10 L20 P{wcs_p_number(wcs)} {words}"


def _num(value: float) -> str:
    text = f"{float(value):.4f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def work_position(mpos, wco) -> tuple[float, float, float]:
    """The DRO's work position: MPos - WCO."""
    return tuple(float(mpos[i]) - float(wco[i]) for i in range(3))


def contact_edge(contact: float, direction: int, radius: float = 0.0) -> float:
    """Machine coordinate of the edge touched with the tool / probe centre at ``contact`` while moving in
    ``direction`` (+1 / -1): the edge is one radius further along the travel."""
    sign = 1.0 if int(direction) >= 0 else -1.0
    return float(contact) + sign * max(float(radius), 0.0)


@dataclass
class EdgeFinder:
    """Record edge 1 and edge 2 on one axis; the middle becomes the part zero (centre finding)."""

    axis: str = "X"
    radius: float = 0.0  # edge finder or probe tip radius (0 = no compensation)
    edges: list = field(default_factory=list)  # [(contact machine coordinate, direction)]

    def record(self, contact: float, direction: int) -> int:
        """Store a touch; a third touch starts again. Returns how many edges are recorded."""
        if len(self.edges) >= 2:
            self.edges = []
        self.edges.append((float(contact), 1 if int(direction) >= 0 else -1))
        return len(self.edges)

    def clear(self) -> None:
        self.edges = []

    def edge_positions(self) -> list[float]:
        return [contact_edge(c, d, self.radius) for c, d in self.edges]

    def centre(self) -> float | None:
        edges = self.edge_positions()
        return (edges[0] + edges[1]) / 2.0 if len(edges) == 2 else None

    def width(self) -> float | None:
        edges = self.edge_positions()
        return abs(edges[1] - edges[0]) if len(edges) == 2 else None

    def single_edge(self) -> float | None:
        edges = self.edge_positions()
        return edges[0] if len(edges) == 1 else None


def zero_at(axis: str, current_mpos: float, target_mpos: float, wcs: str = "G54") -> str:
    """Make machine coordinate ``target_mpos`` the part zero on ``axis`` without moving."""
    return set_zero_command(axis, wcs, {axis.upper(): float(current_mpos) - float(target_mpos)})
