"""Smart Dimension (sketch-engine.spec B7), no Qt: what a selection dimensions, a safe
arithmetic parser for typed values, measured values and label geometry."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

import numpy as np

from basicam.sketch_solver import plane_for, reference_points

LINE_KINDS = ("Line", "Construction line")
ROUND_KINDS = ("Circle", "Curve")
CIRCLE_LIKE = ("Circle", "Polygon")  # one pick (edge or centre) = diameter; edge + centre = radius  # a circle or arc picked with another entity measures to its centre
ANGULAR_KINDS = ("Angle", "LineAngle", "ArcAngle")
_UNITS_MM = {
    "mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4, "inch": 25.4, "inches": 25.4, '"': 25.4,
    "ft": 304.8, "foot": 304.8, "feet": 304.8, "'": 304.8,
}


# ---------------------------------------------------------------- inference
@dataclass
class Pick:
    """One picked item: an entity, or a point of it (point_index from reference_points)."""

    entity_id: str
    kind: str
    point_index: int | None = None


@dataclass
class DimensionPlan:
    kind: str  # SketchDimension kind
    targets: list[str] = field(default_factory=list)
    point_refs: list[int] = field(default_factory=list)
    orientable: bool = False  # aligned / horizontal / vertical chosen by mouse position
    angular: bool = False
    condition: str = ""  # "min" / "max" (circle side, Shift) or "supplement" (two-line angle quadrant)

    @property
    def owner(self) -> str:
        return self.targets[-1] if self.targets else ""


def infer_dimension(picks: list[Pick]) -> DimensionPlan | None:
    """The dimension a selection makes (SolidWorks Smart Dimension rules, spec B7)."""
    if not picks:
        return None
    if len(picks) == 1:
        p = picks[0]
        if p.kind in CIRCLE_LIKE and p.point_index in (None, 0):
            return DimensionPlan("Diameter", [p.entity_id])  # the edge or the centre: its diameter
        if p.kind == "Curve" and p.point_index in (None, 0):
            return DimensionPlan("Radius", [p.entity_id])  # arcs are always radii
        if p.point_index is not None or p.kind == "Point":
            return DimensionPlan("X", [p.entity_id], [p.point_index or 0], orientable=True)  # from the origin
        if p.kind in LINE_KINDS:
            return DimensionPlan("Length", [p.entity_id], orientable=True)  # v8: H / V extent or angle by cursor
        if p.kind == "Circle":
            return DimensionPlan("Diameter", [p.entity_id])
        if p.kind == "Slot":
            return DimensionPlan("SlotWidth", [p.entity_id])  # v8 Block 3 (corner radius: see the app)
        if p.kind == "Curve":
            return DimensionPlan("Radius", [p.entity_id])
        if p.kind == "Rectangle":
            return DimensionPlan("Width", [p.entity_id], orientable=True)
        return None
    a, b = picks[0], picks[1]
    if a.entity_id == b.entity_id and a.kind in CIRCLE_LIKE + ("Curve",):
        indexes = {a.point_index, b.point_index}
        if indexes == {None, 0} or (a.kind == "Curve" and 0 in indexes):
            return DimensionPlan("Radius", [a.entity_id])  # edge and centre of the same circle: radius
        if a.kind == "Curve" and None in indexes:
            return DimensionPlan("ArcLength", [a.entity_id])  # an arc, then its own end point
    a_point = a.point_index is not None or a.kind == "Point"
    b_point = b.point_index is not None or b.kind == "Point"
    a_centre = a.kind in ROUND_KINDS and a.point_index is None
    b_centre = b.kind in ROUND_KINDS and b.point_index is None
    if (a_point or a_centre) and (b_point or b_centre):
        return DimensionPlan(
            "Distance", [a.entity_id, b.entity_id], [a.point_index or 0, b.point_index or 0], orientable=True
        )
    if (a_point or a_centre) and b.kind in LINE_KINDS:
        return DimensionPlan("PointLine", [a.entity_id, b.entity_id], [a.point_index or 0, 0])
    if (b_point or b_centre) and a.kind in LINE_KINDS:
        return DimensionPlan("PointLine", [b.entity_id, a.entity_id], [b.point_index or 0, 0])
    if a.kind in LINE_KINDS and b.kind in LINE_KINDS:
        return DimensionPlan("Angle", [a.entity_id, b.entity_id], angular=True)  # parallel: see refine_plan
    return None


_ORIENT_CODE = {"HDistance": "H", "X": "H", "Width": "H", "VDistance": "V", "Y": "V", "Height": "V",
                "Distance": "A", "Length": "A"}


def orient(uv_points, mouse_uv, previous: str | None = None, band: float = 0.0) -> str:
    """SOLIDWORKS placement rule for a dimension between points (v8 Block 2): 'H' when the cursor is above
    or below the pair (between them in u), 'V' when left or right (between them in v), else 'A' (aligned,
    beside the joining line). ``previous`` ('H' / 'V' / 'A') widens its own region by ``band`` (uv units)
    so the type does not flicker at a boundary."""
    uv = np.asarray(uv_points, dtype=float).reshape(-1, 2)
    mu, mv = float(mouse_uv[0]), float(mouse_uv[1])
    umin, umax = float(uv[:, 0].min()), float(uv[:, 0].max())
    vmin, vmax = float(uv[:, 1].min()), float(uv[:, 1].max())
    b = abs(float(band))

    def inside(lo, hi, x, grow):
        return lo - grow <= x <= hi + grow

    gu = b if previous == "H" else -b if previous else 0.0  # the u range that makes H
    gv = b if previous == "V" else -b if previous else 0.0
    ov = -b if previous == "H" else b if previous == "A" else 0.0  # v range that counts as "beside", for H
    ou = -b if previous == "V" else b if previous == "A" else 0.0
    h = inside(umin, umax, mu, gu) and not inside(vmin, vmax, mv, ov)
    v = inside(vmin, vmax, mv, gv) and not inside(umin, umax, mu, ou)
    if h and v:
        return previous if previous in ("H", "V") else "H"
    return "H" if h else "V" if v else "A"


def _line_uv(feat, plane):
    return (np.asarray(plane.world_to_uv(np.asarray(feat.points[0], float)), dtype=float),
            np.asarray(plane.world_to_uv(np.asarray(feat.points[-1], float)), dtype=float))


def angle_condition(features: dict, targets: list[str], mouse_uv) -> str:
    """Two lines: which of the angle / its supplement the cursor's quadrant shows ("" or "supplement")."""
    a, b = (features[t] for t in targets[:2])
    plane = plane_for([a, b])
    (a0, a1), (b0, b1) = _line_uv(a, plane), _line_uv(b, plane)
    da, db = a1 - a0, b1 - b0
    denom = float(da[0] * db[1] - da[1] * db[0])
    if abs(denom) < 1e-12:
        return ""
    t = float((b0 - a0)[0] * db[1] - (b0 - a0)[1] * db[0]) / denom
    vertex = a0 + da * t
    m = np.asarray(mouse_uv, dtype=float)[:2] - vertex
    sa = 1.0 if float(np.dot(m, da)) >= 0 else -1.0
    sb = 1.0 if float(np.dot(m, db)) >= 0 else -1.0
    return "supplement" if sa * sb < 0 else ""


