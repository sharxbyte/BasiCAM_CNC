from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pyvista as pv

from basicam.models import PartModel, PartRole
from basicam.operations import Operation, pass_depths
from basicam.setups import MachiningSetup
from basicam.sketch_workflow import ParametricSketchFeature, SketchDimension


@dataclass
class DynamicFeatureRecognitionResult:
    """Result of scanning geometry/sketch features for pocket, hole, slot, and contour candidates."""

    pockets: list[dict[str, Any]] = field(default_factory=list)
    holes: list[dict[str, Any]] = field(default_factory=list)
    slots: list[dict[str, Any]] = field(default_factory=list)
    contours: list[dict[str, Any]] = field(default_factory=list)
    source_summary: str = ""


class DynamicFeatureRecognizer:
    """
    Scans imported meshes and parametric sketch features to suggest candidate
    machining features (pockets, holes, slots, contours).
    """

    def analyze(
        self,
        part_meshes: list[pv.PolyData] | None = None,
        stock_mesh: pv.PolyData | None = None,
        sketch_features: list[ParametricSketchFeature] | None = None,
    ) -> DynamicFeatureRecognitionResult:
        result = DynamicFeatureRecognitionResult()
        meshes = [m for m in (part_meshes or []) if m is not None and m.n_points > 0]
        sketches = list(sketch_features or [])

        for idx, mesh in enumerate(meshes):
            bounds = mesh.bounds  # xmin, xmax, ymin, ymax, zmin, zmax
            dx = max(0.0, float(bounds[1] - bounds[0]))
            dy = max(0.0, float(bounds[3] - bounds[2]))
            dz = max(0.0, float(bounds[5] - bounds[4]))
            if dx > 0 and dy > 0 and dz > 0:
                result.contours.append(
                    {
                        "name": f"Outer Contour · Part {idx + 1}",
                        "kind": "Contour",
                        "x_mm": round(dx, 3),
                        "y_mm": round(dy, 3),
                        "z_mm": round(dz, 3),
                        "suggested_depth_mm": round(min(dz, max(1.0, dz * 0.5)), 2),
                        "suggested_tool_mm": round(min(12.0, max(2.0, min(dx, dy) * 0.1)), 2),
                    }
                )
                if dz > 0.5 and min(dx, dy) > 4.0:
                    result.pockets.append(
                        {
                            "name": f"Pocket Candidate · Part {idx + 1}",
                            "kind": "Pocket",
                            "x_mm": round(dx * 0.7, 3),
                            "y_mm": round(dy * 0.7, 3),
                            "suggested_depth_mm": round(max(1.0, dz * 0.35), 2),
                            "suggested_tool_mm": round(min(6.0, max(1.5, min(dx, dy) * 0.08)), 2),
                        }
                    )

        for feat in sketches:
            kind_l = str(feat.kind).lower()
            pts = np.asarray(feat.points, dtype=float)
            span_x = float(np.ptp(pts[:, 0])) if pts.ndim == 2 and pts.shape[0] > 0 else 0.0
            span_y = float(np.ptp(pts[:, 1])) if pts.ndim == 2 and pts.shape[0] > 0 else 0.0
            dim_vals = [float(d.value) for d in feat.dimensions if float(d.value) > 0]
            nom_size = dim_vals[0] if dim_vals else max(span_x, span_y, 6.0)

            if "circle" in kind_l or "hole" in kind_l or "arc" in kind_l:
                result.holes.append(
                    {
                        "name": f"Hole · {feat.name}",
                        "kind": "Hole",
                        "diameter_mm": round(nom_size, 3),
                        "suggested_depth_mm": round(max(2.0, nom_size * 1.2), 2),
                        "suggested_tool_mm": round(max(1.0, min(nom_size * 0.8, 10.0)), 2),
                        "sketch_id": feat.feature_id,
                    }
                )
            elif "slot" in kind_l or "rect" in kind_l:
                result.slots.append(
                    {
                        "name": f"Slot · {feat.name}",
                        "kind": "Slot",
                        "length_mm": round(max(span_x, span_y, nom_size), 3),
                        "width_mm": round(min(span_x, span_y) if min(span_x, span_y) > 0 else nom_size * 0.5, 3),
                        "suggested_depth_mm": round(max(1.5, nom_size * 0.4), 2),
                        "suggested_tool_mm": round(max(1.5, min(6.0, nom_size * 0.25)), 2),
                        "sketch_id": feat.feature_id,
                    }
                )
            else:
                result.contours.append(
                    {
                        "name": f"Sketch Profile · {feat.name}",
                        "kind": "Contour",
                        "length_mm": round(max(span_x, span_y, nom_size), 3),
                        "suggested_depth_mm": 2.0,
                        "suggested_tool_mm": 4.0,
                        "sketch_id": feat.feature_id,
                    }
                )

        result.source_summary = (
            f"{len(result.pockets)} pocket(s), {len(result.holes)} hole(s), "
            f"{len(result.slots)} slot(s), {len(result.contours)} contour(s)"
        )
        return result


