from pathlib import Path
from dataclasses import dataclass
import sys
import tempfile

import ezdxf
import numpy as np
import pyvista as pv
import trimesh


from basicam import accel
from basicam.mesh_solid import MESH_TOLERANCE_MM, mesh_to_solid

SUPPORTED_SUFFIXES = {".sldprt", ".step", ".stp", ".igs", ".iges", ".stl", ".dxf", ".dwg"}
HANDLED_DXF_TYPES = {"LINE", "LWPOLYLINE", "POLYLINE", "CIRCLE"}

_dwg_converter_path: str | None = None
_mesh_tolerance_mm = MESH_TOLERANCE_MM


def _quiet(_step: str, _done: float, _until: float | None = None, _seconds: float = 0.0) -> None:
    """Default progress report. ``done`` is the share of the whole import finished at the start of ``step``;
    a step that cannot report from inside also gives where it ends and about how long it takes."""


def set_mesh_tolerance(mm: float | None) -> None:
    """How far a solid made from a mesh may be from that mesh (Options > Settings > Advanced)."""
    global _mesh_tolerance_mm
    _mesh_tolerance_mm = min(max(float(MESH_TOLERANCE_MM if mm is None else mm), 0.0), MESH_TOLERANCE_MM)


def set_dwg_converter(path: str | None) -> None:
    """User-installed ODA File Converter executable (Settings > Preferences)."""
    global _dwg_converter_path
    _dwg_converter_path = path or None


@dataclass
class ImportedGeometry:
    mesh: pv.PolyData
    brep_shape: object | None = None
    solid_shape: object | None = None
    edge_mesh: pv.PolyData | None = None
    solid_conversion_message: str = ""
    native_brep: bool = False
    unsupported: list[str] | None = None  # drawing entity types that were not imported
    placement_offset: tuple[float, float, float] = (0.0, 0.0, 0.0)  # translation applied by place_at_origin
    min_corner: tuple[float, float, float] | None = None  # exact low corner when already measured (import worker)

    @property
    def geometry_type(self) -> str:
        if self.solid_shape is not None:
            return "Solid"
        if self.brep_shape is not None:
            return "Surface model"
        return "Mesh / drawing"


def load_part(path: str | Path, millimeters_per_unit: float) -> pv.PolyData:
    return load_part_geometry(path, millimeters_per_unit).mesh


def load_part_geometry(path: str | Path, millimeters_per_unit: float, report=_quiet) -> ImportedGeometry:
    """``report`` is told what is being done and how far the import is (see ``_quiet``)."""
    source = Path(path)
    suffix = source.suffix.lower()
    brep_shape = None
    solid_shape = None
    edge_mesh = None
    native_brep = False
    solid_conversion_message = ""
    unsupported: list[str] | None = None

    report("Reading the file", 0.0)
    if suffix == ".stl":
        imported = _load_stl(source)
        if not isinstance(imported, trimesh.Trimesh) or imported.is_empty:
            raise ValueError("The STL file does not contain a triangle mesh.")
        faces = np.column_stack(
            (np.full(len(imported.faces), 3, dtype=np.int64), imported.faces)
        ).ravel()
        part = pv.PolyData(imported.vertices, faces)
        step = f"Grouping {len(imported.faces):,} triangles into faces"
        report(step, 0.05)
        part.cell_data["feature_id"] = group_planar_facets(imported, report=lambda f: report(step, 0.05 + 0.2 * f))
        solid_shape, solid_conversion_message = mesh_to_solid(
            imported, _mesh_tolerance_mm / max(float(millimeters_per_unit), 1e-12),
            lambda text, f: report(text, 0.25 + 0.65 * f))
        brep_shape = solid_shape
    elif suffix == ".dxf":
        part, unsupported = _dxf_document_to_mesh(ezdxf.readfile(source))
    elif suffix == ".dwg":
        part, unsupported = _dxf_document_to_mesh(_read_dwg(source))
        solid_conversion_message = "Converted from DWG with the ODA File Converter."
    elif suffix in {".step", ".stp", ".igs", ".iges"}:
        part, brep_shape, edge_mesh = _load_open_cascade(source, report)
        native_brep = True
        if _contains_solid(brep_shape):
            solid_shape = brep_shape
    elif suffix == ".sldprt":
        geometry = _load_sldprt(source, millimeters_per_unit, report)
        return geometry
    else:
        raise ValueError(
            f"{suffix or 'This file'} is not supported. "
            "Supported formats are SLDPRT (Windows with SolidWorks), STEP, IGES, STL, DXF and DWG (with the ODA File Converter)."
        )

    part.scale((millimeters_per_unit,) * 3, inplace=True)
    if brep_shape is not None:
        brep_shape = scale_solid_shape(brep_shape, millimeters_per_unit)
        if solid_shape is not None:
            solid_shape = brep_shape
    if edge_mesh is not None:
        edge_mesh.scale((millimeters_per_unit,) * 3, inplace=True)
    return ImportedGeometry(
        part, brep_shape, solid_shape, edge_mesh, solid_conversion_message, native_brep, unsupported
    )