def refine_plan(plan: DimensionPlan, features: dict, mouse_uv=None, previous: str | None = None,
                band: float = 0.0) -> DimensionPlan:
    """Settle choices that depend on geometry or mouse position (parallel lines, H/V/aligned, the angle
    quadrant). ``previous`` is the kind shown a moment ago (dead band against flicker)."""
    if plan.kind == "Angle" and len(plan.targets) == 2:
        a, b = (features[t] for t in plan.targets)
        da, db = (np.asarray(f.points[-1], float) - np.asarray(f.points[0], float) for f in (a, b))
        cross = float(np.linalg.norm(np.cross(da, db)))
        if cross <= 1e-6 * max(float(np.linalg.norm(da) * np.linalg.norm(db)), 1e-12):
            # parallel lines: distance between them (point of the second to the first line)
            return DimensionPlan("PointLine", [plan.targets[1], plan.targets[0]], [0, 0])
        condition = angle_condition(features, plan.targets, mouse_uv) if mouse_uv is not None else plan.condition
        return DimensionPlan("Angle", plan.targets, plan.point_refs, angular=True, condition=condition)
    if not plan.orientable or mouse_uv is None:
        return plan
    code = _ORIENT_CODE.get(previous or "", "A" if previous else None)
    first = features.get(plan.targets[0]) if plan.targets else None
    single_line = (first is not None and first.kind in LINE_KINDS and plan.kind in ("Length", "HDistance", "VDistance", "LineAngle")
                   and all(t == plan.targets[0] for t in plan.targets))
    if single_line:
        lid = plan.targets[0]
        plane = plane_for([first])
        a, b = _line_uv(first, plane)
        d = b - a
        length = float(np.linalg.norm(d))
        m = np.asarray(mouse_uv, dtype=float)[:2]
        if length > 1e-9:
            t = float(np.dot(m - a, d)) / (length * length)
            perp = abs(float(d[0] * (m - a)[1] - d[1] * (m - a)[0])) / length
            beyond = (t - 1.0) if t > 1.0 else -t if t < 0.0 else 0.0
            wedge = 0.35 * beyond * length + (band if previous == "LineAngle" else 0.0)
            if beyond > 0.0 and perp <= wedge:
                # beside the end, along the line: the angle to the sketch horizontal (SOLIDWORKS)
                return DimensionPlan("LineAngle", [lid], [], orientable=True, angular=True)
        side = orient([a, b], m, code, band)
        if side == "H":
            return DimensionPlan("HDistance", [lid, lid], [0, 1], orientable=True)
        if side == "V":
            return DimensionPlan("VDistance", [lid, lid], [0, 1], orientable=True)
        return DimensionPlan("Length", [lid], [], orientable=True)
    pts = _plan_points(plan, features)
    if plan.kind in ("Width", "Height"):
        pts = list(reference_points(features[plan.targets[0]]))
    if not pts:
        return plan
    sketch_plane = plane_for([features[t] for t in plan.targets])
    uv = np.asarray([sketch_plane.world_to_uv(p) for p in pts], dtype=float)
    side = orient(uv, mouse_uv, code, band)
    if plan.kind in ("Distance", "HDistance", "VDistance"):
        kind = {"H": "HDistance", "V": "VDistance"}.get(side, "Distance")
        return DimensionPlan(kind, plan.targets, plan.point_refs, orientable=True, condition=plan.condition)
    if plan.kind in ("X", "Y"):
        # one point to the origin: label above/below -> X (horizontal), left/right -> Y
        return DimensionPlan("Y" if side == "V" else "X", plan.targets, plan.point_refs, orientable=True)
    if plan.kind in ("Width", "Height"):
        return DimensionPlan("Height" if side == "V" else "Width", plan.targets, plan.point_refs, orientable=True)
    return plan