@dataclass
class ToolpathDynamicsConfig:
    """Configurable toolpath dynamics, corner smoothing, lead-in/out, and clearance parameters."""

    clearance_z_mm: float = 5.0
    retract_z_mm: float = 2.0
    corner_smoothing_radius_mm: float = 0.5
    lead_in_radius_mm: float = 1.5
    lead_out_radius_mm: float = 1.5
    plunge_feed_ratio: float = 0.35
    finish_feed_ratio: float = 0.75
    trochoidal_stepover_ratio: float = 0.12
    rapid_feed_mm_min: float = 3000.0
    approach_feed_mm_min: float = 0.0  # v10 Block 9: machine default approach feed (0 = the max Z rate)
    max_z_feed_mm_min: float = 0.0  # the machine's max Z rate (0 = unknown, no clamp)


@dataclass
class ToolpathSegment:
    """Single motion segment with feed override and dynamic metadata."""

    kind: str  # "rapid", "approach", "plunge", "cut", "lead_in", "lead_out", "retract"
    start: tuple[float, float, float]
    end: tuple[float, float, float]
    feed_mm_min: float
    rpm: int
    metadata: dict[str, Any] = field(default_factory=dict)


class ToolpathDynamicsEngine:
    """
    Generates and refines multi-pass toolpath motion segments from Operations and
    MachiningSetups, applying clearance planes, lead-in/lead-out transitions,
    and corner smoothing.
    """

    def __init__(self, config: ToolpathDynamicsConfig | None = None) -> None:
        self.config = config or ToolpathDynamicsConfig()

    @property
    def clearance_z_mm(self) -> float:
        return float(self.config.clearance_z_mm)

    @clearance_z_mm.setter
    def clearance_z_mm(self, value: float) -> None:
        self.config.clearance_z_mm = float(value)

    def build_operation_segments(
        self,
        operation: Operation,
        setup: MachiningSetup | None = None,
        stock_top_z_mm: float = 0.0,
        bounds_xy: tuple[float, float, float, float] = (-40.0, 40.0, -40.0, 40.0),
        path_xy: list[tuple[float, float]] | None = None,
        surface_passes: list[list[tuple[float, float, float]]] | None = None,
        contour_paths: list[list[tuple[float, float]]] | None = None,
        drill_points: list[tuple[float, float]] | None = None,
        undercut: bool = False,
        tool_radius_mm: float | None = None,
    ) -> list[ToolpathSegment]:
        """Segments for one operation.

        Path: the target sketch's closed contour (path_xy) or, without one, the bounds rectangle.
        Depths: light first passes, roughing at the step-down, then the final pass (pass_depths).
        Entry: plunge, or a ramp by angle or length along the path; optional straight lead-in/out.
        Direction: climb runs the contour clockwise, conventional counter-clockwise; the first pass
        of each new layer is marked full-width (slotting) and fed slower.
        Surface passes (from basicam.surfacing) are emitted as given, never below the surface.
        v10 Block 9: Climb / Conventional / Climb finish only per pass (material side aware); the descent runs
        at the approach feed down to the clearance above the material face, then at the plunge feed; overtravel
        runs past the path end before the retract; an undercut tool enters and leaves sideways past the edge
        and refuses pockets, inside profiles and drilling (ValueError).
        """
        from basicam import cut_direction as cdir

        if undercut:
            problem = cdir.undercut_problem(operation) or ("An undercut tool cannot drill." if drill_points else "")
            if problem:
                raise ValueError(problem)
        ox, oy, oz = setup.origin_mm if setup is not None else (0.0, 0.0, 0.0)
        safe_clear = float(getattr(setup, "safe_z_mm", self.config.clearance_z_mm)) if setup is not None else float(self.config.clearance_z_mm)
        retract_clear = float(getattr(setup, "retract_clearance_mm", self.config.retract_z_mm)) if setup is not None else float(self.config.retract_z_mm)
        top = stock_top_z_mm + oz
        safe_z = top + max(1.0, safe_clear)
        retract_z = top + max(0.5, min(retract_clear, safe_clear))
        cut_feed = max(10.0, float(operation.feed_mm_min))
        plunge_feed = max(5.0, cut_feed * float(self.config.plunge_feed_ratio))
        rapid_feed = max(cut_feed, float(self.config.rapid_feed_mm_min))
        max_z = float(self.config.max_z_feed_mm_min or 0.0)
        if max_z > 0:
            plunge_feed = min(plunge_feed, max_z)
        approach_feed = cdir.approach_feed(operation, float(self.config.approach_feed_mm_min or 0.0), max_z, rapid_feed)
        clearance = cdir.approach_clearance(operation)
        overtravel = max(0.0, float(getattr(operation, "overtravel_mm", 0.0) or 0.0))
        inside = cdir.material_inside(operation)
        radius = float(tool_radius_mm) if tool_radius_mm else max(float(operation.tool_diameter_mm), 0.1) / 2.0
        side_out = radius + cdir.UNDERCUT_EXIT_CLEARANCE_MM  # undercut: the head clears the edge by this much
        rpm = int(operation.rpm)
        meta = {"op": operation.name, "tool": operation.tool}
        if setup is not None:
            meta["setup"] = f"{setup.name} · {setup.orientation}"
        segments: list[ToolpathSegment] = []

        def add(kind, start, end, feed, **extra):
            extra = {("pass" if key == "pass_" else key): value for key, value in extra.items()}
            segments.append(ToolpathSegment(kind, tuple(map(float, start)), tuple(map(float, end)), feed, rpm, {**meta, **extra}))

        def descend(x, y, z_from, z_to, face_z, **extra):
            """Approach feed down to the clearance above the material face, then the plunge feed."""
            switch = float(face_z) + clearance
            if z_from > switch + 1e-9 and switch > z_to + 1e-9:
                add("approach", (x, y, z_from), (x, y, switch), approach_feed, approach=True, **extra)
                z_from = switch
            add("plunge", (x, y, z_from), (x, y, z_to), plunge_feed, **extra)

        if surface_passes:
            first = surface_passes[0][0]
            add("rapid", (first[0], first[1], safe_z), (first[0], first[1], safe_z), rapid_feed, pass_=0)
            far = 2.0 * max(float(operation.tool_diameter_mm), 1.0)
            previous_end = None
            for index, line in enumerate(surface_passes, start=1):
                start = line[0]
                if previous_end is not None and math.dist(previous_end[:2], start[:2]) > far:
                    # separate region: over the top at safe Z, not dragging at the retract height
                    add("rapid", (previous_end[0], previous_end[1], retract_z), (previous_end[0], previous_end[1], safe_z), rapid_feed, pass_=index)
                    add("rapid", (previous_end[0], previous_end[1], safe_z), (start[0], start[1], safe_z), rapid_feed, pass_=index)
                    add("rapid", (start[0], start[1], safe_z), (start[0], start[1], retract_z), rapid_feed, pass_=index)
                else:
                    add("rapid", (start[0], start[1], safe_z if index == 1 else retract_z), (start[0], start[1], retract_z), rapid_feed, pass_=index)
                previous_end = line[-1]
                add("plunge", (start[0], start[1], retract_z), start, plunge_feed, pass_=index)
                for a, b in zip(line[:-1], line[1:]):
                    add("cut", a, b, cut_feed, pass_=index, surface=True)
                add("retract", line[-1], (line[-1][0], line[-1][1], retract_z), rapid_feed, pass_=index)
            last = surface_passes[-1][-1]
            add("rapid", (last[0], last[1], retract_z), (last[0], last[1], safe_z), rapid_feed, final=True)
            return segments

        if drill_points:
            depth = abs(float(operation.depth_mm))
            from basicam.drilling import peck_for

            peck = peck_for(operation)  # v10 Block 8: 0 unless Peck drilling is on
            for index, (x, y) in enumerate(drill_points, start=1):
                x, y = float(x) + ox, float(y) + oy
                add("rapid", (x, y, safe_z), (x, y, retract_z), rapid_feed, pass_=index, hole=index)
                reached = 0.0
                # G83-style pecks expanded to G0/G1 (GRBL has no canned cycles)
                while reached < depth - 1e-9:
                    target = min(depth, reached + peck) if peck > 0 else depth
                    start_z = top - max(0.0, reached - 0.5) if reached > 0 else retract_z
                    if reached > 0:
                        add("rapid", (x, y, retract_z), (x, y, start_z), rapid_feed, pass_=index, hole=index)
                    descend(x, y, start_z, top - target, top, pass_=index, hole=index)
                    add("retract", (x, y, top - target), (x, y, retract_z), rapid_feed, pass_=index, hole=index)
                    reached = target
                add("rapid", (x, y, retract_z), (x, y, safe_z), rapid_feed, pass_=index, hole=index)
            if segments:
                segments[-1].metadata["final"] = True
            return segments

        if contour_paths:
            depths = pass_depths(
                operation.depth_mm, operation.stepdown_mm,
                getattr(operation, "first_pass_count", 0), getattr(operation, "first_pass_depth_mm", 0.5),
                getattr(operation, "final_pass_depth_mm", 0.0),
            )
            paths = [[(float(x) + ox, float(y) + oy) for x, y in path] for path in contour_paths if len(path) >= 2]
            if not paths:
                return segments
            add("rapid", (paths[0][0][0], paths[0][0][1], safe_z), (paths[0][0][0], paths[0][0][1], safe_z), rapid_feed, pass_=0)
            face = top
            last = paths[-1][-1]
            for pass_idx, depth in enumerate(depths, start=1):
                z_pass = top - depth
                climb = cdir.pass_is_climb(operation.direction, pass_idx, len(depths))
                for ring_index, raw_path in enumerate(paths):
                    path = cdir.orient_path(raw_path, climb, inside)
                    start = path[0]
                    entry = start
                    if undercut:  # come in sideways from past the edge
                        if cdir.is_closed(path):
                            n = cdir.outward_normal(path, 0, inside)
                        else:
                            a, b = path[0], path[1]
                            length = max(math.dist(a, b), 1e-12)
                            n = (-(b[0] - a[0]) / length, -(b[1] - a[1]) / length)
                        entry = (start[0] + n[0] * side_out, start[1] + n[1] * side_out)
                    add("rapid", (entry[0], entry[1], retract_z), (entry[0], entry[1], retract_z), rapid_feed, pass_=pass_idx)
                    descend(entry[0], entry[1], retract_z, z_pass, face, pass_=pass_idx)
                    if undercut:
                        add("lead_in", (entry[0], entry[1], z_pass), (start[0], start[1], z_pass), cut_feed, pass_=pass_idx,
                            lateral=True)
                    tag = "climb" if climb else "conventional"
                    for a, b in zip(path[:-1], path[1:]):
                        add("cut", (a[0], a[1], z_pass), (b[0], b[1], z_pass), cut_feed, pass_=pass_idx, ring=ring_index,
                            direction=tag)
                    end = path[-1]
                    run_on = cdir.overtravel_path(path, overtravel)
                    for b in run_on:
                        add("cut", (end[0], end[1], z_pass), (b[0], b[1], z_pass), cut_feed, pass_=pass_idx, ring=ring_index,
                            overtravel=True)
                        end = b
                    if undercut:  # leave sideways past the edge before any retract
                        if cdir.is_closed(path):
                            seg_i = 0 if run_on else len(path) - 2
                            n = cdir.outward_normal(path, seg_i, inside)
                        else:
                            a, b = path[-2], path[-1]
                            length = max(math.dist(a, b), 1e-12)
                            n = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
                        out = (end[0] + n[0] * side_out, end[1] + n[1] * side_out)
                        add("lead_out", (end[0], end[1], z_pass), (out[0], out[1], z_pass), cut_feed, pass_=pass_idx,
                            lateral=True)
                        end = out
                    add("retract", (end[0], end[1], z_pass), (end[0], end[1], retract_z), rapid_feed, pass_=pass_idx)
                    last = end
                face = z_pass
            add("rapid", (last[0], last[1], retract_z), (last[0], last[1], safe_z), rapid_feed, final=True)
            return segments

        if path_xy and len(path_xy) >= 2:
            loop = [(float(x) + ox, float(y) + oy) for x, y in path_xy]
            if math.dist(loop[0], loop[-1]) > 1e-6 and len(loop) > 2:
                loop.append(loop[0])
        else:
            xmin, xmax, ymin, ymax = bounds_xy
            loop = [(xmin + ox, ymin + oy), (xmax + ox, ymin + oy), (xmax + ox, ymax + oy), (xmin + ox, ymax + oy), (xmin + ox, ymin + oy)]
        loops = {flag: cdir.orient_path(loop, flag, inside) for flag in (True, False)}

        depths = pass_depths(
            operation.depth_mm, operation.stepdown_mm,
            getattr(operation, "first_pass_count", 0), getattr(operation, "first_pass_depth_mm", 0.5),
            getattr(operation, "final_pass_depth_mm", 0.0),
        )
        lead_in = max(0.0, float(getattr(operation, "lead_in_mm", 0.0)))
        lead_out = max(0.0, float(getattr(operation, "lead_out_mm", 0.0)))
        ramp_mode = str(getattr(operation, "ramp_mode", "Plunge"))

        def entry_for(path):
            a, b = path[0], path[1]
            length = max(math.dist(a, b), 1e-9)
            if undercut:  # sideways from past the edge
                n = cdir.outward_normal(path, 0, inside)
                return (a[0] + n[0] * side_out, a[1] + n[1] * side_out)
            return (a[0] - (b[0] - a[0]) / length * lead_in, a[1] - (b[1] - a[1]) / length * lead_in)

        first_loop = loops[cdir.pass_is_climb(operation.direction, 1, len(depths))]
        entry = entry_for(first_loop)
        add("rapid", (entry[0], entry[1], safe_z), (entry[0], entry[1], safe_z), rapid_feed, pass_=0)

        previous_z = top
        for pass_idx, depth in enumerate(depths, start=1):
            z_pass = top - depth
            climb = cdir.pass_is_climb(operation.direction, pass_idx, len(depths))
            loop = loops[climb]
            p0, p1 = loop[0], loop[1]
            seg_len = max(math.dist(p0, p1), 1e-9)
            new_entry = entry_for(loop)
            if math.dist(new_entry, entry) > 1e-9:  # the direction changed: the entry moved
                add("rapid", (entry[0], entry[1], retract_z), (new_entry[0], new_entry[1], retract_z), rapid_feed, pass_=pass_idx)
                entry = new_entry
            add("rapid", (entry[0], entry[1], safe_z if pass_idx == 1 else retract_z), (entry[0], entry[1], retract_z), rapid_feed, pass_=pass_idx)
            start_z = previous_z if ramp_mode != "Plunge" else z_pass
            descend(entry[0], entry[1], retract_z, start_z, previous_z, pass_=pass_idx)
            if undercut:
                add("lead_in", (entry[0], entry[1], start_z), (p0[0], p0[1], start_z), cut_feed, pass_=pass_idx, lateral=True)
            elif lead_in > 0:
                add("lead_in", (entry[0], entry[1], start_z), (p0[0], p0[1], start_z), cut_feed * float(self.config.finish_feed_ratio), pass_=pass_idx)
            if ramp_mode != "Plunge" and start_z > z_pass + 1e-9:
                drop = start_z - z_pass
                if ramp_mode == "Angle":
                    run = drop / math.tan(math.radians(max(0.5, float(getattr(operation, "ramp_angle_deg", 3.0)))))
                else:
                    run = max(0.1, float(getattr(operation, "ramp_length_mm", 10.0)))
                # zig-zag along the first edge until the ramp distance is covered
                legs = max(1, int(math.ceil(run / seg_len)))
                z = start_z
                here = p0
                for leg in range(legs):
                    target = p1 if leg % 2 == 0 else p0
                    leg_len = min(seg_len, run - leg * seg_len)
                    frac = leg_len / seg_len
                    end_xy = (here[0] + (target[0] - here[0]) * frac, here[1] + (target[1] - here[1]) * frac)
                    z_next = start_z - drop * min(1.0, (leg * seg_len + leg_len) / run)
                    add("ramp", (here[0], here[1], z), (end_xy[0], end_xy[1], z_next), plunge_feed, pass_=pass_idx)
                    here, z = end_xy, z_next
                if math.dist(here, p0) > 1e-9:
                    add("cut", (here[0], here[1], z_pass), (p0[0], p0[1], z_pass), cut_feed, pass_=pass_idx)
            full_width = pass_idx == 1 or depth == depths[0]
            for i in range(len(loop) - 1):
                add(
                    "cut", (loop[i][0], loop[i][1], z_pass), (loop[i + 1][0], loop[i + 1][1], z_pass),
                    cut_feed * (0.7 if full_width else 1.0), pass_=pass_idx,
                    direction="full width" if full_width else ("climb" if climb else "conventional"),
                    climb=climb,
                )
            end = loop[-1]
            last_a, last_b = loop[-2], loop[-1]
            run_on = cdir.overtravel_path(loop, overtravel)
            for b in run_on:
                add("cut", (end[0], end[1], z_pass), (b[0], b[1], z_pass), cut_feed, pass_=pass_idx, overtravel=True)
                last_a, last_b, end = end, b, b
            exit_xy = end
            if undercut:  # sideways past the edge before any retract
                n = cdir.outward_normal(loop, 0 if run_on else len(loop) - 2, inside)
                exit_xy = (end[0] + n[0] * side_out, end[1] + n[1] * side_out)
                add("lead_out", (end[0], end[1], z_pass), (exit_xy[0], exit_xy[1], z_pass), cut_feed, pass_=pass_idx, lateral=True)
            elif lead_out > 0:
                length = max(math.dist(last_a, last_b), 1e-9)
                exit_xy = (end[0] + (last_b[0] - last_a[0]) / length * lead_out, end[1] + (last_b[1] - last_a[1]) / length * lead_out)
                add("lead_out", (end[0], end[1], z_pass), (exit_xy[0], exit_xy[1], z_pass), cut_feed * float(self.config.finish_feed_ratio), pass_=pass_idx)
            add("retract", (exit_xy[0], exit_xy[1], z_pass), (exit_xy[0], exit_xy[1], retract_z), rapid_feed, pass_=pass_idx)
            add("rapid", (exit_xy[0], exit_xy[1], retract_z), (entry[0], entry[1], retract_z), rapid_feed, pass_=pass_idx)
            previous_z = z_pass

        add("rapid", (entry[0], entry[1], retract_z), (entry[0], entry[1], safe_z), rapid_feed, final=True)
        return segments

    def estimate_cycle_time_seconds(self, segments: list[ToolpathSegment]) -> float:
        total_sec = 0.0
        for seg in segments:
            dx = seg.end[0] - seg.start[0]
            dy = seg.end[1] - seg.start[1]
            dz = seg.end[2] - seg.start[2]
            dist = math.sqrt(dx * dx + dy * dy + dz * dz)
            feed_mm_sec = max(1e-3, float(seg.feed_mm_min) / 60.0)
            total_sec += dist / feed_mm_sec
        return total_sec


