"""Text as cuttable geometry (v12 Blocks 5 and 6). No Qt at import; the outlines of an installed font come from the
Rust module when it is there and has the letters, otherwise from Qt.

A text keeps its own shapes (``polygons`` with holes, or ``strokes`` for single-line fonts) in millimeters beside
the settings it was made from, so a project opens and cuts the same on a computer without the font. Its sketch
entity is a frame: lower-left corner on the last baseline, lower-right, upper-right, upper-left. Moving, turning,
scaling or mirroring the frame moves the letters with it.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import numpy as np
from shapely.geometry import LineString, MultiLineString, Polygon
from shapely.ops import linemerge, polygonize, unary_union

from basicam import stroke_font

KIND = "Text"
TOLERANCE_MM = 0.002  # chord error of the curves
LINE_PITCH_EM = 1.2
BOLD_EM = 0.02  # each side, for a family without a bold face
SLANT = 0.2126  # tan 12 degrees, for a family without an italic face
EM_PIXELS = 4096
ALIGNMENTS = ("Left", "Center", "Right")


@dataclass(frozen=True)
class FontFace:
    family: str
    style: str = "Regular"
    path: str = ""  # "" = only Qt knows the file
    index: int = 0
    weight: int = 400
    italic: bool = False


@dataclass
class TextSpec:
    text: str = ""
    family: str = stroke_font.FAMILY
    height_mm: float = 10.0  # of the capitals
    bold: bool = False
    italic: bool = False
    letter_spacing_mm: float = 0.0
    line_spacing: float = 1.0
    align: str = "Left"

    def problems(self) -> list[str]:
        out = []
        if not self.text.strip():
            out.append("Type the text first.")
        if not 0.2 <= self.height_mm <= 2000.0:
            out.append("The height must be 0.2 to 2000 mm.")
        return out


def pick_face(faces, bold: bool, italic: bool) -> FontFace:
    """The face nearest to what was asked: slant first, then weight (700 for bold, 400 otherwise)."""
    wanted = 700 if bold else 400
    return min(faces, key=lambda f: (bool(f.italic) != bool(italic), abs(int(f.weight) - wanted), len(f.style)))


# ---------------------------------------------------------------- outlines of one line, in em
def _flatten(points, tolerance: float) -> list[tuple[float, float]]:
    """A cubic as chords within ``tolerance``."""
    a, b, c, d = (np.asarray(p, dtype=float) for p in points)
    bend = max(np.hypot(*(a - 2 * b + c)), np.hypot(*(b - 2 * c + d)))
    n = int(min(256, max(1, math.ceil(math.sqrt(0.75 * bend / tolerance)))))
    t = (np.arange(1, n + 1) / n)[:, None]
    u = 1.0 - t
    return [tuple(p) for p in u**3 * a + 3 * u**2 * t * b + 3 * u * t**2 * c + t**3 * d]


def _qt_family(face: FontFace) -> str:
    from PySide6.QtGui import QFontDatabase

    if face.family in QFontDatabase.families():
        return face.family
    if face.path:  # the two engines name some families differently: load the very file
        loaded = QFontDatabase.applicationFontFamilies(QFontDatabase.addApplicationFont(face.path))
        if loaded:
            return loaded[0]
    return face.family


def _qt_font(face: FontFace):
    """The font at ``EM_PIXELS``. Qt 6.12 can answer a first request with another installed font and then keeps
    that answer for the same request; asking once without the style name finds the right one."""
    from PySide6.QtGui import QFont, QRawFont

    family = _qt_family(face)

    def make(style: str):
        font = QFont(family)
        if style:
            font.setStyleName(style)
        font.setWeight(QFont.Weight(max(1, min(1000, int(face.weight)))))
        font.setItalic(bool(face.italic))
        font.setPixelSize(EM_PIXELS)
        font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        font.setStyleStrategy(QFont.StyleStrategy.ForceOutline)
        return font

    font = make(face.style)
    if face.style and QRawFont.fromFont(font).familyName() != family:
        plain = make("")
        if QRawFont.fromFont(plain).familyName() == family:
            again = make(face.style)
            return again if QRawFont.fromFont(again).familyName() == family else plain
    return font


def outline_qt(face: FontFace, line: str, letter_spacing: float, tolerance: float):
    """(rings, width, cap height) in em, as Qt sets the line (any script, missing letters from other fonts)."""
    from PySide6.QtGui import QFontMetricsF, QPainterPath

    font = _qt_font(face)
    if letter_spacing:
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, letter_spacing * EM_PIXELS)
    path = QPainterPath()
    path.addText(0.0, 0.0, font, line)
    rings: list[list[tuple[float, float]]] = []
    ring: list[tuple[float, float]] = []
    i, count = 0, path.elementCount()
    while i < count:
        e = path.elementAt(i)
        at = (e.x, -e.y)
        if e.isMoveTo():
            rings.append(ring)
            ring = [at]
        elif e.isLineTo():
            ring.append(at)
        else:  # a curve: this element and the next two
            c2, end = path.elementAt(i + 1), path.elementAt(i + 2)
            ring += _flatten((ring[-1], at, (c2.x, -c2.y), (end.x, -end.y)), tolerance * EM_PIXELS)
            i += 2
        i += 1
    rings.append(ring)
    width = QFontMetricsF(font).horizontalAdvance(line) / EM_PIXELS - (letter_spacing if line else 0.0)
    cap_path = QPainterPath()
    cap_path.addText(0.0, 0.0, font, "H")
    cap = -cap_path.boundingRect().top() / EM_PIXELS
    return [np.asarray(r, dtype=float) / EM_PIXELS for r in rings if len(r) > 2], width, cap if cap > 0.0 else 0.7


def outline_rust(face: FontFace, line: str, letter_spacing: float, tolerance: float):
    """As ``outline_qt``, from the Rust module; None when Qt has to set the line."""
    from basicam import accel

    if not accel.HAS_RUST_FONTS or not face.path:
        return None
    try:
        made = accel.rs.outline_text(face.path, int(face.index), line, float(letter_spacing), LINE_PITCH_EM, float(tolerance))
    except ValueError:
        return None  # the file went away or is damaged: Qt uses its own copy or another font
    if made is None:
        return None
    rings, widths, cap = made
    return rings, widths[0], cap


def filled(rings) -> list[Polygon]:
    """Letters from their outlines by the non-zero rule: overlapping strokes join, counters stay open."""
    lines = []
    for ring in rings:
        ring = np.asarray(ring, dtype=float)
        if len(ring) > 2:
            lines.append(LineString(np.vstack((ring, ring[:1]))))
    if not lines:
        return []
    faces = [f for f in polygonize(unary_union(lines)) if f.area > 0.0]
    if not faces:
        return []
    spots = np.asarray([f.representative_point().coords[0] for f in faces])
    winding = np.zeros(len(faces), dtype=int)
    for line in lines:
        xy = np.asarray(line.coords)
        x1, y1, x2, y2 = xy[:-1, 0], xy[:-1, 1], xy[1:, 0], xy[1:, 1]
        near = np.nonzero((spots[:, 0] >= xy[:, 0].min()) & (spots[:, 0] <= xy[:, 0].max())
                          & (spots[:, 1] >= xy[:, 1].min()) & (spots[:, 1] <= xy[:, 1].max()))[0]
        for k in near:
            px, py = spots[k]
            side = (x2 - x1) * (py - y1) - (px - x1) * (y2 - y1)
            winding[k] += int(np.count_nonzero((y1 <= py) & (y2 > py) & (side > 0)))
            winding[k] -= int(np.count_nonzero((y1 > py) & (y2 <= py) & (side < 0)))
    solid = unary_union([f for f, w in zip(faces, winding) if w != 0])
    if solid.is_empty:
        return []
    return list(solid.geoms) if hasattr(solid, "geoms") else [solid]


def _strokes_of(rings) -> list[list[tuple[float, float]]]:
    """Single-line fonts run along each stroke and back: every piece once."""
    merged = unary_union([LineString(np.vstack((r, r[:1]))) for r in rings if len(r) > 1])
    if isinstance(merged, MultiLineString):  # linemerge refuses one single line (the letter "I")
        merged = linemerge(merged)
    return [list(g.coords) for g in (merged.geoms if isinstance(merged, MultiLineString) else [merged]) if g.length > 0.0]


# ---------------------------------------------------------------- the whole text, in mm
def make_text(spec: TextSpec, faces=()) -> dict:
    """The settings of ``spec`` with the shapes: ``polygons`` [[outer, hole, ...], ...], ``strokes`` [[x, y], ...],
    ``width`` and ``frame_height``. Raises ValueError with the reason when nothing can be cut."""
    problems = spec.problems()
    if problems:
        raise ValueError(" ".join(problems))
    lines = [line.rstrip() for line in spec.text.replace("\r\n", "\n").split("\n")]
    while lines and not lines[-1].strip():
        lines.pop()
    builtin = spec.family == stroke_font.FAMILY
    if not builtin and not faces:
        raise ValueError(f"The font \u201c{spec.family}\u201d is not installed on this computer.")
    if builtin:
        absent = stroke_font.missing(spec.text)
        if absent:
            raise ValueError(f"{stroke_font.FAMILY} has no " + " ".join(absent[:12]) + ". Choose another font for these letters.")
        pitch = 1.65 * spec.height_mm * spec.line_spacing
    else:
        face = pick_face(faces, spec.bold, spec.italic)
        scale = None
    laid: list[tuple[list, list, float]] = []  # (polygons, strokes, width) of each line, mm, baseline at 0
    for line in lines:
        if builtin:
            strokes, width = stroke_font.outline_line(line, spec.letter_spacing_mm / spec.height_mm, TOLERANCE_MM / spec.height_mm)
            lean = SLANT if spec.italic else 0.0
            laid.append(([], [np.asarray([(x + y * lean, y) for x, y in s]) * spec.height_mm for s in strokes], width * spec.height_mm))
            continue
        if scale is None:
            _rings, _width, cap = outline_rust(face, "H", 0.0, 0.01) or outline_qt(face, "H", 0.0, 0.01)
            scale = spec.height_mm / cap  # mm per em
        rings, width, _cap = (outline_rust(face, line, spec.letter_spacing_mm / scale, TOLERANCE_MM / scale)
                              or outline_qt(face, line, spec.letter_spacing_mm / scale, TOLERANCE_MM / scale))
        rings = [np.asarray(r, dtype=float) * scale for r in rings]
        if spec.italic and not face.italic:
            rings = [np.column_stack((r[:, 0] + r[:, 1] * SLANT, r[:, 1])) for r in rings]
        solids = filled(rings)
        length = sum(LineString(r).length for r in rings)
        strokes = []
        if rings and sum(p.area for p in solids) < length * spec.height_mm * 1e-4:  # no width: a single-line font
            solids, strokes = [], [np.asarray(s) for s in _strokes_of(rings)]
        elif spec.bold and face.weight < 600:
            solids = [p.buffer(BOLD_EM * scale, join_style=1, quad_segs=8) for p in solids]
            solid = unary_union(solids)
            solids = list(solid.geoms) if hasattr(solid, "geoms") else [solid]
        laid.append((solids, strokes, width * scale))
    if not builtin:
        pitch = LINE_PITCH_EM * scale * spec.line_spacing
    total = max((w for _p, _s, w in laid), default=0.0)
    shift = {"Center": 0.5, "Right": 1.0}.get(spec.align, 0.0)
    polygons, strokes = [], []

    def placed(points, dx: float, dy: float) -> list[list[float]]:
        return (np.asarray(points, dtype=float)[:, :2] + (dx, dy)).round(5).tolist()

    for row, (solids, lines_, width) in enumerate(laid):
        dx, dy = (total - width) * shift, (len(laid) - 1 - row) * pitch
        for p in solids:
            polygons.append([placed(p.exterior.coords, dx, dy)] + [placed(i.coords, dx, dy) for i in p.interiors])
        strokes += [placed(s, dx, dy) for s in lines_]
    if not polygons and not strokes:
        raise ValueError("This text has nothing to cut: only spaces, or letters without a shape in this font.")
    return {**asdict(spec), "polygons": polygons, "strokes": strokes, "width": round(max(total, 1e-3), 5),
            "frame_height": round((len(laid) - 1) * pitch + spec.height_mm, 5)}


def spec_of(data: dict) -> TextSpec:
    """The settings part of a saved text; unknown keys are left out."""
    known = {k: data[k] for k in TextSpec.__dataclass_fields__ if k in data}
    return TextSpec(**known)


# ---------------------------------------------------------------- the sketch entity
def frame_points(plane, data: dict, origin_uv: tuple[float, float], angle_deg: float = 0.0) -> np.ndarray:
    """World points of the frame, lower-left first and closed."""
    a = math.radians(angle_deg)
    x, y = (math.cos(a), math.sin(a)), (-math.sin(a), math.cos(a))
    w, h = float(data["width"]), float(data["frame_height"])
    u, v = origin_uv
    corners = [(0.0, 0.0), (w, 0.0), (w, h), (0.0, h), (0.0, 0.0)]
    return np.asarray([plane.uv_to_world(u + i * x[0] + j * y[0], v + i * x[1] + j * y[1]) for i, j in corners], dtype=float)


def _map(feat):
    """2D text coordinates -> world, from the frame as it is now."""
    p = np.asarray(feat.points, dtype=float)
    data = feat.text
    ex, ey = (p[1] - p[0]) / float(data["width"]), (p[3] - p[0]) / float(data["frame_height"])
    return lambda ring: p[0] + np.asarray(ring, dtype=float) @ np.vstack((ex, ey))


def is_text(feat) -> bool:
    return getattr(feat, "kind", "") == KIND and bool(getattr(feat, "text", None))


def polylines(feat) -> list[np.ndarray]:
    """Every outline and stroke in the world, for drawing and export."""
    to_world = _map(feat)
    return [to_world(r) for rings in feat.text["polygons"] for r in rings] + [to_world(s) for s in feat.text["strokes"]]


def regions(feat, plane) -> list[Polygon]:
    """The letters on the sketch plane (uv), counters as holes."""
    to_world = _map(feat)

    def uv(ring):
        return [tuple(map(float, plane.world_to_uv(p))) for p in to_world(ring)]

    return [Polygon(uv(rings[0]), [uv(r) for r in rings[1:]]) for rings in feat.text["polygons"]]


def strokes(feat, plane) -> list[LineString]:
    to_world = _map(feat)
    return [LineString([tuple(map(float, plane.world_to_uv(p))) for p in to_world(s)]) for s in feat.text["strokes"]]


def tool_paths(feat, plane, kind: str, side: str, tool_diameter_mm: float, stepover_mm: float) -> list[list[tuple[float, float]]]:
    """Tool-center paths (uv) of a text for Engrave, Pocket, Profile and Trace. Raises ValueError when the tool
    does not fit, instead of cutting something else."""
    from basicam.contours import _rings, pocket_rings

    radius = float(tool_diameter_mm) / 2.0
    lines = [list(s.coords) for s in strokes(feat, plane)]
    letters = regions(feat, plane)
    if kind in ("Engrave", "Trace"):
        return lines + [r for p in letters for r in _rings(p)]
    if not letters:
        raise ValueError(f"{feat.name}: a single-line font has no inside to {kind.lower()}. Use Engrave.")
    if kind == "Pocket":
        made = [pocket_rings(p, radius, stepover_mm) for p in letters]
        empty = sum(1 for rings in made if not rings)
        if empty == len(made):
            raise ValueError(f"{feat.name}: a {tool_diameter_mm:g} mm tool is wider than every stroke of the letters. "
                             "Use a smaller tool, larger text or Engrave.")
        return [r for rings in made for r in rings]
    solid = unary_union(letters)
    if side.casefold().startswith("on"):
        return _rings(solid)
    inside = side.casefold().startswith("in")
    paths = _rings(solid.buffer(-radius if inside else radius, join_style=1))
    if not paths:
        raise ValueError(f"{feat.name}: a {tool_diameter_mm:g} mm tool does not fit inside the letters. "
                         "Use a smaller tool or cut outside.")
    return paths


def skipped_parts(feat, plane, tool_diameter_mm: float) -> int:
    """Letter parts a pocket with this tool leaves out (thinner than the tool)."""
    return sum(1 for p in regions(feat, plane) if p.buffer(-float(tool_diameter_mm) / 2.0).is_empty)
