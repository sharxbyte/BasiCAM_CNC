"""Outlined X / Y / Z labels for the orientation triad (v11 Block 1).

VTK's camera orientation widget can only shadow its letters. Its own letters are blanked and each one is
drawn as a bold fill over copies offset all round by the outline width, which gives a crisp even outline.
The letters live in the widget's own renderer and follow the main camera.
"""
from __future__ import annotations

import math

import numpy as np
from vtkmodules.vtkRenderingCore import vtkTextActor

HANDLE_RADIUS = 0.8  # where the widget draws its round handles, in its own units
_DIRECTIONS = 16


class TriadLabels:
    def __init__(self, widget, parent_renderer) -> None:
        self.widget = widget
        self.parent_renderer = parent_renderer
        self.renderer = widget.GetDefaultRenderer()
        self.fills: dict[str, vtkTextActor] = {}
        self.outlines: dict[str, list[vtkTextActor]] = {}
        rep = widget.GetRepresentation()
        for setter in (rep.SetXPlusLabelText, rep.SetYPlusLabelText, rep.SetZPlusLabelText,
                       rep.SetXMinusLabelText, rep.SetYMinusLabelText, rep.SetZMinusLabelText):
            setter(" ")  # an empty string makes VTK complain about a texture without pixels
        for axis in "XYZ":
            outline = [self._actor(axis, 2) for _ in range(_DIRECTIONS)]
            fill = self._actor(axis, 3)
            for actor in outline:  # placed relative to the fill, in pixels
                coordinate = actor.GetPositionCoordinate()
                coordinate.SetCoordinateSystemToViewport()
                coordinate.SetReferenceCoordinate(fill.GetPositionCoordinate())
            self.outlines[axis], self.fills[axis] = outline, fill
            for actor in (*outline, fill):
                self.renderer.AddViewProp(actor)
        self._observer = parent_renderer.AddObserver("StartEvent", lambda *_a: self.update())

    @staticmethod
    def _actor(text: str, layer: int) -> vtkTextActor:
        actor = vtkTextActor()
        actor.SetInput(text)
        actor.SetLayerNumber(layer)
        actor.GetPositionCoordinate().SetCoordinateSystemToWorld()
        prop = actor.GetTextProperty()
        prop.SetFontFamilyToArial()
        prop.SetBold(True)
        prop.SetShadow(False)
        prop.SetJustificationToCentered()
        prop.SetVerticalJustificationToCentered()
        actor.PickableOff()
        return actor

    def style(self, fill_rgb, outline_rgb, font_px: int, outline_px: float = 2.0) -> None:
        for axis, fill in self.fills.items():
            fill.GetTextProperty().SetColor(*fill_rgb)
            fill.GetTextProperty().SetFontSize(int(font_px))
            for index, actor in enumerate(self.outlines[axis]):
                angle = 2.0 * math.pi * index / _DIRECTIONS
                actor.SetPosition(outline_px * math.cos(angle), outline_px * math.sin(angle))
                actor.GetTextProperty().SetColor(*outline_rgb)
                actor.GetTextProperty().SetFontSize(int(font_px))
        self.update()

    def update(self) -> None:
        """Each letter on its handle; a letter behind a nearer handle is hidden, like the handle itself."""
        matrix = self.parent_renderer.GetActiveCamera().GetViewTransformMatrix()
        rotation = np.array([[matrix.GetElement(r, c) for c in range(3)] for r in range(3)])
        places = {axis: HANDLE_RADIUS * rotation[:, i] for i, axis in enumerate("XYZ")}
        handles = [sign * place for place in places.values() for sign in (1.0, -1.0)]
        for axis, place in places.items():
            covered = any(other[2] > place[2] + 1e-6 and math.hypot(other[0] - place[0], other[1] - place[1]) < 0.25
                          for other in handles)
            self.fills[axis].GetPositionCoordinate().SetValue(*map(float, place))
            for actor in (*self.outlines[axis], self.fills[axis]):
                actor.SetVisibility(not covered)


__all__ = ["TriadLabels"]