@dataclass
class SimulationFrame:
    """Single playback frame along a simulated toolpath."""

    index: int
    time_s: float
    position: tuple[float, float, float]
    segment_kind: str
    feed_mm_min: float
    rpm: int
    operation_name: str


class ToolpathSimulationPlayer:
    """Steps through toolpath segments at a configurable playback speed for live or stepped preview."""

    def __init__(self, segments: list[ToolpathSegment] | None = None) -> None:
        self.segments: list[ToolpathSegment] = list(segments or [])
        self.current_index: int = 0
        self.playback_rate: float = 1.0
        self.elapsed_s: float = 0.0

    def set_segments(self, segments: list[ToolpathSegment]) -> None:
        self.segments = list(segments)
        self.current_index = 0
        self.elapsed_s = 0.0

    def reset(self) -> SimulationFrame | None:
        self.current_index = 0
        self.elapsed_s = 0.0
        return self.current_frame()

    def current_frame(self) -> SimulationFrame | None:
        if not self.segments:
            return None
        idx = max(0, min(self.current_index, len(self.segments) - 1))
        seg = self.segments[idx]
        return SimulationFrame(
            index=idx,
            time_s=round(self.elapsed_s, 3),
            position=seg.end,
            segment_kind=seg.kind,
            feed_mm_min=seg.feed_mm_min,
            rpm=seg.rpm,
            operation_name=str(seg.metadata.get("op", "")),
        )

    def step(self, delta_steps: int = 1) -> SimulationFrame | None:
        if not self.segments:
            return None
        prev_idx = self.current_index
        self.current_index = max(0, min(self.current_index + int(delta_steps), len(self.segments) - 1))
        for i in range(min(prev_idx, self.current_index), max(prev_idx, self.current_index)):
            seg = self.segments[i]
            dx = seg.end[0] - seg.start[0]
            dy = seg.end[1] - seg.start[1]
            dz = seg.end[2] - seg.start[2]
            dist = math.sqrt(dx * dx + dy * dy + dz * dz)
            dt = (dist / max(1e-3, seg.feed_mm_min / 60.0)) / max(0.05, self.playback_rate)
            self.elapsed_s += dt if self.current_index >= prev_idx else -dt
        self.elapsed_s = max(0.0, self.elapsed_s)
        return self.current_frame()


