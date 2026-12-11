"""CAD import outside the window's process (v11 Block 4).

Reading, meshing, face grouping and solid conversion of a complex file can take minutes. Open CASCADE keeps
Python's global lock for the whole of each call, so a worker *thread* would still freeze the window. The work
runs in a second copy of the program instead: the window stays live, shows the step, and Cancel ends the copy.

Parent and worker exchange files in a temporary folder:
  job.json       {"path", "factor", "dwg_converter"}
  progress.json  {"step", "done", "until", "seconds"}: the current step and the share of the import done
  result.json    {"error": ...} or the geometry's plain fields
  mesh.npz, edges.npz, brep.bin   the geometry itself
"""
from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

WORKER_FLAG = "--import-worker"
# smaller files finish sooner than a second process starts; meshes cost more per byte (solid conversion)
DIRECT_LIMIT_BYTES = {".stl": 100_000, ".step": 250_000, ".stp": 250_000, ".igs": 250_000, ".iges": 250_000,
                      ".dxf": 2_000_000}


class ImportCancelled(Exception):
    """The owner pressed Cancel."""


def needs_worker(path: str | Path) -> bool:
    source = Path(path)
    limit = DIRECT_LIMIT_BYTES.get(source.suffix.lower(), 0)
    try:
        return source.stat().st_size > limit
    except OSError:
        return False  # the direct path reports the missing file


# ---------------------------------------------------------------- transfer
def _write_poly(path: Path, mesh) -> None:
    arrays = {"points": np.asarray(mesh.points), "faces": np.asarray(mesh.faces), "lines": np.asarray(mesh.lines)}
    if "feature_id" in mesh.cell_data:
        arrays["feature_id"] = np.asarray(mesh.cell_data["feature_id"])
    with open(path, "wb") as handle:
        np.savez(handle, **arrays)


def _read_poly(path: Path):
    import pyvista as pv

    with np.load(path) as data:
        mesh = pv.PolyData(data["points"], faces=data["faces"] if data["faces"].size else None,
                           lines=data["lines"] if data["lines"].size else None)
        if "feature_id" in data:
            mesh.cell_data["feature_id"] = data["feature_id"]
    return mesh


def write_geometry(folder: Path, geometry) -> None:
    from basicam.importers import geometry_min_corner

    _write_poly(folder / "mesh.npz", geometry.mesh)
    if geometry.edge_mesh is not None:
        _write_poly(folder / "edges.npz", geometry.edge_mesh)
    if geometry.brep_shape is not None:
        from OCP.BinTools import BinTools

        BinTools.Write_s(geometry.brep_shape, str(folder / "brep.bin"))
    result = {
        "solid": geometry.solid_shape is not None,
        "message": geometry.solid_conversion_message,
        "native_brep": geometry.native_brep,
        "unsupported": geometry.unsupported,
        "min_corner": [float(v) for v in geometry_min_corner(geometry)],
    }
    (folder / "result.json").write_text(json.dumps(result), encoding="utf-8")


def read_geometry(folder: Path):
    from basicam.importers import ImportedGeometry

    result = json.loads((folder / "result.json").read_text(encoding="utf-8"))
    if "error" in result:
        raise ValueError(result["error"])
    shape = None
    if (folder / "brep.bin").exists():
        from OCP.BinTools import BinTools
        from OCP.TopoDS import TopoDS_Shape

        shape = TopoDS_Shape()
        BinTools.Read_s(shape, str(folder / "brep.bin"))
        if shape.IsNull():
            raise ValueError("The imported solid could not be read back.")
    edges = _read_poly(folder / "edges.npz") if (folder / "edges.npz").exists() else None
    return ImportedGeometry(
        _read_poly(folder / "mesh.npz"), shape, shape if result["solid"] else None, edges, result["message"],
        result["native_brep"], result["unsupported"], min_corner=tuple(result["min_corner"]))


# ---------------------------------------------------------------- the worker process
def worker_main(folder: str) -> int:
    """``basicam --import-worker FOLDER``: no window, no Qt."""
    root = Path(folder)
    try:
        from basicam import importers

        job = json.loads((root / "job.json").read_text(encoding="utf-8"))
        importers.set_dwg_converter(job.get("dwg_converter"))

        importers.set_mesh_tolerance(job.get("mesh_tolerance"))

        def report(step: str, done: float, until: float | None = None, seconds: float = 0.0) -> None:
            fresh = root / "progress.new"
            fresh.write_text(json.dumps({"step": step, "done": done, "until": until, "seconds": seconds}), encoding="utf-8")
            try:
                fresh.replace(root / "progress.json")  # never half written
            except OSError:
                pass  # the window is reading it: the next report follows

        geometry = importers.load_part_geometry(job["path"], float(job["factor"]), report)
        size = Path(job["path"]).stat().st_size / 1e6
        report("Measuring the part", 0.82 if geometry.native_brep else 0.9, 0.97, (0.14 if geometry.native_brep else 0.05) * size)
        geometry.min_corner = tuple(float(v) for v in importers.geometry_min_corner(geometry))
        report("Handing over the geometry", 0.97)
        write_geometry(root, geometry)
        return 0
    except Exception as error:  # reported in the window
        (root / "result.json").write_text(json.dumps({"error": str(error) or type(error).__name__}), encoding="utf-8")
        return 1


