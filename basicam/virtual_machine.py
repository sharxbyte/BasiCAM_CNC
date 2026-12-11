"""The virtual machine: simple bodies of the active machine, moved along the simulated toolpath (v11 Block 3).

``machine_bodies`` builds every body once, at its place for a tool tip at 0,0,0; each body says which axes
carry it. A frame of the simulation then only sets actor positions, so playback costs nothing however large
the job is. The table, clamps, fixtures and the rotary device are drawn by the window already; this adds the
envelope, the bed, the frame, the spindle (or other) head, the holder, the cutter and the auxiliaries.

Shapes are plain primitives sized from the machine profile: a picture of what moves where, not a model of a
particular machine. All lengths are mm. No Qt here.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pyvista as pv

BEAM_PROCESSES = ("laser", "rotary_laser", "laser_lathe")
NOZZLE_KINDS = ("flood", "mist", "cutting_fluid", "air_assist", "process_gas")


@dataclass
class VmBody:
    name: str
    mesh: pv.PolyData
    color: str  # theme token
    moves: str = ""  # axes that carry it: "" (fixed), "Y", "XY", "XYZ"...
    opacity: float = 1.0
    wire: bool = False
    tool: bool = False  # part of the tool assembly: turns red in a collision


def _box(x0, x1, y0, y1, z0, z1) -> pv.PolyData:
    return pv.Box(bounds=(x0, x1, y0, y1, z0, z1))


def _tube(start, end, radius: float, resolution: int = 20) -> pv.PolyData:
    start, end = np.asarray(start, dtype=float), np.asarray(end, dtype=float)
    axis = end - start
    return pv.Cylinder(center=(start + end) / 2.0, direction=axis, radius=radius, height=float(np.linalg.norm(axis)),
                       resolution=resolution)


def _ring(inner: float, outer: float, z0: float, z1: float) -> pv.PolyData:
    """An open tube (a dust shoe's skirt)."""
    disc = pv.Disc(center=(0, 0, z0), inner=inner, outer=outer, r_res=1, c_res=32)
    return disc.extrude((0, 0, z1 - z0), capping=True).extract_surface(algorithm="dataset_surface").triangulate()


def frame_style(machine) -> str:
    """"gantry" (the bridge travels in Y), "moving_table" (fixed bridge) or "column" (a mill's column)."""
    style = str(getattr(machine, "frame", "") or "")
    return style if style in ("gantry", "moving_table", "column") else "gantry"


def envelope(machine, extent=None) -> tuple[tuple[float, float], ...]:
    """The work envelope in machine coordinates; without a machine, one around the parts (``extent``)."""
    if machine is not None:
        return tuple(tuple(float(v) for v in machine.hard_bounds(axis)) for axis in "XYZ")
    x0, x1, y0, y1, z0, z1 = extent if extent is not None else (0.0, 300.0, 0.0, 300.0, 0.0, 60.0)
    margin = max(x1 - x0, y1 - y0, 60.0) * 0.4
    return ((x0 - margin, x1 + margin), (y0 - margin, y1 + margin), (z0, z1 + max(margin, 40.0)))


def machine_bodies(machine, tool_mesh, stick_out: float, holder: tuple[float, float], aux_kinds=(), table=None,
                   extent=None) -> list[VmBody]:
    """Every body of the virtual machine. Fixed bodies are in machine coordinates; a moving body is placed for
    the tip at 0,0,0 on the axes that carry it and in machine coordinates on the others.

    ``tool_mesh``: the cutter with its tip at 0,0,0 (None: no cutter). ``holder``: (diameter, length)."""
    (x0, x1), (y0, y1), (z0, z1) = envelope(machine, extent)
    process = str(getattr(machine, "process", "mill") or "mill") if machine is not None else "mill"
    layout = str(getattr(machine, "layout", "gantry3") or "gantry3") if machine is not None else "gantry3"
    width, depth, height = x1 - x0, y1 - y0, max(z1 - z0, 1.0)
    aux = set(aux_kinds)
    out = [VmBody("envelope", _box(x0, x1, y0, y1, z0, z1), "vm_envelope", wire=True)]
    if layout.startswith("lathe"):
        return _lathe_bodies(tool_mesh)

    # bed
    bed_top = float(table.top_z_mm) if table is not None else z0
    rim = max(min(width, depth) * 0.06, 12.0)
    if table is None:
        bed = _box(x0 - rim, x1 + rim, y0 - rim, y1 + rim, bed_top - 12.0, bed_top - 0.05)
        out.append(VmBody("bed", bed, "vm_bed", opacity=0.9))
        if "vacuum" in aux:
            lines = [pv.Line((x0, y, bed_top), (x1, y, bed_top)) for y in np.linspace(y0, y1, 9)]
            lines += [pv.Line((x, y0, bed_top), (x, y1, bed_top)) for x in np.linspace(x0, x1, 9)]
            out.append(VmBody("vacuum bed", pv.merge(lines), "vm_aux"))

    # head (tip at 0,0,0)
    stick_out = max(float(stick_out), 5.0)
    nut_d, nut_l = (max(float(holder[0]), 12.0), max(float(holder[1]), 8.0))
    if process in BEAM_PROCESSES:
        gap = 8.0  # focus distance below the nozzle
        head_r, nose = 16.0, gap + 14.0
        out.append(VmBody("beam", _tube((0, 0, 0), (0, 0, gap), 0.4, 8), "keepout", "XYZ", 0.9, tool=True))
        out.append(VmBody("laser nozzle", pv.Cone(center=(0, 0, gap + 7), direction=(0, 0, -1), height=14, radius=9,
                                                  resolution=24), "tool_shank", "XYZ", tool=True))
        out.append(VmBody("laser module", _box(-head_r, head_r, -head_r, head_r, nose, nose + 70), "vm_head", "XYZ"))
        head_low, head_high = nose, nose + 70.0
    elif process in ("plasma", "waterjet"):
        gap = 3.0
        out.append(VmBody("nozzle", pv.Cone(center=(0, 0, gap + 9), direction=(0, 0, -1), height=18, radius=8,
                                            resolution=24), "tool_cutting", "XYZ", tool=True))
        out.append(VmBody("torch" if process == "plasma" else "cutting head", _tube((0, 0, gap + 18), (0, 0, gap + 100), 13.0),
                          "vm_head", "XYZ"))
        head_low, head_high, head_r = gap + 18.0, gap + 100.0, 13.0
    elif process == "wire_edm":
        span = max(float(getattr(machine, "wire_height_mm", 50.0) or 50.0), 10.0)
        out.append(VmBody("wire", _tube((0, 0, -5), (0, 0, span), 0.3, 8), "tool_cutting", "XY", tool=True))
        out.append(VmBody("lower guide", _tube((0, 0, -25), (0, 0, -5), 8.0), "vm_head", "XY", tool=True))
        out.append(VmBody("upper guide", _tube((0, 0, span), (0, 0, span + 20), 8.0), "vm_head", "XY", tool=True))
        head_low, head_high, head_r = span, span + 60.0, 8.0
    else:
        head_r = max(nut_d * 0.9, 26.0)
        if tool_mesh is not None:
            out.append(VmBody("cutter", tool_mesh, "tool_cutting", "XYZ", tool=True))
        out.append(VmBody("holder", _tube((0, 0, stick_out), (0, 0, stick_out + nut_l), nut_d / 2.0), "tool_shank", "XYZ",
                          tool=True))
        head_low = stick_out + nut_l
        head_high = head_low + 4.5 * head_r
        out.append(VmBody("spindle", _tube((0, 0, head_low), (0, 0, head_high), head_r), "vm_head", "XYZ"))

    # the frame that carries the head: behind it (Y+), never between the viewer at the front and the cut
    plate = head_r + 10.0
    style = frame_style(machine)
    # the view stays on the part, so a moving table shows as its frame moving over the part, like a gantry
    out.append(VmBody("head carriage", _box(-plate, plate, head_r, head_r + 14.0, head_low + 6.0, head_high), "vm_frame",
                      "XYZ", 0.9))
    if style == "column":
        thick = max(2.2 * head_r, 60.0)
        back = head_r + 14.0
        out.append(VmBody("head ram", _box(-thick / 2, thick / 2, back, back + 1.2 * thick, head_low + 10.0, head_high),
                          "vm_frame", "XYZ", 0.8))
        out.append(VmBody("column", _box(-thick * 0.7, thick * 0.7, back + 1.2 * thick, back + 2.2 * thick, bed_top - 12.0,
                                         z1 + head_high + 40.0), "vm_frame", "XY", 0.5))
    else:
        low = z1 + head_low * 0.4 + 10.0
        high = max(low + 45.0, z1 + head_high * 0.7)
        back = head_r + 16.0
        out.append(VmBody("bridge", _box(x0 - rim - 30.0, x1 + rim + 30.0, back, back + 40.0, low, high), "vm_frame", "Y", 0.8))
        for side, (a, b) in {"left": (x0 - rim - 30.0, x0 - rim - 4.0), "right": (x1 + rim + 4.0, x1 + rim + 30.0)}.items():
            out.append(VmBody(f"{side} upright", _box(a, b, back - 20.0, back + 60.0, bed_top - 12.0, high), "vm_frame", "Y", 0.8))

    # auxiliaries on the head
    if "dust" in aux:
        skirt = max(nut_d * 0.9, 24.0)
        low, high = max(stick_out * 0.35, 4.0), max(stick_out, 12.0)
        out.append(VmBody("dust shoe", _ring(skirt, skirt + 5.0, low, high), "vm_aux", "XYZ", 0.35))
        out.append(VmBody("dust hose", _tube((skirt + 18.0, 0, high - 4.0), (skirt + 18.0, 0, head_high + 40.0), 14.0), "vm_aux",
                          "XYZ", 0.5))
    if "fume" in aux:
        out.append(VmBody("fume nozzle", _tube((-head_r - 60.0, 0, head_low), (-head_r - 14.0, 0, 18.0), 10.0), "vm_aux", "XYZ", 0.5))
    for index, kind in enumerate(k for k in NOZZLE_KINDS if k in aux):
        angle = math.radians(200.0 + 35.0 * index)
        c, s = math.cos(angle), math.sin(angle)
        reach = head_r + 8.0
        out.append(VmBody(f"{kind.replace('_', ' ')} nozzle", _tube((c * reach, s * reach, head_low + 10.0), (c * 9.0, s * 9.0, 12.0), 2.6, 12),
                          "vm_aux", "XYZ"))
    if machine is not None and getattr(machine, "probe_present", False):
        thickness = max(float(getattr(machine, "probe_plate_mm", 0.0) or 0.0), 2.0)
        out.append(VmBody("probe plate", _box(x0 + 6.0, x0 + 46.0, y0 + 6.0, y0 + 36.0, bed_top, bed_top + thickness), "vm_aux"))
    if layout in ("table_table5", "head_table5"):
        out += _rotary_table(machine, bed_top, min(width, depth, 4.0 * height))
    return out


def _rotary_table(machine, bed_top: float, size: float) -> list[VmBody]:
    """5-axis tables: a round platter on its cradle at the rotary centre (it turns with the workpiece)."""
    cx, cy, cz = (float(v) for v in getattr(machine, "rotary_centre_mm", (0.0, 0.0, 0.0)))
    radius = max(size * 0.22, 30.0)
    platter = pv.Cylinder(center=(cx, cy, cz - 6.0), direction=(0, 0, 1), radius=radius, height=12.0, resolution=40)
    bodies = [VmBody("rotary platter", platter, "vm_frame", "ROTARY", 0.6)]
    if getattr(machine, "layout", "") == "table_table5":
        cradle = _box(cx - radius * 1.2, cx + radius * 1.2, cy - 14.0, cy + 14.0, cz - 34.0, cz - 12.5)
        bodies.append(VmBody("trunnion", cradle, "vm_frame", "ROTARY", 0.6))
    return bodies


def _lathe_bodies(tool_mesh) -> list[VmBody]:
    """A tool post in the lathe's side view (Z along the view's X, the radius upward)."""
    tip = pv.Cone(center=(0, 0, 5), direction=(0, 0, -1), height=10, radius=4, resolution=4)
    shank = _box(-6, 6, -6, 6, 10, 70)
    post = _box(-25, 25, -25, 25, 45, 95)
    slide = _box(-35, 35, -30, 30, 95, 125)
    return [VmBody("insert", tip, "tool_cutting", "XYZ", tool=True), VmBody("tool holder", shank, "tool_shank", "XYZ", tool=True),
            VmBody("tool post", post, "vm_head", "XYZ", 0.8), VmBody("cross slide", slide, "vm_frame", "XYZ", 0.6)]


def body_position(body: VmBody, tip_scene, machine_zero_scene) -> tuple[float, float, float]:
    """Where the body's actor goes: the tip on the axes that carry it, the machine's place on the others."""
    if body.moves == "ROTARY":  # placed like the rotary device: where the G-code turns the part about
        return (0.0, 0.0, 0.0)
    return tuple(float(tip_scene[i]) if axis in body.moves else float(machine_zero_scene[i])
                 for i, axis in enumerate("XYZ"))


def workpiece_matrix(machine, rotary: dict | None) -> np.ndarray:
    """4x4 that turns the workpiece (and its chuck or platter) to the given rotary angles."""
    from basicam.kinematics import KinematicSetup, _rot

    matrix = np.eye(4)
    if machine is None or not rotary:
        return matrix
    setup = KinematicSetup.of(machine)
    device = machine.rotary_device()
    centre = np.asarray(device.centre_mm if device is not None else setup.centre_mm, dtype=float)
    rotation = np.eye(3)
    for letter in ("A", "B", "C"):  # the tilt carries the turntable: tilt first, C last
        if letter not in rotary or (letter == "B" and setup.layout == "head_table5"):
            continue
        axis = letter
        if device is not None and letter == device.axis:
            axis = "A" if device.orientation == "X" else "B"
        rotation = rotation @ _rot(axis, float(rotary[letter]))
    matrix[:3, :3] = rotation
    matrix[:3, 3] = centre - rotation @ centre
    return matrix


def advance(segments, index: int, along: float, distance: float) -> tuple[int, float]:
    """Move ``distance`` further: (segment being travelled, mm travelled on it). Stops at the last end."""
    while index < len(segments):
        length = math.dist(segments[index].start, segments[index].end)
        if along + distance < length:
            return index, along + distance
        distance -= max(length - along, 0.0)
        along = 0.0
        if index == len(segments) - 1:
            return index, length
        index += 1
    return max(len(segments) - 1, 0), 0.0


def point_on(segment, along: float) -> tuple[float, float, float]:
    length = math.dist(segment.start, segment.end)
    share = 1.0 if length < 1e-9 else min(max(along / length, 0.0), 1.0)
    return tuple(a + (b - a) * share for a, b in zip(segment.start, segment.end))


def view_point(point, metadata=None) -> tuple[float, float, float]:
    """Segment coordinates -> view: lathe moves (x = radius, z along the spindle) are shown with the spindle
    along X, like the stock and the chuck."""
    if metadata and metadata.get("lathe"):
        return (float(point[2]), float(point[1]), float(point[0]))
    return tuple(float(v) for v in point)


__all__ = ["VmBody", "advance", "body_position", "envelope", "frame_style", "machine_bodies", "point_on", "view_point",
           "workpiece_matrix"]