def _load_stl(source: Path):
    if accel.HAS_RUST_MESH:
        return trimesh.Trimesh(*accel.rs.load_stl(str(source)), process=False)
    imported = trimesh.load(source, force="mesh")
    return imported.dump(concatenate=True) if isinstance(imported, trimesh.Scene) else imported


def _read_dwg(path: Path):
    """DWG -> ezdxf document through ezdxf.addons.odafc and the user-installed ODA File Converter."""
    from ezdxf.addons import odafc

    if _dwg_converter_path:
        ezdxf.options.set("odafc-addon", "win_exec_path", _dwg_converter_path)
        ezdxf.options.set("odafc-addon", "unix_exec_path", _dwg_converter_path)
    if not odafc.is_installed():
        raise ValueError(
            "DWG import needs the free ODA File Converter. Install it, then set its path in "
            "Options > Preferences > DWG converter."
        )
    try:
        return odafc.readfile(str(path))
    except odafc.ODAFCError as error:
        raise ValueError(f"The ODA File Converter could not convert this DWG: {error}") from error


def _load_dxf(path: Path) -> pv.PolyData:
    return _dxf_document_to_mesh(ezdxf.readfile(path))[0]


def _dxf_document_to_mesh(document) -> tuple[pv.PolyData, list[str]]:
    """Linework from LINE, LWPOLYLINE, POLYLINE and CIRCLE; other entity types are listed as unsupported."""
    points: list[tuple[float, float, float]] = []
    line_cells: list[int] = []
    feature_ids: list[int] = []

    def add_polyline(
        vertices: list[tuple[float, float, float]],
        feature_id: int,
        closed: bool = False,
    ) -> None:
        if len(vertices) < 2:
            return
        start = len(points)
        points.extend(vertices)
        count = len(vertices)
        segment_count = count if closed else count - 1
        for index in range(segment_count):
            line_cells.extend((2, start + index, start + ((index + 1) % count)))
            feature_ids.append(feature_id)

    modelspace = document.modelspace()
    skipped: dict[str, int] = {}
    for feature_id, entity in enumerate(modelspace):
        kind = entity.dxftype()
        if kind not in HANDLED_DXF_TYPES:
            skipped[kind] = skipped.get(kind, 0) + 1
            continue
        if kind == "LINE":
            start = entity.dxf.start
            end = entity.dxf.end
            add_polyline(
                [(start.x, start.y, start.z), (end.x, end.y, end.z)], feature_id
            )
        elif kind == "LWPOLYLINE":
            vertices = [
                (float(vertex[0]), float(vertex[1]), 0.0)
                for vertex in entity.get_points("xy")
            ]
            add_polyline(vertices, feature_id, entity.closed)
        elif kind == "POLYLINE":
            vertices = [
                (vertex.dxf.location.x, vertex.dxf.location.y, vertex.dxf.location.z)
                for vertex in entity.vertices
            ]
            add_polyline(vertices, feature_id, entity.is_closed)
        elif kind == "CIRCLE":
            center = entity.dxf.center
            radius = float(entity.dxf.radius)
            angles = np.linspace(0.0, 2.0 * np.pi, 65)[:-1]
            vertices = [
                (
                    center.x + radius * float(np.cos(angle)),
                    center.y + radius * float(np.sin(angle)),
                    center.z,
                )
                for angle in angles
            ]
            add_polyline(vertices, feature_id, closed=True)

    if not points:
        raise ValueError("No LINE, POLYLINE, or CIRCLE entities were found in this DXF.")

    part = pv.PolyData(np.asarray(points), lines=np.asarray(line_cells, dtype=np.int64))
    part.cell_data["feature_id"] = np.asarray(feature_ids, dtype=np.int64)
    return part, [f"{kind} × {count}" for kind, count in sorted(skipped.items())]


