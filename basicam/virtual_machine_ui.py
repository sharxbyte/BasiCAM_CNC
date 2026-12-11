"""The window's side of the virtual machine: toggle, actors, playback and collision colours (v11 Block 3)."""
from __future__ import annotations

import math

import numpy as np
import pyvista as pv
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QCheckBox

from basicam.theme import color as theme_color
from basicam.tooling import create_tool_mesh
from basicam.virtual_machine import advance, body_position, machine_bodies, point_on, view_point, workpiece_matrix

WORKPIECE_ACTORS = ("part-surface-", "part-edges-", "stock-outline-", "rotary-body-", "vm-rotary", "vm-trunnion")


class VirtualMachineMixin:
    VM_KEY = "view/virtual_machine"

    # --- toggle ---------------------------------------------------------------------------
    def _vm_on(self) -> bool:
        return bool(self.settings.value(self.VM_KEY, False, type=bool))

    def _new_vm_checkbox(self) -> QCheckBox:
        box = QCheckBox("Virtual machine")
        box.setChecked(self._vm_on())
        box.setToolTip("Show the loaded machine around the part: bed, frame, spindle, holder and cutter follow the simulation "
                       "(or the keyboard's ghost tool). Anything the cutter or holder would hit turns red.")
        box.toggled.connect(self.set_virtual_machine)
        self.vm_checkbox = box
        return box

    def _new_vm_action(self) -> QAction:
        action = QAction("Virtual machine", self)
        action.setCheckable(True)
        action.setChecked(self._vm_on())
        action.toggled.connect(self.set_virtual_machine)
        self.vm_action = action
        return action

    def set_virtual_machine(self, on: bool) -> None:
        self.settings.setValue(self.VM_KEY, bool(on))
        for control in (getattr(self, "vm_checkbox", None), getattr(self, "vm_action", None)):
            if control is not None and control.isChecked() != bool(on):
                control.blockSignals(True)
                control.setChecked(bool(on))
                control.blockSignals(False)
        self._sim_timer.setInterval(40 if on else 120)
        self._refresh_scene(reset_camera=False)

    # --- pose -----------------------------------------------------------------------------
    def _vm_segments(self) -> list:
        return list(getattr(getattr(self, "toolpath_player", None), "segments", []) or [])

    def _vm_pose(self) -> tuple[tuple, dict]:
        """(tool tip in the view, metadata): the keyboard's ghost, else the simulation, else parked above."""
        ghost = getattr(self, "ghost_tool_pose", None)
        segments = self._vm_segments()
        if self._vm_ghost_leads():
            return tuple(float(v) for v in ghost), {}
        if segments:
            segment = segments[min(self.toolpath_player.current_index, len(segments) - 1)]
            along = getattr(self, "_vm_along", None)
            point = segment.end if along is None else point_on(segment, along)
            return view_point(point, segment.metadata), dict(segment.metadata or {})
        tops = [float(p.mesh.bounds[5]) for p in self.parts if p.mesh is not None and p.mesh.n_points]
        return (0.0, 0.0, max(tops, default=0.0) + float(getattr(self.active_setup, "safe_z_mm", 5.0))), {}

    def _vm_take_lead(self, along: float | None) -> None:
        """The simulation was started or stepped: it leads until the keyboard moves the ghost tool again.
        ``along``: mm travelled on the current segment (None: at its end)."""
        self._vm_along = along
        self._vm_old_ghost = getattr(self, "ghost_tool_pose", None)

    def _vm_ghost_leads(self) -> bool:
        ghost = getattr(self, "ghost_tool_pose", None)
        return ghost is not None and (not self._vm_segments() or ghost != getattr(self, "_vm_old_ghost", None))

    def _vm_tool(self, metadata: dict):
        name = str(metadata.get("tool", "") or "")
        if name:
            found = next((t for t in self.tools if t.name == name), None)
            if found is not None:
                return found
        index = self.tool_name.currentIndex() if hasattr(self, "tool_name") else -1
        return self.tools[index] if 0 <= index < len(self.tools) else None

    # --- drawing --------------------------------------------------------------------------
    def _draw_virtual_machine(self) -> None:
        """All bodies of the machine, once per scene rebuild; ``_move_virtual_machine`` then only places them."""
        self._vm_bodies = []
        self._vm_actors = {}
        self._vm_hit = None
        if not self._vm_on() or not hasattr(self, "tools"):
            return
        tip, metadata = self._vm_pose()
        tool = self._vm_tool(metadata)
        mesh = None
        if tool is not None:
            try:
                mesh = create_tool_mesh(tool, 24)
            except (ValueError, TypeError, AttributeError):
                mesh = None
        stick_out = float(getattr(tool, "stick_out_mm", 25.0) or 25.0) if tool is not None else 25.0
        holder = (float(getattr(tool, "holder_diameter_mm", 0.0) or 0.0), float(getattr(tool, "holder_length_mm", 0.0) or 0.0))
        zero = self._machine_zero_scene()
        bounds = [np.asarray(p.mesh.bounds) for p in self.parts if p.mesh is not None and p.mesh.n_points]
        extent = None
        if bounds:
            stacked = np.vstack(bounds)
            extent = tuple(v for i in range(3) for v in (stacked[:, 2 * i].min() - zero[i], stacked[:, 2 * i + 1].max() - zero[i]))
        bodies = machine_bodies(getattr(self, "current_machine", None), mesh, stick_out, holder, self._machine_aux_kinds(),
                                self._table_spec(), extent)
        for body in bodies:
            name = f"vm-{body.name.replace(' ', '-')}"
            actor = self.plotter.add_mesh(body.mesh, color=theme_color(body.color), opacity=body.opacity, name=name,
                                          style="wireframe" if body.wire else None, line_width=1.5 if body.wire else None,
                                          lighting=not body.wire, pickable=False, render=False, reset_camera=False)
            self._vm_actors[body.name] = actor
        self._vm_bodies = bodies
        self._vm_tool_name = getattr(tool, "name", "")
        self._move_virtual_machine(render=False)

    def _move_virtual_machine(self, render: bool = True) -> None:
        """Place the bodies for the current pose, turn the workpiece, and colour what collides."""
        if not getattr(self, "_vm_bodies", None):
            return
        tip, metadata = self._vm_pose()
        tool = self._vm_tool(metadata)
        if getattr(tool, "name", "") != self._vm_tool_name:  # tool change: another cutter and holder
            self._refresh_scene(reset_camera=False)
            return
        zero = self._machine_zero_scene()
        for body in self._vm_bodies:
            self._vm_actors[body.name].SetPosition(*body_position(body, tip, zero))
        self._turn_workpiece(metadata.get("rotary"))
        self._show_vm_collisions(self._vm_violations(tip, metadata, tool))
        if render:
            self.plotter.render()

    def _turn_workpiece(self, rotary: dict | None) -> None:
        matrix = workpiece_matrix(getattr(self, "current_machine", None), rotary)
        if getattr(self, "_vm_turned", False) or rotary:
            for name, actor in self.plotter.renderer.actors.items():
                if str(name).startswith(WORKPIECE_ACTORS) and "Tailstock" not in str(name):
                    actor.user_matrix = matrix
        self._vm_turned = bool(rotary)

    # --- collisions -----------------------------------------------------------------------
    def _vm_violations(self, tip, metadata: dict, tool) -> list:
        """The motion guard's own rules at this tip: keep-outs, table, clamps, fixtures and end stops."""
        from basicam.cam_features import GrblModalState
        from basicam.motion_guard import ViolationKind, check_move

        if metadata.get("lathe"):
            return []
        segments = self._vm_segments()
        kind = "cut"
        if segments and not self._vm_ghost_leads():
            kind = segments[min(self.toolpath_player.current_index, len(segments) - 1)].kind
        motion = "G0" if kind in ("rapid", "retract") else "G1"
        at = tuple(float(v) for v in np.asarray(tip, dtype=float) + self._wco())
        placed = self.motion_guard.work_offset_known() or self.planned_part_zero() is not None
        found = check_move(self.current_machine if placed else None, tool, at, at, GrblModalState(motion=motion),
                           obstacles=self.motion_guard.obstacles(), release_allowed=True)
        return [v for v in found if v.kind is not ViolationKind.SOFT]

    def _show_vm_collisions(self, violations: list) -> None:
        key = tuple(sorted(v.message for v in violations))
        if key == self._vm_hit:
            return
        self._vm_hit = key
        hit = bool(violations)
        for body in self._vm_bodies:
            if body.tool:
                self._vm_actors[body.name].prop.color = theme_color("keepout" if hit else body.color)
        envelope = self._vm_actors.get("envelope")
        if envelope is not None:
            envelope.prop.color = theme_color("keepout" if any(v.axis for v in violations) else "vm_envelope")
        zero = self._machine_zero_scene()
        boxes = []
        obstacles = self.motion_guard.obstacles()
        machine = getattr(self, "current_machine", None)
        named = [(o.name, o.min_xyz, o.max_xyz) for o in obstacles]
        named += [(z.name, z.min_xyz, z.max_xyz) for z in (machine.keep_out_zones if machine is not None else [])]
        for name, lo, hi in named:
            if any(f"'{name}'" in v.message for v in violations):
                boxes.append(pv.Box(bounds=tuple(v for i in range(3) for v in (lo[i] + zero[i], hi[i] + zero[i]))))
        self.plotter.remove_actor("vm-collision", render=False)
        if boxes:
            self.plotter.add_mesh(pv.merge(boxes), color=theme_color("keepout"), opacity=0.55, name="vm-collision", pickable=False,
                                  render=False, reset_camera=False)
        if hit:
            self.statusBar().showMessage("Simulation: " + "; ".join(v.message for v in violations[:2]), 4000)

    # --- playback -------------------------------------------------------------------------
    def _vm_step(self) -> bool:
        """One smooth step of the playback along the path; False at its end."""
        segments = self._vm_segments()
        player = self.toolpath_player
        index = min(player.current_index, len(segments) - 1)
        span = np.ptp(np.array([s.end for s in segments], dtype=float), axis=0) if len(segments) > 1 else np.zeros(3)
        stride = max(float(np.linalg.norm(span)) / 150.0, 0.3) * max(player.playback_rate, 0.05)
        along = getattr(self, "_vm_along", None)
        new_index, new_along = advance(segments, index, 0.0 if along is None else along, stride)
        if new_index != index:
            player.step(new_index - index)
        self._vm_along = new_along
        finished = new_index == len(segments) - 1 and new_along >= math.dist(segments[-1].start, segments[-1].end) - 1e-9
        self._move_virtual_machine()
        return not finished


__all__ = ["VirtualMachineMixin"]