def worker_command(folder: str) -> tuple[str, list[str]]:
    from PySide6.QtCore import QCoreApplication

    if "__compiled__" in globals() or getattr(sys, "frozen", False):
        return QCoreApplication.applicationFilePath(), [WORKER_FLAG, folder]
    return sys.executable, ["-m", "basicam", WORKER_FLAG, folder]


# ---------------------------------------------------------------- the window's side
class ProgressReader:
    """Percent of the whole operation from the worker's reports. Native steps cannot report from inside, so
    within those the bar follows their expected time and never passes the step's end. It never runs back."""

    def __init__(self, file: Path, span: tuple[float, float] = (0.0, 1.0)) -> None:
        self.file, self.span = file, span
        self.step, self.percent = "Starting", int(100 * span[0])
        self._last, self._since = None, 0.0

    def poll(self, now: float) -> None:
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if data != self._last:
            self._last, self._since = data, now
        done = float(data["done"])
        if data.get("until"):
            elapsed = (now - self._since) / max(float(data["seconds"]), 0.2)
            done += (float(data["until"]) - done) * (1.0 - math.exp(-1.5 * elapsed))
        lo, hi = self.span
        self.step = str(data["step"])
        self.percent = max(self.percent, int(100 * (lo + (hi - lo) * min(done, 1.0))))


def load_with_progress(path: str | Path, factor: float, parent=None, title: str = "Importing",
                       span: tuple[float, float] = (0.0, 1.0)):
    """The file's geometry; large files load in the worker behind a progress dialog. Raises ImportCancelled
    when cancelled and ValueError with the importer's message when the file cannot be read. ``span``: the share
    of the whole operation this file is (several files in one import)."""
    from basicam import importers

    if not needs_worker(path):
        return importers.load_part_geometry(path, factor)

    from PySide6.QtCore import QEventLoop, QProcess, QProcessEnvironment, Qt, QTimer
    from PySide6.QtWidgets import QProgressDialog

    with tempfile.TemporaryDirectory(prefix="basicam-import-", ignore_cleanup_errors=True) as tmp:
        folder = Path(tmp)
        (folder / "job.json").write_text(json.dumps({
            "path": str(Path(path).resolve()), "factor": float(factor),
            "dwg_converter": importers._dwg_converter_path,
            "mesh_tolerance": importers._mesh_tolerance_mm}), encoding="utf-8")
        name = Path(path).name
        dialog = QProgressDialog(f"{name}\nStarting", "Cancel", 0, 100, parent)
        dialog.setWindowTitle(title)
        dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
        dialog.setMinimumDuration(0)
        dialog.setMinimumWidth(360)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        process = QProcess()
        environment = QProcessEnvironment.systemEnvironment()
        root = str(Path(__file__).resolve().parent.parent)
        environment.insert("PYTHONPATH", os.pathsep.join(p for p in (root, environment.value("PYTHONPATH")) if p))
        process.setProcessEnvironment(environment)
        process.setStandardOutputFile(QProcess.nullDevice())  # Open CASCADE prints its own messages
        process.setStandardErrorFile(QProcess.nullDevice())
        progress = ProgressReader(folder / "progress.json", span)
        dialog.setValue(progress.percent)
        loop = QEventLoop()
        process.finished.connect(loop.quit)
        process.errorOccurred.connect(loop.quit)
        dialog.canceled.connect(loop.quit)
        timer = QTimer()
        timer.setInterval(150)

        def show_step() -> None:
            if dialog.wasCanceled():
                loop.quit()
                return
            progress.poll(time.monotonic())
            text = f"{name}\n{progress.step}"
            if text != dialog.labelText():
                dialog.setLabelText(text)
            if progress.percent != dialog.value():
                dialog.setValue(progress.percent)

        timer.timeout.connect(show_step)
        timer.start()
        dialog.show()
        process.start(*worker_command(tmp))
        if process.state() is not QProcess.ProcessState.NotRunning:
            loop.exec()
        timer.stop()
        cancelled = dialog.wasCanceled()
        if not cancelled:
            dialog.setValue(int(100 * span[1]))
        if process.state() is not QProcess.ProcessState.NotRunning:
            process.kill()
            process.waitForFinished(5000)
        dialog.canceled.disconnect(loop.quit)  # close() emits canceled too
        dialog.close()
        dialog.deleteLater()
        if cancelled:
            raise ImportCancelled(name)
        if not (folder / "result.json").exists():
            raise ValueError("The import stopped unexpectedly (the file may be damaged, or memory ran out).")
        return read_geometry(folder)


__all__ = ["ImportCancelled", "WORKER_FLAG", "load_with_progress", "needs_worker", "read_geometry", "worker_main",
           "write_geometry"]
