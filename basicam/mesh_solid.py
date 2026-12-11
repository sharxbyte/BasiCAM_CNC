"""Watertight triangle mesh -> faceted Open CASCADE solid (v11 Block 4).

1. The mesh is simplified only as far as a machining tolerance allows (0.0001 in by default). VTK's own error
   figure is not a bound, so the deviation is measured afterwards, both ways, and a result outside the
   tolerance is thrown away. Flat areas collapse to a few triangles; strongly curved ones stay as they are.
2. The solid is built with the mesh's own shared vertices and edges. Sewing loose faces back together needed
   minutes to find what the mesh already states.

No Qt here: it runs in the import worker.
"""
from __future__ import annotations

import math

import numpy as np
import trimesh

MESH_TOLERANCE_MM = 0.00254  # 0.0001 in
MAXIMUM_FACES = 100_000  # after simplification: a solid this large is still usable

# (feature angle, error offered to VTK as a share of the tolerance), from coarse to lossless
_ATTEMPTS = ((15.0, 1.0), (15.0, 0.04), (1.0, 1.0), (15.0, 0.0004), (1.0, 0.0004))


def _quiet(*_args) -> None:
    pass


def _poly(mesh):
    import pyvista as pv

    faces = np.asarray(mesh.faces, dtype=np.int64)
    return pv.PolyData(np.asarray(mesh.vertices, dtype=float),
                       np.column_stack((np.full(len(faces), 3, dtype=np.int64), faces)).ravel())


def deviation(first, second) -> float:
    """Largest distance between two meshes, sampled at every vertex, edge middle and face centre, both ways."""
    import pyvista as pv

    worst = 0.0
    for a, b in ((first, second), (second, first)):
        corners = np.asarray(a.vertices, dtype=float)[np.asarray(a.faces)]
        samples = np.vstack([a.vertices, corners.mean(axis=1), np.asarray(a.vertices)[a.edges_unique].mean(axis=1)])
        distance = pv.PolyData(samples).compute_implicit_distance(_poly(b))["implicit_distance"]
        worst = max(worst, float(np.abs(distance).max()))
    return worst


def simplify(mesh, tolerance: float):
    """The smallest closed mesh found within ``tolerance`` (the mesh's own units); the mesh itself if none is."""
    import pyvista as pv
    from vtkmodules.vtkFiltersCore import vtkDecimatePro

    best = mesh
    if tolerance <= 0.0 or len(mesh.faces) < 20:
        return best
    for feature_angle, share in _ATTEMPTS:
        decimate = vtkDecimatePro()
        decimate.SetInputData(_poly(mesh))
        decimate.SetTargetReduction(0.9999)
        decimate.PreserveTopologyOn()
        decimate.SplittingOff()
        decimate.BoundaryVertexDeletionOff()
        decimate.SetFeatureAngle(feature_angle)
        decimate.SetErrorIsAbsolute(1)
        decimate.SetAbsoluteError(tolerance * share)
        decimate.AccumulateErrorOn()
        decimate.SetOutputPointsPrecision(1)  # double
        decimate.Update()
        output = pv.wrap(decimate.GetOutput())
        if not output.n_cells or output.n_cells >= len(best.faces):
            continue
        candidate = trimesh.Trimesh(np.asarray(output.points), np.asarray(output.faces).reshape(-1, 4)[:, 1:],
                                    process=False)
        if (candidate.is_watertight and candidate.is_winding_consistent and candidate.area_faces.min() > 0.0
                and deviation(mesh, candidate) <= tolerance):
            best = candidate
    return best


def _shell_groups(mesh) -> list[list[np.ndarray]]:
    """Faces of each solid: its outer shell first, then the shells of the cavities inside it."""
    labels = trimesh.graph.connected_component_labels(mesh.face_adjacency, node_count=len(mesh.faces))
    shells = [np.flatnonzero(labels == label) for label in np.unique(labels)]
    if len(shells) == 1:
        return [shells]
    triangles = np.asarray(mesh.vertices, dtype=float)[np.asarray(mesh.faces)]
    volume = np.einsum("ij,ij->i", triangles[:, 0], np.cross(triangles[:, 1], triangles[:, 2])) / 6.0
    outer = [(s, float(volume[s].sum())) for s in shells]
    solids = [[s] for s, v in outer if v >= 0.0]
    boxes = [(triangles[g[0]].min(axis=(0, 1)), triangles[g[0]].max(axis=(0, 1)), volume[g[0]].sum()) for g in solids]
    for shell, v in outer:
        if v >= 0.0:
            continue
        lo, hi = triangles[shell].min(axis=(0, 1)), triangles[shell].max(axis=(0, 1))
        around = [i for i, (a, b, _v) in enumerate(boxes) if (a <= lo).all() and (b >= hi).all()]
        if around:
            solids[min(around, key=lambda i: boxes[i][2])].append(shell)
        else:
            solids.append([shell])
    return solids