def _plan_points(plan: DimensionPlan, features: dict) -> list[np.ndarray]:
    pts = []
    for index, target in enumerate(plan.targets):
        feat = features.get(target)
        if feat is None:
            continue
        refs = reference_points(feat)
        if feat.kind in ("Rectangle",) and plan.kind in ("Width", "Height"):
            pts.extend(refs[0:2] if plan.kind == "Width" else refs[1:3])
            continue
        if feat.kind == "Slot" and plan.kind == "SlotWidth" and len(refs) >= 4:
            pts.extend(refs[2:4])  # across the slot at its first centre
            continue
        point_index = plan.point_refs[index] if index < len(plan.point_refs) else 0
        if refs:
            pts.append(np.asarray(refs[min(point_index, len(refs) - 1)], dtype=float))
    if plan.kind in ("X", "Y"):
        pts.append(np.zeros(3))
    return pts


# ---------------------------------------------------------------- measuring
def feature_radius(feat) -> float | None:
    """Radius of a circle or arc feature (None for anything else)."""
    refs = reference_points(feat)
    if feat.kind == "Circle" and refs:
        pts = np.asarray(feat.points, dtype=float)
        return float(np.mean(np.linalg.norm(pts - np.asarray(refs[0], float), axis=1)))
    if feat.kind in ("Curve", "Polygon") and len(refs) >= 3:
        return float(np.linalg.norm(np.asarray(refs[1], float) - np.asarray(refs[0], float)))
    return None