@dataclass
class PostProcessorSpec:
    """Machine/controller post-processor dialect definition."""

    name: str
    controller: str  # "grbl", "linuxcnc", "mach3", "fanuc"
    line_ending: str = "\n"
    use_line_numbers: bool = False
    line_number_step: int = 10
    coolant_command: str = "M8"
    spindle_cw_command: str = "M3"
    spindle_off_command: str = "M5"
    program_header: list[str] = field(default_factory=lambda: ["G90", "G94"])
    program_footer: list[str] = field(default_factory=lambda: ["M5", "M9", "G0 Z10.0", "M30"])


class PostProcessorCompiler:
    """Compiles toolpath segments and operations into controller-specific G-code."""

    def __init__(self, spec: PostProcessorSpec | None = None) -> None:
        self.spec = spec or PostProcessorSpec(name="Generic GRBL / 3-Axis", controller="grbl")

    @staticmethod
    def _scale_words(line: str, scale: float, digits: int) -> str:
        """Convert X/Y/Z/F values written in millimetres (header/footer text) to the program units."""
        import re

        return re.sub(
            r"([XYZF])([-+]?\d*\.?\d+)",
            lambda m: f"{m.group(1)}{float(m.group(2)) * scale:.{digits}f}",
            line,
        )

    def compile_segments(
        self,
        segments: list[ToolpathSegment],
        units_code: str = "G21",
        manual_spindle: bool = False,
        coolant: bool = False,
        work_offset: str = "G54",
        tool_change_lines=None,
        op_start_lines=None,
        op_end_lines=None,
    ) -> str:
        """``tool_change_lines(tool_name, first)``: G-code for a change to that tool (Block 11)."""
        """Segments are millimetres; under G20 every coordinate and feed is converted to inches."""
        inches = str(units_code).upper() == "G20"
        scale = 1.0 / 25.4 if inches else 1.0
        digits = 5 if inches else 4
        lines: list[str] = []
        lines.append(f"; Post-processor: {self.spec.name} ({self.spec.controller})")
        lines.append(units_code)
        lines.append("G90")
        lines.append(work_offset if work_offset in ("G54", "G55", "G56", "G57", "G58", "G59") else "G54")
        if "G17" not in self.spec.program_header:
            lines.append("G17")  # a controller left in G18 / G19 would read arcs in the wrong plane
        for hdr in self.spec.program_header:
            lines.append(hdr)

        active_rpm: int | None = None
        active_op: str | None = None
        active_rotary: dict = {}
        inverse_time = False
        active_tool: str | None = None
        pending_start: list[str] = []
        # Where the tool is before the first rapid: "low" = unknown, perhaps on the part zero (program start, or
        # a change by hand): straight up first. "high" = above everything after an automatic change: across, then down.
        approach = "low"
        if coolant and self.spec.coolant_command:
            lines.append(self.spec.coolant_command)

        for seg in segments:
            op_name = seg.metadata.get("op") if seg.metadata else None
            if op_name and op_name != active_op:
                if active_op is not None and op_end_lines is not None:
                    lines.extend(op_end_lines(active_op) or [])
                tool = seg.metadata.get("tool", "")
                if tool_change_lines is not None and tool and tool != active_tool:
                    block = tool_change_lines(tool, active_tool is None) or []
                    lines.extend(block)
                    if block:
                        active_rpm = None  # the spindle restarts after a change
                        approach = "high" if any(re.search(r"\bM0?6\b", line) for line in block) else "low"
                    active_tool = tool
                lines.append(f"; Operation: {op_name}" + (f" · Tool: {tool}" if tool else ""))
                if op_start_lines is not None:
                    pending_start = list(op_start_lines(op_name) or [])
                else:
                    pending_start = []
                active_op = op_name
            if not manual_spindle and seg.rpm > 0 and seg.rpm != active_rpm:
                lines.append(f"{self.spec.spindle_cw_command} S{int(seg.rpm)}")
                active_rpm = int(seg.rpm)
            if pending_start:  # auxiliaries on once the spindle is running, before the first move
                lines.extend(pending_start)
                pending_start = []

            meta_lines = seg.metadata or {}
            if meta_lines.get("beam_on"):  # laser / plasma / waterjet on (process post, Block 13)
                lines.extend(str(l) for l in meta_lines["beam_on"])
            if float(meta_lines.get("dwell_s", 0.0) or 0.0) > 0:
                lines.append(f"G4 P{float(meta_lines['dwell_s']):.2f}")
            x, y, z = (v * scale for v in seg.end)
            gcode_cmd = "G0" if seg.kind in ("rapid", "retract") else "G1"
            feed = float(seg.feed_mm_min) * scale
            rotary = dict((seg.metadata or {}).get("rotary") or {})
            words = "".join(f" {name}{float(value):.3f}" for name, value in sorted(rotary.items()))
            turned = any(abs(float(rotary[n]) - float(active_rotary.get(n, rotary[n]))) > 1e-9 for n in rotary)
            if gcode_cmd == "G0":
                if approach == "low":
                    lines.append(f"G0 Z{z:.{digits}f}")
                elif approach == "high":
                    lines.append(f"G0 X{x:.{digits}f} Y{y:.{digits}f}{words}")
                lines.append(f"G0 X{x:.{digits}f} Y{y:.{digits}f} Z{z:.{digits}f}{words}")
            elif turned:
                # moves that turn a rotary axis use inverse-time feed: F = 1 / minutes for the move
                if not inverse_time:
                    lines.append("G93")
                    inverse_time = True
                length = math.dist(seg.start, seg.end)
                minutes = max(length / max(float(seg.feed_mm_min), 1e-6), 1e-4)
                arc = float((seg.metadata or {}).get("surface_mm", 0.0) or 0.0)
                if arc > 0:  # wrapped / rotary: the surface distance sets the time
                    minutes = max(math.hypot(length, arc) / max(float(seg.feed_mm_min), 1e-6), 1e-4)
                lines.append(f"G1 X{x:.{digits}f} Y{y:.{digits}f} Z{z:.{digits}f}{words} F{1.0 / minutes:.4f}")
            else:
                if inverse_time:
                    lines.append("G94")
                    inverse_time = False
                lines.append(f"G1 X{x:.{digits}f} Y{y:.{digits}f} Z{z:.{digits}f}{words} F{feed:.{2 if inches else 1}f}")
            approach = ""
            active_rotary.update(rotary)
            if meta_lines.get("beam_off"):
                lines.extend(str(l) for l in meta_lines["beam_off"])

        if inverse_time:
            lines.append("G94")
        if active_op is not None and op_end_lines is not None:
            lines.extend(op_end_lines(active_op) or [])
        for ftr in self.spec.program_footer:
            lines.append(self._scale_words(ftr, scale, digits) if inches else ftr)

        if self.spec.use_line_numbers:
            numbered: list[str] = []
            n = int(self.spec.line_number_step)
            for idx, ln in enumerate(lines):
                if ln.startswith(";"):
                    numbered.append(ln)
                else:
                    numbered.append(f"N{(idx + 1) * n} {ln}")
            lines = numbered

        return self.spec.line_ending.join(lines) + self.spec.line_ending