def _count(shape, kind) -> int:
    from OCP.TopExp import TopExp_Explorer

    explorer, count = TopExp_Explorer(shape, kind), 0
    while explorer.More():
        count += 1
        explorer.Next()
    return count


def _load_open_cascade(path: Path, report=_quiet) -> tuple[pv.PolyData, object, pv.PolyData]:
    try:
        from OCP.BRep import BRep_Tool
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        from OCP.BRepMesh import BRepMesh_IncrementalMesh
        from OCP.GeomAbs import GeomAbs_Line
        from OCP.IFSelect import IFSelect_RetDone
        from OCP.IGESControl import IGESControl_Reader
        from OCP.STEPControl import STEPControl_Reader
        from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_REVERSED
        from OCP.TopExp import TopExp_Explorer
        from OCP.TopLoc import TopLoc_Location
        from OCP.TopoDS import TopoDS
    except ImportError as error:
        raise ValueError(
            "STEP/IGES support needs the optional Open CASCADE bindings. "
            "Install the project's declared dependencies and retry."
        ) from error

    megabytes = path.stat().st_size / 1e6  # sets how long the native calls below are expected to take
    report("Reading the file", 0.0, 0.14, 0.06 * megabytes)
    reader = IGESControl_Reader() if path.suffix.lower() in {".igs", ".iges"} else STEPControl_Reader()
    if reader.ReadFile(str(path)) != IFSelect_RetDone:
        raise ValueError(f"Open CASCADE could not read {path.name}.")
    report("Building the solids and surfaces", 0.14, 0.45, 0.12 * megabytes)
    if reader.TransferRoots() == 0:
        raise ValueError(f"No geometry could be transferred from {path.name}.")
    shape = reader.OneShape()
    if shape.IsNull():
        raise ValueError(f"{path.name} contains no usable solid or surface geometry.")

    report("Meshing the surfaces", 0.45, 0.52, 0.02 * megabytes)
    BRepMesh_IncrementalMesh(shape, 0.1, False, 0.35, True)
    report("Collecting faces and edges", 0.52)
    face_total, edge_total = max(_count(shape, TopAbs_FACE), 1), max(_count(shape, TopAbs_EDGE), 1)
    points: list[tuple[float, float, float]] = []
    faces: list[int] = []
    feature_ids: list[int] = []
    edge_points: list[tuple[float, float, float]] = []
    edge_lines: list[int] = []
    explorer = TopExp_Explorer(shape, TopAbs_FACE)
    feature_id = 0

    while explorer.More():
        face = TopoDS.Face(explorer.Current())
        location = TopLoc_Location()
        triangulation = BRep_Tool.Triangulation_s(face, location)
        if triangulation is not None:
            start = len(points)
            transform = location.Transformation()
            for node_index in range(1, triangulation.NbNodes() + 1):
                point = triangulation.Node(node_index).Transformed(transform)
                points.append((point.X(), point.Y(), point.Z()))
            reverse = face.Orientation() == TopAbs_REVERSED
            for triangle_index in range(1, triangulation.NbTriangles() + 1):
                first, second, third = triangulation.Triangle(triangle_index).Get()
                if reverse:
                    second, third = third, second
                faces.extend((3, start + first - 1, start + second - 1, start + third - 1))
                feature_ids.append(feature_id)
        feature_id += 1
        if feature_id % 500 == 0:
            report("Collecting faces and edges", 0.52 + 0.18 * min(feature_id / face_total, 1.0))
        explorer.Next()

    edge_explorer = TopExp_Explorer(shape, TopAbs_EDGE)
    edge_number = 0
    while edge_explorer.More():
        edge_number += 1
        if edge_number % 1000 == 0:
            report("Collecting faces and edges", 0.70 + 0.12 * min(edge_number / edge_total, 1.0))
        edge = TopoDS.Edge(edge_explorer.Current())
        curve = BRepAdaptor_Curve(edge)
        first_parameter = curve.FirstParameter()
        last_parameter = curve.LastParameter()
        if np.isfinite(first_parameter) and np.isfinite(last_parameter) and last_parameter > first_parameter:
            sample_count = (
                2
                if curve.GetType() == GeomAbs_Line
                else max(12, min(96, int(np.ceil((last_parameter - first_parameter) * 8)) + 1))
            )
            point_start = len(edge_points)
            for parameter in np.linspace(first_parameter, last_parameter, sample_count):
                point = curve.Value(float(parameter))
                edge_points.append((point.X(), point.Y(), point.Z()))
            edge_lines.extend((sample_count, *range(point_start, point_start + sample_count)))
        edge_explorer.Next()

    if not faces:
        raise ValueError(f"No triangulatable faces were found in {path.name}.")
    part = pv.PolyData(np.asarray(points), np.asarray(faces, dtype=np.int64))
    part.cell_data["feature_id"] = np.asarray(feature_ids, dtype=np.int64)
    edge_mesh = pv.PolyData(np.asarray(edge_points), lines=np.asarray(edge_lines, dtype=np.int64))
    return part, shape, edge_mesh