def _arc_sweep(feat, plane) -> float | None:
    """Counter-clockwise sweep (radians) of an arc from its start to its end reference point."""
    refs = reference_points(feat)
    if feat.kind != "Curve" or len(refs) < 3:
        return None
    c, s, e = (np.asarray(plane.world_to_uv(np.asarray(r, float)), dtype=float) for r in refs[:3])
    a0 = math.atan2(s[1] - c[1], s[0] - c[0])
    a1 = math.atan2(e[1] - c[1], e[0] - c[0])
    sweep = (a1 - a0) % (2.0 * math.pi)
    return sweep if sweep > 1e-12 else 2.0 * math.pi


def measure(kind: str, targets: list[str], point_refs: list[int], features: dict, condition: str = "") -> float | None:
    """Current geometric value of a dimension (driven dimensions show this)."""
    feats = [features.get(t) for t in targets]
    if not feats or any(f is None for f in feats):
        return None
    plane = plane_for(feats)

    def point(i):
        refs = reference_points(feats[i])
        index = point_refs[i] if i < len(point_refs) else 0
        return np.asarray(refs[min(index, len(refs) - 1)], dtype=float)

    def uv(p):
        return np.asarray(plane.world_to_uv(p), dtype=float)

    first = feats[0]
    if kind == "SlotWidth" and first.kind == "Slot":
        refs = reference_points(first)
        return 2.0 * float(np.linalg.norm(np.asarray(refs[2], float) - np.asarray(refs[0], float))) if len(refs) >= 3 else None
    if kind == "CornerRadius" and first.kind == "Slot":
        return float(getattr(first, "corner_radius", 0.0) or 0.0)
    if kind in ("ArcLength", "ArcAngle"):
        sweep, radius = _arc_sweep(first, plane), feature_radius(first)
        if sweep is None or radius is None:
            return None
        return math.degrees(sweep) if kind == "ArcAngle" else radius * sweep
    if kind == "LineAngle" and len(first.points) >= 2:
        d = uv(np.asarray(first.points[-1], float)) - uv(np.asarray(first.points[0], float))
        length = float(np.linalg.norm(d))
        return math.degrees(math.acos(min(max(float(d[0]) / length, -1.0), 1.0))) if length > 1e-12 else None
    if kind == "Length" and len(first.points) >= 2:
        return float(np.linalg.norm(np.asarray(first.points[-1]) - np.asarray(first.points[0])))
    if kind in ("Diameter", "Radius"):
        refs = reference_points(first)
        centre = np.asarray(refs[0], dtype=float)
        pts = np.asarray(first.points, dtype=float)
        radius = float(np.mean(np.linalg.norm(pts - centre, axis=1))) if first.kind not in ("Slot", "Polygon") else float(
            np.linalg.norm(np.asarray(refs[2 if first.kind == "Slot" else 1]) - centre)
        )
        return 2.0 * radius if kind == "Diameter" else radius
    if kind in ("Width", "Height") and first.kind == "Rectangle":
        refs = reference_points(first)
        return float(np.linalg.norm(refs[1] - refs[0])) if kind == "Width" else float(np.linalg.norm(refs[2] - refs[1]))
    if kind in ("X", "Y", "Z"):
        p = point(0)
        return float(p["XYZ".index(kind)])
    if kind == "Distance" and len(feats) == 2:
        value = float(np.linalg.norm(point(1) - point(0)))
        if condition in ("min", "max"):
            radii = [feature_radius(f) or 0.0 for i, f in enumerate(feats)
                     if f.kind in ROUND_KINDS and (point_refs[i] if i < len(point_refs) else 0) == 0]
            value = value - sum(radii) if condition == "min" else value + sum(radii)
        return value
    if kind in ("HDistance", "VDistance") and len(feats) == 2:
        d = uv(point(1)) - uv(point(0))
        value = abs(float(d[0] if kind == "HDistance" else d[1]))
        if condition in ("min", "max"):
            radii = [feature_radius(f) or 0.0 for i, f in enumerate(feats)
                     if f.kind in ROUND_KINDS and (point_refs[i] if i < len(point_refs) else 0) == 0]
            value = value - sum(radii) if condition == "min" else value + sum(radii)
        return value
    if kind == "PointLine" and len(feats) == 2:
        p = uv(point(0))
        a, b = (uv(np.asarray(feats[1].points[i], dtype=float)) for i in (0, -1))
        ab = b - a
        length = float(np.linalg.norm(ab))
        if length <= 1e-12:
            return None
        value = abs(float(ab[0] * (p - a)[1] - ab[1] * (p - a)[0])) / length
        if condition in ("min", "max") and first.kind in ROUND_KINDS:
            radius = feature_radius(first) or 0.0
            value = value - radius if condition == "min" else value + radius
        return value
    if kind == "Angle" and len(feats) == 2:
        da, db = (uv(np.asarray(f.points[-1], float)) - uv(np.asarray(f.points[0], float)) for f in feats)
        cosine = float(np.dot(da, db)) / max(float(np.linalg.norm(da) * np.linalg.norm(db)), 1e-12)
        angle = math.degrees(math.acos(min(max(cosine, -1.0), 1.0)))
        return 180.0 - angle if condition == "supplement" else angle
    return None