@dataclass
class SetupSheetSummary:
    """Structured CAM setup/job sheet data for export or preview."""

    job_name: str
    job_notes: str
    stock_material: str
    stock_dimensions: dict[str, float]
    setup_count: int
    operation_count: int
    estimated_total_time_s: float
    operations_table: list[dict[str, Any]]
    post_processor_name: str


def build_setup_sheet_summary(
    job_name: str,
    job_notes: str,
    stock_material: str,
    stock_dimensions: dict[str, float],
    setups: list[MachiningSetup],
    dynamics: ToolpathDynamicsEngine | None = None,
    post_name: str = "Generic GRBL / 3-Axis",
) -> SetupSheetSummary:
    eng = dynamics or ToolpathDynamicsEngine()
    rows: list[dict[str, Any]] = []
    total_time = 0.0
    for s_idx, setup in enumerate(setups):
        for op in setup.operations:
            segs = eng.build_operation_segments(op, setup=setup)
            est_s = eng.estimate_cycle_time_seconds(segs)
            total_time += est_s
            rows.append(
                {
                    "setup": setup.name,
                    "setup_index": s_idx,
                    "operation": op.name,
                    "kind": op.kind,
                    "tool": op.tool,
                    "diameter_mm": op.tool_diameter_mm,
                    "rpm": op.rpm,
                    "feed_mm_min": op.feed_mm_min,
                    "stepdown_mm": op.stepdown_mm,
                    "depth_mm": op.depth_mm,
                    "direction": op.direction,
                    "est_time_s": round(est_s, 1),
                }
            )
    return SetupSheetSummary(
        job_name=job_name,
        job_notes=job_notes,
        stock_material=stock_material,
        stock_dimensions=dict(stock_dimensions),
        setup_count=len(setups),
        operation_count=len(rows),
        estimated_total_time_s=round(total_time, 1),
        operations_table=rows,
        post_processor_name=post_name,
    )