def group_planar_facets(mesh: trimesh.Trimesh, angle_deg: float = 1.0, report=lambda _f: None) -> np.ndarray:
    """One face id per triangle: edge-connected triangles whose normals stay within
    ``angle_deg`` of the group's first triangle form one planar face. Curved areas
    therefore stay small groups (the seed normal stops the drift)."""
    count = len(mesh.faces)
    labels = np.full(count, -1, dtype=np.int64)
    if count == 0:
        return labels
    if accel.HAS_RUST_MESH:
        return accel.rs.group_facets(np.ascontiguousarray(mesh.faces, dtype=np.int64),
                                     np.ascontiguousarray(mesh.face_normals, dtype=np.float64), float(angle_deg))
    normals = np.asarray(mesh.face_normals, dtype=float)
    limit = float(np.cos(np.radians(angle_deg)))
    pairs = np.asarray(mesh.face_adjacency, dtype=np.int64).reshape(-1, 2)
    if len(pairs):
        dots = np.einsum("ij,ij->i", normals[pairs[:, 0]], normals[pairs[:, 1]])
        pairs = pairs[dots >= limit]
    neighbours: list[list[int]] = [[] for _ in range(count)]
    for a, b in pairs.tolist():
        neighbours[a].append(b)
        neighbours[b].append(a)
    next_label = 0
    for seed in range(count):
        if seed % 5000 == 0:
            report(seed / count)
        if labels[seed] >= 0:
            continue
        seed_normal = normals[seed]
        labels[seed] = next_label
        stack = [seed]
        while stack:
            current = stack.pop()
            for other in neighbours[current]:
                if labels[other] < 0 and float(np.dot(normals[other], seed_normal)) >= limit:
                    labels[other] = next_label
                    stack.append(other)
        next_label += 1
    return labels


def _brep_min_corner(shape: object) -> np.ndarray | None:
    try:
        from OCP.Bnd import Bnd_Box
        from OCP.BRepBndLib import BRepBndLib

        box = Bnd_Box()
        BRepBndLib.AddOptimal_s(shape, box, False, False)
        if box.IsVoid():
            return None
        corner = box.CornerMin()  # Bnd_Box.Get() is not wrapped in this OCP build
        return np.array([corner.X(), corner.Y(), corner.Z()], dtype=float)
    except Exception:
        return None


def translate_solid_shape(shape: object, offset) -> object:
    """Moved through its location: the geometry is shared, so this is instant for any number of faces."""
    from OCP.TopLoc import TopLoc_Location
    from OCP.gp import gp_Trsf, gp_Vec

    transform = gp_Trsf()
    transform.SetTranslation(gp_Vec(float(offset[0]), float(offset[1]), float(offset[2])))
    return shape.Moved(TopLoc_Location(transform))


def place_at_origin(geometry: ImportedGeometry) -> ImportedGeometry:
    """Move mesh, edge mesh and B-rep so the bounding-box minimum corner is at (0, 0, 0)."""
    if geometry.brep_shape is None and (geometry.mesh is None or geometry.mesh.n_points == 0):
        return geometry
    return offset_geometry(geometry, -geometry_min_corner(geometry))