# ---------------------------------------------------------------- label geometry
def _arrow_uv(tip, toward, size: float) -> list[tuple[np.ndarray, np.ndarray]]:
    """Two short uv segments forming an arrowhead at ``tip`` whose wings point back toward ``toward``."""
    d = np.asarray(toward, dtype=float) - np.asarray(tip, dtype=float)
    length = float(np.linalg.norm(d))
    if size <= 0 or length < 1e-12:
        return []
    d = d / length * size
    out = []
    for sign in (1.0, -1.0):
        c, s = math.cos(math.radians(22.0)), sign * math.sin(math.radians(22.0))
        wing = np.array([d[0] * c - d[1] * s, d[0] * s + d[1] * c])
        out.append((np.asarray(tip, dtype=float), np.asarray(tip, dtype=float) + wing))
    return out


def _round_side(feat, centre_uv, toward_uv, condition: str):
    """The point on a circle / arc nearest (min) or farthest (max) from ``toward_uv`` along the centre line."""
    radius = feature_radius(feat) or 0.0
    d = np.asarray(toward_uv, float) - np.asarray(centre_uv, float)
    length = float(np.linalg.norm(d))
    if length < 1e-12 or radius <= 0:
        return np.asarray(centre_uv, float)
    unit = d / length
    return np.asarray(centre_uv, float) + unit * radius * (1.0 if condition == "min" else -1.0)


