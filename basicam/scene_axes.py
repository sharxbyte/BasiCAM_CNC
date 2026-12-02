"""Origin axes that are never covered (v8 Block 1).

The coloured axis lines, their dark halo and the grid lines through the origin lie on the same points. With
equal depths the renderer can draw the halo or the grid over the colour. Each layer gets a coincident-
topology line offset: the grid and the halo are pushed back, the coloured line pulled slightly forward, so
the colour always wins over coincident lines while real solids in front still hide the axes.
"""
from __future__ import annotations

import pyvista as pv

HALO_OFFSET_UNITS = 30.0  # pushed away from the camera (tested: smaller gaps let the grid blend over)
GRID_OFFSET_UNITS = 20.0
AXIS_OFFSET_UNITS = -10.0  # pulled slightly toward the camera (only past coincident lines)


def set_line_offset(actor, units: float) -> None:
    """Shift an actor's lines in depth by ``units`` (VTK relative coincident-topology offset)."""
    if actor is None:
        return
    mapper = actor.GetMapper()
    if mapper is None:
        return
    mapper.SetResolveCoincidentTopologyToPolygonOffset()
    mapper.SetRelativeCoincidentTopologyLineOffsetParameters(0.0, float(units))


def draw_axis_lines(plotter, lengths, colors, outline: str, width: float, prefix: str = "origin-axis") -> list:
    """X / Y / Z from the origin: a dark halo behind each coloured line. Returns the actors."""
    actors = []
    for index, (axis, color) in enumerate(zip("XYZ", colors)):
        end = [0.0, 0.0, 0.0]
        end[index] = float(lengths[index])
        line = pv.Line((0, 0, 0), tuple(end))
        halo = plotter.add_mesh(line, color=outline, line_width=width + 2.0, name=f"{prefix}-halo-{axis}",
                                pickable=False, render=False)
        actor = plotter.add_mesh(line.copy(), color=color, line_width=width, name=f"{prefix}-{axis}",
                                 pickable=False, render=False)
        set_line_offset(halo, HALO_OFFSET_UNITS)
        set_line_offset(actor, AXIS_OFFSET_UNITS)
        for item in (halo, actor):
            if item is not None:
                item.SetPickable(False)
        actors += [halo, actor]
    return actors