def geometry_min_corner(geometry: ImportedGeometry) -> np.ndarray:
    if geometry.min_corner is not None:
        return np.asarray(geometry.min_corner, dtype=float)
    corner = _brep_min_corner(geometry.brep_shape) if geometry.brep_shape is not None else None
    if corner is None:
        bounds = geometry.mesh.bounds
        corner = np.array([bounds[0], bounds[2], bounds[4]], dtype=float)
    return corner


def offset_geometry(geometry: ImportedGeometry, offset) -> ImportedGeometry:
    """Translate mesh, edge mesh and B-rep by ``offset``; placement_offset accumulates it."""
    offset = np.asarray(offset, dtype=float)
    if not np.any(np.abs(offset) > 1e-12):
        return geometry
    mesh = geometry.mesh.translate(offset, inplace=False)
    edge_mesh = (
        geometry.edge_mesh.translate(offset, inplace=False) if geometry.edge_mesh is not None else None
    )
    brep_shape = geometry.brep_shape
    solid_shape = geometry.solid_shape
    if brep_shape is not None:
        same = solid_shape is brep_shape
        brep_shape = translate_solid_shape(brep_shape, offset)
        if same:
            solid_shape = brep_shape
        elif solid_shape is not None:
            solid_shape = translate_solid_shape(solid_shape, offset)
    elif solid_shape is not None:
        solid_shape = translate_solid_shape(solid_shape, offset)
    return ImportedGeometry(
        mesh,
        brep_shape,
        solid_shape,
        edge_mesh,
        geometry.solid_conversion_message,
        geometry.native_brep,
        geometry.unsupported,
        tuple(float(a + b) for a, b in zip(geometry.placement_offset, offset)),
        None if geometry.min_corner is None else tuple(float(a + b) for a, b in zip(geometry.min_corner, offset)),
    )


def scale_solid_shape(shape: object, factor: float) -> object:
    if factor == 1.0:
        return shape
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Pnt, gp_Trsf

    transform = gp_Trsf()
    transform.SetScale(gp_Pnt(0.0, 0.0, 0.0), factor)
    return BRepBuilderAPI_Transform(shape, transform, True).Shape()


def _contains_solid(shape: object) -> bool:
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer

    return TopExp_Explorer(shape, TopAbs_SOLID).More()


def _load_sldprt(path: Path, millimeters_per_unit: float, report=_quiet) -> ImportedGeometry:
    if sys.platform != "win32":
        raise ValueError(
            "SolidWorks .sldprt is a proprietary format and cannot be read natively on Linux. "
            "Export it to STEP from SolidWorks (or another licensed converter), then import the STEP file."
        )
    try:
        import win32com.client
    except ImportError as error:
        raise ValueError(
            "Importing .sldprt directly requires Windows, an installed licensed SolidWorks "
            "application, and the optional pywin32 package. Export to STEP as an alternative."
        ) from error

    application = win32com.client.Dispatch("SldWorks.Application")
    document = None
    try:
        opened = application.OpenDoc6(str(path), 1, 1, "", 0, 0)
        document = opened[0] if isinstance(opened, tuple) else opened
        if document is None:
            raise ValueError("SolidWorks could not open this part. Check the file and license.")
        with tempfile.TemporaryDirectory(prefix="basicam-sldprt-") as temporary_directory:
            step_path = Path(temporary_directory) / f"{path.stem}.step"
            saved = document.Extension.SaveAs(str(step_path), 0, 0, None, 0, 0)
            succeeded = saved[0] if isinstance(saved, tuple) else saved
            if not succeeded or not step_path.exists():
                raise ValueError("SolidWorks opened the part but could not export it to STEP.")
            part, brep_shape, edge_mesh = _load_open_cascade(step_path, report)
            part.scale((millimeters_per_unit,) * 3, inplace=True)
            edge_mesh.scale((millimeters_per_unit,) * 3, inplace=True)
            brep_shape = scale_solid_shape(brep_shape, millimeters_per_unit)
            solid_shape = brep_shape if _contains_solid(brep_shape) else None
            return ImportedGeometry(part, brep_shape, solid_shape, edge_mesh, native_brep=True)
    except ValueError:
        raise
    except Exception as error:
        raise ValueError(f"SolidWorks conversion failed: {error}") from error
    finally:
        if document is not None:
            try:
                application.CloseDoc(document.GetTitle())
            except Exception:
                pass