def label_geometry(kind: str, targets: list[str], point_refs: list[int], label_offset, features: dict,
                   condition: str = "", arrow: float = 0.0):
    """(segments [(2, 3) arrays], label world position) for drawing a dimension. ``arrow`` (world units)
    adds arrowheads and a small gap between the geometry and the extension lines (v8 Block 2)."""
    feats = [features.get(t) for t in targets]
    if not feats or any(f is None for f in feats):
        return [], None
    plane = plane_for(feats)
    offset = np.asarray(label_offset if label_offset else (0.0, 0.0), dtype=float)[:2]

    def world(u, v):
        return np.asarray(plane.uv_to_world(float(u), float(v)), dtype=float)

    def to_uv(p):
        return np.asarray(plane.world_to_uv(np.asarray(p, dtype=float)), dtype=float)

    def segs(pairs):
        return [np.vstack((world(*a), world(*b))) for a, b in pairs]

    plan = DimensionPlan(kind, targets, point_refs)
    if kind == "Length":
        pts = [np.asarray(feats[0].points[0], float), np.asarray(feats[0].points[-1], float)]
    elif kind == "CornerRadius":
        anchor_uv = label_anchor_uv(kind, targets, point_refs, features)
        if anchor_uv is None:
            return [], None
        label = world(*(anchor_uv + offset))
        return [np.vstack((world(*anchor_uv), label))] + segs(_arrow_uv(anchor_uv, anchor_uv + offset, arrow)), label
    elif kind in ("ArcLength", "ArcAngle", "LineAngle"):
        anchor_uv = label_anchor_uv(kind, targets, point_refs, features)
        start = world(*anchor_uv)
        label = world(*(anchor_uv + offset))
        out = [np.vstack((start, label))]
        out += segs(_arrow_uv(anchor_uv, anchor_uv + offset, arrow))
        if kind == "LineAngle":  # the horizontal the angle is measured from
            reach = max(float(np.linalg.norm(offset)), arrow * 4.0, 1e-6)
            out.append(np.vstack((start, world(anchor_uv[0] + reach, anchor_uv[1]))))
        return out, label
    elif kind in ("Diameter", "Radius"):
        centre = np.asarray(reference_points(feats[0])[0], dtype=float)
        cu, cv = plane.world_to_uv(centre)
        label = world(cu + offset[0], cv + offset[1])
        out = [np.vstack((centre, label))]
        radius = feature_radius(feats[0]) or 0.0
        length = float(np.linalg.norm(offset))
        if arrow > 0 and radius > 0 and length > 1e-12:
            c_uv = np.array([cu, cv], dtype=float)
            unit = offset / length
            ends = [c_uv + unit * radius] + ([c_uv - unit * radius] if kind == "Diameter" else [])
            for tip in ends:
                out += segs(_arrow_uv(tip, c_uv, arrow))
            if kind == "Diameter":
                out.append(np.vstack((world(*(c_uv - unit * radius)), centre)))
        return out, label
    elif kind == "PointLine":
        pts = [np.asarray(reference_points(feats[0])[point_refs[0] if point_refs else 0], float)]
        a, b = np.asarray(feats[1].points[0], float), np.asarray(feats[1].points[-1], float)
        pa, pb, pp = (np.asarray(plane.world_to_uv(x)) for x in (a, b, pts[0]))
        ab = pb - pa
        t = float(np.dot(pp - pa, ab) / max(float(np.dot(ab, ab)), 1e-12))
        foot = pa + ab * t
        if condition in ("min", "max") and feats[0].kind in ROUND_KINDS:
            pts[0] = world(*_round_side(feats[0], pp, foot, condition))
        pts.append(world(*foot))
    elif kind == "Angle":
        vertex = np.asarray(feats[0].points[0], float)
        vu, vv = plane.world_to_uv(vertex)
        label = world(vu + offset[0], vv + offset[1])
        return [np.vstack((vertex, label))], label
    else:
        pts = _plan_points(plan, features)
        if condition in ("min", "max") and len(pts) >= 2:
            centres = [to_uv(p) for p in pts[:2]]
            for i in (0, 1):
                ref = point_refs[i] if i < len(point_refs) else 0
                if feats[min(i, len(feats) - 1)].kind in ROUND_KINDS and ref == 0:
                    toward = centres[1 - i]
                    if kind in ("HDistance", "VDistance"):  # the circle side along the measured axis
                        axis = 0 if kind == "HDistance" else 1
                        toward = centres[i].copy()
                        toward[axis] += 1.0 if centres[1 - i][axis] >= centres[i][axis] else -1.0
                    pts[i] = world(*_round_side(feats[i], centres[i], toward, condition))
    if len(pts) < 2:
        return [], (pts[0] if pts else None)
    a_uv, b_uv = (np.asarray(plane.world_to_uv(p), dtype=float) for p in pts[:2])
    mid = (a_uv + b_uv) / 2.0
    if kind in ("HDistance", "X", "Width"):
        line_a, line_b = np.array([a_uv[0], mid[1] + offset[1]]), np.array([b_uv[0], mid[1] + offset[1]])
    elif kind in ("VDistance", "Y", "Height"):
        line_a, line_b = np.array([mid[0] + offset[0], a_uv[1]]), np.array([mid[0] + offset[0], b_uv[1]])
    else:
        d = b_uv - a_uv
        length = float(np.linalg.norm(d)) or 1.0
        normal = np.array([-d[1], d[0]]) / length
        shift = normal * float(np.dot(offset, normal))
        line_a, line_b = a_uv + shift, b_uv + shift
    gap = arrow * 0.5

    def witness(start_uv, end_uv):
        d = end_uv - start_uv
        length = float(np.linalg.norm(d))
        if length <= gap or length < 1e-12:
            return None  # the dimension line runs through the geometry: no extension line
        return np.vstack((world(*(start_uv + d / length * gap)), world(*end_uv)))

    out = [w for w in (witness(a_uv, line_a), witness(b_uv, line_b)) if w is not None]
    out.append(np.vstack((world(*line_a), world(*line_b))))
    if arrow > 0 and float(np.linalg.norm(line_b - line_a)) > 1e-12:
        out += segs(_arrow_uv(line_a, line_b, arrow) + _arrow_uv(line_b, line_a, arrow))
    label = world(*(mid + offset))  # the label sits where it was placed / dragged
    return out, label