def render_setup_sheet_markdown(summary: SetupSheetSummary) -> str:
    dims = summary.stock_dimensions
    lines = [
        f"# CAM Setup Sheet — {summary.job_name}",
        "",
        f"- **Stock Material:** {summary.stock_material}",
        f"- **Stock Dimensions:** {dims.get('X', 0):.2f} × {dims.get('Y', 0):.2f} × {dims.get('Z', 0):.2f} mm",
        f"- **Setups:** {summary.setup_count} | **Operations:** {summary.operation_count}",
        f"- **Estimated Cycle Time:** {summary.estimated_total_time_s:.1f} s ({summary.estimated_total_time_s / 60.0:.2f} min)",
        f"- **Post-Processor:** {summary.post_processor_name}",
    ]
    if summary.job_notes:
        lines.extend(["", "## Notes", "", summary.job_notes])
    lines.extend(
        [
            "",
            "## Operations",
            "",
            "| Setup | Operation | Kind | Tool | Ø (mm) | RPM | Feed (mm/min) | Stepdown (mm) | Depth (mm) | Est. Time (s) |",
            "| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for r in summary.operations_table:
        lines.append(
            f"| {r['setup']} | {r['operation']} | {r['kind']} | {r['tool']} | "
            f"{r['diameter_mm']:.2f} | {r['rpm']} | {r['feed_mm_min']:.1f} | "
            f"{r['stepdown_mm']:.2f} | {r['depth_mm']:.2f} | {r['est_time_s']:.1f} |"
        )
    return "\n".join(lines)


def write_setup_sheet_files(summary: SetupSheetSummary, out_dir: str | Path) -> dict[str, Path]:
    dest = Path(out_dir)
    dest.mkdir(parents=True, exist_ok=True)
    md_path = dest / "setup_sheet.md"
    json_path = dest / "setup_sheet.json"
    md_path.write_text(render_setup_sheet_markdown(summary), encoding="utf-8")
    payload = {
        "job_name": summary.job_name,
        "job_notes": summary.job_notes,
        "stock_material": summary.stock_material,
        "stock_dimensions": summary.stock_dimensions,
        "setup_count": summary.setup_count,
        "operation_count": summary.operation_count,
        "estimated_total_time_s": summary.estimated_total_time_s,
        "post_processor_name": summary.post_processor_name,
        "operations": summary.operations_table,
    }
    json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return {"markdown": md_path, "json": json_path}