def build_solid(mesh, report=_quiet):
    """(shape, number of solids) from a watertight, consistently wound mesh. ``report(fraction)``."""
    from OCP.BRep import BRep_Builder
    from OCP.Geom import Geom_Line, Geom_Plane
    from OCP.TopAbs import TopAbs_FORWARD, TopAbs_REVERSED
    from OCP.TopoDS import TopoDS_Compound, TopoDS_Edge, TopoDS_Face, TopoDS_Shell, TopoDS_Solid, TopoDS_Vertex, TopoDS_Wire
    from OCP.gp import gp_Dir, gp_Pnt

    tolerance = 1e-7
    builder = BRep_Builder()
    vertices = np.asarray(mesh.vertices, dtype=float)
    faces = np.asarray(mesh.faces, dtype=np.int64)
    points = [gp_Pnt(x, y, z) for x, y, z in vertices.tolist()]
    corners = []
    for point in points:
        vertex = TopoDS_Vertex()
        builder.MakeVertex(vertex, point, tolerance)
        corners.append(vertex)
    report(0.1)

    pairs = np.sort(faces[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), axis=1)
    unique, index = np.unique(pairs, axis=0, return_inverse=True)
    face_edges = index.reshape(-1, 3).tolist()
    along = vertices[unique[:, 1]] - vertices[unique[:, 0]]
    lengths = np.linalg.norm(along, axis=1)
    if len(lengths) and lengths.min() <= tolerance:
        raise ValueError("the mesh has triangles too small for a solid")
    edges = []
    for (a, b), direction, length in zip(unique.tolist(), along.tolist(), lengths.tolist()):
        edge = TopoDS_Edge()
        builder.MakeEdge(edge, Geom_Line(points[a], gp_Dir(*direction)), tolerance)
        builder.Add(edge, corners[a].Oriented(TopAbs_FORWARD))
        builder.Add(edge, corners[b].Oriented(TopAbs_REVERSED))
        builder.Range(edge, 0.0, length)
        edges.append(edge)
    backwards = [edge.Reversed() for edge in edges]
    report(0.5)

    normals = np.cross(vertices[faces[:, 1]] - vertices[faces[:, 0]], vertices[faces[:, 2]] - vertices[faces[:, 0]])
    if len(normals) and not np.linalg.norm(normals, axis=1).min() > 0.0:
        raise ValueError("the mesh has triangles without an area")
    normals = normals.tolist()
    triangles = faces.tolist()
    groups = _shell_groups(mesh)
    solids, done = [], 0
    for group in groups:
        solid = TopoDS_Solid()
        builder.MakeSolid(solid)
        for members in group:
            shell = TopoDS_Shell()
            builder.MakeShell(shell)
            for number in members.tolist():
                triangle = triangles[number]
                face, wire = TopoDS_Face(), TopoDS_Wire()
                builder.MakeFace(face, Geom_Plane(points[triangle[0]], gp_Dir(*normals[number])), tolerance)
                builder.MakeWire(wire)
                for k, edge in enumerate(face_edges[number]):
                    builder.Add(wire, edges[edge] if triangle[k] < triangle[(k + 1) % 3] else backwards[edge])
                wire.Closed(True)
                builder.Add(face, wire)
                builder.Add(shell, face)
                done += 1
                if done % 5000 == 0:
                    report(0.5 + 0.5 * done / len(triangles))
            shell.Closed(True)
            builder.Add(solid, shell)
        solids.append(solid)
    if len(solids) == 1:
        return solids[0], 1
    compound = TopoDS_Compound()
    builder.MakeCompound(compound)
    for solid in solids:
        builder.Add(compound, solid)
    return compound, len(solids)


def mesh_to_solid(mesh, tolerance: float = MESH_TOLERANCE_MM, report=_quiet) -> tuple[object | None, str]:
    """(solid or None, message). ``tolerance`` is in the mesh's units. ``report(step, fraction)``."""
    if not mesh.is_watertight:
        return None, "Mesh is open or non-manifold; kept as a mesh."
    if not mesh.is_winding_consistent:
        return None, "Mesh face winding is inconsistent; kept as a mesh."
    before = len(mesh.faces)
    report(f"Simplifying {before:,} triangles within tolerance", 0.0)
    try:
        reduced = simplify(mesh, float(tolerance))
    except Exception:
        reduced = mesh  # the exact mesh still converts
    after = len(reduced.faces)
    if after > MAXIMUM_FACES:
        return None, (f"Mesh has {after:,} faces; automatic solid conversion is limited to "
                      f"{MAXIMUM_FACES:,} faces to avoid excessive import time and memory.")
    step = f"Building a solid from {after:,} faces"
    report(step, 0.4)
    try:
        shape, count = build_solid(reduced, lambda part: report(step, 0.4 + 0.6 * part))
    except ImportError as error:
        return None, f"Open CASCADE unavailable for mesh solidification: {error}"
    except Exception as error:
        return None, f"Mesh solidification failed ({error}); kept as a mesh."
    fewer = f" ({before:,} facets simplified to {after:,})" if after < before else ""
    return shape, f"Converted watertight STL mesh to {count} faceted solid(s){fewer}."


__all__ = ["MAXIMUM_FACES", "MESH_TOLERANCE_MM", "build_solid", "deviation", "mesh_to_solid", "simplify"]