def label_anchor_uv(kind: str, targets: list[str], point_refs: list[int], features: dict) -> np.ndarray | None:
    """The uv point a dimension's label_offset is measured from."""
    feats = [features.get(t) for t in targets]
    if not feats or any(f is None for f in feats):
        return None
    plane = plane_for(feats)
    if kind in ("Diameter", "Radius"):
        return np.asarray(plane.world_to_uv(reference_points(feats[0])[0]), dtype=float)
    if kind == "Angle":
        return np.asarray(plane.world_to_uv(np.asarray(feats[0].points[0], float)), dtype=float)
    if kind == "LineAngle":
        return np.asarray(plane.world_to_uv(np.asarray(feats[0].points[0], float)), dtype=float)
    if kind in ("ArcLength", "ArcAngle"):
        pts = np.asarray(feats[0].points, dtype=float)
        return np.asarray(plane.world_to_uv(pts[len(pts) // 2]), dtype=float)
    if kind == "CornerRadius":
        refs = [np.asarray(plane.world_to_uv(r), dtype=float) for r in reference_points(feats[0])]
        if len(refs) < 3:
            return None
        c1, c2 = refs[0], refs[1]
        d = c2 - c1
        d = d / (float(np.linalg.norm(d)) or 1.0)
        n = np.array([-d[1], d[0]])
        r = float(np.linalg.norm(refs[2] - c1))
        rc = min(float(getattr(feats[0], "corner_radius", 0.0) or 0.0), r)
        centre = c2 + d * (r - rc) + n * (r - rc)
        return centre + (d + n) / math.sqrt(2.0) * rc  # on the corner arc
    if kind == "Length":
        pts = [np.asarray(feats[0].points[0], float), np.asarray(feats[0].points[-1], float)]
    elif kind == "PointLine":
        segments, _label = label_geometry(kind, targets, point_refs, (0.0, 0.0), features)
        if not segments:
            return None
        pts = [segments[0][0], segments[1][0]]
    else:
        pts = _plan_points(DimensionPlan(kind, targets, point_refs), features)
    if not pts:
        return None
    uv = np.asarray([plane.world_to_uv(p) for p in pts[:2]], dtype=float)
    return uv.mean(axis=0)


def label_text(kind: str, value: float, driving: bool, unit: str = "mm", decimals: int | None = None) -> str:
    """The shown text: R / Ø prefixes, degrees for angles, driven values in brackets. ``decimals`` None =
    automatic (4 significant figures); otherwise a fixed number of decimals (display setting)."""
    if kind in ANGULAR_KINDS:
        text = f"{value:.{2 if decimals is None else decimals}f}°"
    else:
        inches = unit in ("in", "inch", "inches")
        shown = value / 25.4 if inches else value
        prefix = "Ø" if kind == "Diameter" else "R" if kind in ("Radius", "CornerRadius") else ""
        number = f"{shown:.4g}" if decimals is None else f"{shown:.{int(decimals)}f}"
        text = f"{prefix}{number} {'in' if inches else 'mm'}"
    return text if driving else f"({text})"


# ---------------------------------------------------------------- arithmetic parser
_TOKEN = re.compile(
    r"\s*(?:"
    r"(?P<num>(?:\d+\s+)?\d*\.?\d+(?:/\d*\.?\d+)?)\s*(?P<unit>mm|cm|inches|inch|in|ft|feet|foot|m(?![a-z])|\"|')?"
    r"|(?P<op>[-+*/()]))"
)


def _number(text: str) -> float:
    text = text.strip()
    whole = 0.0
    if " " in text:
        head, text = text.split(None, 1)
        whole = float(head)
    if "/" in text:
        num, den = text.split("/")
        return whole + float(num) / float(den)
    return whole + float(text)


def parse_dimension_expression(text: str, default_unit_mm: float = 1.0, angular: bool = False) -> float | None:
    """Evaluate '10+2.5', '1/2in*2', '(3 ft)/4' safely (numbers, units, + - * / and brackets).

    Lengths come back in millimetres (a bare number uses ``default_unit_mm``); angles in degrees.
    No eval: a small recursive-descent parser. Returns None for anything else.
    """
    tokens: list[tuple[str, object]] = []
    position, text = 0, (text or "").strip().lower()
    if not text:
        return None
    while position < len(text):
        match = _TOKEN.match(text, position)
        if match is None or match.end() == position:
            return None
        position = match.end()
        if match.group("op"):
            tokens.append(("op", match.group("op")))
        else:
            try:
                value = _number(match.group("num"))
            except (ValueError, ZeroDivisionError):
                return None
            unit = match.group("unit")
            if unit and angular:
                return None
            tokens.append(("len" if unit else "num", value * _UNITS_MM[unit] if unit else value))
    index = 0

    def peek():
        return tokens[index] if index < len(tokens) else (None, None)

    def take():
        nonlocal index
        index += 1
        return tokens[index - 1]

    def factor():
        kind, value = peek()
        if kind == "op" and value in "+-":
            take()
            is_len, number = factor()
            return is_len, -number if value == "-" else number
        if kind == "op" and value == "(":
            take()
            result = expression()
            if peek() != ("op", ")"):
                raise ValueError("missing )")
            take()
            return result
        if kind in ("num", "len"):
            take()
            return kind == "len", float(value)
        raise ValueError("expected a number")

    def term():
        is_len, value = factor()
        while peek()[0] == "op" and peek()[1] in "*/":
            op = take()[1]
            other_len, other = factor()
            if op == "*":
                if is_len and other_len:
                    raise ValueError("length x length")
                is_len, value = is_len or other_len, value * other
            else:
                if other == 0 or (other_len and not is_len):
                    raise ValueError("bad division")
                is_len, value = is_len and not other_len, value / other
        return is_len, value

    def expression():
        is_len, value = term()
        while peek()[0] == "op" and peek()[1] in "+-":
            op = take()[1]
            other_len, other = term()
            if is_len != other_len:  # a bare number next to a length is in the default unit
                value = value if is_len else value * default_unit_mm
                other = other if other_len else other * default_unit_mm
                is_len = True
            value = value + other if op == "+" else value - other
        return is_len, value

    try:
        is_len, value = expression()
        if index != len(tokens):
            return None
    except (ValueError, ZeroDivisionError):
        return None
    if angular:
        return value
    return value if is_len else value * default_unit_mm


__all__ = [
    "DimensionPlan", "Pick", "infer_dimension", "label_anchor_uv", "label_geometry", "label_text", "measure",
    "parse_dimension_expression", "refine_plan",
]
