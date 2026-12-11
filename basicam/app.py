from __future__ import annotations

import copy
import math
import json
import re
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pyvista as pv
from pyvistaqt import QtInteractor
try:
    import pyvista_cad  # registers .cad accessor, STEP/BREP readers, and CAD view helpers
    HAS_PYVISTA_CAD = True
except ImportError:
    pyvista_cad = None
    HAS_PYVISTA_CAD = False
from PySide6.QtCore import QEvent, QPoint, QRect, QSettings, QUrl, QTimer, Qt
from PySide6.QtGui import QAction, QActionGroup, QFont, QKeySequence, QColor, QDesktopServices, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDockWidget,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QKeySequenceEdit,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QRubberBand,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QSplitter,
    QStyle,
    QTableWidget,
    QTableWidgetItem,
    QTabBar,
    QTabWidget,
    QTextEdit,
    QToolTip,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)
from vtkmodules.vtkRenderingCore import vtkCellPicker
from vtkmodules.vtkInteractionStyle import vtkInteractorStyleUser

from basicam.face_selection import box_select_faces, project_points_to_display
from basicam.importers import (
    SUPPORTED_SUFFIXES,
    load_part,
    geometry_min_corner,
    offset_geometry,
    place_at_origin,
    scale_solid_shape,
)
from basicam.materials import MaterialStore, is_hard
from basicam.machine_profiles import RotaryDeviceDialog
from basicam.tool_changer import ToolChanger, ToolTable, tool_change_block, tools_not_loaded
from basicam.about import APP_VERSION, about_text, show_about_dialog, show_terms_dialog
from basicam.kill_button import KillButton
from basicam.toggle_switch import ToggleSwitch
from basicam.flow_layout import FlowLayout
from basicam.dro_widget import DroWidget
from basicam.axis_labels import TriadLabels
from basicam.import_worker import ImportCancelled, load_with_progress
from basicam.origins import DEFAULT_PART_ZERO, PART_ZERO_CHOICES, PartZeroDialog, part_zero_point, planned_corner
from basicam.scene_axes import AXIS_OFFSET_UNITS, GRID_OFFSET_UNITS, ISOMETRIC_DIRECTION, draw_axis_lines, set_line_offset, use_front_right_view
from basicam.highlight_tabs import HighlightTabWidget
from basicam.wheel_guard import mark_no_wheel_edits
from basicam.background_job import (LeaveMachineModeDialog, OpenDuringJobDialog, bounds_union,
                                    placement_beside)
from basicam.program_pump import ProgramPump
from basicam.connection_keeper import ConnectionKeeperMixin
from basicam.tool_change_ui import ToolChangeMixin
from basicam.single_block import SingleBlockMixin
from basicam.spindle_load_ui import SpindleLoadMixin
from basicam.project_bundle import default_session_cache
from basicam.session_state import (fresh_session_requested, remember as remember_dir, reset_for_fresh_session,
                                   reset_for_version, start_dir)
from basicam.manual_cut import CutValues, ManualCutTab, cut_lines
from basicam.jog_pad import capped_feeds
from basicam.auxiliaries import AUX_KINDS, AuxOutput, aux_lines, default_aux_for, missing_required
from basicam.usage_tracking import ITEMS as USAGE_ITEMS, JobUsage, UsageStore, format_usage, usage_from_program
from basicam.sketch_interaction import (
    inference_snap,
    ChainState,
    cursor_readout,
    hv_relation,
    parse_typed_length,
    preview_geometry,
    relation_for_snap,
    tangent_arc_points,
)
from basicam.localization import source_text, tr
from basicam.gcode_export import export_program, gcode_filter
from basicam.gcode_formats import DIALECTS, FormatError, FORMATS, lathe_lines, program_lines
from basicam.virtual_machine import view_point
from basicam.virtual_machine_ui import VirtualMachineMixin
from basicam.part_materials_dialog import make_searchable, PartMaterialsDialog, SharedMaterialDialog, StockDialog
from basicam.stock import StockSpec, build_stock_mesh
from basicam.machine import (
    GrblCapabilities,
    GrblController,
    open_controller,
    GrblStatus,
    available_serial_ports,
    describe_grbl_message,
    parse_grbl_capabilities,
    parse_grbl_status,
)
from basicam.importers import set_dwg_converter, set_mesh_tolerance
from basicam.exporters import export_parts
from basicam.models import PartModel, PartRole
from basicam.operations import Operation, operation_warnings
from basicam.readiness import gcode_readiness
from basicam.sketches import SketchEntity, construction_line
from basicam.tooling_ui import ToolLibraryDialog
from basicam.window_fit import WindowFitter, fit_to_screen, make_working_window
from basicam import ui_visibility
from basicam import experience
from basicam.guidance_ui import GuidanceMixin
from basicam.text_geometry import is_text, regions as text_regions, skipped_parts, tool_paths
from basicam.text_tool import TextToolMixin, text_mesh
from basicam.grbl_handshake import Handshake, all_limits_active, describe_pins, limit_diagnostic
from basicam import machine_readiness as readiness_rules
from basicam.jog_pad import JogPad
from basicam.machine_controls import MachineControlStrip, side_by_side
from basicam.units import LengthUnit, UnitSettings
from vtkmodules.vtkInteractionWidgets import vtkCameraOrientationWidget
from basicam.gcode import GCodeSettings, generate_gcode
from basicam.feeds_speeds import (
    multiplier_to_slider,
    recommend_cutting_params,
    slider_to_multiplier,
)
from basicam.setups import MachiningSetup
from basicam.theme import ACTIVE_SETUP_PALETTE as SETUP_PALETTE  # follows the theme (v7 Block 9)
from basicam.theme import setup_palette_index
from basicam.stock_analysis import RoughingAnalysis
from basicam.tooling import ToolDefinition, count_label, create_tool_mesh, default_tool_inventory, migrate_library_entries
from basicam.sketch_workflow import (
    ParametricSketchFeature,
    SketchDimension,
    SketchWorkflowManager,
    build_sketch_plane_from_surface,
    build_standard_sketch_plane,
    export_sketches_to_dxf,
    is_construction_entity,
    flood_select_manifold_features,
    sample_catmull_rom_spline,
    sample_center_arc,
    sample_circle_points,
    sample_circle_three_points,
    sample_rectangle_points,
    sample_polygon,
    sample_rectangle_three_points,
    sample_slot,
    SLOT_SQUARE,
    slot_is_square,
    sample_three_point_arc,
)
from basicam.cam_features import validate_gcode_program
from basicam.project_bundle import (
    brep_bytes_to_shape,
    shape_to_brep_bytes,
    CrashResilientSessionManager,
    WorkspaceHistoryManager,
    WorkspaceSnapshot,
    _deserialize_sketch_feature,
    _serialize_sketch_feature,
    load_bcam_bundle,
    save_bcam_bundle,
)
from basicam.cam_dynamics_post import (
    DynamicFeatureRecognizer,
    PostProcessorCompiler,
    PostProcessorSpec,
    ToolpathDynamicsConfig,
    ToolpathDynamicsEngine,
    ToolpathSimulationPlayer,
    build_setup_sheet_summary,
    write_setup_sheet_files,
)
from basicam.cam_library_validation import (
    DEFAULT_TOOL_LIBRARY,
    GCodeValidationIssue,
    GCodeValidator,
)
from basicam.cam_fixtures_speeds_export import (
    CollisionAndFixtureManager,
    FeedsAndSpeedsCalculator,
    WorkholdingFixture,
    export_cam_package,
)
from basicam.cam_envelope_stock_removal import (
    MachineEnvelopeChecker,
    MachineKinematicsProfile,
    StockRemovalEstimator,
)
from basicam.safety import AdvancedSettingsDialog, SafetyGates, mesh_tolerance_setting
from basicam.terminal import CommandValidator, TerminalCore, TerminalDock, TerminalView
from basicam.operation_stack import OperationDropArea, OperationRow, move_operation, renumber
from basicam.ui_tips import apply_tooltips
from basicam.ui_tips import gate as gate_control
from basicam.ui_tips import install as install_tips
from basicam.machine_profiles import (
    BedFitDialog,
    ends_from_homing,
    MachineProfile,
    MachineStore,
    PreflightDialog,
    SoftLimitWizard,
    compatible_machines,
    fit_report,
    generation_fit_rule,
)
from basicam.motion_guard import MotionGuard
from basicam.sketch_solver import (
    RELATION_KINDS,
    LastGoodStateStore,
    Relation,
    broken_ids,
    closest_reference_points,
    delete_entities,
    dependents_of,
    mark_part_deleted,
    model_reference_shift,
    sketch_groups,
    sketch_status_text,
    solve_all,
)
from basicam.sketch_dialogs import CascadeDeleteDialog, CascadeStepDialog, DeleteBadSketchDialog
from basicam.assignments import (
    AssignmentLedger,
    RetainAssignmentsDialog,
    SketchStatus,
    can_assign_tool,
    check_assignments_walk,
    entity_operations,
    generation_gate,
    mark_future,
    sketch_status,
    untooled,
)
from basicam.operations import default_entry_params
from basicam.keyboard_control import KeyboardMachineControl, MoveRequest
from basicam.gcode_viewer import AdvancedEditorWindow, build_resume_preamble, parse_program, section_setup_sheet
from basicam.gcode_dialogs import ResumeDialog, StartDisclaimerDialog
from basicam.cycle_time import (
    CycleEstimator,
    MultiplierState,
    clamp_multiplier,
    format_duration,
    machine_max_feed,
    override_bytes,
    parse_grbl_settings,
    scale_feed_line,
    split_multiplier,
)
from basicam.surfacing import SurfaceParams, plan_surface, suggest_finer_tool, trace_surface_dialog
from basicam.transforms import (
    Frame,
    TransformResult,
    align_faces_matrix,
    apply_to_point,
    apply_to_points,
    frame_from_origin_and_edge,
    matrix_rotate,
    matrix_translate,
    part_center,
    transform_mesh,
    transform_part,
)
from basicam.theme import COLORS, TOKENS, activate as activate_theme, color as theme_color, font_px, is_red, theme_mode
from basicam.theme import VISION_LABELS, VISION_MODES, vision_mode
from basicam.display_modes import (
    DISPLAY_MODES,
    LIGHTING_DEFAULTS,
    dash_lines,
    lighting_params,
    mode_flags,
    normalize_mode,
)

# Kill-button behaviour (see BasiCAMWindow._kill_machine)
KILL_Z_RETRACT_MM = 20.0        # retract distance, reduced if the Z stop is nearer
KILL_Z_FEED_MM_MIN = 600.0      # retract feed rate (controller limits jogs to 5000 mm/min)
KILL_Z_MACHINE_TOP_MM = 0.0     # machine-coordinate Z at the top stop (GRBL default: 0, travel negative)
KILL_Z_STOP_MARGIN_MM = 1.0     # stay this far below the stop
KILL_UNLOCKABLE_ALARMS = {3, 6}  # reset-caused alarms only: 3 = reset while in motion, 6 = homing reset
KILL_POLL_MS = 100
NOT_CONNECTED = "Connect the machine first (Machine mode)."
KILL_SHORTCUT = "Ctrl+Shift+K"  # application-wide: works from every BasiCAM window (v4 Block 3)
HOMING_TIMEOUT_S = 120.0


def _shrinkable(widget) -> None:
    """A label that may be narrower than its text (it elides / wraps) so it never sets the window's
    minimum width; a maximised window then always fits the screen's work area (v4 Block 11)."""
    policy = widget.sizePolicy()
    policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)
    widget.setSizePolicy(policy)
    widget.setMinimumWidth(40)


def _shrinkable_combo(combo) -> None:
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(6)
# v4 Block 10: Ready checklist steps whose control is already on the machine panel (no second button)
CHECKLIST_ACTIONS_ON_PANEL = frozenset({"Connect", "Verify position", "Limit-switch test"})        # a homing cycle may take this long with no status reports (v4 Block 1)
GRID_LINE_WIDTH = 1.0           # origin axes use the same line width as the grid
KILL_HOLD_TIMEOUT_S = 2.0
PAUSE_STAGE_TIMEOUT_S = 15.0
STATUS_GAP_WARN_S = 5.0  # v7 Block 7: a quiet controller is only noted ...
NOT_RESPONDING_S = 15.0  # ... and called "not responding" (position unverified) after this long
NOT_RESPONDING_BUSY_S = 30.0  # while it runs, jogs or homes
ENDSTOP_LOCK_WINDOW_S = 30.0  # v9 Block 4: a limit input turning on within this long after a jog locks that direction
RESET_UNLOCK_WINDOW_S = 5.0  # v9 Block 4: Reset sends $X when the controller reports its alarm within this long
WORKFLOW_MENUS = ("File", "Edit", "Sketch", "View", "Tools", "Turning")  # per-workflow menus (viewport tabs)
KILL_RESET_SETTLE_S = 0.6
KILL_RESET_TIMEOUT_S = 5.0
KILL_UNLOCK_TIMEOUT_S = 3.0

# ---- length parsing for dimension entry -------------------------------------------------
_UNIT_MM = {
    "mm": 1.0, "millimeter": 1.0, "millimeters": 1.0, "millimetre": 1.0, "millimetres": 1.0,
    "cm": 10.0, "centimeter": 10.0, "centimeters": 10.0, "centimetre": 10.0, "centimetres": 10.0,
    "m": 1000.0, "meter": 1000.0, "meters": 1000.0, "metre": 1000.0, "metres": 1000.0,
    "in": 25.4, "inch": 25.4, "inches": 25.4, '"': 25.4, "\u2033": 25.4,
    "ft": 304.8, "foot": 304.8, "feet": 304.8, "'": 304.8, "\u2032": 304.8,
}
_QUANTITY = re.compile(
    r"\s*(?P<num>\d+\s+\d+\s*/\s*\d+|\d+\s*/\s*\d+|\d+\.?\d*|\.\d+)\s*"
    r"(?P<unit>mm|millimet(?:er|re)s?|cm|centimet(?:er|re)s?|m|met(?:er|re)s?|inches|inch|in|feet|foot|ft|[\"'\u2033\u2032])?",
    re.IGNORECASE,
)


def _number(token: str) -> float:
    token = token.strip()
    if "/" in token:
        parts = token.split()
        whole = float(parts[0]) if len(parts) == 2 else 0.0
        numerator, denominator = (float(v) for v in parts[-1].replace(" ", "").split("/"))
        return whole + numerator / denominator
    return float(token)


def _alive(widget) -> bool:
    """False once Qt has deleted the widget (a closed dialog's pad)."""
    try:
        widget.objectName()
        return True
    except RuntimeError:
        return False


def parse_length_to_mm(text: str, default_unit_mm: float = 1.0) -> float | None:
    """Parse '12.5 mm', '1/2 in', '1 1/4"', '3 ft', '5\\' 3 1/2"' into millimetres.

    A bare number uses ``default_unit_mm`` (the current display unit). Returns None if invalid.
    """
    text = text.strip()
    if not text:
        return None
    sign = 1.0
    if text[0] in "+-":
        sign = -1.0 if text[0] == "-" else 1.0
        text = text[1:]
    position, total, matched, last_unit = 0, 0.0, 0, None
    while position < len(text):
        found = _QUANTITY.match(text, position)
        if found is None:
            return None
        try:
            value = _number(found.group("num"))
        except (ValueError, ZeroDivisionError):
            return None
        unit = found.group("unit")
        if unit is None:
            factor = 25.4 if last_unit in ("'", "\u2032", "ft", "foot", "feet") and matched else default_unit_mm
        else:
            factor = _UNIT_MM[unit.lower()]
        last_unit = unit.lower() if unit else last_unit
        total += value * factor
        matched += 1
        position = found.end()
    return sign * total if matched else None


def _is_plain_number(text: str) -> bool:
    try:
        float(str(text).strip())
        return True
    except ValueError:
        return False


def describe_length_text(text: str, display_unit: str = "mm") -> tuple[str, int]:
    """Unit the user typed (display unit if bare) and the significant figures of the number."""
    found = re.search(r"[a-zA-Z\"'′″]+", text)
    unit = found.group(0).lower() if found else display_unit
    unit = {'"': "in", "″": "in", "'": "ft", "′": "ft"}.get(unit, unit)
    digits = re.sub(r"[^0-9.]", "", text.split("/")[0] if "/" in text and " " not in text.strip() else text)
    core = digits.replace(".", "").lstrip("0") or "0"
    return unit, max(1, min(len(core), 10))


def _model_vertices_and_edges(part) -> tuple[np.ndarray, np.ndarray]:
    """Snap targets of a part: true vertices (edge end points) and edge segments (M, 2, 3).

    B-rep parts use their edge mesh (one polyline per edge); meshes use the edges between their
    facet groups (feature edges) and the mesh vertices on them.
    """
    edge_mesh = getattr(part, "edge_mesh", None)
    if edge_mesh is None or edge_mesh.n_points == 0:
        try:
            edge_mesh = part.mesh.extract_feature_edges(
                feature_angle=10.0, boundary_edges=True, feature_edges=True,
                manifold_edges=False, non_manifold_edges=False,
            )
        except Exception:
            edge_mesh = None
    if edge_mesh is None or edge_mesh.n_points == 0:
        points = np.asarray(part.mesh.points, dtype=float)
        return points, np.zeros((0, 2, 3))
    points = np.asarray(edge_mesh.points, dtype=float)
    segments, ends = [], []
    lines = np.asarray(edge_mesh.lines, dtype=np.int64) if edge_mesh.n_lines else np.zeros(0, dtype=np.int64)
    i = 0
    while i < len(lines):
        count = int(lines[i])
        ids = lines[i + 1:i + 1 + count]
        if count >= 2:
            ends.extend((ids[0], ids[-1]))
            segments.extend(zip(ids[:-1], ids[1:]))
        i += count + 1
    if not segments:
        return points, np.zeros((0, 2, 3))
    seg = np.asarray(segments, dtype=np.int64)
    vertices = points[np.unique(np.asarray(ends, dtype=np.int64))]
    return vertices, np.stack((points[seg[:, 0]], points[seg[:, 1]]), axis=1)


def format_length(value_mm: float, display_unit: str = "mm", sig_figs: int = 4) -> str:
    """Show a length in the display unit, keeping significant figures."""
    if display_unit in ("in", "inch", "inches"):
        value, suffix = value_mm / 25.4, "in"
    else:
        value, suffix = value_mm, "mm"
    return f"{float(f'{value:.{max(1, sig_figs)}g}'):g} {suffix}"


class WorkspaceBundleMixin:
    """Drop-in integration helpers for .BCAM bundles, crash recovery, autosave, and undo/redo."""

    def init_bundle_and_history(self) -> None:
        host = getattr(self, "secondary_host", None)
        if host is not None:  # a workflow tab autosaves into its own folder (recovered by the main window)
            import uuid

            self.session_manager = CrashResilientSessionManager(
                default_session_cache() / "workflows" / uuid.uuid4().hex)
        else:
            self.session_manager = CrashResilientSessionManager()
        settings = getattr(self, "settings", None)
        try:
            limit = int(settings.value("history/limit", 50)) if settings is not None else 50
        except (TypeError, ValueError):
            limit = 50
        self.HISTORY_LIMIT = max(1, limit)
        self.history_manager = WorkspaceHistoryManager(max_steps=self.HISTORY_LIMIT)
        self.current_bcam_path: Path | None = None
        self.session_manager.mark_session_started()
        if host is None and hasattr(self, "_usb_keep_awake_off"):
            self._usb_keep_awake_off()  # v10 Block 1: a crash left USB power saving off; put it back
        self._bind_bundle_actions()
        # Runs once the window is built: restoring a snapshot needs the project panel and stock widgets.
        if host is None:
            QTimer.singleShot(0, self, self._check_crash_recovery)  # dropped if the window is gone first

    def _bind_bundle_actions(self) -> None:
        self.save_bcam_action = QAction("Save Project (.bcam)", self)
        self.save_bcam_action.setShortcut(QKeySequence.StandardKey.Save)
        self.save_bcam_action.triggered.connect(self.save_project_bcam)

        self.save_bcam_as_action = QAction("Save Project As (.bcam)…", self)
        self.save_bcam_as_action.setShortcut(QKeySequence.StandardKey.SaveAs)
        self.save_bcam_as_action.triggered.connect(self.save_project_bcam_as)

        self.open_bcam_action = QAction("Open Project (.bcam)…", self)
        self.open_bcam_action.setShortcut(QKeySequence.StandardKey.Open)
        self.open_bcam_action.triggered.connect(self.open_project_bcam)

        self.undo_action = QAction("Undo", self)
        self.undo_action.setShortcut(QKeySequence.StandardKey.Undo)
        self.undo_action.triggered.connect(self.undo_workspace)

        self.redo_action = QAction("Redo", self)
        self.redo_action.setShortcut(QKeySequence.StandardKey.Redo)
        self.redo_action.triggered.connect(self.redo_workspace)

        self._refresh_history_action_states()

    def _refresh_history_action_states(self) -> None:
        if hasattr(self, "undo_action"):
            self.undo_action.setEnabled(self.history_manager.can_undo())
        if hasattr(self, "redo_action"):
            self.redo_action.setEnabled(self.history_manager.can_redo())

    def _part_meta(self, part) -> dict:
        solid_is_brep = part.solid_shape is not None and part.solid_shape is part.brep_shape
        return {
            "name": part.name,
            "role": part.role.name,
            "source_path": str(part.source_path) if getattr(part, "source_path", None) else None,
            "imported": bool(getattr(part, "imported", False)),
            "note": getattr(part, "note", "") or "",
            "feature_notes": {str(k): v for k, v in getattr(part, "feature_notes", {}).items()},
            "native_brep": bool(getattr(part, "native_brep", False)),
            "solid_conversion_message": getattr(part, "solid_conversion_message", "") or "",
            "solid_is_brep": solid_is_brep,
            "material": getattr(part, "material", "") or "",
            "thickness_mm": float(getattr(part, "thickness_mm", 0.0) or 0.0),
            "quantity": int(getattr(part, "quantity", 1) or 1),
            "allow_rotation": bool(getattr(part, "allow_rotation", False)),
            "stock_for": str(getattr(part, "stock_for", "") or ""),
            "placement_offset": [float(v) for v in getattr(part, "placement_offset", (0.0, 0.0, 0.0))],
            "kept_file_coordinates": bool(getattr(part, "kept_file_coordinates", False)),
        }

    def _collect_extras(self) -> dict:
        """Project data added by later roadmap blocks; each block adds its own key here."""
        extras = dict(getattr(self, "_loaded_extras", {}) or {})
        extras["sketch_notes"] = {k: v for k, v in getattr(self, "sketch_notes", {}).items() if v}
        machine = getattr(self, "current_machine", None)
        extras["machine"] = {"id": machine.machine_id, "profile": machine.to_dict()} if machine else None
        extras["sketch_state"] = self.sketch_workflow.state_dict()
        extras["sketch_relations"] = [r.to_dict() for r in getattr(self.sketch_workflow, "relations", [])]
        manager = getattr(self, "fixture_manager", None)
        if manager is not None:  # v5 Block 2: fixtures and KEEP OUTs (a running job's) travel with the project
            from dataclasses import asdict as _asdict

            extras["fixtures"] = [_asdict(f) for f in manager.fixtures]
        extras["table_clamps"] = [c.to_dict() for c in getattr(self, "table_clamps", [])]  # v8 Block 7
        extras["lock_operation_order"] = bool(getattr(self, "lock_operation_order", False))  # v10 Block 6
        from basicam.tooling import offsets_dict

        extras["tool_offsets"] = offsets_dict(getattr(self, "tools", []))  # v10 Block 4
        extras["part_supports"] = dict(getattr(self, "part_supports", {}))
        extras["patterns"] = [p.to_dict() for p in getattr(self, "patterns", [])]  # v8 Block 8
        if hasattr(self, "assignment_ledger"):
            extras["tool_assignments"] = self.assignment_ledger.to_dict()
        if getattr(self, "gcode_progress", None):
            extras["gcode_progress"] = dict(self.gcode_progress)
        spec = getattr(self, "stock_spec", None)
        extras["stock_spec"] = spec.to_dict() if spec is not None else None
        job = getattr(self, "job_usage", None)
        extras["job_usage"] = {"items": job.items, "cut_minutes": job.cut_minutes} if job is not None else None
        store = getattr(self.sketch_workflow, "last_good", None)
        extras["sketch_last_good"] = {
            owner: {
                "features": [_serialize_sketch_feature(f) for f in state["features"]],
                "relations": [r.to_dict() for r in state["relations"]],
            }
            for owner, state in (store.states.items() if store is not None else [])
        }
        return extras

    def _apply_extras(self, extras: dict) -> None:
        """Restore project data stored under `extras`; unknown keys are kept for round trips."""
        self._loaded_extras = dict(extras or {})
        saved_job = self._loaded_extras.get("job_usage")
        self.job_usage = (
            JobUsage({k: float(v) for k, v in dict(saved_job.get("items", {})).items()}, float(saved_job.get("cut_minutes", 0.0)))
            if isinstance(saved_job, dict) else None
        )
        saved_spec = self._loaded_extras.get("stock_spec")
        self.stock_spec = StockSpec.from_dict(saved_spec) if isinstance(saved_spec, dict) else None
        if "fixtures" in self._loaded_extras and hasattr(self, "fixture_manager"):
            self._load_fixtures(self._loaded_extras.get("fixtures") or [])
        from basicam.machine_table import PlacedClamp

        self.table_clamps = [PlacedClamp.from_dict(c) for c in self._loaded_extras.get("table_clamps") or []]
        self.lock_operation_order = bool(self._loaded_extras.get("lock_operation_order", False))
        if hasattr(self, "lock_order_box"):
            self.lock_order_box.blockSignals(True)
            self.lock_order_box.setChecked(self.lock_operation_order)
            self.lock_order_box.blockSignals(False)
        if self._loaded_extras.get("tool_offsets"):
            from basicam.tooling import apply_offsets

            if apply_offsets(getattr(self, "tools", []), self._loaded_extras.get("tool_offsets")):
                self._refresh_tool_offsets()  # v10 Block 4
        self.part_supports = {str(k): dict(v) for k, v in dict(self._loaded_extras.get("part_supports") or {}).items()}
        from basicam.patterns import PatternSpec

        self.patterns = [PatternSpec.from_dict(p) for p in self._loaded_extras.get("patterns") or []]
        if hasattr(self, "pattern_list"):
            self._editing_pattern = None
            self._refresh_pattern_list()
        if hasattr(self, "table_items_list"):
            self._refresh_table_items()
        if hasattr(self, "stock_kind_label"):
            self._refresh_stock_kind_label()
        self.sketch_notes ={str(k): str(v) for k, v in dict(self._loaded_extras.get("sketch_notes", {})).items()}
        if hasattr(self, "notes_list"):
            self._refresh_notes_list()
        if hasattr(self, "sketch_workflow"):
            manager = self.sketch_workflow
            manager.load_state_dict(dict(self._loaded_extras.get("sketch_state", {}) or {}))
            manager.relations = [Relation.from_dict(r) for r in self._loaded_extras.get("sketch_relations", []) or []]
            store = LastGoodStateStore()
            for owner, state in dict(self._loaded_extras.get("sketch_last_good", {}) or {}).items():
                store.states[owner] = {
                    "features": [_deserialize_sketch_feature(f) for f in state.get("features", [])],
                    "relations": [Relation.from_dict(r) for r in state.get("relations", [])],
                }
            manager.last_good = store
            self.assignment_ledger = AssignmentLedger.from_dict(self._loaded_extras.get("tool_assignments"))
            progress = self._loaded_extras.get("gcode_progress")
            self.gcode_progress = dict(progress) if isinstance(progress, dict) else None
            if self.gcode_progress and self.gcode_progress.get("acked", 0) < self.gcode_progress.get("lines", 0) + self.gcode_progress.get("start_line", 1) - 1:
                self.terminal_core.log(
                    "warning",
                    f"The last program stopped after line {self.gcode_progress.get('acked', 0)}; "
                    "use Advanced G-code > Resume code here to continue.",
                )
            if hasattr(self, "sketch_tree"):
                self._refresh_sketch_tree()
        saved = self._loaded_extras.get("machine")
        if isinstance(saved, dict) and saved.get("id") and hasattr(self, "machine_store"):
            machine = self.machine_store.get(saved["id"])
            if machine is None and saved.get("profile"):
                machine = MachineProfile.from_dict(saved["profile"])  # deleted from inventory: use the project copy
                self.terminal_core.log("warning", f"Machine '{machine.name}' is not in the inventory; using the project copy.")
            if machine is not None:
                self._save_machine_state()
                self.current_machine = machine
                self.machine_store.default_id = machine.machine_id if self.machine_store.get(machine.machine_id) else self.machine_store.default_id
                self._load_machine_state()
                self._sync_machine_profile()
                self._refresh_machine_combo()

    def capture_workspace_snapshot(self) -> WorkspaceSnapshot:
        """Everything needed to rebuild the workspace, including exact B-rep geometry."""
        stock_index = self.parts.index(self.stock_part) if self.stock_part in self.parts else None
        parts = list(self.parts)
        return WorkspaceSnapshot(
            job_name=self.project_name_label.text(),
            job_notes=getattr(self, "job_notes", ""),
            stock_material=self.stock_material.currentText(),
            stock_dimensions={axis: float(spin.value()) for axis, spin in self.stock_dimensions.items()},
            stock_note=self.stock_note,
            stock_imported=bool(self.stock_imported),
            stock_part_index=stock_index,
            active_setup_index=int(self.active_setup_index),
            setups=list(self.setups),
            sketch_features=list(self.sketch_workflow.features),
            active_sketch_id=self.active_sketch_id,
            parts_meta=[self._part_meta(part) for part in parts],
            part_meshes=[part.mesh if part.mesh is not None else pv.PolyData() for part in parts],
            part_edge_meshes=[getattr(part, "edge_mesh", None) for part in parts],
            part_breps=[shape_to_brep_bytes(part.brep_shape) for part in parts],
            part_solids=[
                None
                if part.solid_shape is None or part.solid_shape is part.brep_shape
                else shape_to_brep_bytes(part.solid_shape)
                for part in parts
            ],
            stock_mesh=self.stock_mesh,
            form_draft={
                "display_unit": self.units.display.value,
                "finish_quality": self.finish_quality.currentText(),
                "tool": self.tool_name.currentText(),
            },
            extras=self._collect_extras(),
        )

    def apply_workspace_snapshot(self, snapshot: WorkspaceSnapshot) -> None:
        """Rebuild parts (with B-rep), stock, setups, sketches, and form state from a snapshot."""
        parts = []
        for index, meta in enumerate(snapshot.parts_meta):
            mesh = snapshot.part_meshes[index] if index < len(snapshot.part_meshes) else pv.PolyData()
            edge_mesh = snapshot.part_edge_meshes[index] if index < len(snapshot.part_edge_meshes) else None
            brep = brep_bytes_to_shape(snapshot.part_breps[index]) if index < len(snapshot.part_breps) else None
            solid_blob = snapshot.part_solids[index] if index < len(snapshot.part_solids) else None
            solid = brep_bytes_to_shape(solid_blob) if solid_blob else (brep if meta.get("solid_is_brep") else None)
            source = meta.get("source_path")
            try:
                role = PartRole[str(meta.get("role", "TARGET"))]
            except KeyError:
                role = PartRole.TARGET
            part = PartModel(
                str(meta.get("name", f"Part {index + 1}")),
                mesh,
                Path(source) if source else None,
                imported=bool(meta.get("imported", False)),
                brep_shape=brep,
                solid_shape=solid,
                edge_mesh=edge_mesh,
                solid_conversion_message=str(meta.get("solid_conversion_message", "")),
                native_brep=bool(meta.get("native_brep", False)),
                role=role,
            )
            part.note = str(meta.get("note", ""))
            part.feature_notes = {int(k): v for k, v in dict(meta.get("feature_notes", {})).items()}
            part.material = str(meta.get("material", "") or "")
            part.thickness_mm = float(meta.get("thickness_mm", 0.0) or 0.0)
            part.quantity = max(1, int(meta.get("quantity", 1) or 1))
            part.allow_rotation = bool(meta.get("allow_rotation", False))
            part.stock_for = str(meta.get("stock_for", "") or "")
            part.placement_offset = tuple(float(v) for v in (meta.get("placement_offset") or (0.0, 0.0, 0.0)))
            part.kept_file_coordinates = bool(meta.get("kept_file_coordinates", False))
            parts.append(part)

        self.parts = parts
        index = snapshot.stock_part_index
        self.stock_part = parts[index] if index is not None and 0 <= index < len(parts) else None
        self.stock_mesh = self.stock_part.mesh if self.stock_part is not None else None
        self.stock_imported = bool(snapshot.stock_imported)
        self.stock_note = snapshot.stock_note
        self.job_notes = snapshot.job_notes
        job_name = (snapshot.job_name or "").strip()
        if job_name in ("", "Untitled job") and parts:
            job_name = parts[0].name  # an unnamed project takes the name of its part
        self.project_name_label.setText(job_name or "Untitled job")
        self.stock_material.setCurrentText(snapshot.stock_material)
        for axis, spin in self.stock_dimensions.items():
            if axis in snapshot.stock_dimensions:
                spin.setValue(float(snapshot.stock_dimensions[axis]))
        self.stock_status.setText(
            f"Stock · {self.stock_part.name}" if self.stock_part is not None else "No stock geometry"
        )
        self.setups = list(snapshot.setups) or self.setups
        self.active_setup_index = min(max(snapshot.active_setup_index, 0), max(len(self.setups) - 1, 0))
        self.sketch_workflow.features = list(snapshot.sketch_features)
        self.active_sketch_id = snapshot.active_sketch_id
        self.selected_cells.clear()
        self.selected_features.clear()
        self.selected_feature = None
        self.pending_sketch_points.clear()

        draft = snapshot.form_draft or {}
        wants_inches = draft.get("display_unit") == LengthUnit.INCHES.value
        if hasattr(self, "display_button") and self.display_button.isChecked() != wants_inches:
            self.display_button.setChecked(wants_inches)
        if draft.get("finish_quality"):
            self.finish_quality.setCurrentText(str(draft["finish_quality"]))
        position = self.tool_name.findText(str(draft.get("tool", "")))
        if position >= 0:
            self.tool_name.setCurrentIndex(position)

        has_ops = self._has_any_operations()
        self.generate_action.setEnabled(has_ops)
        self.export_button.setEnabled(has_ops)
        self._refresh_parts()
        self._refresh_note_targets()
        self._refresh_operation_stack()
        self._refresh_sketch_tree()
        self._apply_extras(getattr(snapshot, "extras", {}) or {})
        self._refresh_scene()
        self._undo_stack, self._redo_stack = [], []
        self._refresh_history_action_states()

    def _project_title(self) -> str:
        name = self.project_name_label.text() if hasattr(self, "project_name_label") else "Untitled job"
        star = " *" if getattr(self, "_project_dirty", False) else ""
        return f"{name}{star} · BasiCAM CNC"

    def _update_window_title(self) -> None:
        self.setWindowTitle(self._project_title())
        host = getattr(self, "secondary_host", None)
        if host is not None and hasattr(host, "workflow_tabs"):
            index = host.workflow_tabs.indexOf(self)
            if index > 0:
                name = self.project_name_label.text() if hasattr(self, "project_name_label") else "Workflow"
                host.workflow_tabs.setTabText(index, name + (" *" if getattr(self, "_project_dirty", False) else ""))

    def _mark_dirty(self) -> None:
        if not getattr(self, "_project_dirty", False):
            self._project_dirty = True
            self._update_window_title()

    def _write_project(self, path) -> bool:
        if self.sketch_workflow.has_errors():
            message = "Save refused: a sketch is in the error state. Solve it or press Esc to revert first."
            self.terminal_core.log("error", message)
            self.statusBar().showMessage(message, 6000)
            return False
        try:
            saved = save_bcam_bundle(self.capture_workspace_snapshot(), path)
        except Exception as error:
            self._critical_box(self, "Save project", f"Could not save the project:\n{error}")
            return False
        self.current_bcam_path = Path(saved)
        self._project_dirty = False
        self._update_window_title()
        self.statusBar().showMessage(f"Saved {Path(saved).name}", 4000)
        return True

    def save_project_bcam(self) -> None:
        if self.current_bcam_path is None:
            self.save_project_bcam_as()
            return
        self._write_project(self.current_bcam_path)

    def save_project_bcam_as(self) -> None:
        safe_name = re.sub(r'[\\/:*?"<>|]+', "_", self.project_name_label.text().strip()) or "Untitled job"
        start = self.current_bcam_path or start_dir(self.settings, "project", f"{safe_name}.bcam")
        file_path, _ = QFileDialog.getSaveFileName(
            self, "Save Project Bundle", str(start), "BasiCAM Bundle (*.bcam);;All Files (*)"
        )
        if not file_path:
            return
        remember_dir(self.settings, "project", file_path)
        self._write_project(file_path)

    def open_project_bcam(self) -> None:
        target = self._open_target("project", "the project")
        if target is None:
            return
        if target == "tab":
            self._new_workflow_tab(lambda tab: tab.open_project_bcam())
            return
        folder = str(self.current_bcam_path.parent if self.current_bcam_path else start_dir(self.settings, "project"))
        file_path, _ = QFileDialog.getOpenFileName(
            self, "Open Project Bundle", folder, "BasiCAM Bundle (*.bcam);;All Files (*)"
        )
        if not file_path:
            return
        remember_dir(self.settings, "project", file_path)
        try:
            snapshot = load_bcam_bundle(file_path)
            self.apply_workspace_snapshot(snapshot)
        except Exception as error:
            self._critical_box(self, "Open project", f"Could not open the project:\n{error}")
            return
        self.current_bcam_path = Path(file_path)
        self._project_dirty = False
        self._update_window_title()
        self.statusBar().showMessage(f"Opened {Path(file_path).name}", 4000)
        self.check_project_tools()

    def _autosave_if_due(self) -> None:
        try:
            if self.session_manager.should_autosave():
                self.session_manager.autosave_atomic(self.capture_workspace_snapshot())
        except Exception:
            pass  # autosave must never interrupt editing

    def _check_crash_recovery(self) -> None:
        if not self.session_manager.had_unclean_exit():
            return
        reply = QMessageBox.question(
            self,
            "Recover Unsaved Session?",
            "The previous session did not close cleanly. Restore the last autosaved state?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if reply == QMessageBox.StandardButton.Yes:
            recovered = self.session_manager.recover_last_good_snapshot()
            if recovered is not None:
                self.apply_workspace_snapshot(recovered)
        self._recover_workflow_tabs()

    def _recover_workflow_tabs(self) -> None:
        """Workflow tabs left by a session that did not close cleanly: reopen them, or drop them."""
        import shutil

        root = default_session_cache() / "workflows"
        folders = [f for f in sorted(root.glob("*")) if f.is_dir()] if root.is_dir() else []
        found = []
        for folder in folders:
            try:
                snapshot = CrashResilientSessionManager(folder).recover_last_good_snapshot()
            except Exception:
                snapshot = None
            if snapshot is not None:
                found.append((folder, snapshot))
            else:
                shutil.rmtree(folder, ignore_errors=True)
        if not found:
            return
        reply = QMessageBox.question(
            self, "Recover workflow tabs?",
            f"The previous session also had {len(found)} other workflow tab(s). Reopen them from their last autosave?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes)
        for folder, snapshot in found:
            if reply == QMessageBox.StandardButton.Yes:
                tab = self._new_workflow_tab()
                tab.apply_workspace_snapshot(snapshot)
            shutil.rmtree(folder, ignore_errors=True)

    def handle_clean_shutdown(self) -> None:
        """Call inside your main window's closeEvent after any final save/prompt."""
        self.session_manager.mark_clean_exit()
class CamWorkspaceTabsMixin:
    """Tabbed CAM dock exposing Tool Library/Speeds, Fixtures/Envelope, Simulation/Post, and Setup Sheet."""

    def init_cam_tabs_dock(self) -> None:
        self.cam_tabs = QTabWidget(self)
        self.cam_tabs.setUsesScrollButtons(True)  # many tabs scroll instead of widening the window (v4 Block 11)
        self.cam_tabs.tabBar().setExpanding(False)
        self.cam_tabs.addTab(self._build_tools_speeds_tab(), "Tools && Speeds")
        self.cam_tabs.addTab(self._build_fixtures_envelope_tab(), "Fixtures && Envelope")
        self.cam_tabs.addTab(self._build_sim_post_tab(), "Sim && Post")
        self.cam_tabs.addTab(self._build_setup_export_tab(), "Setup && Export")

        self.cam_tabs_dock = QDockWidget("CAM Workflows", self)
        self.cam_tabs_dock.setObjectName("CamWorkflowsDock")
        self.cam_tabs_dock.setWidget(self.cam_tabs)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.cam_tabs_dock)

    def _build_tools_speeds_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        # v3 Block 3: the tool inventory is the only tool list; this combo follows it.
        self.tool_library_combo = QComboBox()
        self.tool_library_combo.currentIndexChanged.connect(self._on_library_tool_changed)
        layout.addWidget(QLabel("Tool inventory"))
        layout.addWidget(self.tool_library_combo)

        apply_tool_btn = QPushButton("Load Selected Tool")
        apply_tool_btn.clicked.connect(self._on_apply_library_tool_clicked)
        layout.addWidget(apply_tool_btn)

        flutes_row = QHBoxLayout()
        flutes_row.addWidget(QLabel("Flutes:"))
        self.flutes_spin = QSpinBox()
        self.flutes_spin.setRange(1, 12)
        self.flutes_spin.setValue(2)
        flutes_row.addWidget(self.flutes_spin)
        layout.addLayout(flutes_row)
        self._refresh_library_combo()

        calc_btn = QPushButton("Calculate Feeds && Speeds")
        calc_btn.clicked.connect(self._on_calc_feeds_speeds_clicked)
        layout.addWidget(calc_btn)

        self.speeds_readout = QTextEdit()
        self.speeds_readout.setReadOnly(True)
        self.speeds_readout.setMaximumHeight(110)
        layout.addWidget(self.speeds_readout)
        layout.addStretch()
        return tab

    def _build_fixtures_envelope_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        self.fixture_name_combo = QComboBox()
        self.fixture_name_combo.addItems(["Vise", "Strap Clamp", "Fixture Plate", "Soft Jaws", "Sub-plate"])
        layout.addWidget(QLabel("Workholding Fixture Kind"))
        layout.addWidget(self.fixture_name_combo)

        coords_row = QHBoxLayout()
        self.fix_x = QDoubleSpinBox()
        self.fix_y = QDoubleSpinBox()
        self.fix_z = QDoubleSpinBox()
        for sp in (self.fix_x, self.fix_y, self.fix_z):
            sp.setRange(-2000.0, 2000.0)
            sp.setDecimals(2)
        coords_row.addWidget(QLabel("X:"))
        coords_row.addWidget(self.fix_x)
        coords_row.addWidget(QLabel("Y:"))
        coords_row.addWidget(self.fix_y)
        coords_row.addWidget(QLabel("Z:"))
        coords_row.addWidget(self.fix_z)
        layout.addLayout(coords_row)
        self.fix_keep_out = QCheckBox("Keep out")
        self.fix_keep_out.setChecked(True)
        self.fix_keep_out.setToolTip("The tool envelope may never enter this fixture; no setting can override it.")
        layout.addWidget(self.fix_keep_out)

        add_fix_btn = QPushButton("Add Fixture")
        add_fix_btn.clicked.connect(self._on_add_fixture_clicked)
        layout.addWidget(add_fix_btn)

        self.fixtures_list = QListWidget()
        self.fixtures_list.setMaximumHeight(100)
        layout.addWidget(self.fixtures_list)
        layout.addWidget(self._build_table_items_box())

        check_btn = QPushButton("Check Collisions && Envelope")
        check_btn.clicked.connect(self._on_check_collisions_envelope_clicked)
        layout.addWidget(check_btn)

        self.safety_log = QTextEdit()
        self.safety_log.setReadOnly(True)
        layout.addWidget(self.safety_log)
        return tab

    def _build_sim_post_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        self.post_label = QLabel("The G-code format is the machine's own (Settings > Machines).")
        self.post_label.setWordWrap(True)
        layout.addWidget(self.post_label)

        step_row = QHBoxLayout()
        prev_btn = QPushButton("Step -1")
        next_btn = QPushButton("Step +1")
        reset_btn = QPushButton("Reset")
        prev_btn.clicked.connect(lambda: self._on_step_sim(-1))
        next_btn.clicked.connect(lambda: self._on_step_sim(1))
        reset_btn.clicked.connect(self._on_reset_sim)
        step_row.addWidget(prev_btn)
        step_row.addWidget(next_btn)
        step_row.addWidget(reset_btn)
        layout.addLayout(step_row)

        self.sim_status = QTextEdit()
        self.sim_status.setReadOnly(True)
        layout.addWidget(self.sim_status)
        return tab

    def _build_setup_export_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)

        setup_box = QGroupBox("Active setup")
        setup_form = QFormLayout(setup_box)
        self.setup_work_offset = QComboBox()
        self.setup_work_offset.addItems(["G54", "G55", "G56", "G57", "G58", "G59"])
        self.setup_work_offset.setToolTip("Work coordinate system written at the start of the program.")
        setup_form.addRow("Work offset", self.setup_work_offset)
        self.setup_safe_z = self._double_spin(5.0, 1.0, 500.0, 2)
        self.setup_safe_z.setToolTip("Rapid moves travel this far above the stock top.")
        setup_form.addRow("Safe Z · mm above stock", self.setup_safe_z)
        self.setup_retract = self._double_spin(2.0, 0.5, 500.0, 2)
        self.setup_retract.setToolTip("Retract height above the stock top between passes.")
        setup_form.addRow("Retract clearance · mm", self.setup_retract)
        self.setup_stock_clearance = self._double_spin(1.0, 0.0, 100.0, 2)
        self.setup_stock_clearance.setToolTip("Extra margin around the part for toolpaths.")
        setup_form.addRow("Stock clearance · mm", self.setup_stock_clearance)
        for widget in (self.setup_safe_z, self.setup_retract, self.setup_stock_clearance):
            widget.valueChanged.connect(self._store_setup_fields)
        self.setup_work_offset.currentTextChanged.connect(self._store_setup_fields)
        layout.addWidget(setup_box)

        stock_est_btn = QPushButton("Estimate Stock Removal && Features")
        stock_est_btn.clicked.connect(self._on_estimate_stock_and_features)
        layout.addWidget(stock_est_btn)

        export_pkg_btn = QPushButton("Export CAM Package (.nc + Sheets)")
        export_pkg_btn.clicked.connect(self._on_export_cam_package_clicked)
        layout.addWidget(export_pkg_btn)

        # v10 Block 6: run sequence and printable setup sheet
        sequence_row = QHBoxLayout()
        sequence_btn = QPushButton("Run sequence")
        sequence_btn.setToolTip("List every step in order: set-ups, re-zero, tool changes, Z touch-offs, operations.")
        sequence_btn.clicked.connect(lambda *_: self.show_run_sequence())
        sequence_row.addWidget(sequence_btn)
        self.minimise_changes_btn = QPushButton("Fewer tool changes")
        self.minimise_changes_btn.setToolTip(
            "Reorder each setup's operations to group them by tool. Operations on the same target keep their "
            "order (drill before tap, rough before finish). Refused while Keep my order is on."
        )
        self.minimise_changes_btn.clicked.connect(lambda *_: self.minimise_tool_changes_in_stack())
        sequence_row.addWidget(self.minimise_changes_btn)
        self.lock_order_box = QCheckBox("Keep my order")
        self.lock_order_box.setToolTip("Lock the operation order: Fewer tool changes leaves it as you set it.")
        self.lock_order_box.toggled.connect(lambda on: setattr(self, "lock_operation_order", bool(on)))
        sequence_row.addWidget(self.lock_order_box)
        layout.addLayout(sequence_row)
        sheet_row = QHBoxLayout()
        export_sheet_btn = QPushButton("Export sheet...")
        export_sheet_btn.setToolTip("Save the setup sheet as HTML or PDF (check boxes per step, part picture).")
        export_sheet_btn.clicked.connect(lambda *_: self.export_setup_sheet_dialog())
        sheet_row.addWidget(export_sheet_btn)
        print_sheet_btn = QPushButton("Print sheet...")
        print_sheet_btn.setToolTip("Print the setup sheet.")
        print_sheet_btn.clicked.connect(lambda *_: self.print_setup_sheet())
        sheet_row.addWidget(print_sheet_btn)
        layout.addLayout(sheet_row)

        self.setup_sheet_preview = QTextEdit()
        self.setup_sheet_preview.setReadOnly(True)
        layout.addWidget(self.setup_sheet_preview)
        return tab

    # ------------------------------------------------------------ v10 Block 6: run sequence / setup sheet
    def _operation_estimates(self) -> dict:
        try:
            summary = build_setup_sheet_summary("", "", "", {}, list(self.setups), self.toolpath_dynamics)
        except Exception:  # noqa: BLE001 - an estimate is optional on the sheet
            return {}
        return {row["operation"]: float(row.get("est_time_s", 0.0) or 0.0) for row in summary.operations_table}

    def run_sequence_steps(self) -> list:
        from basicam.setup_sheet import run_sequence

        machine = getattr(self, "current_machine", None)
        return run_sequence(list(self.setups), {t.name: t for t in getattr(self, "tools", [])},
                            self._operation_estimates(), bool(getattr(machine, "indexed_holders", False)))

    def show_run_sequence(self) -> list:
        steps = self.run_sequence_steps()
        if not steps:
            self.setup_sheet_preview.setPlainText("Add operations to see the run sequence.")
            return steps
        self.setup_sheet_preview.setPlainText("\n".join(f"{i:>2}. [ ] {s.text}" for i, s in enumerate(steps, start=1)))
        return steps

    def minimise_tool_changes_in_stack(self) -> int:
        """Group each setup's operations by tool (unless the order is locked); returns tool changes saved."""
        from basicam.operation_stack import renumber
        from basicam.setup_sheet import minimise_tool_changes, tool_switches

        if getattr(self, "lock_operation_order", False):
            self.statusBar().showMessage("The operation order is locked (Keep my order).", 4000)
            return 0
        before = sum(tool_switches(s.operations) for s in self.setups)
        new_orders = [minimise_tool_changes(s.operations) for s in self.setups]
        after = sum(tool_switches(ops) for ops in new_orders)
        if after >= before:
            self.statusBar().showMessage("The operations already use the fewest tool changes.", 4000)
            return 0
        self._push_history("Fewer tool changes")
        for setup, ops in zip(self.setups, new_orders):
            setup.operations[:] = ops
            renumber(setup.operations)
        self.selected_operation = None
        self._refresh_operation_stack()
        self._mark_dirty()
        self.statusBar().showMessage(f"Operations regrouped: {before - after} fewer tool change(s).", 5000)
        return before - after

    def _setup_sheet_header(self) -> dict:
        dims = {axis: float(spin.value()) for axis, spin in getattr(self, "stock_dimensions", {}).items()}
        machine = getattr(self, "current_machine", None)
        header = {
            "Part": self.project_name_label.text() if hasattr(self, "project_name_label") else "",
            "Material": self.stock_material.currentText() if hasattr(self, "stock_material") else "",
            "Stock": " x ".join(f"{dims[a]:g}" for a in "XYZ" if a in dims) + " mm" if dims else "",
            "Machine": getattr(machine, "name", "") if machine is not None else "",
        }
        for setup in self.setups:
            zero = None if getattr(setup, "part_zero_planned", False) else getattr(setup, "part_zero_mpos", None)
            note = getattr(setup, "part_zero_note", "") or "set at the machine"
            header[f"Part zero ({setup.name})"] = (f"{setup.work_offset}: {note}"
                                                   + (f" at X{zero[0]:.3f} Y{zero[1]:.3f} Z{zero[2]:.3f}" if zero else ""))
        return header

    def _setup_sheet_picture(self) -> bytes | None:
        """The current view as PNG (the zero is the origin marker); None when no picture can be taken."""
        try:
            from PySide6.QtCore import QBuffer, QByteArray, QIODevice
            from PySide6.QtGui import QImage

            image = np.ascontiguousarray(self.plotter.screenshot(None, return_img=True)[:, :, :3])
            height, width = image.shape[:2]
            qimage = QImage(image.data, width, height, 3 * width, QImage.Format.Format_RGB888).copy()
            data = QByteArray()
            buffer = QBuffer(data)
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            qimage.save(buffer, "PNG")
            buffer.close()
            return bytes(data) or None
        except Exception:  # noqa: BLE001 - the picture is optional
            return None

    def setup_sheet_html(self, picture: bool = True) -> str:
        from basicam.setup_sheet import render_html

        return render_html(self._setup_sheet_header(), self.run_sequence_steps(),
                           self._setup_sheet_picture() if picture else None)

    def export_setup_sheet_file(self, path: str, picture: bool = True) -> Path:
        from basicam.setup_sheet import export_html, export_pdf

        text = self.setup_sheet_html(picture)
        target = Path(path)
        if target.suffix.lower() == ".pdf":
            return export_pdf(target, text)
        if target.suffix.lower() not in (".html", ".htm"):
            target = target.with_suffix(".html")
        return export_html(target, text)

    def export_setup_sheet_dialog(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export setup sheet", start_dir(self.settings, "sheet"),
                                              "PDF (*.pdf);;HTML (*.html)")
        remember_dir(self.settings, "sheet", path)
        if not path:
            return
        target = self.export_setup_sheet_file(path)
        self.statusBar().showMessage(f"Setup sheet saved: {target.name}", 5000)

    def print_setup_sheet(self) -> None:
        from PySide6.QtGui import QTextDocument
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter

        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        if QPrintDialog(printer, self).exec() != QDialog.DialogCode.Accepted:
            return
        document = QTextDocument()
        document.setHtml(self.setup_sheet_html())
        document.print_(printer)

    def _refresh_library_combo(self) -> None:
        if not hasattr(self, "tool_library_combo"):
            return
        current = self.tool_library_combo.currentText().split(" (Ø")[0]
        self.tool_library_combo.blockSignals(True)
        self.tool_library_combo.clear()
        for index, tool in enumerate(getattr(self, "tools", []) or []):
            self.tool_library_combo.addItem(f"{tool.name} (Ø{tool.diameter_mm:g} mm, {tool.flute_count} {count_label(tool.tool_type).lower()})", index)
        found = next((i for i, tool in enumerate(getattr(self, "tools", []) or []) if tool.name == current), 0)
        if self.tool_library_combo.count():
            self.tool_library_combo.setCurrentIndex(found)
        self.tool_library_combo.blockSignals(False)
        self._on_library_tool_changed()

    def _on_library_tool_changed(self, *_args) -> None:
        index = self.tool_library_combo.currentData() if hasattr(self, "tool_library_combo") else None
        tools = getattr(self, "tools", []) or []
        if isinstance(index, int) and 0 <= index < len(tools) and hasattr(self, "flutes_spin"):
            self.flutes_spin.setValue(max(1, min(int(tools[index].flute_count or 1), self.flutes_spin.maximum())))

    def _on_apply_library_tool_clicked(self) -> None:
        index = self.tool_library_combo.currentData()
        tool = self.apply_inventory_tool(index) if isinstance(index, int) else None
        if tool is not None:
            self.speeds_readout.setPlainText(
                f"Loaded {tool.name}\nDiameter: {tool.diameter_mm:g} mm | {count_label(tool.tool_type)}: {tool.flute_count} | Type: {tool.tool_type}"
            )

    def _on_calc_feeds_speeds_clicked(self) -> None:
        if hasattr(self, "recommend_feeds_and_speeds"):
            rec = self.recommend_feeds_and_speeds(flutes=int(self.flutes_spin.value()))
            self.speeds_readout.setPlainText(
                f"RPM: {rec.rpm}\nFeed: {rec.feed_mm_min} mm/min (Plunge: {rec.plunge_mm_min})\n"
                f"Stepdown: {rec.stepdown_mm} mm | SFM: {rec.surface_speed_m_min} m/min"
            )

    def _on_add_fixture_clicked(self) -> None:
        kind = self.fixture_name_combo.currentText()
        idx = len(self.fixture_manager.fixtures) + 1
        fix = WorkholdingFixture(
            fixture_id=f"FIX_{idx:02d}",
            name=f"{kind} {idx}",
            kind=kind,
            position_mm=(float(self.fix_x.value()), float(self.fix_y.value()), float(self.fix_z.value())),
            keep_out=self.fix_keep_out.isChecked(),
        )
        self.fixture_manager.add_fixture(fix)
        tag = " · KEEP OUT" if fix.keep_out else ""
        self.fixtures_list.addItem(f"{fix.fixture_id}: {fix.name} @ {fix.position_mm}{tag}")
    def _init_preview_and_sketch_assign_ui(self) -> None:
        self._sim_timer = QTimer(self)
        self._sim_timer.setInterval(120)
        self._sim_timer.timeout.connect(self._on_sim_timer_tick)
        self._toolpath_preview_actors: list = []
        self._sim_marker_actor = None

        # Append Sketch -> Toolpath Assignment & 3D Preview controls to Sim & Post tab
        sim_tab = self.cam_tabs.widget(2)
        if sim_tab is not None and sim_tab.layout() is not None:
            lay = sim_tab.layout()

            play_btn = QPushButton("Play / Pause Sim")
            play_btn.clicked.connect(self._on_toggle_sim_playback)
            lay.addWidget(play_btn)

            preview_tp_btn = QPushButton("Show / Refresh 3D Toolpath Preview")
            preview_tp_btn.clicked.connect(self.render_toolpath_preview)
            lay.addWidget(preview_tp_btn)

            clear_tp_btn = QPushButton("Clear 3D Toolpath Preview")
            clear_tp_btn.clicked.connect(self.clear_toolpath_preview)
            lay.addWidget(clear_tp_btn)

            lay.addWidget(QLabel("Assign Operation to Sketch"))
            self.sketch_assign_combo = QComboBox()
            self.op_assign_combo = QComboBox()
            lay.addWidget(self.sketch_assign_combo)
            lay.addWidget(self.op_assign_combo)

            assign_btn = QPushButton("Assign Toolpath to Sketch")
            assign_btn.clicked.connect(self._on_assign_toolpath_to_sketch)
            lay.addWidget(assign_btn)

            self.refresh_sketch_and_op_combos()

        # Append Tool Preview button/readout to Tools & Speeds tab
        tools_tab = self.cam_tabs.widget(0)
        if tools_tab is not None and tools_tab.layout() is not None:
            t_lay = tools_tab.layout()
            tool_prev_btn = QPushButton("Preview Tool Cylinder in Scene")
            tool_prev_btn.clicked.connect(self.render_tool_preview)
            t_lay.addWidget(tool_prev_btn)

    def refresh_sketch_and_op_combos(self) -> None:
        if not hasattr(self, "sketch_assign_combo") or not hasattr(self, "op_assign_combo"):
            return
        self.sketch_assign_combo.clear()
        for feat in getattr(getattr(self, "sketch_workflow", None), "features", []):
            fid = getattr(feat, "feature_id", "")
            fname = getattr(feat, "name", fid)
            assigned = getattr(feat, "assigned_operation_name", None) or "Unassigned"
            self.sketch_assign_combo.addItem(f"{fname} [{assigned}]", fid)

        self.op_assign_combo.clear()
        ops = list(getattr(self, "operations", []))
        if not ops:
            for s in getattr(self, "setups", []):
                ops.extend(getattr(s, "operations", []))
        for op in ops:
            self.op_assign_combo.addItem(getattr(op, "name", "Operation"), getattr(op, "name", ""))

    def _on_assign_toolpath_to_sketch(self) -> None:
        sketch_id = self.sketch_assign_combo.currentData()
        op_name = self.op_assign_combo.currentData()
        if not sketch_id or not op_name:
            return
        setups = list(getattr(self, "setups", []))
        active_setup = setups[getattr(self, "active_setup_index", 0)] if setups else None
        for feat in getattr(getattr(self, "sketch_workflow", None), "features", []):
            if getattr(feat, "feature_id", None) == sketch_id:
                feat.assigned_operation_name = str(op_name)
                if active_setup is not None:
                    feat.assigned_setup_name = getattr(active_setup, "name", None)
                    feat.assigned_setup_color = getattr(active_setup, "color", None)
                if hasattr(self, "record_workspace_edit"):
                    self.record_workspace_edit(f"Assign {op_name} to {getattr(feat, 'name', sketch_id)}")
                break
        self.refresh_sketch_and_op_combos()
        if hasattr(self, "_refresh_sketch_tree"):
            self._refresh_sketch_tree()

    def render_tool_preview(self) -> None:
        plotter = getattr(self, "plotter", None) or getattr(self, "engine", None)
        if plotter is None or not hasattr(plotter, "add_mesh"):
            return
        dia = float(self._tool_diameter_mm()) if hasattr(self, "tool_diameter") else 6.0
        length = max(10.0, dia * 4.0)
        radius = max(0.25, dia * 0.5)
        pos = (0.0, 0.0, length * 0.5 + 5.0)
        frame = self.toolpath_player.current_frame()
        if frame is not None:
            pos = (frame.position[0], frame.position[1], frame.position[2] + length * 0.5)
        cyl = pv.Cylinder(center=pos, direction=(0.0, 0.0, 1.0), radius=radius, height=length)
        actor = plotter.add_mesh(cyl, name="cam_tool_preview", color=theme_color("tool"), opacity=0.75)
        self._toolpath_preview_actors.append(actor)
        if hasattr(plotter, "render"):
            plotter.render()

    def render_toolpath_preview(self) -> None:
        plotter = getattr(self, "plotter", None)
        if plotter is None or not hasattr(plotter, "add_mesh"):
            return
        self.clear_toolpath_preview()
        segs = self._current_toolpath_segments()
        problems, self._preview_problems = getattr(self, "_preview_problems", []), []
        if problems:
            QMessageBox.warning(self, "Preview", "Not shown:\n" + "\n".join(problems[:8]))
        if not segs:
            return
        self.toolpath_player.set_segments(segs)
        self._vm_take_lead(0.0)

        cut_pts, cut_lines = [], []
        rapid_pts, rapid_lines = [], []
        for seg in segs:
            s = list(view_point(seg.start, seg.metadata))  # lathe moves: along the stock, like the side view
            e = list(view_point(seg.end, seg.metadata))
            if seg.kind in ("rapid", "retract"):
                idx = len(rapid_pts)
                rapid_pts.extend([s, e])
                rapid_lines.append([2, idx, idx + 1])
            else:
                idx = len(cut_pts)
                cut_pts.extend([s, e])
                cut_lines.append([2, idx, idx + 1])

        if cut_pts and cut_lines:
            cut_poly = pv.PolyData(cut_pts)
            cut_poly.lines = [v for row in cut_lines for v in row]
            self._toolpath_preview_actors.append(
                plotter.add_mesh(cut_poly, name="cam_tp_cut", color=theme_color("toolpath_cut"), line_width=2.5)
            )
        if rapid_pts and rapid_lines:
            rapid_poly = pv.PolyData(rapid_pts)
            rapid_poly.lines = [v for row in rapid_lines for v in row]
            self._toolpath_preview_actors.append(
                plotter.add_mesh(rapid_poly, name="cam_tp_rapid", color=theme_color("toolpath_rapid"), line_width=1.2, opacity=0.65)
            )
        self._update_sim_marker()
        if hasattr(plotter, "render"):
            plotter.render()

    def clear_toolpath_preview(self) -> None:
        plotter = getattr(self, "plotter", None)
        if plotter is not None and hasattr(plotter, "remove_actor"):
            for name in ("cam_tp_cut", "cam_tp_rapid", "cam_sim_marker", "cam_tool_preview"):
                try:
                    plotter.remove_actor(name)
                except Exception:
                    pass
        self._toolpath_preview_actors.clear()
        self._sim_marker_actor = None

    def _update_sim_marker(self) -> None:
        plotter = getattr(self, "plotter", None)
        frame = self.toolpath_player.current_frame()
        if plotter is None or frame is None or not hasattr(plotter, "add_mesh"):
            return
        if self._vm_on():  # the virtual machine's own cutter shows the position
            self._move_virtual_machine()
            return
        dia = float(self._tool_diameter_mm()) if hasattr(self, "tool_diameter") else 6.0
        at = view_point(frame.position, self.toolpath_player.segments[frame.index].metadata)
        sphere = pv.Sphere(radius=max(0.5, dia * 0.4), center=at)
        self._sim_marker_actor = plotter.add_mesh(sphere, name="cam_sim_marker", color=theme_color("sim_marker"))

    def _on_toggle_sim_playback(self) -> None:
        if self._sim_timer.isActive():
            self._sim_timer.stop()
            self.sim_status.append("Playback paused.")
        else:
            if not self.toolpath_player.segments:
                self.toolpath_player.set_segments(self._current_toolpath_segments())
            if self.toolpath_player.current_index >= len(self.toolpath_player.segments) - 1:
                self.toolpath_player.reset()  # played to the end: start over
                self._vm_take_lead(0.0)
            self._vm_take_lead(getattr(self, "_vm_along", None))
            self._sim_timer.setInterval(40 if self._vm_on() else 120)
            self._sim_timer.start()
            self.sim_status.append("Playback running...")

    def _on_sim_timer_tick(self) -> None:
        if not self.toolpath_player.segments:
            self._sim_timer.stop()
            return
        if self._vm_on():
            running = self._vm_step()
            self._show_sim_frame(self.toolpath_player.current_frame())
            if not running:
                self._sim_timer.stop()
                self.sim_status.append("Playback complete.")
            return
        if self.toolpath_player.current_index >= len(self.toolpath_player.segments) - 1:
            self._sim_timer.stop()
            self.sim_status.append("Playback complete.")
            return
        frame = self.toolpath_player.step(1)
        if frame is not None:
            self._show_sim_frame(frame)
            self._update_sim_marker()

    def _show_sim_frame(self, frame) -> None:
        x, y, z = frame.position
        text = (f"Frame {frame.index + 1}/{len(self.toolpath_player.segments)} | t={frame.time_s:.2f}s\n"
                f"Kind: {frame.segment_kind} | Op: {frame.operation_name}\n"
                f"Pos: X={x:.3f}, Y={y:.3f}, Z={z:.3f} | F={frame.feed_mm_min:.1f} | S={frame.rpm}")
        hits = getattr(self, "_vm_hit", None)
        if self._vm_on() and hits:
            text += "\nCOLLISION: " + "; ".join(hits)
        self.sim_status.setPlainText(text)

    def _current_toolpath_segments(self):
        """The segments of the last program while nothing changed since, else the paths the program would have
        now (v12: before, a preview without a program drew a box of the stock's size for every operation)."""
        segs = list(getattr(self.toolpath_player, "segments", []))
        key = self._toolpath_state_key()
        made_for = getattr(self, "_segments_key", None)
        if segs and (made_for is None or made_for == key or self._program_running()):
            return segs
        setups = list(getattr(self, "setups", []))
        active_setup = setups[getattr(self, "active_setup_index", 0)] if setups else None
        settings = self._gcode_settings()
        out, self._preview_problems = [], []
        for op in self.operations:
            try:
                out.extend(self._operation_segments(op, active_setup, settings))
            except ValueError as error:
                self._preview_problems.append(f"{op.name}: {error}")
                self.terminal_core.log("error", f"Preview of {op.name}: {error}")
        self._segments_key = key
        return out

    def _toolpath_state_key(self) -> int:
        """Changes when an operation, a sketch, the stock or the setup changes."""
        stock = getattr(self, "stock_mesh", None)
        shapes = [(f.feature_id, f.state, np.asarray(f.points, dtype=float).tobytes(), str((f.text or {}).get("polygons", "")),
                   str((f.text or {}).get("strokes", ""))) for f in self.sketch_workflow.features]
        setup = self.active_setup
        return hash((repr([vars(op) for op in self.operations]), tuple(shapes), repr(vars(setup) if hasattr(setup, "__dict__") else setup),
                     tuple(stock.bounds) if stock is not None and stock.n_points else (),
                     tuple(float(v.value()) for v in self.stock_dimensions.values())))

    def _on_check_collisions_envelope_clicked(self) -> None:
        segs = self._current_toolpath_segments()
        col = self.check_toolpath_collisions(segs) if hasattr(self, "check_toolpath_collisions") else None
        env = self.check_machine_envelope(segs) if hasattr(self, "check_machine_envelope") else None
        issues = self.validate_gcode_and_toolpaths() if hasattr(self, "validate_gcode_and_toolpaths") else []

        lines = [f"Checked {len(segs)} segment(s):"]
        if col is not None:
            lines.append(f"- Fixture collisions: {'YES' if col.has_collisions else 'None'} ({len(col.errors)} errors, {len(col.warnings)} warnings)")
            lines.extend(f"  ERR: {e}" for e in col.errors)
            lines.extend(f"  WARN: {w}" for w in col.warnings)
        if env is not None:
            lines.append(f"- Machine envelope: {'OK' if env.within_limits else 'VIOLATIONS'} ({len(env.violations)})")
            lines.extend(f"  ENV: {v}" for v in env.violations)
        if issues:
            lines.append(f"- Validator diagnostics: {len(issues)}")
            lines.extend(f"  [{i.severity.upper()}] {i.code}: {i.message}" for i in issues)
        self.safety_log.setPlainText("\n".join(lines))

    def _on_step_sim(self, delta: int) -> None:
        if not self.toolpath_player.segments:
            self.toolpath_player.set_segments(self._current_toolpath_segments())
        frame = self.toolpath_player.step(delta)
        self._vm_take_lead(None)
        if frame is not None:
            self._update_sim_marker()
            self._show_sim_frame(frame)

    def _on_reset_sim(self) -> None:
        frame = self.toolpath_player.reset()
        self._vm_take_lead(0.0)
        self._update_sim_marker()
        self.sim_status.setPlainText("Simulation reset." if frame is None else f"Frame 1: {frame.position}")

    def _on_estimate_stock_and_features(self) -> None:
        est = self.estimate_stock_removal() if hasattr(self, "estimate_stock_removal") else None
        feats = self.recognize_dynamic_features() if hasattr(self, "recognize_dynamic_features") else None
        parts = []
        if est is not None:
            parts.append(
                f"Stock Vol: {est.stock_volume_mm3:.1f} mm³ | Removed: {est.estimated_removed_mm3:.1f} mm³ "
                f"({est.removal_ratio * 100:.1f}%) | Remaining: {est.remaining_volume_mm3:.1f} mm³"
            )
        if feats is not None:
            parts.append(f"Detected features: {feats.source_summary}")
        self.setup_sheet_preview.setPlainText("\n".join(parts))

    def build_setup_sheet(self, program_map, start: int = 1, end: int | None = None, estimate_s: float | None = None) -> str:
        """Setup sheet for what a program (or a section of it) contains: operations, tools,
        time estimate, work offsets and notes. Used by the export tab and the advanced editor."""
        end = end or len(program_map.lines)
        info = section_setup_sheet(program_map, start, end, estimate_s)
        lines = [
            f"# Setup sheet · {self.project_name_label.text() if hasattr(self, 'project_name_label') else 'Job'}",
            "",
            f"- Program lines: {info['lines'][0]}-{info['lines'][1]}",
            f"- Units: {info['units']}",
            f"- Work offsets: {', '.join(info['work_offsets']) or 'G54'}",
            f"- Estimated time: {format_duration(estimate_s) if estimate_s is not None else 'not estimated'}",
            f"- Stock: {self._stock_material_name()} · " + " × ".join(f"{v:g}" for v in self._stock_dims_mm().values()) + " mm",
            "",
            "## Operations",
        ]
        lines += [f"{i}. {name}" for i, name in enumerate(info["operations"], start=1)] or ["(none in this section)"]
        lines += ["", "## Tools"] + ([f"- {t}" for t in info["tools"]] or ["- (not stated in the code)"])
        notes = getattr(self, "job_notes", "") or ""
        if notes:
            lines += ["", "## Notes", notes]
        return "\n".join(lines) + "\n"

    def _load_setup_fields(self) -> None:
        if not hasattr(self, "setup_safe_z") or not self.setups:
            return
        setup = self.active_setup
        widgets = (self.setup_work_offset, self.setup_safe_z, self.setup_retract, self.setup_stock_clearance)
        for widget in widgets:
            widget.blockSignals(True)
        self.setup_work_offset.setCurrentText(getattr(setup, "work_offset", "G54"))
        self.setup_safe_z.setValue(float(getattr(setup, "safe_z_mm", 5.0)))
        self.setup_retract.setValue(float(getattr(setup, "retract_clearance_mm", 2.0)))
        self.setup_stock_clearance.setValue(float(getattr(setup, "stock_clearance_mm", 1.0)))
        for widget in widgets:
            widget.blockSignals(False)

    def _store_setup_fields(self, *_args) -> None:
        if not self.setups:
            return
        setup = self.active_setup
        setup.work_offset = self.setup_work_offset.currentText()
        setup.safe_z_mm = self.setup_safe_z.value()
        setup.retract_clearance_mm = min(self.setup_retract.value(), self.setup_safe_z.value())
        setup.stock_clearance_mm = self.setup_stock_clearance.value()
        self._mark_dirty()

    def _on_export_cam_package_clicked(self) -> None:
        prepared = self._prepare_gcode()  # same checks as Generate G-code (sketches, gate, fit, guard)
        if prepared is None:
            return
        gcode_text, _settings = prepared
        out_dir = QFileDialog.getExistingDirectory(self, "Select CAM Export Folder",
                                                   start_dir(self.settings, "cam_package"))
        if not out_dir:
            return
        remember_dir(self.settings, "cam_package", out_dir)
        segs = list(self.toolpath_player.segments)
        paths = self.export_full_cam_package(out_dir, gcode_text=gcode_text, segments=segs)
        self.setup_sheet_preview.setPlainText(
            "Exported CAM package:\n" + "\n".join(f"- {k}: {v}" for k, v in paths.items())
        )
class BasiCAMWindow(GuidanceMixin, TextToolMixin, VirtualMachineMixin, SpindleLoadMixin, SingleBlockMixin, ToolChangeMixin, ConnectionKeeperMixin, CamWorkspaceTabsMixin, WorkspaceBundleMixin, QMainWindow):
    def __init__(self, secondary_host=None) -> None:
        """``secondary_host``: the main window this workflow is a viewport tab of (v5 Block 2). A secondary
        workflow has its own parts, setups, undo history, autosave and .bcam file, but no machine control."""
        super().__init__()
        self.secondary_host = secondary_host
        self.settings = QSettings("BasiCAM", "BasiCAM CNC")
        # an older version's window layout is not reused; a fresh-session start (test launches) also drops
        # the mode and the recovery cache. Remembered folders (paths/*) always stay.
        if secondary_host is None:
            reset_for_version(self.settings, APP_VERSION)
            if fresh_session_requested():
                reset_for_fresh_session(self.settings, default_session_cache())
        activate_theme(self.settings)
        self._sync_terminal_colors()
        set_dwg_converter(str(self.settings.value("import/dwg_converter", "") or ""))
        set_mesh_tolerance(mesh_tolerance_setting(self.settings))
        self.safety = SafetyGates(self.settings)
        self.machine_store = MachineStore(self.settings)
        self.material_store = MaterialStore(self.settings)
        self.stock_spec: StockSpec | None = None
        # start-up selects the last loaded machine again; it is never connected automatically
        self.current_machine: MachineProfile | None = self.machine_store.get(
            self.settings.value("machines/last", "") or self.machine_store.default_id
        ) or self.machine_store.get(self.machine_store.default_id)
        self.last_wco: tuple[float, float, float] | None = None
        self.preflight_complete = False
        self._preflight_pending = False
        # a workflow tab logs into the main window's terminal (one log file, one console)
        self.terminal_core = secondary_host.terminal_core if secondary_host is not None else TerminalCore(self.settings)
        self.motion_guard = MotionGuard(self)
        self.setWindowTitle("BasiCAM CNC")
        self.resize(1500, 930)
        # Every dialog fits the screen it opens on and remembers its size (roadmap v3 Block 1).
        self.window_fitter = WindowFitter(self.settings, self)
        if secondary_host is None:
            QApplication.instance().installEventFilter(self.window_fitter)
        self.init_bundle_and_history()
        self.feature_recognizer = DynamicFeatureRecognizer()
        self.gcode_validator = GCodeValidator()
        self.fixture_manager = CollisionAndFixtureManager()
        self.feeds_speeds_calc = FeedsAndSpeedsCalculator()
        self.envelope_checker = MachineEnvelopeChecker(
            self.current_machine.kinematics_profile() if self.current_machine else MachineKinematicsProfile()
        )
        self.init_cam_tabs_dock()
        self._init_preview_and_sketch_assign_ui()
        self.stock_removal_estimator = StockRemovalEstimator()
        self.toolpath_dynamics = ToolpathDynamicsEngine(ToolpathDynamicsConfig())
        self.toolpath_player = ToolpathSimulationPlayer()
        self.post_compiler = PostProcessorCompiler(
            PostProcessorSpec(name="Generic GRBL / 3-Axis", controller="grbl")
        )
        self.tools = self._load_tool_inventory()
        self._refresh_library_combo()  # Tools & Speeds lists the inventory
        self.command_actions: dict[str, QAction] = {}
        _raw_orbit = self.settings.value("view/orbit_sensitivity", 0.45, type=float)
        self.orbit_sensitivity = float(_raw_orbit if isinstance(_raw_orbit, (int, float)) else 0.45)
        self.units = UnitSettings()
        self.parts: list[PartModel] = []
        self.stock_part: PartModel | None = None
        self.stock_mesh: pv.PolyData | None = None
        self.stock_imported = False
        self.stock_note = ""
        self.finish_allowance = 0.5
        self.roughing_analysis: RoughingAnalysis | None = None
        self.setups: list[MachiningSetup] = [
            MachiningSetup(name="Setup 1", orientation="Top (+Z)", color=SETUP_PALETTE[0])
        ]
        self.active_setup_index = 0
        self.sketch_workflow = SketchWorkflowManager()
        self.sketch_workflow.last_good = LastGoodStateStore()
        self.assignment_ledger = AssignmentLedger()
        self.sketch_entities: list[SketchEntity] = []
        self.pending_sketch_points: list[np.ndarray] = []
        self.sketch_chain = ChainState()  # line chaining (sketch-engine.spec B4)
        self._click_snaps: list = []  # snap of each placed click of the entity in progress
        self._last_snap = None
        self._typed_value = ""  # digits typed while drawing (length / radius)
        self._slot_from_line: str | None = None  # v8 Block 3: the line a slot is being made around
        self._last_cursor_world: np.ndarray | None = None
        self._suppress_inference = False  # Ctrl held: no automatic relations
        self._model_snap_cache: dict = {}
        self._dim_picks: list = []  # Smart Dimension: picked entities / points
        self._dim_plan = None
        self._pending_dimension: dict | None = None  # placed, waiting for its value
        self._dimension_editor = None
        self._editing_dimension: tuple[str, str] | None = None
        self.table_clamps: list = []  # v8 Block 7: clamps placed on the table for this job (machine coordinates)
        self.patterns: list = []  # v8 Block 8: editable patterns (patterns.PatternSpec), saved with the project
        self._pattern_mouse: dict | None = None
        self._pattern_focus: dict | None = None
        self.part_supports: dict = {}  # part name -> {"fixture", "mode", "depth", "locked"}
        self._table_placing: dict | None = None  # Place clamp / Place fixture in progress
        self._dim_live: dict | None = None  # v8 Block 2: the dimension following the cursor before the lock
        self._dim_session: dict | None = None  # the open Modify box (geometry before it, the new dimension)
        self._dim_shift_clicks: dict = {}
        self._dim_hover_key = None
        self._dimension_hold: list = []
        self.dragging_dimension: tuple[str, str] | None = None
        self.active_sketch_id: str | None = None
        self.dragging_sketch: tuple[str, int] | None = None
        self.measure_points: list[np.ndarray] = []
        self.measure_active = False
        self.feature_pick_active = False
        self.selected_feature: tuple[int, int] | None = None
        self.selected_features: set[tuple[int, int]] = set()
        self.operation_target = "Whole part"
        self.highlight_feature_ids: set[tuple] = set()
        self.sketch_notes: dict[str, str] = {}
        self.selected_operation: tuple[int, int] | None = None
        self.known_feature_targets: set[tuple[int, int]] = set()
        self.dataset_part_indexes: dict[str, int] = {}
        self.stock_dataset_keys: set[str] = set()
        self.selected_cells: dict[int, set[int]] = {}
        self.drag_origin = QPoint()
        self.drag_current = QPoint()
        self.drag_mode = ""
        self.drag_rubber_band: QRubberBand | None = None
        self.drag_threshold = 5
        self.drag_additive = False
        self.last_hover_note = ""
        self.work_origin_set = False
        self.machine_profile_set = False
        self.postprocessor_set = False
        self.workholding_checked = False
        self.grbl_controller: GrblController | None = None
        self.grbl_capabilities: GrblCapabilities | None = None
        self.grbl_status: GrblStatus | None = None
        self.grbl_identification_lines: list[str] = []
        self.machine_poll_ticks = 0
        self.position_verified = False
        self.homing_in_progress = False
        self.speed_multiplier = 1.0
        self.keyboard_control = KeyboardMachineControl()
        self.ghost_tool_pose: tuple[float, float, float] | None = None
        self.ghost_path: tuple[tuple[float, float, float], tuple[float, float, float]] | None = None
        self.multiplier_state = MultiplierState()
        self.stream_feed_scale = 1.0  # software F-word scale beyond GRBL's 200% override
        self.grbl_settings: dict[int, float] = {}
        self.cycle_estimator: CycleEstimator | None = None
        self.stream_index = 0
        self.stream_lines: list[str] = []
        self.stream_source_offset = 0
        self.stream_waiting = False
        self.program_running = False
        self.streaming_program = False
        self.gcode_progress: dict | None = None
        self.advanced_editor = None
        # v5 Block 2: background jobs, pause, the running job's edit lock and workflow tabs
        self.program_pump: ProgramPump | None = None
        self.background_job = False
        self._pause_state = ""  # "", holding, spindle, reset, retracting, paused, failed
        self.paused_job: dict | None = None
        self._job_lock: dict | None = None
        self.secondary_workflows: list = []
        self._secondary_tab_current = False
        self._build_ui()
        self.terminal_core.log("info", about_text().replace("\n", " · "))
        self._load_machine_state()
        self.parts_list.installEventFilter(self)
        self._refresh_scene(reset_camera=False)
        self.zero_reference_mpos: tuple[float, float, float] | None = None
        self.tracked_work_pos: list[float] = [0.0, 0.0, 0.0]
    def _toggle_tooltips(self, enabled: bool) -> None:
        self.settings.setValue("ui/tooltips_enabled", enabled)

    def render_cad_or_mesh(
        plotter,
        part_model,
        *,
        name_prefix: str,
        color: str = "#8a9296",
        opacity: float = 1.0,
        show_surface: bool = True,
        show_topological_edges: bool = True,
        edge_color: str = "#9aa7ab",
        line_width: float = 1.4,
    ) -> None:
        """Renders a CAD/B-rep part via pyvista-cad when available, hiding triangle-mesh noise."""
        mesh = getattr(part_model, "mesh", None)
        brep_shape = getattr(part_model, "brep_shape", None)

        if HAS_PYVISTA_CAD and show_surface and hasattr(plotter, "cad"):
            cad_source = brep_shape if brep_shape is not None else mesh
            if cad_source is not None:
                plotter.cad.add(
                    cad_source,
                    color=color,
                    edge_color=edge_color if show_topological_edges else None,
                    line_width=line_width,
                    opacity=opacity,
                    name=f"{name_prefix}-cad",
                )
                return

        if show_surface and mesh is not None and mesh.n_cells > 0:
            plotter.add_mesh(
                mesh,
                color=color,
                opacity=opacity,
                smooth_shading=True,
                show_edges=False,
                name=f"{name_prefix}-surface",
            )

        edge_mesh = getattr(part_model, "edge_mesh", None)
        if show_topological_edges and edge_mesh is not None and edge_mesh.n_cells > 0:
            plotter.add_mesh(
                edge_mesh,
                color=edge_color,
                opacity=0.82,
                line_width=line_width,
                name=f"{name_prefix}-edges",
            )
            
        
    def _draw_sketch_entities(self) -> None:
        self.sketch_workflow.sync_tooling_assignments(self.setups)
        if not self.sketch_workflow.features:
            return
        if hasattr(self, "sketch_visible") and not self.sketch_visible.isChecked():
            return
        show_construction = (
            self.construction_visible.isChecked()
            if hasattr(self, "construction_visible")
            else True
        )

        for idx, feat in enumerate(self.sketch_workflow.features):
            if feat.construction and not show_construction:
                continue
            pts = np.asarray(feat.active_points, dtype=float)
            if pts.size == 0:
                continue
            color = feat.display_color
            is_selected = feat.feature_id == self.active_sketch_id
            if ("sketch", feat.feature_id, -1) in getattr(self, "highlight_feature_ids", set()):
                color = theme_color("highlight")
                is_selected = True
            if feat.kind == "Point" or len(pts) == 1:
                cloud = pv.PolyData(pts[:1])
                self.plotter.add_mesh(
                    cloud,
                    color=color,
                    point_size=12 if is_selected else 9,
                    render_points_as_spheres=True,
                    name=f"sketch-point-{idx}",
                )
            else:
                line_mesh = text_mesh(feat) if is_text(feat) else self._sketch_polyline(pts)
                if feat.construction:  # pyvista has no line-style option: build dashes as geometry
                    line_mesh = self._dashed(line_mesh)
                self.plotter.add_mesh(
                    line_mesh,
                    color=color,
                    line_width=3.2 if is_selected else (1.5 if feat.construction else 2.4),
                    name=f"sketch-entity-{idx}",
                )
                ctrl_pts = np.asarray(feat.points, dtype=float)
                if is_text(feat):
                    ctrl_pts = ctrl_pts[:1]  # a text moves by its lower-left corner
                endpoints = pv.PolyData(ctrl_pts)
                self.plotter.add_mesh(
                    endpoints,
                    color=color,
                    point_size=10 if is_selected else 7,
                    render_points_as_spheres=True,
                    name=f"sketch-handles-{idx}",
                )
                if feat.is_projected and len(ctrl_pts) >= 2:
                    flat_mesh = self._dashed(self._sketch_polyline(ctrl_pts))
                    self.plotter.add_mesh(
                        flat_mesh,
                        color=theme_color("reference"),
                        line_width=1.2,
                        opacity=0.65,
                        name=f"sketch-plane-ref-{idx}",
                    )
        self._draw_dimensions()
        if self._show_relation_glyphs():
            positions, labels = self._relation_glyphs()
            if len(labels):
                self.plotter.add_point_labels(
                    positions, labels, name="sketch-relation-glyphs", font_size=11,
                    text_color=theme_color("muted"), shape_opacity=0.0, show_points=False,
                    always_visible=True, pickable=False,
                )

    def _show_relation_glyphs(self) -> bool:
        return bool(self.settings.value("view/sketch_relations", True, type=bool))

    def _set_relation_glyphs(self, on: bool) -> None:
        self.settings.setValue("view/sketch_relations", bool(on))
        self._refresh_scene(reset_camera=False)

    @staticmethod
    def _sketch_polyline(points) -> pv.PolyData:
        pts = np.asarray(points, dtype=float).reshape(-1, 3)
        return pv.lines_from_points(pts) if len(pts) >= 2 else pv.PolyData(pts)

    def _dashed(self, mesh: pv.PolyData) -> pv.PolyData:
        if mesh.n_cells == 0 or mesh.n_points < 2:
            return mesh
        size = float(np.linalg.norm(np.ptp(np.asarray(mesh.points), axis=0))) or 10.0
        dashed = dash_lines(mesh, dash=max(size / 40.0, 0.5), gap=max(size / 60.0, 0.3))
        return dashed if dashed.n_cells else mesh
    @property
    def active_setup(self) -> MachiningSetup:
        if not self.setups:
            self.setups.append(
                MachiningSetup(name="Setup 1", orientation="Top (+Z)", color=SETUP_PALETTE[0])
            )
            self.active_setup_index = 0
        self.active_setup_index = min(max(self.active_setup_index, 0), len(self.setups) - 1)
        return self.setups[self.active_setup_index]

    @property
    def operations(self) -> list[Operation]:
        return [op for setup in self.setups for op in setup.operations]

    def _has_any_operations(self) -> bool:
        return any(setup.operations for setup in self.setups)

    def _build_ui(self) -> None:
        self.setStyleSheet(self._stylesheet())
        root = QWidget()
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        root_layout.addWidget(self._build_header())

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        self.project_panel = self._build_project_panel()
        self.project_panel_area = self._scroll_wrap(self.project_panel)  # scrolls on short screens (v4 Block 11)
        self.project_panel_area.setMinimumWidth(220)
        splitter.addWidget(self.project_panel_area)
        splitter.addWidget(self._build_view_panel())
        self.main_splitter = splitter
        splitter.setSizes([245, 900])
        # v5 Block 2: one workflow per viewport tab; the first is this window's own (it runs the machine)
        self.workflow_tabs = QTabWidget()
        self.workflow_tabs.setObjectName("workflowTabs")
        self.workflow_tabs.setDocumentMode(True)
        self.workflow_tabs.setTabBarAutoHide(True)
        self.workflow_tabs.setTabsClosable(True)
        self.workflow_tabs.addTab(splitter, "This job")
        self.workflow_tabs.tabBar().setTabButton(0, QTabBar.ButtonPosition.RightSide, None)
        self.workflow_tabs.tabBar().setTabButton(0, QTabBar.ButtonPosition.LeftSide, None)
        self.workflow_tabs.tabCloseRequested.connect(self._close_workflow_tab)
        self.workflow_tabs.currentChanged.connect(self._on_workflow_tab_changed)
        root_layout.addWidget(self.workflow_tabs, 1)
        self.setCentralWidget(root)
        self._install_workflow_tabs()
        self._build_machine_dock()
        self.terminal = TerminalDock(self.terminal_core, self)
        self.terminal.view.submitted.connect(lambda text: self._send_console_command(text, self.terminal.view))
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.terminal)
        self.machine_dock.visibilityChanged.connect(self._terminal_takeover)
        self._build_menus()
        self._install_guidance()
        apply_tooltips(self)
        install_tips(lambda: self.settings.value("ui/tooltips_enabled", True, type=bool))
        self._apply_machine_visibility()
        self._set_machine_controls()  # menu commands start disabled until a controller is identified
        self.statusBar().showMessage("Ready")
        # The window's one KILL: a fixed dock at the bottom right, below the right-hand panels (which reach
        # down to its top) and beside the terminal (same height); it never takes a whole row.
        self.kill_dock = QDockWidget("KILL", self)
        self.kill_dock.setObjectName("KillDock")
        self.kill_dock.setFeatures(QDockWidget.DockWidgetFeature.NoDockWidgetFeatures)
        self.kill_dock.setAllowedAreas(Qt.DockWidgetArea.RightDockWidgetArea | Qt.DockWidgetArea.BottomDockWidgetArea)
        self.kill_dock.setTitleBarWidget(QWidget(self.kill_dock))
        self.kill_dock.toggleViewAction().setVisible(False)
        holder = QWidget()
        holder_layout = QVBoxLayout(holder)
        holder_layout.setContentsMargins(4, 4, 4, 4)
        self.main_kill_button = KillButton(self._kill_machine, host=holder, parent=holder, fill=True)
        holder_layout.addWidget(self.main_kill_button)
        self.kill_dock.setWidget(holder)
        self.setCorner(Qt.Corner.BottomRightCorner, Qt.DockWidgetArea.RightDockWidgetArea)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.kill_dock)
        self.main_kill_button.setToolTip("Stops the machine at once (the physical E-stop is still the safest).")
        gate_control(self.main_kill_button, False, NOT_CONNECTED)
        self.kill_button = self.main_kill_button  # v4 Block 3: the one KILL is the window's bottom-right one
        self.terminal.installEventFilter(self)  # the KILL follows the terminal's height
        for panel in (self.machine_dock, self.cam_tabs_dock, self.terminal):
            panel.visibilityChanged.connect(self._queue_place_kill_dock)
            panel.topLevelChanged.connect(self._queue_place_kill_dock)
        self._place_kill_dock()
        self.kill_shortcut = QShortcut(QKeySequence(KILL_SHORTCUT), self)
        self.kill_shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)  # works from every BasiCAM window
        self.kill_shortcut.activated.connect(self._kill_machine)
        if getattr(self, "secondary_host", None) is not None:
            # one application-wide KILL shortcut only: a second one would make the key ambiguous (neither fires)
            self.kill_shortcut.setEnabled(False)
            self.kill_shortcut.setKey(QKeySequence())

    def _load_tool_inventory(self) -> list[ToolDefinition]:
        tools = None
        serialized = self.settings.value("tools/inventory", "")
        if serialized:
            try:
                tools = [ToolDefinition.from_dict(item) for item in json.loads(serialized)]
            except (TypeError, ValueError, KeyError):
                self.settings.remove("tools/inventory")
        fresh = tools is None
        if tools is None:
            tools = default_tool_inventory(self._machine_holding())  # v8 Block 6: tools that fit the holder
        if fresh:  # a new install has no old "Tools & Speeds" list to bring over (no holder: no tools)
            self.settings.setValue("tools/library_migrated", True)
        if not self.settings.value("tools/library_migrated", False, type=bool):
            # v3 Block 3: the old separate "Tools & Speeds" list joins the inventory once; a tool the
            # owner deletes afterwards is not added again.
            tools = migrate_library_entries(tools, DEFAULT_TOOL_LIBRARY)
            self.settings.setValue("tools/library_migrated", True)
        if not self.settings.value("tools/v8_defaults_migrated", False, type=bool):
            from basicam.tooling import update_old_defaults

            if any([update_old_defaults(tool) for tool in tools]):
                self.settings.setValue("tools/inventory", json.dumps([tool.to_dict() for tool in tools]))
            self.settings.setValue("tools/v8_defaults_migrated", True)
        if not self.settings.value("tools/v7_shapes_migrated", False, type=bool):
            # v7 Block 5: straight-fluted types lose the old blanket 30° helix (the owner's other values stay)
            from basicam.tooling import STRAIGHT_FLUTE_TYPES

            for tool in tools:
                if tool.tool_type in STRAIGHT_FLUTE_TYPES and abs(float(tool.helix_angle_deg) - 30.0) < 1e-9:
                    tool.helix_angle_deg = 0.0
            self.settings.setValue("tools/v7_shapes_migrated", True)
            self.settings.setValue("tools/inventory", json.dumps([tool.to_dict() for tool in tools]))
            self.settings.setValue("tools/inventory", json.dumps([tool.to_dict() for tool in tools]))
        return tools

    def _set_tool_inventory(self, tools: list[ToolDefinition]) -> bool:
        """Write the inventory at once (tool window Add / update and Remove) and refresh every list."""
        self.tools = list(tools)
        self.settings.setValue("tools/inventory", json.dumps([tool.to_dict() for tool in self.tools]))
        self.settings.sync()
        ok = self.settings.status() == type(self.settings).Status.NoError
        if not ok:
            self._critical_box(self, "Tool inventory", "The tool inventory could not be saved to the settings file.")
        self._tools_changed()
        return ok

    def _tools_changed(self) -> None:
        """Every tool list reads self.tools: operation combo, Tools & Speeds, tool table, manual cut."""
        self._refresh_tool_combo()
        if hasattr(self, "manual_cut_tab"):
            self.manual_cut_tab.reload()
        self._refresh_library_combo()
        if hasattr(self, "_refresh_tool_table_panel"):
            try:
                self._refresh_tool_table_panel()
            except Exception:  # noqa: BLE001 - a panel refresh must not lose the saved inventory
                pass

    def check_project_tools(self, ask: bool = True) -> list[str]:
        """Tools used by the project's operations but missing from this computer's inventory."""
        names = {tool.name for tool in self.tools}
        missing: dict[str, object] = {}
        for op in getattr(self, "operations", []) or []:
            if op.tool and op.tool not in names and op.tool not in missing:
                missing[op.tool] = op
        if missing:
            self.terminal_core.log(
                "warning", "Tools missing from this computer's inventory: " + ", ".join(sorted(missing))
            )
        if missing and ask:
            answer = QMessageBox.question(
                self,
                "Missing tools",
                "This project uses tools that are not in this computer's tool inventory:\n\n"
                + "\n".join(f"- {name}" for name in sorted(missing))
                + "\n\nAdd them to the inventory, with the diameters the operations use? "
                "Check their lengths in the tool inventory afterwards.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if answer == QMessageBox.StandardButton.Yes:
                added = []
                for name, op in missing.items():
                    diameter = float(getattr(op, "tool_diameter_mm", 6.0) or 6.0)
                    kind = "Drill" if str(getattr(op, "kind", "")) == "Drill" else "End mill"
                    added.append(ToolDefinition(name, kind, diameter_mm=diameter, shank_diameter_mm=diameter))
                self._set_tool_inventory(self.tools + added)
                return []
        return sorted(missing)

    def _refresh_tool_combo(self) -> None:
        if not hasattr(self, "tool_name"):
            return
        current = self.tool_name.currentText()
        self.tool_name.blockSignals(True)
        self.tool_name.clear()
        for index, tool in enumerate(self.tools):
            self.tool_name.addItem(tool.name, index)
        if current and self.tool_name.findText(current) >= 0:
            self.tool_name.setCurrentText(current)
        elif current:
            self.tool_name.setEditText(current)
        self.tool_name.blockSignals(False)

    def _apply_tool_to_operation(self, index: int) -> None:
        if not 0 <= index < len(self.tools) or not hasattr(self, "tool_diameter"):
            return
        tool = self.tools[index]
        self._set_tool_diameter_mm(tool.effective_diameter_mm)  # v10 Block 4: diameter + wear offset
        if tool.tool_type in {"Drill", "Tap", "Reamer"}:
            self.operation_kind.setCurrentText(tool.tool_type)
        if hasattr(self, "tool_description"):
            flutes = getattr(tool, "flute_count", None)
            parts = [str(tool.tool_type), f"Ø{tool.diameter_mm:g} mm"]
            if flutes:
                parts.append(f"{flutes} flute")
            self.tool_description.setText(" · ".join(parts))
        self._refresh_tool_preview()
        self._apply_recommended_defaults()

    def _refresh_tool_preview(self) -> None:
        """Show the selected inventory tool's 3D envelope in the operation panel."""
        plotter = getattr(self, "tool_preview_plotter", None)
        index = self.tool_name.currentIndex() if hasattr(self, "tool_name") else -1
        if plotter is None or not 0 <= index < len(self.tools):
            return
        try:
            mesh = create_tool_mesh(self.tools[index])
        except (ValueError, TypeError, AttributeError) as error:
            self.tool_description.setText(f"Preview unavailable: {error}")
            return
        plotter.clear_actors()
        try:  # v7 Block 9: the same cutting / body / shank colours as the inventory preview, outlined
            from basicam.tooling import tool_preview_mesh

            zoned = tool_preview_mesh(self.tools[index])
            plotter.add_mesh(zoned, scalars="zone", clim=[0, 2], n_colors=3, show_scalar_bar=False, smooth_shading=True,
                             cmap=[theme_color("tool_cutting"), theme_color("tool_body"), theme_color("tool_shank")],
                             silhouette={"color": theme_color("axis_outline"), "line_width": 1.5}, name="tool_preview")
        except (ValueError, TypeError, AttributeError):
            plotter.add_mesh(mesh, color=theme_color("tool_body"), show_edges=False, name="tool_preview")
        self.tool_preview_mesh = mesh
        plotter.view_isometric()
        plotter.reset_camera()
        plotter.render()

    # --- tool diameter is stored in mm but shown in the current display unit -------------
    def _tool_diameter_mm(self) -> float:
        value = float(self.tool_diameter.value())
        return value * 25.4 if self.units.display is LengthUnit.INCHES else value

    def _set_tool_diameter_mm(self, mm: float) -> None:
        inches = self.units.display is LengthUnit.INCHES
        self.tool_diameter.blockSignals(True)
        self.tool_diameter.setValue(mm / 25.4 if inches else mm)
        self.tool_diameter.blockSignals(False)

    def _refresh_unit_labels(self, previous_mm: float | None = None) -> None:
        if not hasattr(self, "tool_diameter_label"):
            return
        inches = self.units.display is LengthUnit.INCHES
        mm = previous_mm if previous_mm is not None else self._tool_diameter_mm()
        self.tool_diameter_label.setText(f"Diameter ({self.units.display.value})")
        self.tool_diameter.blockSignals(True)
        self.tool_diameter.setDecimals(3 if inches else 2)
        self.tool_diameter.setRange(0.004 if inches else 0.1, 4.0 if inches else 100.0)
        self.tool_diameter.setValue(mm / 25.4 if inches else mm)
        self.tool_diameter.blockSignals(False)

    # --- overlap defaults ---------------------------------------------------------------
    HARD_MATERIALS = {"Mild steel", "Stainless steel", "Bronze"}
    QUALITY_OVERLAP = {"Draft": 40.0, "Standard": 50.0, "Fine": 70.0}

    def _default_overlap_pct(self) -> float:
        base = self.QUALITY_OVERLAP.get(self.finish_quality.currentText(), 50.0)
        if self.stock_material.currentText() in self.HARD_MATERIALS or is_hard(self.stock_material.currentText()):
            base += 10.0
        return min(base, 90.0)

    def _apply_default_overlap(self, *_args) -> None:
        if not hasattr(self, "overlap") or getattr(self, "_overlap_user_edited", False):
            return
        self.overlap.blockSignals(True)
        self.overlap.setValue(self._default_overlap_pct())
        self.overlap.blockSignals(False)

    def _on_overlap_edited(self, _value: float) -> None:
        self._overlap_user_edited = abs(self.overlap.value() - self._default_overlap_pct()) > 0.01

    # --- pass/end depth only matter when a cut is aimed at a sketch ----------------------
    def _operation_targets_sketch(self) -> bool:
        target = getattr(self, "operation_target", "")
        return any(f.name == target for f in self.sketch_workflow.features)

    def _update_operation_form_visibility(self) -> None:
        if not hasattr(self, "operation_form"):
            return
        visible = self._operation_targets_sketch()
        for widget in (self.stepdown, self.depth):
            self.operation_form.setRowVisible(widget, visible)

    def open_tool_library(self, tab: str | None = None) -> None:
        dialog = ToolLibraryDialog(
            self.tools, self, machine_store=self.machine_store, material_store=self.material_store,
            connect_callback=self.connect_machine_profile, is_connected=self._machine_is_connected,
            on_change=self._set_tool_inventory, inches=self.units.display is LengthUnit.INCHES,
            holding=self._machine_holding(),
        )
        if isinstance(tab, str) and getattr(dialog, "tabs", None) is not None:
            for index in range(dialog.tabs.count()):
                if dialog.tabs.tabText(index).startswith(tab):
                    dialog.tabs.setCurrentIndex(index)
        dialog.exec()  # tools are saved on every Add / update and Remove, however the window closes
        self._refresh_machine_combo()
        if self.current_machine is not None:
            updated = self.machine_store.get(self.current_machine.machine_id)
            if updated is not None:
                self.current_machine = updated
                self._sync_machine_profile()
                self._offer_holding_defaults()  # a holder set in machine settings brings its tools

    # ------------------------------------------------------------ machines (Block 5)
    def _refresh_machine_combo(self) -> None:
        if not hasattr(self, "machine_combo"):
            return
        self.machine_combo.blockSignals(True)
        self.machine_combo.clear()
        self.machine_combo.addItem("No machine selected", None)
        machines = self.machine_store.list()
        current_id = self.current_machine.machine_id if self.current_machine else None
        if self.current_machine is not None and all(m.machine_id != current_id for m in machines):
            machines.append(self.current_machine)  # project copy of a machine deleted from the inventory
        for machine in machines:
            self.machine_combo.addItem(machine.name, machine.machine_id)
        index = self.machine_combo.findData(current_id)
        self.machine_combo.setCurrentIndex(max(index, 0))
        self.machine_combo.blockSignals(False)

    def _machine_state(self) -> dict:
        state = {
            "soft_limits": {a: dict(vars(l)) for a, l in self.current_machine.soft_limits.items()},
            "z_reference_tool": self.current_machine.z_reference_tool,
            "z_reference_stick_out_mm": self.current_machine.z_reference_stick_out_mm,
            "tool": self.tool_name.currentText() if hasattr(self, "tool_name") else "",
            "wco": list(self.last_wco) if self.last_wco is not None else None,
            "home": list(self.zero_reference_mpos) if getattr(self, "zero_reference_mpos", None) else None,
        }
        if hasattr(self, "jog_distance"):
            state["jog_distance"] = self.jog_distance.value()
            state["jog_feed"] = self.jog_feed.value()
        if hasattr(self, "jog_pad"):
            state["jog_pad"] = self.jog_pad.state()
        return state

    def _save_machine_state(self) -> None:
        if self.current_machine is not None:
            self.machine_store.save_state(self.current_machine.machine_id, self._machine_state())

    def _load_machine_state(self, override: dict | None = None) -> None:
        """Restore the machine's last good state (soft limits, tool, work offset, home, jog)."""
        if self.current_machine is None:
            return
        from basicam.machine_profiles import SoftLimit

        state = override if override is not None else self.machine_store.load_state(self.current_machine.machine_id)
        for axis, raw in dict(state.get("soft_limits", {})).items():
            self.current_machine.soft_limits[axis] = SoftLimit.from_dict(raw)
        if state.get("z_reference_stick_out_mm"):
            self.current_machine.z_reference_tool = str(state.get("z_reference_tool", ""))
            self.current_machine.z_reference_stick_out_mm = float(state["z_reference_stick_out_mm"])
        wco = state.get("wco")
        self.last_wco = tuple(float(v) for v in wco) if wco else None
        home = state.get("home")
        self.zero_reference_mpos = tuple(float(v) for v in home) if home else None
        if hasattr(self, "jog_distance") and "jog_distance" in state:
            self.jog_distance.setValue(float(state["jog_distance"]))
            self.jog_feed.setValue(float(state["jog_feed"]))
        if hasattr(self, "jog_pad"):
            self.jog_pad.apply_state(state.get("jog_pad"))
            legacy = {a: on for a, on in self.jog_pad.legacy_flip.items() if on}
            machine = self.current_machine
            if legacy and not (machine.jog_flip_x or machine.jog_flip_y):
                # v4 Block 4: flips moved from the pad state to the machine profile (migrated once)
                machine.jog_flip_x = bool(legacy.get("X", False))
                machine.jog_flip_y = bool(legacy.get("Y", False))
                self.machine_store.save(machine)
            self._apply_jog_flips()
            self._apply_feed_caps()  # v4 Block 5: a machine with no saved pad feeds gets the capped defaults
        if state.get("tool") and hasattr(self, "tool_name"):
            index = self.tool_name.findText(str(state["tool"]))
            if index >= 0:
                self.tool_name.setCurrentIndex(index)

    # --- v8 Block 6: tool holding -----------------------------------------------------------
    def _machine_holding(self) -> dict | None:
        """The current machine's tool holding (None without a machine: no holder check)."""
        machine = getattr(self, "current_machine", None)
        return dict(getattr(machine, "tool_holding", {}) or {}) if machine is not None else None

    def _ask_add_holding_defaults(self, machine, tools: list) -> bool:
        from basicam.tool_holding import normalise

        names = "\n".join(f"  {t.name}" for t in tools[:12]) + ("\n  ..." if len(tools) > 12 else "")
        answer = QMessageBox.question(
            self, "Tools for this machine",
            f"{machine.name} holds tools in {normalise(machine.tool_holding)['system']}. Add the {len(tools)} common "
            f"tools that fit it to the inventory?\n\n{names}\n\nYour own tools are not changed or removed.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes)
        return answer == QMessageBox.StandardButton.Yes

    def _offer_holding_defaults(self) -> int:
        """Switching to a machine with a tool holding set: offer (once) to add the default tools that fit
        it. Only adds; the owner's tools stay as they are. Returns how many were added."""
        machine = getattr(self, "current_machine", None)
        if machine is None or not getattr(machine, "tool_holding", None):
            return 0
        from basicam.tool_holding import normalise

        key = f"tools/holding_defaults_offered/{machine.machine_id}/{normalise(machine.tool_holding)['system']}"
        if self.settings.value(key, False, type=bool):
            return 0
        self.settings.setValue(key, True)
        names = {t.name for t in getattr(self, "tools", [])}
        missing = [t for t in default_tool_inventory(machine.tool_holding) if t.name not in names]
        if not missing or not self._ask_add_holding_defaults(machine, missing):
            return 0
        self._set_tool_inventory(list(self.tools) + missing)
        return len(missing)

    def _sync_machine_profile(self) -> None:
        profile = self.current_machine.kinematics_profile() if self.current_machine else MachineKinematicsProfile()
        self.envelope_checker = MachineEnvelopeChecker(profile)
        self._apply_feed_caps()
        self._apply_machine_visibility()
        if hasattr(self, "usage_table"):
            self._refresh_aux_usage_panel()
        if hasattr(self, "tool_table_widget"):
            self._refresh_tool_table_panel()

    # ------------------------------------------------------------ machine-type visibility (v3 Block 5)
    def machine_traits(self) -> set[str]:
        stock_kind = getattr(getattr(self, "stock_spec", None), "kind", "")
        traits = ui_visibility.machine_traits(getattr(self, "current_machine", None), stock_kind)
        return experience.beginner_traits(traits) if self.safety.beginner_mode else traits

    def _show_all_machine_options(self) -> bool:
        return not self.safety.beginner_mode and bool(self.settings.value("ui/show_all_machine_types", False, type=bool))

    def command_available(self, name: str) -> bool:
        rule = ui_visibility.COMMAND_RULES.get(name)
        return self._show_all_machine_options() or ui_visibility.visible(rule, self.machine_traits())

    def _apply_machine_visibility(self) -> None:
        """Hide what the loaded machine cannot use: menus, commands (and their shortcuts), dock tabs,
        fields and operation types. Runs on machine change, project load and at start-up."""
        if not hasattr(self, "command_actions"):
            return
        traits = self.machine_traits()
        show_all = self._show_all_machine_options()
        if hasattr(self, "spindle_group"):
            self.spindle_group.setTitle("Laser" if "laser" in traits else "Spindle")  # v4 Block 6

        def shown(rule) -> bool:
            return show_all or ui_visibility.visible(rule, traits)

        # v5 Block 1: menus follow the mode once a mode has been applied (start-up always applies one)
        ui_mode = getattr(self, "ui_mode", "design") if getattr(self, "_mode_applied", False) else None
        other_tab = bool(getattr(self, "_secondary_tab_current", False))
        menus_of = getattr(self, "command_menus", {})

        def mode_hidden(name: str, mode_rule: str) -> bool:
            if self._beginner_hides(name):
                return True
            if other_tab and menus_of.get(name) in WORKFLOW_MENUS:
                return True  # another workflow tab is shown: its own menus serve it (v5 Block 2)
            return ui_mode is not None and not ui_visibility.shown_in_mode(mode_rule, ui_mode)

        def hide_for_mode(action, hidden: bool) -> None:
            """Only hide what the mode hides, and only show again what this hid (beginner mode, the
            Advanced G-code gate and the machine controls keep their own state). A hidden action's
            shortcut does not fire."""
            if hidden:
                if action.isVisible():
                    action.setProperty("modeHidden", True)
                    action.setVisible(False)
            elif action.property("modeHidden"):
                action.setProperty("modeHidden", None)
                action.setVisible(True)

        for name, action in self.command_actions.items():
            hidden = mode_hidden(name, ui_visibility.command_mode(name))
            if name in ui_visibility.COMMAND_RULES:  # machine-type rules own these (v3 Block 5)
                on = shown(ui_visibility.COMMAND_RULES[name])
                action.setEnabled(on)
                action.setProperty("modeHidden", None)
                action.setVisible(on and not hidden)
                if on and hidden:
                    action.setProperty("modeHidden", True)
            else:
                hide_for_mode(action, hidden)
        for attribute, mode_rule in ui_visibility.ACTION_MODES.items():
            action = getattr(self, attribute, None)
            if action is not None:
                hide_for_mode(action, mode_hidden(attribute, mode_rule))
        terminal = getattr(self, "terminal", None)
        if terminal is not None:
            hide_for_mode(terminal.toggleViewAction(), ui_mode is not None and ui_mode != "machine")
        for title, rule in ui_visibility.MENU_RULES.items():
            menu = getattr(self, "machine_menus", {}).get(title)
            if menu is not None:
                menu.menuAction().setVisible(shown(rule))
        hidden_titles = {title for title, rule in ui_visibility.MENU_RULES.items() if not shown(rule)}
        if other_tab:
            hidden_titles |= set(WORKFLOW_MENUS)
        self._set_workflow_shortcuts(not other_tab)
        self._hide_empty_menus(hidden_titles)
        tabs = getattr(self, "machine_tabs", None)
        if tabs is not None:
            for index in range(tabs.count()):
                rule = ui_visibility.PANEL_RULES.get(tabs.tabText(index))
                if rule is not None:
                    tabs.setTabVisible(index, shown(rule))
        for attribute, rule in ui_visibility.WIDGET_RULES.items():
            widget = getattr(self, attribute, None)
            if widget is not None:
                widget.setVisible(shown(rule))
        for attribute in ui_visibility.NEVER_HIDDEN:
            widget = getattr(self, attribute, None)
            if widget is not None:
                widget.setVisible(True)
        spindle_shown, laser_shown = shown("spindle"), shown("laser")
        for strip in getattr(self, "control_strips", []):  # v9 Block 4: every tab's strip follows the same rules
            for widget in (strip.spindle_toggle, strip.rpm, strip.set_speed_button, strip.direction, strip.state_label):
                widget.setVisible(spindle_shown)
            strip.laser_button.setVisible(laser_shown)
            strip.spindle_group.setVisible(spindle_shown or laser_shown)
        self._apply_beginner_widgets()
        self._refresh_operation_kinds(traits, show_all)

    def _hide_empty_menus(self, hidden_titles: set[str] = frozenset()) -> None:
        """A menu with no visible command left (in this mode, for this machine) is hidden too."""
        def has_visible(menu) -> bool:
            for action in menu.actions():
                if action.isSeparator() or not action.isVisible():
                    continue
                sub = action.menu()
                if sub is None or has_visible(sub):
                    return True
            return False

        for action in self.menuBar().actions():
            menu = action.menu()
            if menu is not None:
                action.setVisible(menu.title() not in hidden_titles and has_visible(menu))

    def _refresh_operation_kinds(self, traits: set[str] | None = None, show_all: bool | None = None) -> None:
        combo = getattr(self, "operation_kind", None)
        if combo is None:
            return
        traits = self.machine_traits() if traits is None else traits
        show_all = self._show_all_machine_options() if show_all is None else show_all
        kinds = list(ui_visibility.ALL_KINDS) if show_all else ui_visibility.operation_kinds(traits)
        if self.safety.beginner_mode:
            kinds = experience.beginner_kinds(kinds)
        current = combo.currentText()
        in_use = any(op.kind == current for op in self.operations) or not self.safety.beginner_mode
        if current and current not in kinds and in_use:
            kinds.append(current)  # an operation of another machine type keeps its kind (never deleted)
        if [combo.itemText(i) for i in range(combo.count())] != kinds:
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(kinds)
            combo.setCurrentText(current if current in kinds else kinds[0])
            combo.blockSignals(False)
        self._update_operation_kind_note()

    def _update_operation_kind_note(self, *_args) -> None:
        note = getattr(self, "operation_kind_note", None)
        if note is None:
            return
        kind = self.operation_kind.currentText()
        available = self._show_all_machine_options() or kind in ui_visibility.operation_kinds(self.machine_traits())
        note.setText("" if available else f"{kind}: {ui_visibility.needs_text(kind)}")
        note.setVisible(not available)

    def _set_current_machine(self, machine_id: str | None, load_state: bool = True) -> None:
        """Select a machine for this project and as the default for new projects."""
        self._save_machine_state()
        machine = self.machine_store.get(machine_id) if machine_id else None
        if machine_id and machine is None and self.current_machine and self.current_machine.machine_id == machine_id:
            machine = self.current_machine
        self.current_machine = machine
        self.machine_store.default_id = machine.machine_id if machine else None
        if machine is not None:
            self.settings.setValue("machines/last", machine.machine_id)
        self.last_wco = None
        if load_state:
            self._load_machine_state()
        self._sync_machine_profile()
        self._offer_holding_defaults()
        if machine is not None and machine.port and self.grbl_controller is None and hasattr(self, "port_combo"):
            if self.port_combo.findData(machine.port) >= 0:  # preselect its port and baud rate
                self._apply_machine_port(machine)
        self._refresh_machine_combo()
        self._mark_dirty()
        self.terminal_core.log("info", f"Machine: {machine.name if machine else 'none selected'}")
        if machine is not None and hasattr(self, "setups"):
            QTimer.singleShot(0, self._maybe_ask_job_type)  # 2D machines ask flat / round / 3D object once

    def _open_soft_limit_wizard(self) -> None:
        if self.current_machine is None:
            QMessageBox.information(self, "Soft limits", "Select or add a machine first (Tool inventory > Machines).")
            return

        def position():
            status = self.grbl_status
            return status.machine_position if status is not None and status.machine_position else None

        wizard = SoftLimitWizard(copy.deepcopy(self.current_machine), self.safety, self.tools, position, self,
                                 pad=self.make_jog_pad(), kill=self._kill_machine)
        # v4 Block 3: non-modal, so the main window's KILL and console stay usable while it is open
        wizard.setModal(False)
        wizard.finished.connect(lambda result, wz=wizard: self._soft_limit_wizard_finished(wz, result))
        self._soft_limit_wizard = wizard
        wizard.show()

    def _soft_limit_wizard_finished(self, wizard, result: int) -> None:
        self._soft_limit_wizard = None
        if result == QDialog.DialogCode.Accepted:
            self.current_machine = wizard.machine
            self.machine_store.save(self.current_machine)
            self._save_machine_state()
            self._sync_machine_profile()
            self.terminal_core.log("info", f"Soft limits saved for {self.current_machine.name}.")

    def _start_preflight(self) -> None:
        """v9 Block 4: the preflight checklist sits in the Preflight tab beside that tab's own jog pad and
        control strip, which work as soon as the controller is identified and out of alarm (homed or not).
        It can be (re)started any time; finishing it enables manual control in the other tabs."""
        self.preflight_complete = False
        if self.grbl_controller is None or self.grbl_capabilities is None:
            self._refuse(readiness_rules.Readiness(False, "Connect the machine first.", "Connect"), "Preflight")
            self._set_machine_controls()
            return
        old = getattr(self, "_preflight_dialog", None)
        if old is not None and _alive(old):
            old.setParent(None)
            old.deleteLater()
        axes = self.grbl_capabilities.axes if self.grbl_capabilities else "XYZ"
        dialog = PreflightDialog(self.current_machine, axes, self.preflight_page, pad=self.preflight_pad,
                                 flips=self._jog_flips(), on_flip=self.set_jog_flip, spindle_kind=self._spindle_kind(),
                                 embedded=True, on_complete=lambda d: self._preflight_finished(d, QDialog.DialogCode.Accepted),
                                 on_restart=self._start_preflight, on_probe_change=self._save_probe_settings)
        self.preflight_container.addWidget(dialog)
        self._preflight_dialog = dialog
        tabs = getattr(self, "machine_tabs", None)
        if tabs is not None and getattr(self, "preflight_tab_index", None) is not None:
            tabs.setCurrentIndex(self.preflight_tab_index)
        self.terminal_core.log("info", "Preflight: jog each axis and switch the spindle on and off from the Preflight "
                                       "tab, check the workspace, then tick each item.")
        self._set_machine_controls()

    def _preflight_finished(self, dialog, result: int) -> None:
        if result == QDialog.DialogCode.Accepted and dialog.is_complete():
            self.preflight_complete = True
            self.terminal_core.log("info", "Preflight complete; manual control enabled in every tab.")
            if dialog.wants_soft_limit_setup:
                self._open_soft_limit_wizard()
            tabs = getattr(self, "machine_tabs", None)
            if tabs is not None:
                jog = next((i for i in range(tabs.count()) if tabs.tabText(i) == "Jog"), None)
                self._set_machine_controls()
                if jog is not None:
                    tabs.setCurrentIndex(jog)
        else:
            self.terminal_core.log("warning", "Preflight not completed; manual control stays in the Preflight tab.")
        if not getattr(dialog, "embedded", False):
            self._preflight_dialog = None
        self._set_machine_controls()

    def _check_bed_fit(self, part) -> None:
        """Warn when a part is larger than the selected machine, or suggest a machine that fits."""
        if part is None or part.mesh is None or part.mesh.n_points == 0:
            return
        b = part.mesh.bounds
        size = (b[1] - b[0], b[3] - b[2], b[5] - b[4])
        if self.current_machine is not None:
            axes = fit_report(size, self.current_machine)
            if axes:
                message = (
                    f"{part.name} is larger than {self.current_machine.name} in {', '.join(axes)}. "
                    "It may still be machined on an improvised fixture; G-code is refused if all three exceed."
                )
                self.terminal_core.log("warning", message)
                QMessageBox.warning(self, "Part larger than the work area", message)
            return
        machines = self.machine_store.list()
        if not machines:
            return
        fits = compatible_machines(machines, size)
        if not fits:
            message = f"No machine in the inventory is large enough for {part.name}."
            self.terminal_core.log("warning", message)
            QMessageBox.warning(self, "No machine large enough", message)
            return
        dialog = BedFitDialog(fits, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            if dialog.choice == "use" and dialog.selected_id():
                self._set_current_machine(dialog.selected_id())
            elif dialog.choice == "add":
                self.open_tool_library()

    def _part_size_for_generation(self) -> tuple[float, float, float] | None:
        targets = [p for p in self.parts if p is not self.stock_part and p.mesh is not None and p.mesh.n_points]
        if not targets:
            return None
        bounds = np.array([p.mesh.bounds for p in targets])
        return (
            float(bounds[:, 1].max() - bounds[:, 0].min()),
            float(bounds[:, 3].max() - bounds[:, 2].min()),
            float(bounds[:, 5].max() - bounds[:, 4].min()),
        )

    def _generation_fit_allowed(self) -> bool:
        size = self._part_size_for_generation()
        if size is None:
            return True
        ok, message = generation_fit_rule(size, self.current_machine, self.safety.allows("generate_oversize_part"))
        if message:
            self.terminal_core.log("error" if not ok else "warning", message)
            (self._critical_box if not ok else QMessageBox.warning)(self, "Part size and work area", message)
        return ok

    def _add_command(self, menu, name: str, title: str, shortcut: str, callback) -> QAction:
        action = QAction(title, self)
        stored_shortcut = self.settings.value(f"keybinds/{name}", shortcut)
        action.setShortcut(QKeySequence(stored_shortcut))
        action.triggered.connect(callback)
        menu.addAction(action)
        self.addAction(action)
        self.command_actions[name] = action
        self.default_shortcuts[name] = shortcut
        if not hasattr(self, "command_menus"):
            self.command_menus: dict[str, str] = {}
        top = menu
        while isinstance(top.parent(), QMenu):
            top = top.parent()
        self.command_menus[name] = top.title()
        return action

    def _build_menus(self) -> None:
        self.command_actions.clear()
        self.default_shortcuts: dict[str, str] = {}
        file_menu = self.menuBar().addMenu("File")

        self.open_bcam_action.setShortcut(QKeySequence("Ctrl+Alt+O"))
        for project_action in (self.open_bcam_action, self.save_bcam_action, self.save_bcam_as_action):
            file_menu.addAction(project_action)
            self.addAction(project_action)
        file_menu.addSeparator()
        self._add_command(file_menu, "open_part", "Open part...", "Ctrl+O", self.open_part)
        self._add_command(file_menu, "import_part", "Import part...", "Ctrl+Shift+I", self.import_part)
        self._add_command(file_menu, "export_part", "Export part...", "", self.export_part)
        self._add_command(file_menu, "import_stock", "Import stock...", "Ctrl+Shift+O", self.open_stock)
        self._add_command(file_menu, "readiness", "G-code checklist...", "Ctrl+G", self.show_gcode_readiness)
        self.generate_action = QAction("Generate G-code...", self)
        self.generate_action.setEnabled(False)
        self.generate_action.triggered.connect(self.export_gcode)
        file_menu.addAction(self.generate_action)
        self._add_command(file_menu, "export_dxf", "Export sketches as DXF...", "Ctrl+Shift+D", self.export_sketches_dxf_dialog)
        self._add_command(file_menu, "exit", "Exit", "Alt+F4", self.close)

        edit_menu = self.menuBar().addMenu("Edit")
        self.undo_action.setShortcuts([QKeySequence("Ctrl+Z")])
        self.redo_action.setShortcuts([QKeySequence("Ctrl+Y"), QKeySequence("Ctrl+Shift+Z")])
        edit_menu.addAction(self.undo_action)
        edit_menu.addAction(self.redo_action)
        self.addAction(self.undo_action)
        self.addAction(self.redo_action)
        edit_menu.addSeparator()
        self._add_command(edit_menu, "cut", "Cut", "Ctrl+X", self.cut_selection)
        self._add_command(edit_menu, "copy", "Copy", "Ctrl+C", self.copy_selection)
        self._add_command(edit_menu, "paste", "Paste", "Ctrl+V", self.paste_selection)
        self._add_command(edit_menu, "delete", "Delete", "Delete", self.delete_layered)
        self._add_command(edit_menu, "cancel", "Cancel / back out", "Esc", self.escape_layered)
        edit_menu.addSeparator()
        self._add_command(edit_menu, "copy_note", "Copy note", "Ctrl+Shift+C", self._copy_note)
        self._add_command(edit_menu, "paste_note", "Paste note", "Ctrl+Shift+V", self._paste_note)

        sketch_menu = self.menuBar().addMenu("Sketch")
        self._add_command(sketch_menu, "sketch_new", "New sketch / finish sketch", "S", self.sketch_mode.toggle)
        self._add_command(sketch_menu, "sketch_dimension", "Smart Dimension", "D", lambda *_: self.smart_dimension_btn.toggle())
        self._add_command(sketch_menu, "sketch_dimension_text", "Dimension value box", "", self._focus_dimension_input)
        self._add_command(sketch_menu, "sketch_trim", "Trim", "T", lambda *_: self.modify_buttons["trim"].toggle())
        self._add_command(sketch_menu, "sketch_offset", "Offset entities...", "O", lambda *_: self._run_modify("offset"))
        self._add_command(sketch_menu, "sketch_mirror", "Mirror", "M", lambda *_: self._run_modify("mirror"))
        self._add_command(sketch_menu, "sketch_fully_define", "Fully define sketch", "", lambda *_: self._run_modify("fully_define"))
        sketch_menu.addSeparator()
        self._add_command(sketch_menu, "sketch_line", "Line", "L", lambda *_: self._sketch_hotkey("Line", "Two point"))
        self._add_command(sketch_menu, "sketch_circle", "Circle (center point)", "C", lambda *_: self._sketch_hotkey("Circle", "Center"))
        self._add_command(sketch_menu, "sketch_rectangle", "Rectangle (corner)", "R", lambda *_: self._sketch_hotkey("Rectangle", "Corner"))
        self._add_command(sketch_menu, "sketch_point", "Point", "P", lambda *_: self._sketch_hotkey("Point"))
        self._add_command(sketch_menu, "sketch_arc", "Arc (3 point)", "A", lambda *_: self._sketch_hotkey("Curve", "3 point arc"))
        self._add_command(sketch_menu, "sketch_text", "Text...", "", lambda *_: self.open_text_tool())

        view_menu = self.menuBar().addMenu("View")
        self._add_command(view_menu, "fit_view", "Fit model", "F", self._fit_view)
        standard_views = view_menu.addMenu("Standard view")
        for name, shortcut in (
            ("Front", "1"), ("Back", "Ctrl+1"), ("Left", "2"),
            ("Right", "Ctrl+2"), ("Top", "3"), ("Bottom", "Ctrl+3"),
            ("Isometric", "0"),
        ):
            self._add_command(
                standard_views, f"view_{name.casefold()}", name, shortcut,
                lambda checked=False, view=name: self.set_standard_view(view),
            )
        self._add_command(view_menu, "normal_view", "Normal to selected", "N", self.view_normal_to_selected)
        grid_action = QAction("Visible grid", self)
        grid_action.setCheckable(True)
        grid_action.setChecked(True)
        grid_action.toggled.connect(self.grid_toggle.setChecked)
        self.grid_toggle.toggled.connect(grid_action.setChecked)
        view_menu.addAction(grid_action)
        self.relation_glyphs_action = QAction("Sketch relations", self)
        self.relation_glyphs_action.setCheckable(True)
        self.relation_glyphs_action.setChecked(self._show_relation_glyphs())
        self.relation_glyphs_action.toggled.connect(self._set_relation_glyphs)
        view_menu.addAction(self.relation_glyphs_action)
        view_menu.addAction(self._new_vm_action())

        tools_menu = self.menuBar().addMenu("Tools")
        self._add_command(tools_menu, "tool_inventory", "Tool inventory...", "Ctrl+T", self.open_tool_library)
        self._add_command(tools_menu, "assign_tool_surface", "Assign tool to surface...", "", lambda *_: self.assign_tool_to_surface())
        self._add_command(tools_menu, "laser_test_fire", "Laser test fire", "", lambda *_: self.test_fire())
        turning_menu = self.menuBar().addMenu("Turning")
        self.machine_menus = {"Turning": turning_menu}  # menus hidden per machine type (v3 Block 5)
        self._add_command(turning_menu, "turning_setup", "Turning setup...", "", lambda *_: self.turning_setup_dialog())
        self._add_command(turning_menu, "turning_side_view", "Side view", "", lambda *_: self.show_turning_side_view(True))
        self._add_command(turning_menu, "turning_silhouette", "Convert part silhouette", "", lambda *_: self.convert_part_silhouette())
        self._add_command(turning_menu, "chuck_open", "Open chuck", "", lambda *_: self.open_chuck())
        self._add_command(turning_menu, "production_run", "Production run...", "", lambda *_: self.production_run_dialog())
        self._add_command(tools_menu, "orient_3p2", "Orient setup to the selected face (3+2)", "", lambda *_: self.orient_setup_to_face())
        self._add_command(tools_menu, "rotary_index", "Rotary index angle for this setup...", "", lambda *_: self.set_rotary_index())
        self._add_command(tools_menu, "nest_parts", "Nest parts on the stock...", "", lambda *_: self.nest_parts_with_dialog())
        self.advanced_gcode_action = self._add_command(
            tools_menu, "advanced_gcode", "Advanced G-code...", "", lambda *_: self.open_advanced_gcode()
        )
        self.advanced_gcode_action.setToolTip("Edit, preview, export and resume G-code; needs the gate in Settings > Advanced.")
        self._refresh_advanced_gcode_action()

        options_menu = self.menuBar().addMenu("Options")
        self._add_command(options_menu, "key_bindings", "Key bindings...", "", self._show_key_bindings)
        self._add_command(options_menu, "preferences", "Preferences...", "", self._show_preferences)
        language_menu = options_menu.addMenu("Language / Localization")
        self.language_menu = language_menu
        language_menu.aboutToShow.connect(self._fill_language_menu)
        self._fill_language_menu()
        self._add_command(options_menu, "job_info", "Job information...", "", self._show_job_information)
        tooltips_action = QAction("Toggle tool tips", self)
        tooltips_action.setCheckable(True)
        tooltips_action.setChecked(self.settings.value("ui/tooltips_enabled", True, type=bool))
        tooltips_action.toggled.connect(self._toggle_tooltips)
        options_menu.addAction(tooltips_action)
        self.keyboard_confirm_action = QAction("Confirm keyboard operations", self)
        self.keyboard_confirm_action.setCheckable(True)
        self.keyboard_confirm_action.setChecked(self.extra_keyboard_confirm)
        self.keyboard_confirm_action.setEnabled(not self.safety.beginner_mode)
        self.keyboard_confirm_action.setToolTip("Ask before keyboard moves and jogs are applied; always on in Beginner mode.")
        self.keyboard_confirm_action.toggled.connect(self._set_extra_keyboard_confirm)
        options_menu.addAction(self.keyboard_confirm_action)
        self.keyboard_machine_action = QAction("Keyboard machine control", self)
        self.keyboard_machine_action.setCheckable(True)
        self.keyboard_machine_action.setToolTip("Drive the machine (or the virtual ghost) from the keyboard; same as the Machine tab toggle.")
        self.keyboard_machine_action.toggled.connect(self.keyboard_control_toggle.setChecked)
        self.keyboard_control_toggle.toggled.connect(self.keyboard_machine_action.setChecked)
        options_menu.addAction(self.keyboard_machine_action)
        self.usb_keep_awake_action = QAction("Keep USB port awake (Windows)", self)
        self.usb_keep_awake_action.setCheckable(True)
        self.usb_keep_awake_action.setChecked(self.usb_keep_awake_enabled())
        self.usb_keep_awake_action.setToolTip(
            "While a machine is connected, turn off Windows USB selective suspend for the current power plan "
            "(the old setting is put back on disconnect and exit). Needs no administrator rights; if Windows "
            "refuses, a hint explains the Device Manager setting instead."
        )
        self.usb_keep_awake_action.toggled.connect(self.set_usb_keep_awake_enabled)
        options_menu.addAction(self.usb_keep_awake_action)
        self.advanced_settings_action = self._add_command(
            options_menu, "advanced_settings", "Settings > Advanced...", "", self._show_advanced_settings
        )
        self.advanced_settings_action.setToolTip("Safety overrides; each starts off and needs its warning acknowledged.")

        machine_menu = self.menuBar().addMenu("Machine")
        self._add_command(machine_menu, "machine_inventory", "Machine inventory...", "", lambda *_: self.open_machine_inventory())
        self._add_command(machine_menu, "machine_setup", "Machine setup...", "", lambda *_: self.open_machine_setup())
        self._add_command(machine_menu, "machine_load_last", "Load last machine", "", lambda *_: self.load_last_machine())
        self.connect_action = self._add_command(machine_menu, "machine_connect", "Connect", "", lambda *_: self._toggle_machine_connection())
        self._add_command(machine_menu, "machine_ports", "Ports...", "", lambda *_: self.open_ports_dialog())
        self._add_command(machine_menu, "machine_test", "Test connection", "", lambda *_: self.test_connection())
        self._add_command(machine_menu, "machine_reset_connection", "Reset connection", "", lambda *_: self.reset_connection())
        self._add_command(machine_menu, "machine_manual", "Manual controller", "", lambda *_: self.show_manual_controller())
        machine_menu.addSeparator()
        for axis in "XYZ":
            for sign, label in ((-1, "−"), (1, "+")):
                self._add_command(
                    machine_menu, f"machine_jog_{axis.lower()}{'p' if sign > 0 else 'm'}", f"Jog {axis}{label}", "",
                    lambda *_a, a=axis, s=sign: self._jog_axis(a, s),
                )
        machine_menu.addSeparator()
        self._add_command(machine_menu, "machine_home", "Home machine", "", self._home_machine)
        self._add_command(machine_menu, "machine_hold", "Feed hold", "", lambda *_: self._send_realtime(b"!", "Feed hold (!)"))
        self._add_command(machine_menu, "machine_resume", "Resume", "", lambda *_: self._send_realtime(b"~", "Resume (~)"))
        self._add_command(machine_menu, "machine_soft_limits", "Soft limits...", "", self._open_soft_limit_wizard)
        self._add_command(view_menu, "position_part", "Position part...", "", lambda *_: self._show_tab("Position"))
        self._add_command(view_menu, "work_axes", "Assign work axes...", "", self._show_axes_assignment)

        window_menu = self.menuBar().addMenu("Window")
        self._add_command(window_menu, "design_mode", "Setup mode", "", lambda *_: self.set_ui_mode("design"))
        self._add_command(window_menu, "machine_mode", "Machine mode", "", lambda *_: self.set_ui_mode("machine"))
        window_menu.addSeparator()
        window_menu.addAction(self.terminal.toggleViewAction())
        self.terminal_collapse_action = QAction("Collapse terminal", self)
        self.terminal_collapse_action.setCheckable(True)
        self.terminal_collapse_action.setToolTip("Shrink the bottom terminal to its title bar; it stays collapsed until unticked.")
        self.terminal_collapse_action.toggled.connect(self._toggle_terminal_collapsed)
        window_menu.addAction(self.terminal_collapse_action)

        # v6 Block 4: Accessibility (colour vision, brightness / contrast, large text)
        access_menu = self.menuBar().addMenu("Accessibility")
        self.accessibility_menu = access_menu
        vision_menu = access_menu.addMenu("Color vision")
        self.vision_group = QActionGroup(self)
        self.vision_group.setExclusive(True)
        self.vision_actions: dict[str, QAction] = {}
        current = vision_mode(self.settings)
        for key in VISION_MODES:
            action = QAction(VISION_LABELS[key], self)
            action.setCheckable(True)
            action.setChecked(key == current)
            action.triggered.connect(lambda _c=False, k=key: self.set_vision_mode(k))
            self.vision_group.addAction(action)
            vision_menu.addAction(action)
            self.vision_actions[key] = action
        self.brightness_action = QAction("Brightness and contrast...", self)
        self.brightness_action.triggered.connect(lambda *_: self._show_brightness_contrast())
        access_menu.addAction(self.brightness_action)
        self.large_text_action = QAction("Large text", self)
        self.large_text_action.setCheckable(True)
        self.large_text_action.setChecked(self.settings.value("access/large_text", False, type=bool))
        self.large_text_action.toggled.connect(self.set_large_text)
        access_menu.addAction(self.large_text_action)

        help_menu = self.menuBar().addMenu("Help")
        self.help_menu = help_menu
        terms_action = QAction("Terms of Use and License...", self)
        terms_action.triggered.connect(lambda: setattr(self, "_terms_dialog", show_terms_dialog(self)))
        help_menu.addAction(terms_action)
        repo_action = QAction("GitHub Repository", self)
        repo_action.triggered.connect(
            lambda: QDesktopServices.openUrl(QUrl("https://github.com/sharxbyte/BasiCAM_CNC"))
        )
        help_menu.addAction(repo_action)
        self.first_run_action = QAction("Run first-time setup again...", self)
        self.first_run_action.triggered.connect(lambda *_: self.run_first_time_setup())
        help_menu.addAction(self.first_run_action)
        help_menu.addSeparator()
        self.donate_action = QAction("Donate...", self)
        self.donate_action.triggered.connect(lambda: QDesktopServices.openUrl(QUrl("https://paypal.me/sharxbyte")))
        help_menu.addAction(self.donate_action)
        about_action = QAction("About BasiCAM CNC...", self)
        about_action.setToolTip("Version, and whether the Rust engine or the standard Python engine is running.")
        about_action.triggered.connect(lambda *_: show_about_dialog(self))
        help_menu.addAction(about_action)

    def _copy_note(self) -> None:
        QApplication.clipboard().setText(self.note_editor.toPlainText())

    def _paste_note(self) -> None:
        self.note_editor.insertPlainText(QApplication.clipboard().text())

    def _build_machine_dock(self) -> None:
        """v9 Block 4: the machine panel. The DRO is pinned above every tab. Tabs by job, each laid out in
        columns so it fits the (wide, short) dock without scrolling:

        Connect     connection, inputs, ready checklist, position, motor hold, soft limits (no motion)
        Preflight   the checklist beside its own free jog pad and the control strip
        Jog         jog pad, zeroing and keyboard control beside the control strip
        Run         program run / hold / resume / stop and the overrides beside the control strip
        Manual cut  the guarded manual cut beside the control strip
        Console, Auxiliaries && usage, Tool table

        Every tab that moves the machine shows the same control strip (machine actions, endstop locks,
        spindle), so the same control is always in the same place."""
        self.machine_dock = QDockWidget("Machine && Console", self)
        self.machine_dock.setObjectName("machineConsoleDock")
        self.machine_dock.setAllowedAreas(
            Qt.DockWidgetArea.BottomDockWidgetArea | Qt.DockWidgetArea.RightDockWidgetArea
        )
        tabs = HighlightTabWidget()  # the Preflight tab is highlighted green until done
        self.machine_tabs = tabs
        self.dro_widget = DroWidget("XYZ")
        self.dro_label = self.dro_widget.caption  # the position source ("MPos", "est", "position set by you")
        self.machine_action_copies: list[tuple[QPushButton, str]] = []
        self.control_strips: list[MachineControlStrip] = []
        self.endstop_locks: dict[str, int] = {}

        # ---- Connect tab: three columns, nothing here moves the machine
        connect_col = QVBoxLayout()
        machine_row = QHBoxLayout()
        machine_row.addWidget(QLabel("Machine"))
        self.machine_combo = QComboBox()
        self.machine_combo.setToolTip("Machine profile used for travel, limits and keep-out zones; add machines in Tool inventory > Machines.")
        self.machine_combo.activated.connect(lambda _i: self._set_current_machine(self.machine_combo.currentData()))
        machine_row.addWidget(self.machine_combo, 1)
        connect_col.addLayout(machine_row)
        port_row = QHBoxLayout()
        self.port_combo = QComboBox()
        self.port_combo.setMinimumWidth(180)
        port_row.addWidget(self.port_combo, 1)
        refresh_ports = QPushButton("Refresh")
        refresh_ports.clicked.connect(self._refresh_machine_ports)
        port_row.addWidget(refresh_ports)
        connect_col.addLayout(port_row)
        connect_row = QHBoxLayout()
        connect_row.addWidget(QLabel("Baud rate"))
        self.baud_combo = QComboBox()
        self.baud_combo.setEditable(True)
        self.baud_combo.addItems(["Auto", "115200", "250000", "230400", "57600", "38400", "19200", "9600"])
        self.baud_combo.setCurrentText("115200")
        self.baud_combo.setToolTip(
            "The serial speed set in the controller firmware; it must match. GRBL and grblHAL usually use "
            "115200. Auto tries the common rates and keeps the one that answers."
        )
        connect_row.addWidget(self.baud_combo)
        self.connect_button = QPushButton("Connect")
        self.connect_button.clicked.connect(self._toggle_machine_connection)
        connect_row.addWidget(self.connect_button)
        self.reconnect_button = QPushButton("Reconnect")
        self.reconnect_button.setToolTip("Open the port that was lost again, with the same machine.")
        self.reconnect_button.clicked.connect(lambda *_: self.reconnect_lost_port())
        self.reconnect_button.hide()
        connect_row.addWidget(self.reconnect_button)
        connect_col.addLayout(connect_row)
        connect_col.addWidget(self._build_auto_reconnect_box())  # v10 Block 1
        self.machine_status_label = QLabel("Disconnected · GRBL-compatible controllers only")
        self.machine_status_label.setWordWrap(True)
        connect_col.addWidget(self.machine_status_label)
        self.machine_info_label = QLabel("No controller identified")
        self.machine_info_label.setObjectName("mutedText")
        self.machine_info_label.setWordWrap(True)
        connect_col.addWidget(self.machine_info_label)
        self.machine_diag_label = QLabel("")  # connection / limit diagnostics; stays until resolved
        self.machine_diag_label.setObjectName("warningLabel")
        self.machine_diag_label.setWordWrap(True)
        self.machine_diag_label.setVisible(False)
        connect_col.addWidget(self.machine_diag_label)
        connect_col.addStretch(1)

        inputs_col = QVBoxLayout()
        pins_row = QHBoxLayout()
        self.pins_label = QLabel("Inputs: -")
        self.pins_label.setToolTip("Limit switches and inputs the controller reports as active (Pn:).")
        pins_row.addWidget(self.pins_label, 1)
        self.limit_test_button = QPushButton("Limit-switch test...")
        self.limit_test_button.setToolTip("Press each limit switch by hand and watch its input change; nothing moves.")
        self.limit_test_button.clicked.connect(lambda *_: self.open_limit_switch_test())
        pins_row.addWidget(self.limit_test_button)
        inputs_col.addLayout(pins_row)
        self.axis_ends_label = QLabel("")  # v4 Block 2: each axis's ends as measured by homing
        self.axis_ends_label.setWordWrap(True)
        self.axis_ends_label.setVisible(False)
        inputs_col.addWidget(self.axis_ends_label)
        self.position_verified_box = QCheckBox("Machine position homed / verified")
        self.position_verified_box.setToolTip("Needed only by programs and the go-to buttons; jogging works without it.")
        self.position_verified_box.toggled.connect(self._set_position_verified)
        inputs_col.addWidget(self.position_verified_box)
        motor_row = QHBoxLayout()  # v7 Block 7: what $1 does, and keeping the motors powered
        self.motor_hold_label = QLabel("Motor hold ($1): unknown until connected")
        self.motor_hold_label.setObjectName("mutedText")
        self.motor_hold_label.setWordWrap(True)
        motor_row.addWidget(self.motor_hold_label, 1)
        self.motor_hold_button = QPushButton("Keep motors powered")
        self.motor_hold_button.setToolTip("Sets $1=255 so the motors stay powered between moves (asks first).")
        self.motor_hold_button.clicked.connect(lambda *_: self.keep_motors_powered())
        motor_row.addWidget(self.motor_hold_button)
        inputs_col.addLayout(motor_row)
        self.soft_limits_button = QPushButton("Soft limits...")
        self.soft_limits_button.setToolTip("Record hard limits at the endstops and set soft-limit margins for the selected machine.")
        self.soft_limits_button.clicked.connect(self._open_soft_limit_wizard)
        inputs_col.addWidget(self.soft_limits_button)
        inputs_col.addStretch(1)

        checklist_col = QVBoxLayout()
        self._build_ready_checklist(checklist_col)
        checklist_col.addStretch(1)
        connect_page = side_by_side(connect_col, inputs_col, checklist_col, stretch=(3, 3, 2))
        self.connect_page = connect_page

        # ---- Jog pads: the Jog tab's (the main one) and the Preflight tab's own
        # legacy step / feed (saved per machine; the pad supplies the values used)
        self.jog_distance = self._double_spin(1.0, 0.01, 25.0, 2)
        self.jog_feed = self._double_spin(300.0, 1.0, 5000.0, 1)
        self.jog_distance.setVisible(False)
        self.jog_feed.setVisible(False)
        self.extra_pads: list[JogPad] = []
        self.jog_pad = self._new_jog_pad(preflight=False)
        self.jog_pad.settingsChanged.connect(self._save_machine_state)
        self.jog_buttons: dict[str, QPushButton] = {
            key.replace("-", "−") if len(key) == 2 else key: button for key, button in self.jog_pad.buttons.items()
        }
        self.preflight_pad = self._new_jog_pad(preflight=True)
        self.preflight_pad.apply_state(self.jog_pad.state())
        self.extra_pads.append(self.preflight_pad)

        # ---- Preflight tab: checklist | its jog pad | control strip
        preflight_col = QVBoxLayout()
        self.preflight_page = QWidget()  # the checklist's parent
        preflight_col_layout = QVBoxLayout(self.preflight_page)
        preflight_col_layout.setContentsMargins(0, 0, 0, 0)
        status_row = QHBoxLayout()
        self.preflight_status_label = QLabel("Connect the machine to start the preflight.")
        self.preflight_status_label.setWordWrap(True)
        status_row.addWidget(self.preflight_status_label, 1)
        self.preflight_start_button = QPushButton("Start preflight")
        self.preflight_start_button.setToolTip("Start (or start over) the preflight check.")
        self.preflight_start_button.clicked.connect(lambda *_: self._start_preflight())
        status_row.addWidget(self.preflight_start_button)
        preflight_col_layout.addLayout(status_row)
        self.preflight_container = QVBoxLayout()
        preflight_col_layout.addLayout(self.preflight_container, 1)
        preflight_col.addWidget(self.preflight_page, 1)
        preflight_strip = self._new_control_strip(preflight=True)
        self.home_button = preflight_strip.buttons["home"]
        self.unlock_button = preflight_strip.buttons["unlock"]
        self.reset_controller_button = preflight_strip.buttons["reset"]
        preflight_page = side_by_side(preflight_col, self._pad_box(self.preflight_pad, "Free jog"), preflight_strip,
                                      stretch=(3, 2, 2))

        # ---- Jog tab: pad | zeroing and keyboard | control strip
        jog_group = self._pad_box(self.jog_pad, "Jog")
        zero_box = QGroupBox("Part zero")
        zero_grid = QGridLayout(zero_box)
        self.zero_buttons: dict[str, QPushButton] = {}
        for index, (key, text) in enumerate((("X", "Zero X"), ("Y", "Zero Y"), ("Z", "Zero Z"), ("XYZ", "Zero all"))):
            button = QPushButton(text)
            button.setToolTip(f"Set the part zero of {'X, Y and Z' if key == 'XYZ' else key} at the current position "
                              "(G10 L20 in the setup's work offset, G54 by default). Needs manual control (preflight), "
                              "not a verified position.")
            button.clicked.connect(lambda _c=False, k=key: self.zero_work_axes(k))
            zero_grid.addWidget(button, index // 2, index % 2)
            self.zero_buttons[key] = button
        go_zero = QPushButton("Go to X0 Y0")
        go_zero.setToolTip("Raise Z to a safe height, then go to work X0 Y0 (needs a verified position; asks first).")
        go_zero.clicked.connect(lambda *_: self.go_to_work_zero_xy())
        zero_grid.addWidget(go_zero, 2, 0)
        raise_z = QPushButton("Raise Z")
        raise_z.setToolTip("Raise Z to the top of its travel (needs a verified position; asks first).")
        raise_z.clicked.connect(lambda *_: self.go_to_z_top())
        zero_grid.addWidget(raise_z, 2, 1)
        self.goto_buttons = [go_zero, raise_z]
        self.edge_finder_button = QPushButton("Edge finder...")
        self.edge_finder_button.setToolTip(
            "Touch two edges (or one) with an edge finder or probe: the middle becomes the part zero (center "
            "finding), with optional radius compensation."
        )
        self.edge_finder_button.clicked.connect(lambda *_: self.open_edge_finder())
        zero_grid.addWidget(self.edge_finder_button, 3, 0, 1, 2)
        keyboard_box = QGroupBox("Keyboard")
        keyboard_layout = QVBoxLayout(keyboard_box)
        self.keyboard_control_toggle = QPushButton("Keyboard control")
        self.keyboard_control_toggle.setCheckable(True)
        self.keyboard_control_toggle.setToolTip(
            "Arrows X/Y, PgUp/PgDn Z, Home homes, End stops; or X/Y/Z, +/-, distance, Enter (preview), Enter (send)."
        )
        self.keyboard_control_toggle.toggled.connect(self._on_keyboard_control_toggled)
        keyboard_layout.addWidget(self.keyboard_control_toggle)
        self.keyboard_virtual_box = QCheckBox("Virtual (ghost only)")
        self.keyboard_virtual_box.setChecked(True)
        self.keyboard_virtual_box.setToolTip("Virtual moves only the ghost tool and tracked position; nothing is sent.")
        keyboard_layout.addWidget(self.keyboard_virtual_box)
        self.keyboard_prompt = QLabel("")
        self.keyboard_prompt.setObjectName("mutedText")
        self.keyboard_prompt.setWordWrap(True)
        keyboard_layout.addWidget(self.keyboard_prompt)
        middle = QVBoxLayout()
        middle.addWidget(zero_box)
        middle.addWidget(keyboard_box)
        middle.addStretch(1)
        jog_strip = self._new_control_strip(preflight=False)
        jog_page = side_by_side(jog_group, jog_strip, middle, stretch=(3, 3, 2))
        # the main window's spindle names (menus, keyboard, visibility rules) are the Jog tab's strip
        self.main_control_strip = jog_strip
        self.spindle_group = jog_strip.spindle_group
        self.spindle_toggle_button = jog_strip.spindle_toggle
        self.spindle_start_button = self.spindle_stop_button = self.spindle_toggle_button  # older names
        self.spindle_rpm = jog_strip.rpm
        self.spindle_direction = jog_strip.direction
        self.spindle_state_label = jog_strip.state_label
        self.laser_test_button = jog_strip.laser_button
        self.spindle_set_button = jog_strip.set_speed_button

        # ---- Run tab: program | overrides | control strip
        program_group = QGroupBox("Program")
        program_grid = QGridLayout(program_group)
        self.run_program_button = QPushButton("Run program")
        self.run_program_button.setObjectName("primaryButton")
        self.run_program_button.setToolTip("Post the project's operations and stream them (checked first, asks before starting).")
        self.run_program_button.clicked.connect(lambda *_: self.run_current_program())
        self.stop_program_button = QPushButton("Stop")
        self.stop_program_button.setToolTip("Stop sending the program (use KILL to stop the machine at once).")
        self.stop_program_button.clicked.connect(lambda *_: self.stop_program_stream())
        program_grid.addWidget(self.run_program_button, 0, 0)
        program_grid.addWidget(self.stop_program_button, 1, 0)
        hint = QLabel("Feed hold and Resume are in the Machine box beside this.")
        hint.setObjectName("mutedText")
        hint.setWordWrap(True)
        program_grid.addWidget(hint, 2, 0)
        program_col = QVBoxLayout()
        program_col.addWidget(program_group)
        program_col.addWidget(self._build_single_block_box())  # v10 Block 7
        program_col.addWidget(self._build_spindle_load_box())  # v10 Block 10
        program_col.addStretch(1)
        overrides_col = QVBoxLayout()
        self.overrides_enable = QCheckBox("Enable overrides")
        self.overrides_enable.setToolTip("Turning this off returns feed, rapid and spindle to 100 %.")
        self.overrides_enable.toggled.connect(self._overrides_toggled)
        overrides_col.addWidget(self.overrides_enable)
        self.override_buttons: list[QPushButton] = []
        self.spindle_override_down = QPushButton("−10 %")
        self.spindle_override_reset = QPushButton("100 %")
        self.spindle_override_up = QPushButton("+10 %")
        groups = (
            ("Feed", ((QPushButton("−10 %"), b"\x92", "Feed override -10 %"), (QPushButton("−1 %"), b"\x94", "Feed override -1 %"),
                      (QPushButton("100 %"), b"\x90", "Feed override 100 %"), (QPushButton("+1 %"), b"\x93", "Feed override +1 %"),
                      (QPushButton("+10 %"), b"\x91", "Feed override +10 %"))),
            ("Rapid", ((QPushButton("25 %"), b"\x97", "Rapid override 25 %"), (QPushButton("50 %"), b"\x96", "Rapid override 50 %"),
                       (QPushButton("100 %"), b"\x95", "Rapid override 100 %"))),
            ("Spindle", ((self.spindle_override_down, b"\x9b", "Spindle override -10 %"),
                         (self.spindle_override_reset, b"\x99", "Spindle override 100 %"),
                         (self.spindle_override_up, b"\x9a", "Spindle override +10 %"))),
        )
        for title, entries in groups:
            box = QGroupBox(f"{title} override")
            row = QHBoxLayout(box)
            row.setContentsMargins(6, 2, 6, 2)
            for button, code, text in entries:
                button.setToolTip(text)
                if title == "Spindle":
                    button.clicked.connect(lambda _c=False, c=code, d=text: self._spindle_override(c, d))
                else:
                    button.clicked.connect(lambda _c=False, c=code, d=text: self._send_override(c, d))
                row.addWidget(button)
                self.override_buttons.append(button)
            overrides_col.addWidget(box)
        overrides_col.addStretch(1)
        run_strip = self._new_control_strip(preflight=False)
        self.hold_button = run_strip.buttons["hold"]  # older names: the Run tab's Feed hold / Resume
        self.resume_button = run_strip.buttons["resume"]
        run_page = side_by_side(program_col, overrides_col, run_strip, stretch=(1, 3, 3))

        # ---- Manual cut tab: the guarded manual cut beside the control strip (v4 Block 9)
        self.manual_cut_tab = ManualCutTab(
            tools=lambda: list(getattr(self, "tools", []) or []),
            current_tool=lambda: self.tool_name.currentText() if hasattr(self, "tool_name") else "",
            materials=lambda: self.material_store.names() if hasattr(self, "material_store") else [],
            current_material=self._stock_material_name,
            recommend=self._manual_cut_values,
            position=self._manual_cut_position,
            check=self._manual_cut_check,
            run=self.run_manual_cut,
        )
        self.manual_cut_tab.set_error_color(theme_color("error"))
        manual_page = side_by_side(self.manual_cut_tab, self._new_control_strip(preflight=False), stretch=(5, 2))

        self.connect_tab_index = tabs.addTab(self._scroll_wrap(connect_page), "Connect")
        self.preflight_tab_index = tabs.addTab(self._scroll_wrap(preflight_page), "Preflight")
        self._add_gated_tab(tabs, jog_page, "Jog")
        self._add_gated_tab(tabs, run_page, "Run")
        self._add_gated_tab(tabs, manual_page, "Manual cut")

        self.console_view = TerminalView(self.terminal_core)
        self.console_view.submitted.connect(lambda text: self._send_console_command(text, self.console_view))
        self.console_output = self.console_view.output
        self.console_input = self.console_view.input_line
        self.console_send_button = self.console_view.send_button
        self.terminal_core.log(
            "info", "Disconnected. Connect a GRBL-compatible controller to query status or send commands."
        )
        tabs.addTab(self.console_view, "Console")
        self._add_gated_tab(tabs, self._build_aux_usage_panel(), "Auxiliaries && usage")
        self._add_gated_tab(tabs, self._build_tool_table_panel(), "Tool table")

        self.machine_timer = QTimer(self)
        self.machine_timer.setInterval(100)
        self.machine_timer.timeout.connect(self._poll_machine)

        panel = QWidget()
        panel.setObjectName("machinePanel")  # v9 Block 4: compact buttons and fields (KILL is in its own dock)
        panel_layout = QVBoxLayout(panel)
        panel_layout.setContentsMargins(0, 0, 0, 0)
        panel_layout.setSpacing(4)
        panel_layout.addWidget(self.dro_widget)  # pinned above every tab
        panel_layout.addWidget(tabs, 1)
        self.machine_dock.setWidget(panel)
        mark_no_wheel_edits(panel)  # v6 Block 1: scrolling never changes a field that is not selected
        tabs.installEventFilter(self)  # keyboard machine control while the machine panel has focus
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.machine_dock)
        self.machine_dock.hide()
        self._refresh_machine_ports()
        self._refresh_machine_combo()
        self._set_machine_controls()

    def _new_jog_pad(self, preflight: bool) -> JogPad:
        """A jog pad wired to the one guarded jog path; ``preflight``: the Preflight tab's free jog."""
        pad = JogPad(
            go_to_zero=self.go_to_work_zero_xy,
            z_home=self.go_to_z_top,
            jog_cancel=self._jog_cancel,
            parse=lambda text: parse_length_to_mm(text, 25.4 if self.units.display is LengthUnit.INCHES else 1.0),
            inches=self.units.display is LengthUnit.INCHES,
        )
        pad.preflight = bool(preflight)
        pad.jog_callback = lambda moves, feed, p=pad: self._jog_moves(moves, feed, preflight=p.preflight, pad=p)
        pad.hold_callback = lambda axis, sign, feed, p=pad: self._jog_hold(axis, sign, feed, preflight=p.preflight, pad=p)
        for axis, on in self._jog_flips().items():
            pad.set_flip(axis, on)
        return pad

    @staticmethod
    def _pad_box(pad: JogPad, title: str) -> QGroupBox:
        box = QGroupBox(title)
        layout = QVBoxLayout(box)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addWidget(pad)
        layout.addStretch(1)
        return box

    def _new_control_strip(self, preflight: bool) -> MachineControlStrip:
        """The standard control strip (v9 Block 4): one per tab that moves the machine, refreshed together."""
        strip = MachineControlStrip({
            "home": self._home_machine,
            "unlock": self._unlock_machine,
            "reset": self._reset_machine_controller,
            "hold": lambda: self._send_realtime(b"!", "Feed hold"),
            "resume": self._resume_machine,
            "spindle_toggled": self._spindle_toggled,
            "set_speed": self._set_spindle_speed,
            "speed_edited": self._spindle_speed_edited,
            "laser_test": self._strip_laser_test,
        }, preflight=preflight)
        for key, button in strip.buttons.items():
            self.machine_action_copies.append((button, key))
        self.control_strips.append(strip)
        # read on demand when the spindle starts (the UI audit counts these as wired)
        self.spindle_direction_boxes = getattr(self, "spindle_direction_boxes", []) + [strip.direction]
        return strip

    def _resume_machine(self) -> None:
        if self.tool_change_waiting() is not None:
            self.resume_after_tool_change()  # v10 Block 5: refused until the new tool's Z is set
            return
        if self.single_block_waiting():
            self.single_block_next()  # v10 Block 7: Cycle start sends the next block
            return
        if getattr(self, "paused_job", None):
            self.resume_paused_job()
        else:
            self._send_realtime(b"~", "Cycle start")

    # ------------------------------------------------------------ bar feed / production (v2 Block 22)
    def _spindle_running(self) -> bool:
        status = getattr(self, "grbl_status", None)
        rpm = getattr(status, "spindle_rpm", None) if status is not None else None
        return bool((rpm or 0) > 0 or getattr(self, "_spindle_commanded_on", False))

    def open_chuck(self) -> bool:
        """Open the chuck by hand: refused while the spindle turns."""
        machine = getattr(self, "current_machine", None)
        if machine is None or self.grbl_controller is None:
            self.statusBar().showMessage("Connect the lathe first.", 3000)
            return False
        if self._spindle_running():
            self.terminal_core.log("error", "Chuck open refused: the spindle is turning. Stop it first (M5).")
            self.statusBar().showMessage("Stop the spindle before opening the chuck.", 5000)
            return False
        self.grbl_controller.send_line(machine.bar_feed.chuck_open)
        self.terminal_core.log("command", machine.bar_feed.chuck_open)
        return True

    def production_run_dialog(self) -> bool:
        count, ok = QInputDialog.getInt(self, "Production run", "Parts to make (0 = until the bar ends):", 0, 0, 100000)
        if not ok:
            return False
        try:
            program = self._build_full_gcode_program(self._gcode_settings())
        except ValueError as error:
            QMessageBox.warning(self, "Production run", str(error))
            return False
        return self.start_production_run(program.splitlines(), count)

    def start_production_run(self, program_lines: list[str], count: int = 0) -> bool:
        """Repeat a lathe program with a bar advance between parts until ``count`` parts (0 = until
        the bar ends); counted in the job report."""
        from basicam.bar_feed import ProductionRun, advance_lines

        machine = getattr(self, "current_machine", None)
        if machine is None or machine.bar_feed.kind == "none":
            QMessageBox.information(self, "Production run", "Set the machine's bar feed (puller or feeder) first.")
            return False
        if machine.bar_feed.parts_per_bar() == 0:
            QMessageBox.warning(self, "Production run", "No part fits in the bar after the remnant.")
            return False
        self.production = ProductionRun(machine.bar_feed, int(count))
        body = [l for l in program_lines if l.strip() not in ("M30", "M2")]
        self._production_cycle = body + advance_lines(machine.bar_feed)
        self.terminal_core.log("info", f"Production run: {self.production.target or 'until bar end'} parts, "
                                       f"{machine.bar_feed.parts_per_bar()} per bar.")
        return bool(self.start_program_stream(self._production_cycle, "Production run"))

    def _production_next(self) -> None:
        """After each completed cycle: count the part, then loop or finish with the job report."""
        run = getattr(self, "production", None)
        if run is None:
            return
        again = run.part_done()
        job = getattr(self, "job_usage", None) or JobUsage()
        job.items["parts_made"] = float(run.made)
        job.items["bar_used_mm"] = float(run.bar_used_mm())
        self.job_usage = job
        if again:
            QTimer.singleShot(0, lambda: self.start_program_stream(self._production_cycle, f"Production run · part {run.made + 1}", confirm=False))
            return
        self.terminal_core.log("info", f"Production run finished: {run.made} parts, bar used {run.bar_used_mm():.1f} mm, "
                                       f"remnant {run.remnant_mm():.1f} mm. " + " ".join(run.log))
        self.production = None

    # ------------------------------------------------------------ turning operations (v2 Block 21)
    LATHE_KINDS = ("Face", "Rough turn", "Finish turn", "Groove", "Part off", "Center drill", "Thread")

    def _lathe_threading(self) -> bool:
        from basicam.machine_types import controller_spec

        machine = getattr(self, "current_machine", None)
        return machine is not None and controller_spec(machine.controller).threading

    def _turning_profile(self, op) -> list:
        """Half profile [(z, r)] of the target sketch (lines on the XZ plane: X = z, Z = r)."""
        feat = next((f for f in self.sketch_workflow.features if op.target in (f.name, f.feature_id)), None)
        if feat is None:
            return []
        group = [f for f in self.sketch_workflow.features if (f.owner_sketch_id or "_") == (feat.owner_sketch_id or "_")
                 and f.kind in ("Line", "Curve") and not f.construction]
        points = []
        for f in group:
            for p in np.asarray(f.points, dtype=float):
                points.append((round(float(p[0]), 6), round(abs(float(p[2])), 6)))
        if not points:
            return []
        ordered = sorted(set(points), key=lambda c: (c[0], -c[1] if c[0] == min(points)[0] else c[1]))
        outline = [ordered[0]] + sorted(ordered[1:], key=lambda c: c[0])
        return outline

    def _turning_segments(self, op) -> list:
        from basicam import turning as tp
        from basicam.lathe_tools import nose_radius

        kind = str(op.kind)
        params = dict(getattr(op, "lathe", {}) or {})
        spec = getattr(self, "stock_spec", None)
        stock_r = float(spec.diameter) / 2.0 if spec is not None and spec.kind in ("bar", "tube") else 15.0
        z_end = float(spec.origin_x + spec.length) if spec is not None and spec.kind in ("bar", "tube") else 60.0
        tool = next((t for t in getattr(self, "tools", []) if t.name == op.tool), None)
        meta = {"op": op.name, "tool": op.tool}
        feed, rpm = float(op.feed_mm_min), int(op.rpm)
        profile = self._turning_profile(op)
        if kind == "Thread" and not self._lathe_threading():
            raise ValueError("Threading needs a controller with G76 (for example grblHAL in lathe mode).")
        if kind == "Face":
            z_face = max((z for z, _r in profile), default=z_end - float(op.depth_mm))
            return tp.facing(stock_r, z_end, z_face, float(op.stepdown_mm), feed, rpm, meta)
        if kind == "Center drill":
            z_face = max((z for z, _r in profile), default=z_end)
            return tp.drill_on_axis(z_face, float(op.depth_mm), float(op.peck_mm), feed, rpm, meta)
        if kind == "Groove":
            return tp.groove(float(params.get("z", z_end - 10.0)), stock_r, float(params.get("bottom_r", stock_r - op.depth_mm)),
                             float(params.get("width", 3.0)), float(getattr(tool, "groove_width_mm", 3.0) or 3.0), feed, rpm, meta)
        if kind == "Part off":
            return tp.part_off(float(params.get("z", min((z for z, _r in profile), default=0.0))), stock_r, 0.0, feed, rpm, meta)
        if not profile:
            return []
        if kind == "Rough turn":
            return tp.rough_turn(profile, stock_r, z_end, float(op.stepdown_mm), float(params.get("allowance", 0.3)), feed, rpm, meta)
        if kind == "Finish turn":
            return tp.finish_turn(profile, nose_radius(tool) if tool is not None else 0.4, feed, rpm, meta)
        return []

    def _lathe_station_lines(self, tools):
        """For controls that call every tool with its offset (T101): the station of each tool in the tool table, or its
        place in the job on a lathe without a turret, where it is changed by hand."""
        changer, table = self._tool_changer_and_table()
        order = [t for t in dict.fromkeys(tools) if t]

        def lines(tool: str, first: bool) -> list[str]:
            number = table.number_of(tool)
            if changer.automatic and number is None:
                raise ValueError(f"{tool} is not in the turret. Load it in the tool table first.")
            away = [] if first else ["M5", "G53 G0 X0", "G53 G0 Z0"]
            by_hand = [] if first or changer.automatic else [f"M0 (Change tool: {tool})"]
            return [*away, *by_hand, f"T{number or order.index(tool) + 1} M6"]

        return lines

    def _lathe_program(self, segments, ops) -> str:
        from basicam import turning as tp

        machine = self.current_machine
        device = machine.rotary_device()
        spec = getattr(self, "stock_spec", None)
        z_zero = float(spec.origin_x + spec.length) if spec is not None and spec.kind in ("bar", "tube") else 0.0
        threads = []
        for op in ops:
            if str(op.kind) == "Thread":
                params = dict(getattr(op, "lathe", {}) or {})
                threads.append({"pitch": float(params.get("pitch", 1.5)), "z_end": float(params.get("z_end", z_zero - 20.0)),
                                "depth": float(params.get("depth", 0.92)), "first_cut": float(params.get("first_cut", 0.1))})
        css = max((float((getattr(op, "lathe", {}) or {}).get("css_m_min", 0.0)) for op in ops), default=0.0)
        style = FORMATS.get(str((machine.post or {}).get("dialect") or "grbl"))
        header, footer = lathe_lines(machine.post)
        return tp.compile_lathe(
            segments, header=header, footer=footer, name=self._post_name(),
            tool_lines=self._lathe_station_lines([op.tool for op in ops]) if style is not None and (style.lathe or {}).get("tool") else None,
            diameter_mode=bool(machine.diameter_mode), z_zero=z_zero, css_m_min=css,
            max_rpm=float(device.max_rpm if device is not None else machine.spindle_max_rpm),
            controller_threading=self._lathe_threading(), manual_speed=device is not None and device.speed_control == "manual",
            threads=threads, controller=machine.controller,
        )

    # ------------------------------------------------------------ turning setup (v2 Block 20)
    def turning_setup_dialog(self) -> bool:
        from basicam.turning_setup import TurningSetup

        current = TurningSetup.from_dict(getattr(self.active_setup, "turning", None))
        dialog = QDialog(self)
        dialog.setWindowTitle("Turning setup")
        make_working_window(dialog)
        form = QFormLayout(dialog)

        def spin(value, lo=-10000.0, hi=10000.0, suffix=" mm"):
            box = QDoubleSpinBox()
            box.setRange(lo, hi)
            box.setDecimals(3)
            box.setSuffix(suffix)
            box.setValue(float(value))
            return box

        diameter, length, stick = spin(current.stock_diameter_mm, 0.1), spin(current.stock_length_mm, 0.1), spin(current.stick_out_mm, 0.1)
        ev, ew = spin(current.eccentric_mm[0]), spin(current.eccentric_mm[1])
        ev.setToolTip("Off-center turning: how far the turning axis sits from the stock's own center.")
        jaws = QSpinBox()
        jaws.setRange(0, 12)
        jaws.setValue(current.jaw_count)
        grip = spin(current.grip_diameter_mm, 0.1)
        jaw_w, jaw_h = spin(current.jaw_width_mm, 0.1), spin(current.jaw_height_mm, 0.1)
        inside = QCheckBox("Grip from the inside (a bore)")
        inside.setChecked(current.inside_clamp)
        for label, widget in (("Stock diameter", diameter), ("Stock length", length), ("Stick-out from the jaws", stick),
                              ("Off-center Y", ev), ("Off-center Z", ew), ("Jaws", jaws), ("Gripping diameter", grip),
                              ("Jaw width", jaw_w), ("Jaw height", jaw_h)):
            form.addRow(label, widget)
        form.addRow("", inside)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return False
        current.stock_diameter_mm, current.stock_length_mm, current.stick_out_mm = diameter.value(), length.value(), stick.value()
        current.eccentric_mm = (ev.value(), ew.value())
        current.jaw_count, current.grip_diameter_mm = jaws.value(), grip.value()
        current.jaw_width_mm, current.jaw_height_mm, current.inside_clamp = jaw_w.value(), jaw_h.value(), inside.isChecked()
        return self.apply_turning_setup(current) is not None

    def apply_turning_setup(self, turning, part_index: int | None = None):
        """Put the picked axis on the spindle line, set the bar stock (off-centre if asked) and the
        jaw arrangement; refused when the stock and offset do not turn inside the throw."""
        from basicam.turning_setup import axis_from_cylinder, longest_axis, placement_matrix, throw_problems

        device = self.ensure_rotary_device()
        if device is None:
            return None
        problems = throw_problems(turning.stock_diameter_mm, turning.eccentric_mm, device.throw_mm,
                                  device.clamp_min_mm, device.clamp_max_mm)
        if problems:
            message = " ".join(problems)
            self.terminal_core.log("error", f"Turning setup refused: {message}")
            QMessageBox.warning(self, "Turning setup", message)
            return None
        targets = [i for i, p in enumerate(self.parts) if p.role is not PartRole.STOCK and p.mesh is not None and p.mesh.n_points]
        if part_index is None and not targets:
            QMessageBox.information(self, "Turning setup", "Import the part to turn first.")
            return None
        index = part_index if part_index is not None else (sorted(self.selected_features)[0][0] if self.selected_features else targets[0])
        part = self.parts[index]
        if self.selected_features and any(p == index for p, _f in self.selected_features):
            mesh = part.mesh.compute_normals(cell_normals=True, point_normals=False)
            ids = np.asarray(mesh.cell_data.get("feature_id", np.arange(mesh.n_cells)))
            cells = np.isin(ids, [f for p, f in self.selected_features if p == index])
            point, direction = axis_from_cylinder(mesh.cell_centers().points[cells], np.asarray(mesh.cell_data["Normals"])[cells])
        else:
            point, direction = longest_axis(part.mesh.bounds)
        along = (np.asarray(part.mesh.points) - point) @ (direction / np.linalg.norm(direction))
        part_length = float(along.max() - along.min())
        matrix = placement_matrix(point, direction, float(along.min()))
        matrix[0, 3] += turning.stick_out_mm - part_length  # the far end sits at the stick-out
        self._push_history("Turning setup")
        moved = transform_part(part, matrix)
        part.mesh, part.edge_mesh = moved.mesh, moved.edge_mesh
        part.brep_shape, part.solid_shape = moved.brep_shape, moved.solid_shape
        turning.axis_point, turning.axis_direction = tuple(map(float, point)), tuple(map(float, direction))
        device.clamp_diameter_mm = turning.grip_diameter_mm
        device.jaw_width_mm, device.jaw_height_mm, device.inside_clamp = turning.jaw_width_mm, turning.jaw_height_mm, turning.inside_clamp
        if turning.jaw_count in (3, 4, 6) and device.mount.endswith("chuck"):
            device.mount = {3: "3-jaw chuck", 4: "4-jaw independent chuck", 6: "6-jaw chuck"}[turning.jaw_count]
        ev, ew = turning.eccentric_mm
        radius = turning.stock_diameter_mm / 2.0
        self.apply_stock_spec(StockSpec(kind="bar", length=turning.stock_length_mm, diameter=turning.stock_diameter_mm,
                                        origin_x=turning.stick_out_mm - turning.stock_length_mm,
                                        origin_y=ev - radius, origin_z=ew - radius, material=self.stock_material.currentText()))
        self.active_setup.turning = turning.to_dict()
        if math.hypot(ev, ew) > 1e-9:
            from basicam.turning_setup import jaw_offsets

            offsets = jaw_offsets(turning.eccentric_mm, device.jaw_angles())
            self.terminal_core.log("info", "Off-center turning - jaw adjustments: " + ", ".join(f"jaw {i + 1} {o:+.3f} mm" for i, o in enumerate(offsets)))
        self._turning_side_view = True
        self._refresh_scene(reset_camera=False)
        return turning

    def show_turning_side_view(self, on: bool = True) -> None:
        self._turning_side_view = bool(on)
        if on:
            self.plotter.view_xz()
            self.plotter.camera.SetParallelProjection(True)
        self._refresh_scene(reset_camera=False)

    def _draw_turning_side_view(self) -> None:
        """Side view: jaw profile and chuck face in red, the centre axis dashed."""
        if not getattr(self, "_turning_side_view", False):
            return
        machine = getattr(self, "current_machine", None)
        device = machine.rotary_device() if machine is not None else None
        if device is None:
            return
        from basicam.machine_bodies import lathe_bodies

        segments = []
        for body in lathe_bodies(device):
            coords = list(body.polygon.exterior.coords)
            for sign in (1.0, -1.0):  # both sides of the axis
                for (z0, r0), (z1, r1) in zip(coords[:-1], coords[1:]):
                    segments.append(((z0, 0.0, sign * r0), (z1, 0.0, sign * r1)))
        if segments:
            lines = pv.PolyData()
            lines.points = np.array([p for seg in segments for p in seg], dtype=float)
            lines.lines = np.hstack([[2, 2 * i, 2 * i + 1] for i in range(len(segments))])
            self.plotter.add_mesh(lines, color=theme_color("keepout"), line_width=2.5, name="turning-keepout", pickable=False)
        spec = getattr(self, "stock_spec", None)
        reach = float(spec.length) if spec is not None else 100.0
        axis = self._dashed(pv.lines_from_points(np.array([[-device.body_length_mm, 0.0, 0.0], [reach + 20.0, 0.0, 0.0]])))
        self.plotter.add_mesh(axis, color=theme_color("reference"), line_width=1.5, name="turning-axis", pickable=False)

    def convert_part_silhouette(self, part_index: int | None = None) -> list:
        """The part's revolved silhouette as a fully defined half-profile sketch on the XZ plane."""
        from basicam.sketch_tools import EditResult, NewEntity, fully_define
        from basicam.turning_setup import half_profile

        targets = [i for i, p in enumerate(self.parts) if p.role is not PartRole.STOCK and p.mesh is not None and p.mesh.n_points]
        if not targets:
            return []
        index = part_index if part_index is not None else targets[0]
        profile = half_profile(self.parts[index].mesh)
        manager = self.sketch_workflow
        if not self.sketch_mode.isChecked():
            self.work_plane.setCurrentText("XZ plane")
            self.sketch_mode.setChecked(True)
        self.set_work_plane("XZ plane")
        result = EditResult()
        for i, ((x0, r0), (x1, r1)) in enumerate(zip(profile[:-1], profile[1:])):
            result.add.append(NewEntity("Line", np.array([[x0, 0.0, r0], [x1, 0.0, r1]])))
            if i:
                result.relations.append(Relation("coincident", [(f"new:{i - 1}", 1), (f"new:{i}", 0)]))
        created = self._apply_edit(result, "Convert part silhouette")
        relations, dims = fully_define(created, [r for r in manager.relations if set(r.entity_ids()) & {f.feature_id for f in created}])
        for owner, dim in dims:
            feat = manager.get_feature(owner)
            if feat is not None:
                feat.dimensions.append(dim)
        manager.relations.extend(relations)
        self._refresh_sketch_tree()
        self._refresh_scene(reset_camera=False)
        return created

    # ------------------------------------------------------------ lathe bodies (v2 Block 19)
    def _is_lathe(self) -> bool:
        machine = getattr(self, "current_machine", None)
        return machine is not None and (machine.process in ("lathe", "mill_turn", "laser_lathe") or machine.layout.startswith("lathe"))

    def lathe_violations(self, segments) -> list:
        """Tool / holder / turret against chuck, jaws, collet, tailstock and steady rest, and the
        holder against the stock, for lathe segments (x = radius, z from the chuck face)."""
        from basicam.machine_bodies import LatheTool, check_lathe_moves, segments_to_moves, stock_profile

        machine = getattr(self, "current_machine", None)
        device = machine.rotary_device() if machine is not None else None
        if device is None:
            return []
        lathe_segments = [s for s in segments if (s.metadata or {}).get("lathe")]
        if not lathe_segments:
            return []
        tools = {t.name: LatheTool.from_tool(t) for t in getattr(self, "tools", [])}
        spec = getattr(self, "stock_spec", None)
        stock = None
        if spec is not None and spec.kind in ("bar", "tube"):
            stick = float(getattr(spec, "length", 50.0))
            stock = stock_profile(spec.diameter, stick, spec.diameter - 2 * spec.wall if spec.kind == "tube" else 0.0)
        return check_lathe_moves(device, segments_to_moves(lathe_segments), tools, stock)

    # ------------------------------------------------------------ 3+2 positional (v2 Block 18)
    def orient_setup_to_face(self, normal=None) -> dict | None:
        """Orient the active setup so the tool is normal to the picked face (or a given vector):
        the rotary angles come from the machine's inverse kinematics; unreachable faces are refused."""
        from basicam.kinematics import KinematicSetup, inverse

        machine = getattr(self, "current_machine", None)
        if machine is None or machine.layout not in ("table_table5", "head_table5", "gantry3_rotary"):
            QMessageBox.information(self, "3+2", "Choose a 5-axis (or 4th-axis) machine first.")
            return None
        if normal is None:
            if not self.selected_features:
                QMessageBox.information(self, "3+2", "Select the face the tool should be normal to.")
                return None
            part_index = sorted(self.selected_features)[0][0]
            ids = [f for p, f in self.selected_features if p == part_index]
            mesh = self.parts[part_index].mesh.compute_normals(cell_normals=True, point_normals=False)
            fids = np.asarray(mesh.cell_data.get("feature_id", np.arange(mesh.n_cells)))
            cells = np.isin(fids, ids)
            normal = np.asarray(mesh.cell_data["Normals"])[cells].mean(axis=0)
        normal = np.asarray(normal, dtype=float)
        normal = normal / max(float(np.linalg.norm(normal)), 1e-12)
        joints = inverse(KinematicSetup.of(machine), np.zeros(3), normal)
        angles = {k: v for k, v in joints.items() if k in ("A", "B", "C")}
        problems = self._rotary_limit_problems(machine, angles)
        if problems:
            message = "This face cannot be reached: " + "; ".join(problems)
            self.terminal_core.log("error", message)
            QMessageBox.warning(self, "3+2", message)
            return None
        self._push_history("Orient setup (3+2)")
        self.active_setup.tool_orientation = tuple(float(v) for v in normal)
        self.active_setup.rotary_angles = angles
        self.terminal_core.log("info", f"{self.active_setup.name}: tool normal to the face, " + ", ".join(f"{k} {v:.3f}°" for k, v in angles.items()))
        return angles

    @staticmethod
    def _rotary_limit_problems(machine, angles: dict) -> list[str]:
        specs = {a.name: a for a in machine.axis_specs()}
        out = []
        for name, value in angles.items():
            spec = specs.get(name)
            if spec is None:
                out.append(f"the machine has no {name} axis")
            elif spec.kind == "rotary" and not spec.continuous and not (spec.minimum - 1e-9 <= value <= spec.maximum + 1e-9):
                out.append(f"{name} {value:.2f}° is outside {spec.minimum:g}° to {spec.maximum:g}°")
        return out

    def _positional_segments(self, setup, segments) -> list:
        """3+2: passes made in the tilted frame -> machine coordinates computed here (no G68.2),
        after a guarded rotary positioning move."""
        from basicam.cam_dynamics_post import ToolpathSegment
        from basicam.kinematics import KinematicSetup, orient_points
        from basicam.motion_guard import blocking, check_joint_move

        normal = getattr(setup, "tool_orientation", None)
        machine = getattr(self, "current_machine", None)
        if not normal or machine is None or not segments:
            return segments
        kin = KinematicSetup.of(machine)
        points = [s.start for s in segments] + [segments[-1].end]
        joints, angles = orient_points(kin, points, normal, getattr(setup, "origin_mm", (0.0, 0.0, 0.0)))
        problems = self._rotary_limit_problems(machine, angles)
        if problems:
            raise ValueError("3+2 setup unreachable: " + "; ".join(problems))
        known = self.motion_guard.work_offset_known()
        wco = self.motion_guard.work_offset() if known else (0.0, 0.0, 0.0)
        first = joints[0]
        start = {k: (first.get(k, 0.0) + wco["XYZ".index(k)] if k in "XYZ" else 0.0) for k in first}
        target = {k: (first[k] + wco["XYZ".index(k)] if k in "XYZ" else first[k]) for k in first}
        violations = check_joint_move(machine, self.motion_guard.tool(), start, target)
        if not known:
            violations = [v for v in violations if v.axis in angles]
        if blocking(violations):
            raise ValueError("3+2 positioning refused:\n" + "\n".join(v.text() for v in violations[:5]))
        out = [ToolpathSegment("rapid", (first["X"], first["Y"], first["Z"]), (first["X"], first["Y"], first["Z"]), 0.0, 0,
                               {**(segments[0].metadata or {}), "rotary": dict(angles), "position_3p2": True})]
        for seg, a, b in zip(segments, joints[:-1], joints[1:]):
            out.append(ToolpathSegment(seg.kind, (a["X"], a["Y"], a["Z"]), (b["X"], b["Y"], b["Z"]), seg.feed_mm_min, seg.rpm,
                                       dict(seg.metadata or {}, rotary=dict(angles))))
        return out

    # ------------------------------------------------------------ rotary work (v2 Block 17)
    def set_rotary_index(self, angle: float | None = None) -> bool:
        """Indexed (3+1): the active setup's rotary angle; the program indexes before its passes."""
        if angle is None:
            angle, ok = QInputDialog.getDouble(self, "Rotary index", "Rotary angle for this setup (degrees):",
                                               float(getattr(self.active_setup, "rotary_index_deg", 0.0)), -3600.0, 3600.0, 3)
            if not ok:
                return False
        self._push_history("Rotary index")
        self.active_setup.rotary_index_deg = float(angle)
        self._mark_dirty()
        self.terminal_core.log("info", f"{self.active_setup.name}: rotary index {float(angle):g}°.")
        return True

    def _rotary_letter(self) -> str:
        machine = getattr(self, "current_machine", None)
        if machine is None:
            return "A"
        device = machine.rotary_device()
        if device is not None:
            return device.axis
        names = [n for n in machine.axis_names() if n in ("A", "B", "C")]
        return names[0] if names else "A"

    def _rotary_operation_segments(self, op, setup, segments) -> list:
        """Wrap onto round stock, or turn an indexed setup into machine coordinates."""
        from basicam.kinematics import KinematicSetup
        from basicam.motion_guard import blocking, check_joint_move
        from basicam.wrapping import index_segments, wrap_segments

        machine = getattr(self, "current_machine", None)
        letter = self._rotary_letter()
        if bool(getattr(op, "wrap", False)) or (getattr(setup, "work_type", "") == "round" and str(op.kind) in ("Engrave", "Etch", "Trace", "Profile")):
            spec = getattr(self, "stock_spec", None)
            device = machine.rotary_device() if machine is not None else None
            radius = float(spec.diameter) / 2.0 if spec is not None and spec.kind in ("bar", "tube") else (
                float(device.clamp_diameter_mm) / 2.0 if device is not None else 10.0)
            centre = device.centre_mm if device is not None else (0.0, 0.0, 0.0)
            return wrap_segments(segments, radius, letter, (centre[1], centre[2]))
        angle = float(getattr(setup, "rotary_index_deg", 0.0) or 0.0)
        if abs(angle) > 1e-9 and machine is not None:
            safe_z = float(getattr(setup, "safe_z_mm", 5.0)) + 10.0
            moved = index_segments(segments, angle, KinematicSetup.of(machine), letter, safe_z)
            first = moved[0].end
            known = self.motion_guard.work_offset_known()
            wco = self.motion_guard.work_offset() if known else (0.0, 0.0, 0.0)
            start = {"X": first[0] + wco[0], "Y": first[1] + wco[1], "Z": first[2] + wco[2], letter: 0.0}
            violations = check_joint_move(machine, self.motion_guard.tool(), start, dict(start, **{letter: angle}))
            if not known:  # machine limits need the work offset: checked again before streaming
                violations = [v for v in violations if v.axis == letter]
            if blocking(violations):
                raise ValueError("Index move refused:\n" + "\n".join(v.text() for v in violations[:5]))
            return moved
        return segments

    # ------------------------------------------------------------ nesting (v2 Block 16)
    def _nest_settings(self):
        from basicam.nesting import NestSettings

        spec = getattr(self, "stock_spec", None)
        length, width, margin, origin = 1220.0, 2440.0, 5.0, (0.0, 0.0)
        if spec is not None and spec.is_flat:
            length, width, margin, origin = spec.length, spec.width, max(spec.margin, 0.0), (spec.origin_x, spec.origin_y)
        machine = getattr(self, "current_machine", None)
        spacing_default = 0.4
        if machine is not None and machine.process in ("laser", "plasma", "waterjet", "wire_edm"):
            from basicam.process_params import CutChart

            thickness = float(spec.thickness) if spec is not None else 3.0
            spacing_default = CutChart(self.settings).lookup(machine.process, self.stock_material.currentText(), thickness).part_spacing()
        try:
            spacing = float(self.settings.value("nest/spacing_mm", 0.0) or 0.0) or spacing_default
        except (TypeError, ValueError):
            spacing = spacing_default
        allow = bool(self.settings.value("nest/allow_rotation", False, type=bool))
        return NestSettings(sheet_length=length, sheet_width=width, margin=margin, spacing=spacing,
                            allow_rotation=allow, rotation_steps=int(self.settings.value("nest/rotation_steps", 4) or 4),
                            origin=origin)

    def nest_parts_with_dialog(self, parts: list | None = None):
        """Ask spacing and rotation for this nest (rotation off by default), then nest."""
        settings = self._nest_settings()
        dialog = QDialog(self)
        dialog.setWindowTitle("Nest parts")
        make_working_window(dialog)
        form = QFormLayout(dialog)
        spacing = QDoubleSpinBox()
        spacing.setRange(0.0, 100.0)
        spacing.setDecimals(3)
        spacing.setSuffix(" mm")
        spacing.setValue(settings.spacing)
        spacing.setToolTip("Gap between nested parts; defaults to twice the kerf / beam / jet width.")
        form.addRow("Spacing", spacing)
        rotate = QCheckBox("Allow rotation to fit more parts")
        rotate.setChecked(settings.allow_rotation)
        form.addRow("", rotate)
        steps = QSpinBox()
        steps.setRange(1, 72)
        steps.setValue(settings.rotation_steps)
        steps.setToolTip("4 = 0/90/180/270 degrees; more steps = finer free rotation.")
        form.addRow("Rotation steps", steps)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        settings.spacing = float(spacing.value())
        settings.allow_rotation = rotate.isChecked()
        settings.rotation_steps = int(steps.value())
        self.settings.setValue("nest/allow_rotation", settings.allow_rotation)
        self.settings.setValue("nest/rotation_steps", settings.rotation_steps)
        return self.nest_parts(parts, settings)

    def nest_parts(self, parts: list | None = None, settings=None):
        """Nest parts on sheet / plate stock (one undo step). Different materials or thicknesses
        go on separate stocks; extra quantities are added as copies."""
        from basicam.nesting import NestItem, footprint_of_mesh, nest_groups, placement_matrix
        from basicam.stock import StockSpec, build_stock_mesh

        targets = [p for p in (parts or self.parts) if p.role is not PartRole.STOCK and p.mesh is not None and p.mesh.n_cells]
        if not targets:
            self.statusBar().showMessage("Nothing to nest: import parts first.", 3000)
            return None
        settings = settings or self._nest_settings()
        default_material = self.stock_material.currentText()
        footprints, items = {}, []
        for index, part in enumerate(targets):
            key = f"{index}"
            footprints[key] = footprint_of_mesh(part.mesh)
            group = f"{part.material or default_material} · {part.thickness_mm or float(part.mesh.bounds[5] - part.mesh.bounds[4]):.3f} mm"
            items.append(NestItem(key, footprints[key], max(1, int(part.quantity or 1)), bool(part.allow_rotation), False, group))
        results = nest_groups(items, settings)
        self._push_history("Nest parts")
        lines = []
        sheet_offset = 0
        gap = 50.0
        for result in results:
            for placement in result.placements:
                part = targets[int(placement.key)]
                matrix = placement_matrix(footprints[placement.key], placement)
                matrix[0, 3] += (sheet_offset + placement.sheet) * (settings.sheet_length + gap)
                if placement.copy > 0:
                    clone = PartModel(f"{part.name} ({placement.copy + 1})", part.mesh, part.source_path, imported=True,
                                      brep_shape=part.brep_shape, solid_shape=part.solid_shape, edge_mesh=part.edge_mesh,
                                      native_brep=part.native_brep, role=part.role)
                    clone.material, clone.thickness_mm = part.material, part.thickness_mm
                    self.parts.append(clone)
                    part = clone
                moved = transform_part(part, matrix)
                part.mesh, part.edge_mesh = moved.mesh, moved.edge_mesh
                part.brep_shape, part.solid_shape = moved.brep_shape, moved.solid_shape
            for sheet in range(result.sheets):
                spec = StockSpec(kind="sheet", length=settings.sheet_length, width=settings.sheet_width,
                                 thickness=float(getattr(self.stock_spec, "thickness", 3.0) if getattr(self, "stock_spec", None) else 3.0),
                                 material=result.group.split(" · ")[0], margin=settings.margin,
                                 origin_x=settings.origin[0] + (sheet_offset + sheet) * (settings.sheet_length + gap),
                                 origin_y=settings.origin[1], top_at_z0=self._sheet_top_at_z0())
                if sheet_offset + sheet > 0:
                    stock = PartModel(f"Stock · sheet {sheet_offset + sheet + 1}", build_stock_mesh(spec))
                    stock.role = PartRole.STOCK
                    self.parts.append(stock)
            util = ", ".join(f"{u * 100.0:.1f}%" for u in result.utilisation)
            lines.append(f"{result.group}: {len(result.placements)} placed on {result.sheets} sheet(s) ({util})"
                         + (f"; {len(result.unplaced)} did not fit" if result.unplaced else ""))
            sheet_offset += result.sheets
        self.nest_results = results
        self._refresh_parts()
        self._refresh_scene(reset_camera=False)
        summary = "\n".join(lines)
        self.terminal_core.log("info", "Nesting: " + summary.replace("\n", " | "))
        QMessageBox.information(self, "Nesting", summary)
        return results

    # ------------------------------------------------------------ job type (v2 Block 15)
    def _maybe_ask_job_type(self, op_kind: str | None = None) -> str | None:
        from basicam.job_type import needs_prompt

        machine = getattr(self, "current_machine", None)
        process = machine.process if machine is not None else "mill"
        setup = self.active_setup
        if not needs_prompt(process, op_kind, getattr(setup, "work_type", "")):
            return getattr(setup, "work_type", "") or None
        return self.ask_job_type()

    def ask_job_type(self, answer: str | None = None) -> str | None:
        """What is the work? Flat, Round or On a 3D object; then supply what is missing."""
        from basicam.job_type import WORK_TYPES

        if answer is None:
            dialog = QDialog(self)
            dialog.setWindowTitle("What is the work?")
            layout = QVBoxLayout(dialog)
            layout.addWidget(QLabel("What is this job cut or engraved on?"))
            chosen = {"value": None}
            for key, label in WORK_TYPES.items():
                button = QPushButton(label)
                button.clicked.connect(lambda _c=False, k=key: (chosen.update(value=k), dialog.accept()))
                layout.addWidget(button)
            if dialog.exec() != QDialog.DialogCode.Accepted or chosen["value"] is None:
                return None
            answer = chosen["value"]
        setup = self.active_setup
        setup.work_type = answer
        self._mark_dirty()
        if answer == "flat":
            spec = getattr(self, "stock_spec", None)
            if spec is None or not spec.is_flat:
                thickness = float(self._stock_dims_mm().get("Z", 3.0))
                self.apply_stock_spec(StockSpec(kind="sheet", length=600.0, width=400.0, thickness=thickness,
                                                material=self.stock_material.currentText()))
                self.define_stock()  # confirm / edit the sheet or plate
        elif answer == "round":
            device = self.ensure_rotary_device()
            if device is None:
                self.terminal_core.log("warning", "Round work needs a rotary device; set it up under Machines > Rotary axis setup.")
            spec = getattr(self, "stock_spec", None)
            if spec is None or spec.kind not in ("bar", "tube"):
                diameter = float(device.clamp_diameter_mm) if device is not None else 25.0
                self.apply_stock_spec(StockSpec(kind="bar", length=100.0, diameter=diameter, material=self.stock_material.currentText()))
        elif answer == "surface":
            if self.selected_features:
                part_index = sorted(self.selected_features)[0][0]
                setup.work_surface = {"part": part_index, "features": sorted(f for p, f in self.selected_features if p == part_index)}
            else:
                self.terminal_core.log("info", "On a 3D object: select the surface in the view, then choose the work type again.")
        self.terminal_core.log("info", f"Work type: {WORK_TYPES.get(answer, answer)}.")
        return answer

    def _surface_height_function(self, setup):
        """height_at(x, y) of the setup's selected surface (ray cast from above), or None."""
        info = getattr(setup, "work_surface", None) or {}
        if "part" not in info:
            return None
        mesh = self._surface_mesh_for(int(info["part"]), list(info.get("features", [])))
        if mesh is None or mesh.n_points == 0:
            return None
        top = float(mesh.bounds[5]) + 10.0
        bottom = float(mesh.bounds[4]) - 10.0

        def height_at(x: float, y: float):
            points, _ids = mesh.ray_trace((x, y, top), (x, y, bottom), first_point=True)
            return float(points[2]) if len(points) else None

        return height_at

    # ------------------------------------------------------------ rotary devices (v2 Block 14)
    def ensure_rotary_device(self):
        """The active machine's rotary device; opens the rotary setup when it has none."""
        machine = getattr(self, "current_machine", None)
        if machine is None:
            QMessageBox.information(self, "Rotary axis", "Choose a machine first (Tools > Tool inventory > Machines).")
            return None
        device = machine.rotary_device()
        if device is not None:
            return device
        dialog = RotaryDeviceDialog(None, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        machine.rotary_devices.append(dialog.device)
        machine.active_rotary = len(machine.rotary_devices) - 1
        if hasattr(self, "machine_store"):
            self.machine_store.save(machine)
        self.terminal_core.log("info", f"Rotary device '{dialog.device.name}' added to {machine.name}.")
        self._refresh_scene(reset_camera=False)
        return dialog.device

    def _draw_rotary_device(self) -> None:
        """Chuck / collet / rollers / tailstock of the active rotary device, in the keep-out colour."""
        machine = getattr(self, "current_machine", None)
        device = machine.rotary_device() if machine is not None else None
        if device is None or not bool(self.settings.value("view/rotary_device", True, type=bool)):
            return
        from basicam.rotary_devices import body_meshes

        for index, (name, mesh) in enumerate(body_meshes(device)):
            keepout = name.startswith(("Jaw", "Chuck", "Collet", "Tailstock", "Steady"))
            self.plotter.add_mesh(
                mesh, color=theme_color("keepout") if keepout else theme_color("reference"), opacity=0.55,
                name=f"rotary-body-{index}", pickable=False,
            )

    # ------------------------------------------------------------ 2D cutting (v2 Block 13)
    def _process_params_for(self, op):
        from basicam.process_params import CutChart, ProcessParams

        machine = getattr(self, "current_machine", None)
        process = machine.process if machine is not None else "laser"
        if getattr(op, "process_params", None):
            params = ProcessParams.from_dict(op.process_params)
            params.process = process if process in ("laser", "plasma", "waterjet", "wire_edm") else params.process
            return params
        thickness = float(self.stock_spec.thickness) if getattr(self, "stock_spec", None) is not None else float(op.depth_mm)
        return CutChart(self.settings).lookup(process, self.stock_material.currentText(), thickness)

    def _beam_commands(self, params) -> tuple[list[str], list[str]]:
        if params.process == "laser":
            power = int(round(10.0 * max(0.0, min(100.0, params.power_pct))))  # GRBL S0-1000 ($30=1000)
            return ([f"{'M4' if params.dynamic_power else 'M3'} S{power}"], ["M5"])
        if params.process in ("plasma", "waterjet"):
            return (["M3"], ["M5"])
        return ([], [])  # wire EDM: the wire runs for the whole program

    def _stock_polygon_xy(self):
        from shapely.geometry import box

        spec = getattr(self, "stock_spec", None)
        if spec is not None:
            sx, sy, _sz = spec.size()
            return box(spec.origin_x, spec.origin_y, spec.origin_x + sx, spec.origin_y + sy)
        mesh = getattr(self, "stock_mesh", None)
        if mesh is not None and mesh.n_points:
            b = mesh.bounds
            return box(b[0], b[2], b[1], b[3])
        return None

    def _cut_operation_segments(self, op) -> list:
        """Laser / plasma / waterjet / wire EDM cut of the target's sketch: kerf compensation,
        safe leads, tabs or micro-joints, pierces off the contour, inside-first cut order,
        optional flash cutting; the beam is never on during a rapid or outside the stock."""
        from shapely.geometry import Polygon

        from basicam.contours import build_contours
        from basicam.cut_features import (
            beam_violations, compensate, cut_segments, flash_rows, order_cuts, plan_leads, tab_intervals, taper_kerf,
        )

        feat = next((f for f in self.sketch_workflow.features if op.target in (f.name, f.feature_id)), None)
        if feat is None or feat.has_error or feat.state != "defined":
            return []
        group = [f for f in self.sketch_workflow.features if (f.owner_sketch_id or "_") == (feat.owner_sketch_id or "_") and not f.has_error]
        contours = build_contours(group)

        def xy(coords):
            return [(x, y) for x, y, _z in contours.to_world(coords)]

        targets = text_regions(feat, contours.plane) if is_text(feat) else contours.regions  # v12: the letters only
        if is_text(feat) and not targets:
            raise ValueError(f"{feat.name}: a single-line font has no outline to cut. Use Engrave.")
        regions = [Polygon(xy(r.exterior.coords), [xy(i.coords) for i in r.interiors]) for r in targets]
        # nested faces from polygonize: a hole's own face is not a separate part
        parts = [r for r in regions if not any(o is not r and o.contains(r.representative_point()) and o.area > r.area for o in regions)]
        params = self._process_params_for(op)
        kerf = taper_kerf(params.effective_kerf, params.thickness_mm, params.taper_deg, params.good_side)
        outlines = [Polygon(p.exterior) for p in parts]
        sequence = order_cuts([(list(p.exterior.coords), [list(i.coords) for i in p.interiors]) for p in parts])
        machine = getattr(self, "current_machine", None)
        flash = bool(params.flash_cut and params.process == "laser" and machine is not None and machine.fast_beam_gating)
        plans, tabs, problems = [], {}, []
        flash_features = []
        stock_area = self._stock_polygon_xy()
        for part_index, role, ring in sequence:
            is_hole = role == "inner"
            if flash and is_hole:
                flash_features.append(ring)
                continue
            path = compensate(ring, is_hole, kerf)
            if not path:
                problems.append(f"A contour of part {part_index + 1} is smaller than the kerf.")
                continue
            neighbours = [o for i, o in enumerate(outlines) if i != part_index]
            own = [Polygon(r) for r in [list(parts[part_index].exterior.coords)] + [list(i.coords) for i in parts[part_index].interiors] if r != ring]
            plan = plan_leads(path, is_hole, kerf, params.lead_type, params.lead_in_mm, params.lead_out_mm, params.overcut_mm,
                              neighbours=neighbours, own_features=own, safety=params.lead_safety_mm,
                              within=stock_area)
            if not plan.ok:
                x, y = plan.location
                problems.append(f"{plan.message} At X{x:.3f} Y{y:.3f}.")
                continue
            if role == "outer" and (params.tab_count > 0 or params.tab_spacing_mm > 0):
                tabs[len(plans)] = tab_intervals(plan.ring, params.tab_width(), params.tab_count, params.tab_spacing_mm, keep_clear=[plan.ring[0]])
            plans.append(plan)
        if flash_features:
            rows, flagged = flash_rows(flash_features, params.feed_mm_min, machine.min_gate_s if machine else 0.002)
            for f in flagged:
                c = Polygon(f).centroid
                self.terminal_core.log("warning", f"Flash cut: feature at X{c.x:.3f} Y{c.y:.3f} is too small or too close to gate reliably.")
            from basicam.cut_features import LeadPlan

            flash_plans = [LeadPlan(compensate(f, True, kerf)) for row in rows for f in row.features]
            plans = [p for p in flash_plans if len(p.ring) >= 2] + plans
        if problems:
            raise ValueError("Cut not generated:\n" + "\n".join(problems))
        beam_on, beam_off = self._beam_commands(params)
        top = float(self.stock_spec.thickness) if getattr(self, "stock_spec", None) is not None and not self._sheet_top_at_z0() else 0.0
        segments = cut_segments(plans, params, beam_on, beam_off, z_top=top, safe_z=top + 5.0, tabs=tabs,
                                op_meta={"op": op.name, "tool": op.tool}, flash=False)
        if flash and flash_features:
            segments = cut_segments(plans[: len(flash_plans)], params, beam_on, beam_off, z_top=top, safe_z=top + 5.0,
                                    op_meta={"op": op.name, "tool": op.tool}, flash=True) + cut_segments(
                plans[len(flash_plans):], params, beam_on, beam_off, z_top=top, safe_z=top + 5.0, tabs=tabs,
                op_meta={"op": op.name, "tool": op.tool})
        unsafe = beam_violations(segments, self._stock_polygon_xy())
        if unsafe:
            raise ValueError("Cut refused (beam safety):\n" + "\n".join(unsafe[:10]))
        return segments

    def test_fire(self) -> bool:
        """Laser Test fire at low power; needs the laser_test_fire gate (starts OFF)."""
        machine = getattr(self, "current_machine", None)
        if machine is None or machine.process not in ("laser", "rotary_laser", "laser_lathe"):
            self.statusBar().showMessage("Test fire is for laser machines.", 3000)
            return False
        if not self.safety.allows("laser_test_fire"):
            self.statusBar().showMessage("Test fire is switched off (Options > Safety: Allow laser Test fire).", 5000)
            return False
        if self.grbl_controller is None or self._program_running():
            self.statusBar().showMessage("Connect the laser and stop any program first.", 3000)
            return False
        for line in ("M3 S10", "G4 P0.1", "M5"):  # 1% power for 0.1 s
            self.grbl_controller.send_line(line)
            self.terminal_core.log("command", line)
        return True

    # ------------------------------------------------------------ auxiliaries & usage (v2 Block 12)
    def _material_family(self) -> str:
        store = getattr(self, "material_store", None)
        material = store.get(self.stock_material.currentText()) if store is not None else None
        return material.family if material is not None else ""

    def _machine_aux_kinds(self) -> list[str]:
        machine = getattr(self, "current_machine", None)
        return [o.kind for o in machine.aux_output_list()] if machine is not None else []

    def _default_aux(self) -> list[str]:
        """The process / material defaults, limited to the auxiliaries this machine has (v5 Block 3)."""
        machine = getattr(self, "current_machine", None)
        process = machine.process if machine is not None else "mill"
        have = set(self._machine_aux_kinds())
        return [k for k in default_aux_for(process, self._material_family()) if k in have]

    def _missing_operation_aux(self) -> list[tuple[str, str]]:
        """(operation, auxiliary) pairs naming an auxiliary the machine does not have (left out of the G-code)."""
        have = set(self._machine_aux_kinds())
        return [(op.name, AUX_KINDS.get(k, k)) for op in self.operations for k in self._operation_aux(op) if k not in have]

    def _operation_aux(self, op) -> list[str]:
        kinds = list(getattr(op, "aux", []) or [])
        if not kinds and bool(getattr(op, "coolant", False)):
            kinds = ["flood"]  # older projects: the coolant flag means flood coolant
        return kinds

    def _build_aux_usage_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.addWidget(QLabel("Auxiliaries"))
        self.aux_buttons_row = QHBoxLayout()
        layout.addLayout(self.aux_buttons_row)
        layout.addWidget(QLabel("Usage (this machine)"))
        self.usage_table = QTableWidget(0, 3)
        self.usage_table.setHorizontalHeaderLabels(["Item", "Total", "Maintenance at"])
        layout.addWidget(self.usage_table, 1)
        row = QHBoxLayout()
        save = QPushButton("Save thresholds")
        save.clicked.connect(self._save_usage_thresholds)
        reset = QPushButton("Reset counter")
        reset.setToolTip("Set the selected item back to zero (after cleaning or replacing it); the reset is logged.")
        reset.clicked.connect(self._reset_selected_usage)
        row.addWidget(save)
        row.addWidget(reset)
        layout.addLayout(row)
        self.job_usage_label = QLabel("")
        self.job_usage_label.setWordWrap(True)
        self.job_usage_label.setObjectName("mutedText")
        layout.addWidget(self.job_usage_label)
        self._refresh_aux_usage_panel()
        return panel

    def _usage_store(self) -> UsageStore:
        return UsageStore(self.settings)

    def _refresh_aux_usage_panel(self) -> None:
        if not hasattr(self, "usage_table"):
            return
        while self.aux_buttons_row.count():
            item = self.aux_buttons_row.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)  # gone at once, not after the next event loop pass
                widget.deleteLater()
        machine = getattr(self, "current_machine", None)
        outputs = machine.aux_output_list() if machine is not None else []
        for output in outputs:
            button = QPushButton(AUX_KINDS.get(output.kind, output.kind).split(" (")[0])
            button.setCheckable(True)
            button.toggled.connect(lambda on, k=output.kind: self.toggle_aux(k, on))
            self.aux_buttons_row.addWidget(button)
        if not outputs:
            hint = QLabel("No auxiliaries set up for this machine: Machine settings > Auxiliaries.")
            hint.setObjectName("mutedText")
            hint.setWordWrap(True)
            self.aux_buttons_row.addWidget(hint)
        self.usage_table.setRowCount(0)
        if machine is None:
            return
        usage = self._usage_store().get(machine.machine_id)
        from basicam.usage_tracking import PROCESS_ITEMS

        for key in PROCESS_ITEMS.get(machine.process, PROCESS_ITEMS["mill"]):
            label, unit = USAGE_ITEMS.get(key, (key, ""))
            r = self.usage_table.rowCount()
            self.usage_table.insertRow(r)
            name_item = QTableWidgetItem(label)
            name_item.setData(Qt.ItemDataRole.UserRole, key)
            value = usage.counters.get(key, 0.0)
            value_item = QTableWidgetItem(f"{value:.3f} {unit}".strip())
            limit = usage.thresholds.get(key, 0.0)
            if limit and value >= limit:
                value_item.setForeground(QColor(theme_color("warning")))
            self.usage_table.setItem(r, 0, name_item)
            self.usage_table.setItem(r, 1, value_item)
            self.usage_table.setItem(r, 2, QTableWidgetItem(f"{limit:g}" if limit else ""))

    def _save_usage_thresholds(self) -> None:
        machine = getattr(self, "current_machine", None)
        if machine is None:
            return
        store = self._usage_store()
        usage = store.get(machine.machine_id)
        for r in range(self.usage_table.rowCount()):
            key = self.usage_table.item(r, 0).data(Qt.ItemDataRole.UserRole)
            text = (self.usage_table.item(r, 2).text() if self.usage_table.item(r, 2) else "").strip()
            try:
                usage.thresholds[key] = float(text) if text else 0.0
            except ValueError:
                continue
        store.save(machine.machine_id, usage)
        self._refresh_aux_usage_panel()

    def _reset_selected_usage(self) -> None:
        machine = getattr(self, "current_machine", None)
        rows = {i.row() for i in self.usage_table.selectedItems()}
        if machine is None or not rows:
            return
        store = self._usage_store()
        usage = store.get(machine.machine_id)
        for r in rows:
            usage.reset(self.usage_table.item(r, 0).data(Qt.ItemDataRole.UserRole))
        store.save(machine.machine_id, usage)
        self._refresh_aux_usage_panel()

    def toggle_aux(self, kind: str, on: bool) -> bool:
        """Switch an auxiliary by hand; refused while a program is running, in Setup mode, when
        disconnected or in alarm (the readiness gate, v5 Block 3)."""
        if self._program_running():
            self.statusBar().showMessage("Auxiliaries are switched by the program while it runs.", 4000)
            return False
        result = self.readiness("aux")
        if not result.allowed:
            self._refuse(result, "Auxiliary")
            return False
        machine = getattr(self, "current_machine", None)
        if kind not in self._machine_aux_kinds():
            self.statusBar().showMessage("This machine has no such auxiliary (Machine settings > Auxiliaries).", 4000)
            return False
        lines = aux_lines(machine.aux_output_list() if machine is not None else [], [kind], on)
        if self.grbl_controller is None:
            self.statusBar().showMessage("Connect the machine first.", 3000)
            return False
        for line in lines:
            if not line.startswith("G4"):
                self.grbl_controller.send_line(line)
                self.terminal_core.log("command", line)
        return True

    def _record_usage(self, lines: list[str]) -> JobUsage | None:
        """Count the streamed program into this job and the machine's totals (maintenance warnings)."""
        machine = getattr(self, "current_machine", None)
        if machine is None or not lines:
            return None
        usage = usage_from_program(lines, machine.process)
        job = getattr(self, "job_usage", None) or JobUsage()
        job.add(usage)
        self.job_usage = job
        store = self._usage_store()
        totals = store.get(machine.machine_id)
        for warning in totals.add(usage):
            self.terminal_core.log("warning", warning)
            self.statusBar().showMessage(warning, 8000)
        store.save(machine.machine_id, totals)
        self.terminal_core.log("info", f"Job usage: {format_usage(usage)}.")
        if hasattr(self, "job_usage_label"):
            self.job_usage_label.setText(f"This job: {format_usage(job)}")
        self._refresh_aux_usage_panel()
        return usage

    # ------------------------------------------------------------ tool table (v2 Block 11)
    def _tool_changer_and_table(self):
        machine = getattr(self, "current_machine", None)
        if machine is None:
            return ToolChanger(), ToolTable()
        return machine.tool_changer, machine.tool_table

    def _build_tool_table_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        self.tool_table_status = QLabel("")
        self.tool_table_status.setObjectName("mutedText")
        self.tool_table_status.setWordWrap(True)
        layout.addWidget(self.tool_table_status)
        self.tool_table_widget = QTableWidget(0, 2)
        self.tool_table_widget.setHorizontalHeaderLabels(["Pocket", "Tool"])
        layout.addWidget(self.tool_table_widget, 1)
        row = QHBoxLayout()
        self.tool_table_pocket = QSpinBox()
        self.tool_table_pocket.setRange(1, 999)
        self.tool_table_tool = QComboBox()
        load = QPushButton("Load")
        load.setToolTip("Put the chosen inventory tool in this pocket (machine stopped).")
        load.clicked.connect(lambda: self.load_tool_pocket(self.tool_table_pocket.value(), self.tool_table_tool.currentText()))
        unload = QPushButton("Unload")
        unload.clicked.connect(lambda: self.load_tool_pocket(self.tool_table_pocket.value(), ""))
        for widget in (QLabel("Pocket"), self.tool_table_pocket, self.tool_table_tool, load, unload):
            row.addWidget(widget)
        layout.addLayout(row)
        # v10 Block 4: the tool offset table (number, diameter + wear, stick-out, length)
        from basicam.tooling import OFFSET_COLUMNS

        offsets_row = QHBoxLayout()
        offsets_title = QLabel("Tool offsets")
        offsets_title.setObjectName("sectionTitle")
        offsets_row.addWidget(offsets_title, 1)
        self.indexed_holders_box = QCheckBox("Indexed / preset holders")
        self.indexed_holders_box.setToolTip(
            "Same setting as in the machine's auxiliaries. On: a measured length is reused (G43 H<n>). Off: the "
            "Z offset is set at every tool change and a blank length is never treated as 0."
        )
        self.indexed_holders_box.toggled.connect(self.set_indexed_holders)
        offsets_row.addWidget(self.indexed_holders_box)
        layout.addLayout(offsets_row)
        self.tool_offsets_widget = QTableWidget(0, len(OFFSET_COLUMNS))
        self.tool_offsets_widget.setHorizontalHeaderLabels(list(OFFSET_COLUMNS))
        self.tool_offsets_widget.setToolTip(
            "T: tool / offset number. Wear: added to the diameter for cutter compensation and the toolpath. "
            "Stick-out: length out of the collet or holder (feeds the holder and depth checks). Length (Z): the "
            "measured length offset; leave it blank to measure at the tool change."
        )
        self.tool_offsets_widget.itemChanged.connect(self._tool_offset_edited)
        layout.addWidget(self.tool_offsets_widget, 1)
        self._refresh_tool_table_panel()
        return panel

    def set_indexed_holders(self, on: bool) -> None:
        """Machine auxiliaries > Indexed / preset tool holders (also on the Tool table tab)."""
        machine = getattr(self, "current_machine", None)
        box = getattr(self, "indexed_holders_box", None)
        if box is not None and box.isChecked() != bool(on):
            box.blockSignals(True)
            box.setChecked(bool(on))
            box.blockSignals(False)
        if machine is None or bool(getattr(machine, "indexed_holders", False)) == bool(on):
            return
        machine.indexed_holders = bool(on)
        if hasattr(self, "machine_store") and self.machine_store.get(machine.machine_id) is not None:
            self.machine_store.save(machine)
        self._refresh_tool_offsets()

    def _refresh_tool_offsets(self) -> None:
        widget = getattr(self, "tool_offsets_widget", None)
        if widget is None:
            return
        from basicam.tooling import offset_row

        machine = getattr(self, "current_machine", None)
        box = getattr(self, "indexed_holders_box", None)
        if box is not None:
            box.blockSignals(True)
            box.setChecked(bool(getattr(machine, "indexed_holders", False)))
            gate_control(box, machine is not None, "Choose a machine first (Machine > Machines...).")
            box.blockSignals(False)
        widget.blockSignals(True)
        widget.setRowCount(0)
        for tool in getattr(self, "tools", []):
            r = widget.rowCount()
            widget.insertRow(r)
            for c, text in enumerate(offset_row(tool)):
                item = QTableWidgetItem(text)
                if c in (1, 2):
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)  # name and diameter: Tool inventory
                if c == 5 and not text:
                    item.setToolTip("Blank: measured at the tool change")
                widget.setItem(r, c, item)
        widget.blockSignals(False)

    def set_tool_offset(self, tool_name: str, column: str, text: str) -> bool:
        """Edit one offset ("T", "Wear (dia)", "Stick-out", "Length (Z)"); a blank length stays blank."""
        from basicam.tooling import parse_length_offset

        tool = next((t for t in getattr(self, "tools", []) if t.name == tool_name), None)
        if tool is None:
            return False
        text = str(text or "").strip()
        try:
            if column == "T":
                tool.tool_number = max(0, int(float(text))) if text else 0
            elif column == "Wear (dia)":
                tool.wear_offset_mm = float(text) if text else 0.0
            elif column == "Stick-out":
                tool.stick_out_set_mm = max(0.0, float(text)) if text else 0.0
            elif column == "Length (Z)":
                if text and parse_length_offset(text) is None:
                    return False
                tool.length_offset_mm = parse_length_offset(text)
            else:
                return False
        except ValueError:
            return False
        self._set_tool_inventory(self.tools)
        return True

    def _tool_offset_edited(self, item) -> None:
        from basicam.tooling import OFFSET_COLUMNS

        widget = self.tool_offsets_widget
        name_item = widget.item(item.row(), 1)
        if name_item is None:
            return
        column = OFFSET_COLUMNS[item.column()]
        if not self.set_tool_offset(name_item.text(), column, item.text()):
            self.statusBar().showMessage(f"{column}: not a number.", 4000)
        self._refresh_tool_offsets()

    def _refresh_tool_table_panel(self) -> None:
        if not hasattr(self, "tool_table_widget"):
            return
        changer, table = self._tool_changer_and_table()
        self.tool_table_tool.clear()
        self.tool_table_tool.addItems([t.name for t in getattr(self, "tools", [])])
        self.tool_table_widget.setRowCount(0)
        for number, entry in sorted(table.pockets.items()):
            r = self.tool_table_widget.rowCount()
            self.tool_table_widget.insertRow(r)
            self.tool_table_widget.setItem(r, 0, QTableWidgetItem(str(number)))
            self.tool_table_widget.setItem(r, 1, QTableWidgetItem(entry.tool))
        if changer.automatic:
            self.tool_table_status.setText(f"{changer.kind.capitalize()} tool changer · {changer.pockets} pockets · change {changer.time_s():g} s")
        else:
            self.tool_table_status.setText("No tool changer: tool changes pause the program (M0) for a manual change.")
        self._refresh_tool_offsets()

    def load_tool_pocket(self, pocket: int, tool_name: str) -> bool:
        """Edit the tool table; refused while a program is running (the machine must be stopped)."""
        machine = getattr(self, "current_machine", None)
        if machine is None:
            self.statusBar().showMessage("Choose a machine first.", 3000)
            return False
        if self._program_running():
            self.statusBar().showMessage("Stop the machine and spindle before changing the tool table.", 4000)
            return False
        changer = machine.tool_changer
        if changer.automatic and not 1 <= int(pocket) <= int(changer.pockets):
            self.statusBar().showMessage(f"The tool changer has pockets 1 to {changer.pockets}.", 4000)
            return False
        if tool_name:
            machine.tool_table.load(int(pocket), tool_name)
        else:
            machine.tool_table.unload(int(pocket))
        if hasattr(self, "machine_store") and self.machine_store.get(machine.machine_id) is not None:
            self.machine_store.save(machine)
        self._refresh_tool_table_panel()
        return True

    def _refresh_machine_ports(self) -> None:
        current_port = self.port_combo.currentData()
        self.port_combo.clear()
        for device, description in available_serial_ports():
            self.port_combo.addItem(f"{device} · {description}", device)
        if current_port:
            index = self.port_combo.findData(current_port)
            if index >= 0:
                self.port_combo.setCurrentIndex(index)
        if self.port_combo.count() == 0:
            self.port_combo.addItem("No serial ports found", "")

    def _connected_port(self) -> str:
        controller = self.grbl_controller
        if controller is None:
            return ""
        port = getattr(controller, "port", "")
        return str(getattr(port, "port", port) or "")

    def _machine_is_connected(self, machine) -> bool:
        return bool(machine is not None and machine.port and self._connected_port() == machine.port)

    def _apply_machine_port(self, machine) -> bool:
        """Select the profile's port and baud rate in the machine dock. False when the port is absent."""
        if machine is None or not getattr(machine, "port", "") or not hasattr(self, "port_combo"):
            return False
        self._refresh_machine_ports()
        index = self.port_combo.findData(machine.port)
        found = index >= 0
        if not found:
            self.port_combo.addItem(f"{machine.port} · not found", machine.port)
            index = self.port_combo.count() - 1
        self.port_combo.setCurrentIndex(index)
        baud = str(int(getattr(machine, "baud", 115200) or 115200))
        if self.baud_combo.findText(baud) < 0:
            self.baud_combo.addItem(baud)
        self.baud_combo.setCurrentText(baud)
        return found

    def connect_machine_profile(self, machine) -> bool:
        """Machines tab > Connect: load the machine, then the normal connect path (with its warning)."""
        if machine is None:
            return False
        if self.grbl_controller is not None:
            if self._machine_is_connected(machine):
                QMessageBox.information(self, "Connect", f"{machine.name} is already connected.")
                return True
            QMessageBox.information(
                self, "Connect", f"Disconnect from {self._connected_port()} first, then connect to {machine.name}."
            )
            return False
        if self.current_machine is None or self.current_machine.machine_id != machine.machine_id:
            self._set_current_machine(machine.machine_id)
        if not self._apply_machine_port(machine):
            QMessageBox.warning(
                self, "Connect",
                f"Port {machine.port} is not available. Check the cable and Machine > Ports..., then try again.",
            )
            return False
        self._toggle_machine_connection()
        return self.grbl_controller is not None

    def _toggle_machine_connection(self) -> None:
        if self.grbl_controller is not None:
            self._disconnect_controller()
            return
        port = self.port_combo.currentData()
        if not port:
            self.machine_status_label.setText("Select an available serial port first.")
            return
        if not self._confirm_connect():
            return
        self._open_controller(str(port), self.baud_combo.currentText())

    def _confirm_connect(self) -> bool:
        answer = QMessageBox.question(
            self,
            "Connect to GRBL controller",
            "Only GRBL-protocol controllers (GRBL 1.1, grblHAL, FluidNC) are supported. Opening a serial port "
            "can reset some controllers.\n\n"
            "Confirm the machine is clear, the emergency stop is accessible, and the selected port is correct.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        return answer == QMessageBox.StandardButton.Yes

    def _disconnect_controller(self) -> None:
        self._clear_user_position()
        self._cancel_auto_reconnect("Auto-reconnect stopped: disconnected.")  # never after a user disconnect
        self._lost_port = None
        self._usb_keep_awake_off()
        if self.grbl_controller is not None:
            self.machine_timer.stop()
            self._save_machine_state()
            self.preflight_complete = False
            self.grbl_controller.close()
            self.grbl_controller = None
            self.grbl_capabilities = None
            self.grbl_status = None
            self.position_verified = False
            self.homing_in_progress = False
            self.endstop_locks = {}
            self._refresh_lock_labels()
            self.position_verified_box.setChecked(False)
            self.machine_status_label.setText("Disconnected · GRBL-compatible controllers only")
            self.machine_info_label.setText("No controller identified")
            self._console_log("Disconnected.")
            self._set_machine_controls()

    def _make_controller(self, port: str, baudrate: int, reset_on_open: bool = True):
        """The serial controller; v10 Block 1 reopens without the DTR/RTS reset pulse when asked."""
        return open_controller(str(port), baudrate, reset_on_open)

    def _open_controller(self, port: str, baud_text: str, quiet: bool = False) -> bool:
        """Open the port (the owner already confirmed) and start identifying the firmware.
        ``quiet``: the auto-reconnect path (v10 Block 1) logs a failure instead of showing a box."""
        if not quiet:
            self._cancel_auto_reconnect()  # a manual open replaces a pending auto-reconnect
        try:
            baudrate = self._resolve_baud(port, baud_text)
            if baudrate is None:
                return False
            self.grbl_controller = self._make_controller(str(port), baudrate, reset_on_open=True)
            self.grbl_identification_lines.clear()
            self.grbl_capabilities = None
            self.grbl_status = None
            self.position_verified = False
            self.homing_in_progress = False
            self.position_verified_box.setChecked(False)
            self.preflight_complete = False
            self._preflight_pending = True  # preflight repeats after every (re)connect
            self._setup_offered = False  # v7 Block 6: Machine setup is offered once per connection
            self._identified_at = None
            # v3 Block 7: wait for the boot banner, then $I / $$ / ? (a board that resets on open loses
            # anything sent at once); $$ is read-only: rates for the multiplier clamp, $5/$21/$22.
            now = self._clock()
            boot_wait = float(getattr(self.current_machine, "boot_wait_s", 3.0) or 3.0) if self.current_machine else 3.0
            self.handshake = Handshake(baud=baudrate, boot_wait_s=boot_wait)
            self.handshake.start(now)
            self._handshake_reported = False
            self._connected_at = now
            self._last_status_at = now
            self._spindle_connected()  # v10 Block 10
            self._not_responding = False
            self._limit_diag_shown = ""
            self._set_diagnostic("")
            self.grbl_settings = {}
            self.machine_poll_ticks = 0
            self.machine_status_label.setText(f"Connected to {port} · waiting for the controller to start")
            self._console_log(f"Opened {port} at {baudrate} baud; waiting for the controller's start-up message.")
            self.machine_timer.start()
            if not quiet:
                self._usb_keep_awake_on()
        except Exception as error:
            if self.grbl_controller is not None:
                self.grbl_controller.close()
            self.grbl_controller = None
            if quiet:
                self.terminal_core.log("error", f"Reconnect failed: {error}")
            else:
                self._critical_box(self, "Controller connection failed", str(error))
        self._set_machine_controls()
        return self.grbl_controller is not None

    def _resolve_baud(self, port: str, baud_text: str) -> int | None:
        """A baud rate from the combo; "Auto" scans the common rates first (v3 Blocks 6-7)."""
        text = str(baud_text or "").strip()
        if text.casefold() != "auto":
            return int(text or 115200)
        from basicam.grbl_handshake import scan_baud_rates
        from basicam.machine_profiles import BAUD_RATES

        self._console_log(f"Auto baud: trying {', '.join(BAUD_RATES)} on {port}...")
        result = self._run_blocking(lambda wait: scan_baud_rates(port, BAUD_RATES, wait=wait))
        if not result.ok:
            self._critical_box(self, "Auto baud", result.message)
            return None
        self._console_log(f"Auto baud: {port} answers at {result.baud} baud.")
        if self.baud_combo.findText(str(result.baud)) < 0:
            self.baud_combo.addItem(str(result.baud))
        self.baud_combo.setCurrentText(str(result.baud))
        if self.current_machine is not None and self.current_machine.port in ("", port):
            self.current_machine.port, self.current_machine.baud = port, int(result.baud)
            self.machine_store.save(self.current_machine)
        return int(result.baud)

    def _run_blocking(self, job):
        """Run a short serial job (a few seconds) while keeping the window responsive."""
        import time as _time

        def wait(seconds: float) -> None:
            QApplication.processEvents()
            _time.sleep(min(max(seconds, 0.0), 0.05))

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            return job(wait)
        finally:
            QApplication.restoreOverrideCursor()

    # ------------------------------------------------------------ Machine menu (v3 Block 6)
    def open_machine_inventory(self) -> None:
        self.open_tool_library(tab="Machines")

    def load_last_machine(self) -> bool:
        machine_id = self.settings.value("machines/last", "") or self.machine_store.default_id
        machine = self.machine_store.get(machine_id) if machine_id else None
        if machine is None:
            QMessageBox.information(self, "Load last machine", "No machine has been loaded yet; add one in Machine > Machine inventory.")
            return False
        self._set_current_machine(machine.machine_id)
        self.statusBar().showMessage(f"Loaded {machine.name}", 4000)
        return True

    def show_manual_controller(self) -> None:
        self.machine_dock.show()
        self.machine_dock.raise_()
        tabs = getattr(self, "machine_tabs", None)
        if tabs is not None:
            index = next((i for i in range(tabs.count()) if tabs.tabText(i) == "Machine"), 0)
            tabs.setCurrentIndex(index)

    def open_ports_dialog(self):
        from basicam.ports_dialog import PortsDialog

        def connect(device: str, baud: str) -> None:
            if self.grbl_controller is not None:
                QMessageBox.information(self, "Connect", f"Disconnect from {self._connected_port()} first.")
                return
            if not self._confirm_connect():
                return
            self._refresh_machine_ports()
            index = self.port_combo.findData(device)
            if index >= 0:
                self.port_combo.setCurrentIndex(index)
            self._open_controller(device, baud)

        def use(device: str, baud: str) -> str:
            if self.current_machine is None:
                return "Load a machine first (Machine > Machine inventory)."
            self.current_machine.port = device
            if baud.casefold() != "auto":
                self.current_machine.baud = int(baud)
            self.machine_store.save(self.current_machine)
            return f"{self.current_machine.name} now uses {device}."

        dialog = PortsDialog(
            self, in_use=lambda device: bool(device) and self._connected_port() == device,
            test=lambda device, baud: self.test_connection(device, baud, show=False),
            connect=connect, use_for_machine=use, baud=self.baud_combo.currentText(),
        )
        self.ports_dialog = dialog
        dialog.show()
        return dialog

    def test_connection(self, port: str | None = None, baud: str | None = None, show: bool = True) -> str:
        """Machine > Test connection: firmware, version, options, axes, state, pins and round trip.
        Never sends motion. An open connection is only asked for a status report."""
        from basicam.grbl_handshake import probe_controller, scan_baud_rates
        from basicam.machine_profiles import BAUD_RATES

        if self.grbl_controller is not None and (port is None or port == self._connected_port()):
            try:
                self.grbl_controller.send_realtime(b"?")
            except Exception as error:  # noqa: BLE001
                text = f"Status query failed: {error}"
            else:
                caps = self.grbl_capabilities
                status = self.grbl_status
                text = "\n".join([
                    f"Connected to {self._connected_port()} at {self.baud_combo.currentText()} baud.",
                    f"Firmware: {caps.version if caps else 'not identified yet'}",
                    f"Options: {caps.options if caps and caps.options else '-'}",
                    f"Axes: {caps.axes if caps else '-'}",
                    f"State: {status.state if status else 'no status report yet'}",
                    f"Limit / input pins: {(status.pins if status else '') or 'none active'}",
                ])
        else:
            port = port or self.port_combo.currentData()
            if not port:
                text = "Select a serial port first (Machine > Ports...)."
            else:
                baud = baud or self.baud_combo.currentText()
                if str(baud).casefold() == "auto":
                    result = self._run_blocking(lambda wait: scan_baud_rates(str(port), BAUD_RATES, wait=wait))
                else:
                    result = self._run_blocking(lambda wait: probe_controller(str(port), int(baud), wait=wait))
                text = f"{port}:\n" + result.summary()
        for line in text.splitlines():
            self.terminal_core.log("info", f"Test connection: {line}")
        if show:
            QMessageBox.information(self, "Test connection", text)
        return text

    def reset_connection(self) -> bool:
        """Close the port and reconnect with the same settings; position must be verified again."""
        if self.grbl_controller is None:
            return False
        port, baud = self._connected_port(), self.baud_combo.currentText()
        answer = QMessageBox.question(
            self, "Reset connection",
            f"Close {port} and connect again? Opening the port can reset the controller; the position must be "
            "verified and the preflight check repeated afterwards.\n\n"
            "This is not the controller soft reset (Ctrl-X): that is Reset controller in the machine panel.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        self._disconnect_controller()
        return self._open_controller(port, baud)

    def _poll_machine(self) -> None:
        if self.grbl_controller is None:
            return
        try:
            self.machine_poll_ticks += 1
            hs = getattr(self, "handshake", None)
            booting = hs is not None and hs.state in ("boot_wait", "query")
            if self.machine_poll_ticks % 5 == 0 and not booting:
                self.grbl_controller.send_realtime(b"?")
            if getattr(self, "program_pump", None) is not None:
                raw, lines = b"", self._drain_pump()  # the pump thread owns reading while it streams
                if self.program_pump is not None and self.program_pump.held_at is not None:
                    self._check_tool_change_hold()  # v10 Block 5
                self._refresh_single_block()  # v10 Block 7
            else:
                raw = self.grbl_controller.read_raw() if hasattr(self.grbl_controller, "read_raw") else b""
                lines = self.grbl_controller.read_lines()
            if getattr(self, "_reconnect_probe", None) is not None:  # v10 Block 1: no-reset reopen
                lines = self._reconnect_probe_lines(lines)
                if self.grbl_controller is None:
                    return
                hs = getattr(self, "handshake", None)
            if hs is not None and not hs.done:
                for command in hs.feed(lines, raw) + hs.tick(self._clock()):
                    if isinstance(command, bytes):
                        self.grbl_controller.send_realtime(command)
                    elif command == "":
                        if hasattr(self.grbl_controller, "send_blank"):
                            self.grbl_controller.send_blank()
                    else:
                        self.grbl_controller.send_line(command)
                        self.terminal_core.log("command", command)
        except Exception as error:
            self._console_log(f"Serial error: {error}")
            port = getattr(self.grbl_controller, "port_name", "") or ""
            baud = str(getattr(getattr(self.grbl_controller, "port", None), "baudrate", "") or "")
            if not baud.isdigit():
                baud = self.baud_combo.currentText()
            self._lost_port = (port, baud) if port else None
            kept = {  # v10 Block 1: restored when a no-reset reopen proves the board kept running
                "position_verified": bool(self.position_verified) and getattr(self, "_reconnect_probe", None) is None,
                "preflight_complete": bool(getattr(self, "preflight_complete", False)),
                "capabilities": self.grbl_capabilities,
                "settings": dict(getattr(self, "grbl_settings", {}) or {}),
                "handshake": hs if hs is not None and hs.done else None,
            }
            if getattr(self, "_reconnect_probe", None) is not None:
                kept = dict(getattr(self, "_kept_connection_state", {}) or kept)
            self.terminal_core.log("error", "Connection lost: the serial port stopped answering. Check the USB cable "
                                            "and power; on Windows, USB power saving can drop the port. Use Reconnect.")
            self._set_diagnostic("Connection lost. Check the cable and power, then Reconnect.")
            self.statusBar().showMessage("Connection lost: see the terminal. Reconnect when ready.", 15000)
            self.machine_timer.stop()
            self.grbl_controller.close()
            self.grbl_controller = None
            self.grbl_capabilities = None
            self.grbl_status = None
            self.position_verified = False
            self.position_verified_box.blockSignals(True)
            self.position_verified_box.setChecked(False)
            self.position_verified_box.blockSignals(False)
            self._update_dro_readout()
            self._connection_lost(port, baud, kept)
            self._set_machine_controls()
            return

        for line in lines:
            self.terminal_core.log("error" if line.upper().startswith(("ALARM", "ERROR")) else "response", line)
            if getattr(self, "_tool_change_state", None):
                self._tool_change_line(line)  # v10 Block 5: probe result while a tool change waits
            self._record_fault(line)
            if line.startswith("$") and "=" in line:
                self.grbl_settings.update(parse_grbl_settings([line]))
                if line.startswith(("$110=", "$111=", "$112=")):
                    self._apply_feed_caps()  # v4 Block 5: the controller's max rates cap the jog feeds
            self._stream_ack(line)
            if not self._program_running():
                self._ack_received(line)
            self.grbl_identification_lines.append(line)
            if len(self.grbl_identification_lines) > 100:
                self.grbl_identification_lines = self.grbl_identification_lines[-100:]
            status = parse_grbl_status(line)
            if status is not None:
                self.grbl_status = status
                self._status_received(status)
                self._spindle_status(status)  # v10 Block 10
                self._advance_pause(status)
                if getattr(self, "ui_mode", "design") != "machine":
                    self._show_kill_and_terminal_for_mode()  # a background job ending hides KILL again
                if status.work_offset is not None:
                    moved = self._wco()
                    self.last_wco = tuple(status.work_offset)
                    if not np.allclose(moved, self._wco(), atol=1e-4):
                        self._queue_scene_refresh()  # machine zero, table and clamps moved against the part
                    # v10 Block 3: the controller's WCO is the part zero; the DRO shows MPos - WCO
                    self.zero_reference_mpos = tuple(float(v) for v in tuple(status.work_offset)[:3])
                # v9 Block 4: an alarm no longer cancels a finished preflight; Reset / Unlock and carry on
                self._update_dro_readout()
                if status.state.casefold() == "home":
                    self.homing_in_progress = True
                    self._homing_seen_home = True
                elif status.state.casefold() == "idle" and self.homing_in_progress and (
                        getattr(self, "_homing_ok", True) or getattr(self, "_homing_seen_home", False)):
                    # v4 Block 1: an Idle report queued before $H started is not "homed"; wait for
                    # $H's ok (sent when the cycle ends) or a Home -> Idle change
                    self.homing_in_progress = False
                    self._homing_seen_home = False
                    self.position_verified = True
                    self.position_verified_box.setChecked(True)
                    self._homing_finished()
                elif status.state.casefold().startswith("alarm"):
                    self.position_verified = False
                    self.position_verified_box.setChecked(False)
                    self._clear_user_position()
                if status.state.casefold() == "idle":
                    self._last_alarm_code = None
            elif line.upper().startswith("ALARM:"):
                self._alarm_received(line)
                self.grbl_status = GrblStatus(line)
                self.position_verified = False
                self.position_verified_box.setChecked(False)
                self._update_dro_readout()
        self.grbl_capabilities = parse_grbl_capabilities(self.grbl_identification_lines)
        machine = getattr(self, "current_machine", None)
        if machine is not None and self.grbl_capabilities is not None:
            reported = self.grbl_capabilities.axes or "XYZ"
            missing = [a for a in machine.axis_names() if a not in reported]
            if missing and not getattr(self, "_axis_mismatch_logged", False):
                self._axis_mismatch_logged = True
                self.terminal_core.log(
                    "error",
                    f"The controller reports axes {reported}; {machine.name} needs {', '.join(missing)}. "
                    "Motion is refused until the controller and the machine profile match.",
                )
            self._axes_match = not missing
            if missing:
                self.preflight_complete = False
                self._preflight_pending = False
        identified = self.grbl_capabilities is not None
        self._handshake_progress()
        self._check_controller_health()
        self._check_missing_ok()
        if identified:
            self._maybe_start_preflight()  # once the position is verified (v3 Block 8)
            self._maybe_offer_machine_setup()
        self._set_machine_controls()

    # ------------------------------------------------------------ machine setup on first connect (v7 Block 6)
    def _maybe_offer_machine_setup(self) -> None:
        machine = self.current_machine
        if machine is None or getattr(self, "_setup_offered", True):
            return
        if getattr(machine, "setup_done", False) or getattr(machine, "setup_never_ask", False):
            self._setup_offered = True
            return
        now = self._clock()
        if getattr(self, "_identified_at", None) is None:
            self._identified_at = now
        # wait for the $$ answer (travel is reported last) or a few seconds
        if 132 not in self.grbl_settings and now - self._identified_at < 4.0:
            return
        self._setup_offered = True
        self.open_machine_setup()

    def open_machine_setup(self):
        """Machine > Machine setup...: prefilled from the controller; saves to the current machine."""
        from basicam.machine_setup import MachineSetupDialog

        machine = self.current_machine
        if machine is None:
            QMessageBox.information(self, "Machine setup", "Select or add a machine first.")
            return None
        axes = self.grbl_capabilities.axes if self.grbl_capabilities is not None else ""
        dialog = MachineSetupDialog(machine, dict(self.grbl_settings), axes, self)
        make_working_window(dialog)
        dialog.finished.connect(lambda _r, d=dialog: self._machine_setup_finished(d))
        self._machine_setup_dialog = dialog
        dialog.show()
        return dialog

    def _machine_setup_finished(self, dialog) -> None:
        machine = self.current_machine
        if machine is None:
            return
        if dialog.choice == "finish":
            self.machine_store.save(machine)
            self._sync_machine_profile()
            self._refresh_machine_combo()
            self.terminal_core.log("info", f"Machine setup saved to {machine.name}.")
            self._offer_holding_defaults()  # the holder just defined brings its default tools
            if dialog.soft_limits.isChecked():
                self._open_soft_limit_wizard()
        elif dialog.choice == "never":
            machine.setup_never_ask = True
            self.machine_store.save(machine)
            self.terminal_core.log("info", f"Machine setup will not be asked again for {machine.name} "
                                           "(Machine > Machine setup... any time).")
        self._machine_setup_dialog = None

    # ------------------------------------------------------------ connection health and diagnostics (v3 Block 7)
    def _clock(self) -> float:
        return time.monotonic()

    def _handshake_progress(self) -> None:
        hs = getattr(self, "handshake", None)
        if hs is None or getattr(self, "_handshake_reported", True):
            return
        if hs.state == "failed":
            self._handshake_reported = True
            for line in hs.message.splitlines():
                self.terminal_core.log("error", line)
            first = hs.message.splitlines()[0] if hs.message else "No GRBL reply."
            self._set_diagnostic(f"{first} Details are in the terminal; check the port and baud rate.")
            self.statusBar().showMessage("No GRBL reply - see the terminal", 8000)
        elif self.grbl_capabilities is not None:
            self._handshake_reported = True
            caps = self.grbl_capabilities
            self.terminal_core.log("info", f"Identified {getattr(caps, 'firmware_name', 'GRBL')} {caps.version} (axes {caps.axes}).")

    def _status_received(self, status) -> None:
        self._last_status_at = self._clock()
        if getattr(self, "_gap_noted", False):
            self._gap_noted = False
            self.terminal_core.log("info", "Status reports resumed.")
        state_now = status.state.split(":")[0]
        previous = getattr(self, "_last_state_logged", "")
        if state_now != previous:
            self._last_state_logged = state_now
            routine = {"Idle", "Run", "Jog", "Home"}
            if previous and not (state_now in routine and previous in routine):
                # v7 Block 7: Sleep, Alarm, Door, Hold, Check changes are logged (timestamped in the log file)
                self.terminal_core.log("info", f"Controller state: {previous} -> {state_now}")
        tab = getattr(self, "manual_cut_tab", None)
        position = tuple(status.machine_position or status.work_position or ())
        if tab is not None and position != getattr(self, "_manual_cut_last_position", None):
            self._manual_cut_last_position = position
            tab.refresh_check()  # the live check depends on where the machine is now
        if getattr(self, "_not_responding", False):
            self._not_responding = False
            self.terminal_core.log("info", "The controller is responding again. Verify the position before moving.")
            self._set_diagnostic("")
        self._update_pins(status.pins)
        self._update_endstop_locks(status.pins)  # v9 Block 4: an endstop hit while jogging locks that direction
        self._unlock_after_reset(status)
        axes = self.grbl_capabilities.axes if self.grbl_capabilities is not None else "XYZ"
        state = status.state.casefold()
        if (state == "idle" or state.startswith("alarm")) and not self._program_running():
            text = limit_diagnostic(status.pins, axes, self.grbl_settings) if all_limits_active(status.pins, axes) else ""
            if text or not state.startswith("alarm"):  # an alarm-after-reset note stays while in alarm
                self._show_limit_diagnostic(text)
        dialog = getattr(self, "limit_test_dialog", None)
        if dialog is not None and dialog.isVisible():
            dialog.update_pins(status.pins)

    def _alarm_received(self, line: str) -> None:
        code = line.partition(":")[2].strip()
        self._last_alarm_code = int(code) if code.isdigit() else None
        if code == "1":  # hard limit: lock the axes that were jogging into it (v9 Block 4)
            pins = self.grbl_status.pins if self.grbl_status is not None else ""
            last = getattr(self, "_last_jog", ({}, 0.0))[0]
            hit = [a for a in last if a in str(pins or "").upper()] or list(last)
            self._lock_endstops(hit)
        self._clear_user_position()
        if self.undercut_tool_loaded():  # v10 Block 9: the alarm stopped it in place; Z must not lift
            from basicam.cut_direction import UNDERCUT_BACK_OUT

            self.terminal_core.log("warning", f"Alarm: {UNDERCUT_BACK_OUT}")
            self.statusBar().showMessage(UNDERCUT_BACK_OUT, 15000)
        since = self._clock() - getattr(self, "_connected_at", -1e9)
        if code == "1" and since < 5.0 and not self._program_running():
            pins = self.grbl_status.pins if self.grbl_status is not None else ""
            axes = self.grbl_capabilities.axes if self.grbl_capabilities is not None else "XYZ"
            self._show_limit_diagnostic(limit_diagnostic(pins, axes, self.grbl_settings, alarm_after_reset=True))

    def _show_limit_diagnostic(self, text: str) -> None:
        if not text:
            if getattr(self, "_limit_diag_shown", ""):  # inputs read normal again
                self._limit_diag_shown = ""
                self._set_diagnostic("")
            return
        if text == getattr(self, "_limit_diag_shown", ""):
            return
        self._limit_diag_shown = text
        for line in text.splitlines():
            self.terminal_core.log("warning", line)
        self._set_diagnostic(text.splitlines()[0] + " Run the limit-switch test.")

    def _set_diagnostic(self, text: str) -> None:
        if hasattr(self, "machine_diag_label"):
            self.machine_diag_label.setText(text)
            self.machine_diag_label.setVisible(bool(text))

    def _update_pins(self, pins: str) -> None:
        if not hasattr(self, "pins_label"):
            return
        names = describe_pins(pins)
        self.pins_label.setText("Inputs: " + (", ".join(names) if names else "none active"))
        color = theme_color("warning") if names else theme_color("muted")
        self.pins_label.setStyleSheet(f"color: {color};")

    def _check_controller_health(self) -> None:
        """v7 Block 7: a status gap of 5 s is only noted; after 15 s (30 s while busy) the controller is
        "not responding": say so, hold any stream, position unverified. It recovers by itself."""
        hs = getattr(self, "handshake", None)
        if self.grbl_controller is None or self.grbl_capabilities is None or (hs is not None and not hs.done):
            return
        if getattr(self, "_not_responding", False):
            return
        if getattr(self, "homing_in_progress", False) and \
                self._clock() - getattr(self, "_homing_started_at", self._clock()) <= HOMING_TIMEOUT_S:
            return  # many boards do not answer '?' during the homing seek (v4 Block 1)
        gap = self._clock() - getattr(self, "_last_status_at", self._clock())
        if gap <= STATUS_GAP_WARN_S:
            self._gap_noted = False
            return
        state = self.grbl_status.state.casefold() if self.grbl_status is not None else ""
        limit = NOT_RESPONDING_BUSY_S if (state in ("run", "jog", "home") or self._program_running()) else NOT_RESPONDING_S
        if gap <= limit:
            if not getattr(self, "_gap_noted", False):
                self._gap_noted = True
                self.terminal_core.log("warning", f"No status report for {STATUS_GAP_WARN_S:g} s; waiting "
                                                  f"(\"not responding\" after {limit:g} s).")
            return
        self._not_responding = True
        self.terminal_core.log("error", f"Controller not responding: no status report for {limit:g} s.")
        self._set_diagnostic("Controller not responding. Check the cable and power, then Reset connection.")
        if self._program_running():
            self.stop_program_stream()
        self.position_verified = False
        self.position_verified_box.setChecked(False)

    def open_limit_switch_test(self):
        from basicam.limit_test import LimitSwitchTestDialog

        caps = self.grbl_capabilities
        if self.grbl_controller is None or caps is None:
            QMessageBox.information(self, "Limit-switch test", "Connect to the controller first.")
            return None
        state = self.grbl_status.state.casefold() if self.grbl_status is not None else ""
        if self._program_running() or state in ("run", "jog", "home"):
            QMessageBox.information(self, "Limit-switch test", "Stop the machine first; the test needs it standing still.")
            return None

        def send_setting(line: str) -> None:
            # the only place BasiCAM writes $5 (roadmap v3 decision 1); never $20 / $21
            self._send_machine_line(line)
            self.grbl_controller.send_line("$$")

        dialog = LimitSwitchTestDialog(self, axes=caps.axes or "XYZ", settings=self.grbl_settings,
                                       firmware=getattr(caps, "firmware", "grbl"), send_setting=send_setting,
                                       kill=self._kill_machine)
        self.limit_test_dialog = dialog
        if self.grbl_status is not None:
            dialog.update_pins(self.grbl_status.pins)
        dialog.show()
        return dialog

    def _set_machine_controls(self) -> None:
        connected = self.grbl_controller is not None
        # GRBL 1.1, grblHAL and FluidNC are identified the same way (v3 Block 7)
        identified = bool(connected and self.grbl_capabilities is not None)
        state = self.grbl_status.state if self.grbl_status is not None else "Unknown"
        controller_idle = identified and state.casefold() == "idle"
        idle = controller_idle and self.position_verified
        axes = self.grbl_capabilities.axes if identified else ""
        self.connect_button.setText("Disconnect" if connected else "Connect")
        # The console stays usable without a machine (help/status); sending is refused by the validator.
        self.console_input.setEnabled(True)
        self.console_send_button.setEnabled(True)
        # v3 Block 8: every control asks the one readiness gate; a disabled control says why.
        jog = self.readiness("jog")
        motion_ok = jog.allowed
        if identified:
            self.jog_pad.set_extra_axes(axes)
        self.jog_pad.set_enabled_state(motion_ok, axes, "" if motion_ok else self._why(jog), connected=connected)
        dialog = getattr(self, "_preflight_dialog", None)
        if dialog is not None and _alive(dialog):
            status = self.grbl_status
            positions = {}
            if status is not None and status.machine_position:
                positions = dict(zip("XYZ", status.machine_position[:3]))
                positions.update({n: v for n, v in (getattr(status, "axis_values", ()) or ()) if n not in "XYZ"})
            dialog.update_status(positions, status.pins if status is not None else "", {
                "home": self.readiness("home").allowed, "unlock": self.readiness("unlock").allowed,
                "hold": self.readiness("hold").allowed,
            }, verified=bool(self.position_verified), connected=bool(connected), spindle_on=self._spindle_running())
        for pad in [p for p in getattr(self, "extra_pads", []) if _alive(p)]:
            gate = self.readiness("preflight_jog") if getattr(pad, "preflight", False) else jog
            if identified:
                pad.set_extra_axes(axes)
            pad.set_enabled_state(gate.allowed, axes, "" if gate.allowed else self._why(gate), connected=connected)
        goto = self.readiness("goto")
        for pad in [self.jog_pad] + [p for p in getattr(self, "extra_pads", []) if _alive(p)]:
            pad.set_goto_enabled(goto.allowed, self._why(goto))
        for button in getattr(self, "goto_buttons", []):
            gate_control(button, goto.allowed, self._why(goto))
        self._refresh_lock_labels()
        if hasattr(self, "main_kill_button"):
            gate_control(self.main_kill_button, bool(connected), NOT_CONNECTED)
        for button, action in ((self.hold_button, "hold"), (self.resume_button, "resume"),
                               (self.run_program_button, "stream")):
            result = self.readiness(action)
            gate_control(button, result.allowed, self._why(result))
        for button, action in getattr(self, "machine_action_copies", []):
            if action == "reset":
                gate_control(button, bool(connected), NOT_CONNECTED)
                continue
            result = self.readiness(action)
            gate_control(button, result.allowed, self._why(result))
        self._update_preflight_status(connected, identified)
        self._update_machine_tab_gating()
        self._update_motor_hold(connected, identified)
        self.reconnect_button.setVisible(not connected and getattr(self, "_lost_port", None) is not None)
        verify = self.readiness("verify")
        gate_control(self.position_verified_box, verify.allowed or self.position_verified, self._why(verify))
        self._update_spindle_controls(connected, identified)
        self._set_machine_menu_state(connected, identified, state, motion_ok, axes, controller_idle)
        self._refresh_ready_checklist()

        self._update_status_indicator(connected, identified, state)
        if not connected:
            self.machine_status_label.setText("Disconnected · GRBL-compatible controllers only")
            self.machine_badge.setText("●  SIMULATION ONLY")
        elif not identified:
            hs = getattr(self, "handshake", None)
            text = hs.status_text(self._clock()) if hs is not None else "waiting for a GRBL firmware response"
            self.machine_status_label.setText(f"Serial connected · {text}")
            self.machine_badge.setText("●  IDENTIFYING")
        else:
            position_state = "position verified" if self.position_verified else "home/verify position to enable motion"
            self.machine_status_label.setText(
                f"{getattr(self.grbl_capabilities, 'firmware_name', 'GRBL')} {self.grbl_capabilities.version} · {state} · {position_state}"
            )
            self.machine_badge.setText("●  GRBL CONNECTED")
        if identified:
            capabilities = self.grbl_capabilities
            options = f" · options {capabilities.options}" if capabilities.options else ""
            position = ""
            if self.grbl_status and self.grbl_status.machine_position:
                xyz = self.grbl_status.machine_position
                position = f"\nMachine XYZ: {xyz[0]:.3f}, {xyz[1]:.3f}, {xyz[2]:.3f} mm"
            pins = (
                f"\nActive input pins: {self.grbl_status.pins}"
                if self.grbl_status and self.grbl_status.pins
                else ""
            )
            self.machine_info_label.setText(
                f"Axes: {capabilities.axes}{options}{position}{pins}"
            )
        else:
            self.machine_info_label.setText("Motion commands remain disabled until GRBL is identified and Idle.")

    @staticmethod
    def machine_state_text(connected: bool, identified: bool, state: str, verified: bool, running: bool) -> str:
        if not connected:
            return "Disconnected / simulation only"
        if state.casefold().startswith("alarm"):
            return "ALARM"
        if running or state.casefold() in {"run", "jog", "home"}:
            return "RUNNING"
        if identified and verified:
            return "Connected - ready"
        return "Connected - not homed"

    def _record_fault(self, line: str) -> str | None:
        """GRBL alarm/error: timestamped log line, kept for the status indicator."""
        caps = getattr(self, "grbl_capabilities", None)
        description = describe_grbl_message(line, getattr(caps, "firmware", "grbl") if caps is not None else "grbl")
        if description is None:
            return None
        stamp = time.strftime("%H:%M:%S")
        self.last_fault = description
        self.fault_log = (getattr(self, "fault_log", []) + [f"[{stamp}] {description}"])[-200:]
        self.terminal_core.log("error", f"[{stamp}] {description}")
        if hasattr(self, "machine_state_indicator"):
            self.machine_state_indicator.setToolTip(f"Last fault at {stamp}: {description}")
        return description

    def _set_machine_menu_state(self, connected, identified, state, motion_ok, axes, controller_idle) -> None:
        """Machine-communication commands need a connected, identified controller (v3 Block 6)."""
        actions = getattr(self, "command_actions", {})
        lowered = str(state).casefold()
        rules = {
            "machine_home": self.readiness("home").allowed,
            "machine_hold": self.readiness("hold").allowed,
            "machine_resume": self.readiness("resume").allowed,
            "machine_reset_connection": bool(connected),
            "machine_test": bool(connected or (hasattr(self, "port_combo") and self.port_combo.currentData())),
        }
        for axis in "XYZ":
            for suffix in ("m", "p"):
                rules[f"machine_jog_{axis.lower()}{suffix}"] = bool(motion_ok and axis in axes)
        for name, enabled in rules.items():
            action = actions.get(name)
            if action is not None:
                action.setEnabled(enabled)
        if getattr(self, "connect_action", None) is not None:
            self.connect_action.setText("Disconnect" if connected else "Connect")

    def _update_status_indicator(self, connected: bool, identified: bool, state: str) -> None:
        if not hasattr(self, "machine_state_indicator"):
            return
        text = self.machine_state_text(connected, identified, state, self.position_verified, self._program_running())
        fault = getattr(self, "last_fault", "")
        if text == "ALARM" and fault.startswith("ALARM"):
            text = fault.split(":")[0]  # e.g. "ALARM 1"
        colors = {"RUNNING": theme_color("warning"), "Connected - ready": theme_color("ok")}
        color = theme_color("error") if text.startswith("ALARM") else colors.get(text, theme_color("muted"))
        self.machine_state_indicator.setText(text)
        self.machine_state_indicator.setStyleSheet(f"color: {color}; font-weight: 700;")

    def _console_log(self, line: str, level: str = "info") -> None:
        self.terminal_core.log(level, line)

    def _critical_box(self, parent, title: str, text: str, *args):
        """QMessageBox.critical that also logs the failure in the terminal."""
        if hasattr(self, "terminal_core"):
            self.terminal_core.log("error", f"{title}: {text}")
        return QMessageBox.critical(parent, title, text, *args)

    def _terminal_takeover(self, machine_dock_visible: bool) -> None:
        if hasattr(self, "terminal"):
            if getattr(self, "ui_mode", "design") == "machine":
                self.terminal.takeover(False)  # Machine mode: the terminal is the console
                return
            self.terminal.takeover(bool(machine_dock_visible))

    # ------------------------------------------------------------ Design / Machine mode (v4 Block 8)
    MODE_HIDDEN_IN_MACHINE = ("through_toggle", "measure_button", "measure_result")

    def set_ui_mode(self, mode: str) -> None:
        """Switch the main window's layout. Never disconnects, stops a program or changes the project."""
        mode = "machine" if mode == "machine" else "design"
        previous = getattr(self, "ui_mode", "design")
        if getattr(self, "_mode_applied", False):
            if previous == mode:
                self._sync_mode_buttons()
                return
            if previous == "machine" and not self._leave_machine_mode_ok():
                self._sync_mode_buttons()  # cancelled: stay in Machine mode
                return
            self.settings.setValue(f"window/state_{previous}", self.saveState())
        self.ui_mode = mode
        self._mode_applied = True
        self.settings.setValue("ui/mode", mode)
        machine = mode == "machine"
        restored = False
        state = self.settings.value(f"window/state_{mode}")
        if state:
            try:
                restored = bool(self.restoreState(state))
            except TypeError:
                restored = False
        if machine and not restored:
            self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.machine_dock)
            self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.terminal)
        elif not machine and not restored:
            self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.machine_dock)
            self.machine_dock.hide()
        # what each mode shows, whatever the saved layout says
        self.project_panel.setVisible(not machine)
        self.project_panel_area.setVisible(not machine)
        self.cam_tabs_dock.setVisible(not machine)
        for name in self.MODE_HIDDEN_IN_MACHINE:
            widget = getattr(self, name, None)
            if widget is not None:
                widget.setVisible(not machine)
        if machine:
            self.machine_dock.show()
            self.terminal.show()
            self.terminal.takeover(False)
        else:
            self.machine_dock.hide()  # v5 Block 1: Setup mode has no machine controls
        self._set_machine_tab_visible("Console", not machine)  # the terminal is the console in Machine mode
        tabs = getattr(self, "workflow_tabs", None)
        if tabs is not None:
            if machine:
                tabs.setCurrentIndex(0)  # the machine runs this window's own workflow
            for index in range(1, tabs.count()):
                tabs.setTabEnabled(index, not machine)
        self._apply_machine_visibility()  # menus follow the mode
        self._show_kill_and_terminal_for_mode()
        self._place_kill_dock()
        if machine and not restored:
            # v9 Block 4: wide enough for the jog pad and the control strip side by side
            self.resizeDocks([self.machine_dock], [max(600, int(self.width() * 0.53))], Qt.Orientation.Horizontal)
        self._sync_mode_buttons()

    def _in_setup_mode(self) -> bool:
        """Setup mode, once a mode has been applied (start-up always applies one; a window that never had a
        mode applied, such as a bare test window, is not restricted)."""
        return bool(getattr(self, "_mode_applied", False)) and getattr(self, "ui_mode", "design") != "machine"

    def _kill_and_terminal_wanted(self) -> bool:
        """Machine mode always; Setup mode only while a job runs in the background (or a pause has not
        yet been confirmed stopped and retracted)."""
        if not self._in_setup_mode():
            return True
        return bool(self._background_job_active())

    def _background_job_active(self) -> bool:
        return bool(getattr(self, "background_job", False) and (self._program_running() or self._machine_busy()))             or getattr(self, "_pause_state", "") not in ("", "paused")

    def _machine_busy(self) -> bool:
        """Something is moving or turning: a program, a jog, homing, or the spindle / beam on."""
        if self.grbl_controller is None:
            return bool(self._program_running())
        status = self.grbl_status
        state = status.state.casefold() if status is not None else ""
        spindle = (status.spindle_rpm or 0.0) if status is not None else 0.0
        return bool(self._program_running() or state in ("run", "jog", "home") or spindle > 0.0
                    or getattr(self, "homing_in_progress", False))

    def _show_kill_and_terminal_for_mode(self) -> None:
        wanted = self._kill_and_terminal_wanted()
        terminal = getattr(self, "terminal", None)
        if terminal is not None:
            terminal.setVisible(wanted)
            if wanted:
                terminal.takeover(False)
        dock = getattr(self, "kill_dock", None)
        if dock is not None:
            dock.setVisible(wanted)
        label = getattr(self, "background_job_label", None)
        if label is not None:
            show = getattr(self, "ui_mode", "design") != "machine" and self._background_job_active()
            if show:
                label.setText(self._background_status_text())
            label.setVisible(show)

    def _enter_setup_for_open(self) -> bool:
        """Opening a part or file switches to Setup mode first (v5 Block 1); False if the user stayed."""
        if getattr(self, "ui_mode", "design") == "machine":
            self.set_ui_mode("design")
        return getattr(self, "ui_mode", "design") != "machine"

    # ------------------------------------------------------------ background jobs (v5 Block 2)
    def _job_label(self) -> str:
        progress = getattr(self, "gcode_progress", None) or {}
        return str(progress.get("label") or "The program")

    def _job_in_progress(self) -> bool:
        """A program streams, or a paused job waits to be resumed."""
        return bool(self._program_running() or getattr(self, "paused_job", None))

    def _leave_machine_mode_ok(self) -> bool:
        """Leaving Machine mode with the machine busy: background (with a warning), pause, or stay."""
        if not self._machine_busy():
            self.background_job = False
            return True
        if not self._program_running():
            QMessageBox.information(
                self, "The machine is moving",
                "The machine is jogging or homing, or the spindle is on. Let it stop (or stop it) before "
                "switching to Setup mode.")
            return False
        dialog = LeaveMachineModeDialog(self._job_label(), self)
        dialog.exec()
        if dialog.choice == "background":
            self.background_job = True
            self.terminal_core.log("warning", f"{self._job_label()} keeps running in the background: "
                                              "monitor the machine closely.")
            return True
        if dialog.choice == "pause":
            return self.pause_job()
        return False

    def _background_status_text(self) -> str:
        progress = getattr(self, "gcode_progress", None) or {}
        total = int(progress.get("lines", 0) or 0)
        done = max(0, int(progress.get("acked", 0) or 0) - int(progress.get("start_line", 1) or 1) + 1)
        percent = f" {100 * done // total}%" if total else ""
        state = self.grbl_status.state if self.grbl_status is not None else ""
        if self._pause_state and self._pause_state != "paused":
            return f"Pausing {self._job_label()}... (Machine mode)"
        return f"Running: {self._job_label()}{percent} {state} · Machine mode".strip()

    # ------------------------------------------------------------ pause with retract (v5 Block 2)
    def pause_job(self) -> bool:
        """Pause: feed hold, spindle (and beam) off, then lift the tool by the machine's pause retract."""
        if self.grbl_controller is None or not self._program_running():
            return False
        self._pause_state = "holding"
        self._pause_info = {"label": self._job_label(), "retract": True, "offset": self.stream_source_offset}
        self._pause_deadline = time.monotonic() + PAUSE_STAGE_TIMEOUT_S
        self._pause_warned = False
        self._send_realtime(b"!", "Pause: feed hold (!)")
        self.terminal_core.log("info", "Pause: waiting for the machine to stop, then the spindle stops and the tool lifts.")
        self._show_kill_and_terminal_for_mode()
        return True

    def _pause_retract_distance(self) -> float:
        machine = self.current_machine
        if machine is None:
            return 0.0
        if self.undercut_tool_loaded():  # v10 Block 9: never lift an undercut tool inside material
            from basicam.cut_direction import UNDERCUT_BACK_OUT

            self.terminal_core.log("warning", f"Pause: {UNDERCUT_BACK_OUT}")
            self.statusBar().showMessage(UNDERCUT_BACK_OUT, 15000)
            return 0.0
        wanted = max(0.0, float(getattr(machine, "pause_retract_mm", 5.0) or 0.0))
        if wanted <= 0.0:
            return 0.0
        z_now = float(self.motion_guard.position()[2])
        distance = min(wanted, self._z_top(KILL_Z_STOP_MARGIN_MM) - z_now)
        if distance <= 0.001:
            return 0.0
        try:
            problems = self.motion_guard.check_axis_jog("Z", distance)
        except Exception:
            problems = []
        if problems:
            self.terminal_core.log("warning", f"Pause: no retract ({problems[0].text}).")
            return 0.0
        return distance

    def _advance_pause(self, status) -> None:
        stage = getattr(self, "_pause_state", "")
        if stage in ("", "paused", "failed"):
            return
        state = status.state.casefold()
        now = time.monotonic()
        info = self._pause_info
        if state.startswith("alarm") and stage in ("reset", "retracting"):
            self._pause_state = "failed"
            self.position_verified = False
            self.terminal_core.log("error", "Pause: the controller went into alarm after the reset; the position "
                                            "is no longer verified. Home before resuming.")
            self._show_kill_and_terminal_for_mode()
            return
        if stage == "holding" and state == "hold:0":
            pump = getattr(self, "program_pump", None)
            info["resume_index"] = pump.index_for_number(status.line_number) if pump is not None else None
            info["lines"] = list(self.stream_lines)
            self._send_realtime(b"\x9e", "Pause: spindle stop")
            self._pause_state, self._pause_deadline = "spindle", now + PAUSE_STAGE_TIMEOUT_S
        elif stage == "spindle" and status.spindle_off_confirmed():
            if info.get("resume_index") is None:
                # the exact line is unknown: stay in the hold with the spindle stopped, never guess a line
                info["retract"] = False
                self.terminal_core.log("warning", "Paused with the spindle stopped. The controller did not report the "
                                                  "executing line (Ln), so the tool was not lifted; Resume continues the hold.")
                self._finish_pause()
            else:
                pump = getattr(self, "program_pump", None)
                if pump is not None:
                    pump.stop()
                self._pause_state, self._pause_deadline = "reset", now + PAUSE_STAGE_TIMEOUT_S
                self._finish_stream(False)
                self._send_realtime(b"\x18", "Pause: soft reset (the machine is stopped, its position is kept)")
        elif stage == "reset" and state == "idle":
            distance = self._pause_retract_distance()
            if distance > 0.0:
                info["retract_z"] = float(self.motion_guard.position()[2]) + distance
                feed = self._kill_retract_feed() if hasattr(self, "_kill_retract_feed") else 300.0
                self.grbl_controller.send_line(f"$J=G91 G21 Z{distance:.3f} F{feed:.0f}")
                self.terminal_core.log("command", f"Pause: lift Z {distance:.3f} mm")
                self._pause_state, self._pause_deadline = "retracting", now + PAUSE_STAGE_TIMEOUT_S
            else:
                self._finish_pause()
        elif stage == "retracting" and state == "idle":
            target = info.get("retract_z")
            if target is None or abs(float(self.motion_guard.position()[2]) - target) < 0.05:
                self._finish_pause()
        if self._pause_state not in ("paused", "failed") and now > self._pause_deadline and not self._pause_warned:
            self._pause_warned = True
            self.terminal_core.log("warning", f"Pause has not finished ({self._pause_state}); KILL stays visible.")

    def _finish_pause(self) -> None:
        self._pause_state = "paused"
        self.paused_job = dict(self._pause_info)
        where = (f" at line {self.paused_job['offset'] + self.paused_job['resume_index'] + 1}"
                 if self.paused_job.get("resume_index") is not None else "")
        self.terminal_core.log("info", f"Paused {self.paused_job['label']}{where}. Resume it from Machine mode.")
        self._show_kill_and_terminal_for_mode()
        self._set_machine_controls()

    def resume_paused_job(self) -> bool:
        """Machine mode only: back over the paused point, spindle on, plunge, continue from the exact line."""
        job = getattr(self, "paused_job", None)
        if job is None:
            return False
        if self._in_setup_mode():
            self._refuse(readiness_rules.Readiness(False, readiness_rules.SETUP_MODE_REASON, "Machine mode"), "Resume")
            return False
        if not job.get("retract"):
            self._send_realtime(b"~", "Resume (~)")
            self.paused_job, self._pause_state = None, ""
            return True
        lines, index = job["lines"], int(job["resume_index"])
        program = parse_program("\n".join(lines))
        line = index + 1
        safe_z = float(getattr(self.active_setup, "safe_z_mm", 5.0)) + max(
            (p.position[2] for p in program.lines[:line]), default=0.0)
        preamble = build_resume_preamble(program, line, safe_z, manual_spindle=self.manual_spindle_box.isChecked())
        ok = self.start_program_stream(preamble + lines[index:], f"Resume {job['label']}",
                                       start_line=job["offset"] + line)
        if ok:
            self.paused_job, self._pause_state = None, ""
        return ok

    # ------------------------------------------------------------ the running job cannot be edited (v5 Block 2)
    def _start_job_lock(self) -> None:
        self._job_lock = {"parts": len(self.parts), "setups": len(self.setups)}
        self._job_lock["fingerprint"] = self._job_fingerprint()

    @staticmethod
    def _plain_repr(value) -> str:
        return re.sub(r" at 0x[0-9A-Fa-f]+", "", repr(value))

    def _job_fingerprint(self):
        lock = self._job_lock or {"parts": 0, "setups": 0}
        parts = []
        for part in self.parts[:lock["parts"]]:
            bounds = tuple(round(float(v), 4) for v in part.mesh.bounds) if part.mesh is not None and part.mesh.n_points else None
            parts.append((part.name, getattr(part.role, "value", part.role), bounds))
        setups = [self._plain_repr(setup) for setup in self.setups[:lock["setups"]]]
        return len(self.parts) >= lock["parts"], parts, len(self.setups) >= lock["setups"], setups

    def _locked_fixtures(self) -> list:
        return [f for f in getattr(getattr(self, "fixture_manager", None), "fixtures", []) or [] if getattr(f, "locked", False)]

    def _edit_lock_active(self) -> bool:
        if self._job_lock is not None and not self._program_running() and self._machine_and_spindle_stopped():
            self._job_lock = None  # stopped: the job may be edited again
        return self._job_lock is not None

    def _enforce_job_lock(self, label: str) -> None:
        if self._job_lock is None or self._job_fingerprint() == self._job_lock["fingerprint"]:
            return
        undo = getattr(self, "_undo_stack", [])
        if undo:
            _label, snap = undo.pop()
            self._history_restore(snap)
            self._refresh_history_action_states()
        message = (f"{label} refused: the running job cannot be edited until the machine and spindle are stopped. "
                   "Add a new instance or open a new workflow tab for the next job.")
        self.terminal_core.log("warning", message)
        self.statusBar().showMessage(message, 8000)

    # ------------------------------------------------------------ opening files during a job (v5 Block 2)
    def _open_target(self, kind: str, label: str) -> str | None:
        """'here', 'tab' or 'instance' (None: cancelled). Opening switches to Setup mode first."""
        if not self._enter_setup_for_open():
            return None
        if not self._job_in_progress():
            return "here"
        instance_ok = kind == "part"
        reason = "" if instance_ok else "A project or stock opens in a new tab while a job runs."
        dialog = OpenDuringJobDialog(label, instance_ok, reason, self)
        dialog.exec()
        return None if dialog.choice == "cancel" else dialog.choice

    def _running_job_bounds_machine(self):
        """The running job's extent (its stock and parts, as placed) in machine coordinates."""
        lock = self._job_lock or {"parts": len(self.parts)}
        bounds = [p.mesh.bounds for p in self.parts[:lock["parts"]] if p.mesh is not None and p.mesh.n_points]
        union = bounds_union(bounds)
        if union is None:
            return None
        wco = tuple(float(v) for v in self.motion_guard.work_offset())
        return (union[0] + wco[0], union[1] + wco[0], union[2] + wco[1], union[3] + wco[1],
                union[4] + wco[2], union[5] + wco[2])

    def _add_running_job_keep_out(self):
        """A locked KEEP OUT box around the running job, absolute in the workspace (machine coordinates)."""
        box = self._running_job_bounds_machine()
        if box is None:
            return None
        label = self._job_label()
        index = len(self.fixture_manager.fixtures) + 1
        fixture = WorkholdingFixture(
            fixture_id=f"KEEP_{index:02d}", name=f"KEEP OUT · {label}", kind="Running job",
            position_mm=((box[0] + box[1]) / 2, (box[2] + box[3]) / 2, box[4]),
            dimensions_mm=(box[1] - box[0], box[3] - box[2], box[5] - box[4]),
            clearance_margin_mm=0.0, keep_out=True, locked=True, machine_absolute=True)
        self.fixture_manager.add_fixture(fixture)
        self._refresh_fixtures_list()
        return fixture

    def import_as_new_instance(self) -> list:
        """Add parts as a new instance in the current setup table: the running job becomes a locked KEEP OUT
        (absolute in the workspace) and the new parts are placed relative to it, in a new setup."""
        from basicam.transforms import translate_part

        paths = self._choose_part_paths("Import part(s) for the next job")
        if not paths:
            return []
        keep_out = self._add_running_job_keep_out()
        running = self.active_setup
        self.setups.append(MachiningSetup(
            name=f"Setup {len(self.setups) + 1} (next job)", orientation=running.orientation,
            color=SETUP_PALETTE[len(self.setups) % len(SETUP_PALETTE)], work_offset=running.work_offset,
            safe_z_mm=running.safe_z_mm))
        self.active_setup_index = len(self.setups) - 1
        new_parts = self._load_part_paths(paths, replace_workspace=False)
        if keep_out is not None and new_parts:
            wco = tuple(float(v) for v in self.motion_guard.work_offset())
            px, py, pz = keep_out.position_mm
            dx, dy, dz = keep_out.dimensions_mm
            keep_work = (px - dx / 2 - wco[0], px + dx / 2 - wco[0], py - dy / 2 - wco[1], py + dy / 2 - wco[1])
            union = bounds_union([p.mesh.bounds for p in new_parts if p.mesh is not None and p.mesh.n_points])
            machine = self.current_machine
            travel = tuple(machine.travel_mm[:2]) if machine is not None else None
            if union is not None:
                shift = placement_beside(keep_work, union, travel)
                for part in new_parts:
                    moved = translate_part(part, (shift[0], shift[1], 0.0))  # mesh, edges and B-rep together
                    part.mesh, part.edge_mesh = moved.mesh, moved.edge_mesh
                    part.brep_shape, part.solid_shape = moved.brep_shape, moved.solid_shape
                self.terminal_core.log("info", f"New instance: {len(new_parts)} part(s) placed beside the KEEP OUT "
                                               f"(+{shift[0]:.1f}, +{shift[1]:.1f} mm from where they were).")
        self._refresh_setup_combo() if hasattr(self, "_refresh_setup_combo") else None
        self._refresh_operation_stack()
        self._refresh_parts()
        self._refresh_scene(reset_camera=False)
        return new_parts

    def _refresh_fixtures_list(self) -> None:
        widget = getattr(self, "fixtures_list", None)
        if widget is None:
            return
        widget.clear()
        for fix in self.fixture_manager.fixtures:
            tag = " · KEEP OUT" if fix.keep_out else ""
            tag += " · locked, machine coordinates" if getattr(fix, "locked", False) else ""
            widget.addItem(f"{fix.fixture_id}: {fix.name} @ {fix.position_mm}{tag}")

    def _load_fixtures(self, items: list) -> None:
        from dataclasses import fields as _fields

        known = {f.name for f in _fields(WorkholdingFixture)}
        self.fixture_manager.fixtures = []
        for item in items:
            data = {k: v for k, v in dict(item or {}).items() if k in known}
            for key in ("position_mm", "dimensions_mm"):
                if key in data:
                    data[key] = tuple(float(v) for v in data[key])
            try:
                self.fixture_manager.add_fixture(WorkholdingFixture(**data))
            except TypeError:
                continue
        self._refresh_fixtures_list()

    # --- v8 Block 7: the machine table, clamps, fixtures and parts on fixtures ------------------
    def _table_spec(self):
        from basicam.machine_table import TableSpec

        machine = getattr(self, "current_machine", None)
        return TableSpec.from_dict(getattr(machine, "table", {}) or {}) if machine is not None else None

    def _draw_zero_markers(self) -> None:
        """The machine zero (always, the grid's origin) and the part zero (the view's origin, G-code 0,0,0),
        which is shown only once there is a part (v11 Block 2)."""
        for name in ("part-zero-marker", "machine-zero-marker"):
            self.plotter.remove_actor(name, render=False)
        machine_zero = self._machine_zero_scene()
        has_part = any(p.role is not PartRole.STOCK and p.mesh is not None and p.mesh.n_points for p in self.parts)
        part_label = f"Part zero ({self._part_zero_wcs()})"
        markers = []
        if has_part and float(np.linalg.norm(machine_zero)) < 1e-6:
            markers.append(("part-zero-marker", np.zeros(3), f"{part_label} = machine zero", 11, "highlight", 12))
        else:
            markers.append(("machine-zero-marker", machine_zero, "Machine zero", 10, "muted", 9))
            if has_part:
                markers.append(("part-zero-marker", np.zeros(3), part_label, 11, "highlight", 12))
        for name, point, label, font, token, size in markers:
            try:
                self.plotter.add_point_labels(np.asarray([point], dtype=float), [tr(label)], name=name, font_size=font_px(font),
                                              text_color=theme_color("text"), point_color=theme_color(token),
                                              point_size=size, render_points_as_spheres=True, shape_opacity=0.0,
                                              always_visible=True, pickable=False, render=False)
            except Exception:
                pass  # a marker is a convenience: never let it break the scene

    def planned_part_zero(self) -> tuple[float, float, float] | None:
        """Machine coordinates of the active setup's part zero as planned at import (or set earlier)."""
        setups = getattr(self, "setups", None) or []
        index = int(getattr(self, "active_setup_index", 0) or 0)
        if not 0 <= index < len(setups):
            return None
        active = setups[index]
        same_offset = [s for s in setups if s.work_offset == active.work_offset]
        zero = next((s.part_zero_mpos for s in [active, *same_offset, *setups] if s.part_zero_mpos), None)
        return tuple(float(v) for v in zero[:3]) if zero else None

    def _wco(self) -> np.ndarray:
        """Part zero in machine coordinates: reported by the controller, else planned, else machine zero."""
        return np.asarray(self.motion_guard.work_offset(), dtype=float) if hasattr(self, "motion_guard") else np.zeros(3)

    def _machine_zero_scene(self) -> np.ndarray:
        """Where machine zero lies in the view (the view is in part-zero coordinates)."""
        return -self._wco()

    def _build_table_items_box(self) -> QWidget:
        from basicam.machine_table import CLAMP_PRESETS

        box = QGroupBox("Table, clamps and fixtures")
        layout = QVBoxLayout(box)
        row = QHBoxLayout()
        self.clamp_preset_combo = QComboBox()
        self.clamp_preset_combo.addItems(list(CLAMP_PRESETS))
        row.addWidget(self.clamp_preset_combo, 1)
        self.place_clamp_btn = QPushButton("Place clamp")
        self.place_clamp_btn.setToolTip("The clamp follows the mouse with its stud in the nearest T-slot; click to place it.")
        self.place_clamp_btn.clicked.connect(lambda: self._start_table_placing("clamp"))
        row.addWidget(self.place_clamp_btn)
        self.place_fixture_btn = QPushButton("Place fixture")
        self.place_fixture_btn.clicked.connect(lambda: self._start_table_placing("fixture"))
        row.addWidget(self.place_fixture_btn)
        layout.addLayout(row)
        self.table_items_list = QListWidget()
        self.table_items_list.setMaximumHeight(110)
        self.table_items_list.currentRowChanged.connect(self._table_item_selected)
        layout.addWidget(self.table_items_list)
        sizes = QGridLayout()
        self.table_item_fields = {}
        for i, (key, title) in enumerate((("x", "X"), ("y", "Y"), ("z", "Z"), ("length", "Length"), ("width", "Width"),
                                          ("height", "Height"))):
            spin = self._double_spin(0.0, -5000.0, 5000.0, 2)
            sizes.addWidget(QLabel(title), i // 3 * 2, i % 3)
            sizes.addWidget(spin, i // 3 * 2 + 1, i % 3)
            self.table_item_fields[key] = spin
        layout.addLayout(sizes)
        buttons = QHBoxLayout()
        for text, slot in (("Apply size / position", self._apply_table_item_fields), ("Duplicate", self._duplicate_table_item),
                           ("Remove", self._remove_table_item)):
            button = QPushButton(text)
            button.clicked.connect(slot)
            buttons.addWidget(button)
        layout.addLayout(buttons)
        support = QFormLayout()
        self.support_part_combo = QComboBox()
        support.addRow("Part / stock", self.support_part_combo)
        self.support_fixture_combo = QComboBox()
        support.addRow("On fixture", self.support_fixture_combo)
        self.support_mode_combo = QComboBox()
        self.support_mode_combo.addItem("On its top face", "top")
        self.support_mode_combo.addItem("Inset (depth below)", "inset")
        support.addRow("Placement", self.support_mode_combo)
        self.support_depth = self._double_spin(0.0, -1000.0, 1000.0, 3)
        self.support_depth.setToolTip("Inset: from the fixture's top to the part's top (how far the part stands above it).")
        support.addRow("Depth", self.support_depth)
        self.support_lock = QCheckBox("Lock to fixture")
        self.support_lock.setToolTip("The part (and its billet) moves with the fixture and cannot be moved on its own.")
        support.addRow("", self.support_lock)
        layout.addLayout(support)
        place_row = QHBoxLayout()
        on_fixture = QPushButton("Place on fixture")
        on_fixture.clicked.connect(self._place_selected_on_fixture)
        place_row.addWidget(on_fixture)
        on_table = QPushButton("Rest on table")
        on_table.clicked.connect(self._rest_selected_on_table)
        place_row.addWidget(on_table)
        layout.addLayout(place_row)
        return box

    def _start_table_placing(self, kind: str) -> None:
        from basicam.machine_table import PlacedClamp, clamp_size

        spec = self._table_spec()
        if kind == "clamp":
            preset = self.clamp_preset_combo.currentText() if hasattr(self, "clamp_preset_combo") else "Step clamp"
            length, width, height = clamp_size(preset, spec.slot_opening_mm if spec is not None else 8.0)
            item = PlacedClamp(f"Clamp {len(self.table_clamps) + 1}", preset, length_mm=length, width_mm=width, height_mm=height)
        else:
            item = WorkholdingFixture(fixture_id=f"FIX_{len(self.fixture_manager.fixtures) + 1:02d}",
                                      name=f"Fixture {len(self.fixture_manager.fixtures) + 1}", kind="Fixture Plate",
                                      dimensions_mm=(80.0, 60.0, 20.0), keep_out=False, machine_absolute=True)
        self._table_placing = {"kind": kind, "item": item}
        where = "into the nearest T-slot" if spec is not None else "on the table plane"
        self.statusBar().showMessage(f"Place {kind}: it follows the mouse {where}; click to place, Esc cancels.", 6000)

    def _cancel_table_placing(self) -> None:
        self._table_placing = None
        if hasattr(self, "plotter"):
            self.plotter.remove_actor("table-item-preview", render=True)
        self.statusBar().showMessage("Placing canceled.", 2000)

    def _table_point_at(self, position: QPoint):
        """The mouse on the table top (machine coordinates), or on Z 0 of the work without a table."""
        spec = self._table_spec()
        wco = self._wco()
        z_scene = (spec.top_z_mm - wco[2]) if spec is not None else 0.0
        point = self._ray_point_at_z(position, z_scene)
        return None if point is None else point + wco

    def _ray_point_at_z(self, position: QPoint, z_scene: float):
        """Where the view ray through the mouse meets the horizontal plane at ``z_scene`` (view coordinates)."""
        scale = self.plotter.interactor.devicePixelRatioF()
        height = self.plotter.render_window.GetSize()[1]
        renderer = self.plotter.renderer
        points = []
        for depth in (0.0, 1.0):
            renderer.SetDisplayPoint(float(position.x() * scale), float(height - position.y() * scale), depth)
            renderer.DisplayToWorld()
            world = np.asarray(renderer.GetWorldPoint(), dtype=float)
            if abs(world[3]) < 1e-12:
                return None
            points.append(world[:3] / world[3])
        near, far = points
        ray = far - near
        if abs(ray[2]) < 1e-12:
            return None
        t = (z_scene - near[2]) / ray[2]
        return near + ray * t

    def _snapped_table_item(self, machine_point):
        """The item being placed, at the mouse (a clamp's stud snapped into the nearest slot)."""
        from basicam.machine_table import snap_clamp

        placing = self._table_placing
        spec = self._table_spec()
        item = placing["item"]
        x, y = float(machine_point[0]), float(machine_point[1])
        if placing["kind"] == "clamp":
            return snap_clamp(spec, item, x, y)
        z = spec.top_z_mm if spec is not None else float(machine_point[2])
        if spec is not None:
            hit = spec.nearest_slot(x, y)
            if hit is not None:  # a fixture's centre snaps onto a slot line too, and slides along it
                x, y = hit[1][0], hit[1][1]
        item.position_mm = (x, y, z)
        return item

    def _item_box(self, kind: str, item) -> tuple:
        spec = self._table_spec()
        if kind == "clamp":
            return item.box(spec.slot_direction if spec is not None else "X")
        px, py, pz = item.position_mm
        dx, dy, dz = item.dimensions_mm
        return (px - dx / 2, px + dx / 2, py - dy / 2, py + dy / 2, pz, pz + dz)

    def _table_preview_at(self, machine_point) -> None:
        placing = self._table_placing
        if not placing:
            return
        item = self._snapped_table_item(machine_point)
        x0, x1, y0, y1, z0, z1 = self._item_box(placing["kind"], item)
        wco = self._wco()
        box = pv.Box(bounds=(x0 - wco[0], x1 - wco[0], y0 - wco[1], y1 - wco[1], z0 - wco[2], z1 - wco[2]))
        colour = theme_color("keepout" if placing["kind"] == "clamp" else "fixture")
        self.plotter.add_mesh(box, color=colour, opacity=0.45, name="table-item-preview", pickable=False, render=True)

    def _table_place_at(self, machine_point):
        """The click: the clamp / fixture is placed where it is shown (one undo step)."""
        placing = self._table_placing
        if not placing:
            return None
        item = self._snapped_table_item(machine_point)
        self._push_history("Place clamp" if placing["kind"] == "clamp" else "Place fixture")
        if placing["kind"] == "clamp":
            self.table_clamps.append(item)
        else:
            self.fixture_manager.add_fixture(item)
            self._refresh_fixtures_list()
        self._table_placing = None
        self.plotter.remove_actor("table-item-preview", render=False)
        self._refresh_table_items()
        self._refresh_scene(reset_camera=False)
        self.statusBar().showMessage(f"{item.name} placed. Set its size and position below, or drag the fields.", 4000)
        return item

    def _table_items(self) -> list[tuple[str, object]]:
        out = [("clamp", c) for c in self.table_clamps]
        out += [("fixture", f) for f in self.fixture_manager.fixtures if not getattr(f, "keep_out", False)]
        return out

    def _refresh_table_items(self) -> None:
        widget = getattr(self, "table_items_list", None)
        if widget is None:
            return
        widget.blockSignals(True)
        widget.clear()
        for kind, item in self._table_items():
            if kind == "clamp":
                where = f"slot {item.slot_index + 1}" if item.slot_index >= 0 else "free"
                widget.addItem(f"{item.name} · {item.preset} · {where}")
            else:
                widget.addItem(f"{item.name} · fixture")
        widget.blockSignals(False)
        if hasattr(self, "support_fixture_combo"):
            self.support_fixture_combo.clear()
            for fixture in self.fixture_manager.fixtures:
                if not getattr(fixture, "keep_out", False):
                    self.support_fixture_combo.addItem(fixture.name, fixture.fixture_id)
        if hasattr(self, "support_part_combo"):
            self.support_part_combo.clear()
            for part in self.parts:
                self.support_part_combo.addItem(part.name)

    def _table_item_selected(self, row: int) -> None:
        items = self._table_items()
        if not 0 <= row < len(items):
            return
        kind, item = items[row]
        if kind == "clamp":
            values = {"x": item.x_mm, "y": item.y_mm, "z": item.z_mm, "length": item.length_mm, "width": item.width_mm,
                      "height": item.height_mm}
        else:
            (px, py, pz), (dx, dy, dz) = item.position_mm, item.dimensions_mm
            values = {"x": px, "y": py, "z": pz, "length": dx, "width": dy, "height": dz}
        for key, spin in self.table_item_fields.items():
            spin.setValue(float(values[key]))

    def _apply_table_item_fields(self) -> None:
        """Resize / position the selected clamp or fixture by its fields; parts locked to a fixture follow."""
        row = self.table_items_list.currentRow()
        items = self._table_items()
        if not 0 <= row < len(items):
            return
        kind, item = items[row]
        v = {key: float(spin.value()) for key, spin in self.table_item_fields.items()}
        self._push_history("Edit clamp" if kind == "clamp" else "Edit fixture")
        if kind == "clamp":
            item.x_mm, item.y_mm, item.z_mm = v["x"], v["y"], v["z"]
            item.length_mm, item.width_mm, item.height_mm = v["length"], v["width"], v["height"]
        else:
            self._set_fixture_box(item, (v["x"], v["y"], v["z"]), (v["length"], v["width"], v["height"]))
        self._refresh_table_items()
        self._refresh_scene(reset_camera=False)

    def _fixture_box_scene(self, fixture) -> tuple:
        px, py, pz = fixture.position_mm
        dx, dy, dz = fixture.dimensions_mm
        if getattr(fixture, "machine_absolute", False):
            wco = self._wco()
            px, py, pz = px - wco[0], py - wco[1], pz - wco[2]
        return (px - dx / 2, py - dy / 2, pz), (px + dx / 2, py + dy / 2, pz + dz)

    def _set_fixture_box(self, fixture, position, dimensions) -> None:
        """Move / resize a fixture; locked parts on it move with its top."""
        from basicam.transforms import translate_part

        old_lo, old_hi = self._fixture_box_scene(fixture)
        fixture.position_mm = tuple(float(c) for c in position)
        fixture.dimensions_mm = tuple(float(c) for c in dimensions)
        new_lo, new_hi = self._fixture_box_scene(fixture)
        delta = ((new_lo[0] + new_hi[0] - old_lo[0] - old_hi[0]) / 2.0, (new_lo[1] + new_hi[1] - old_lo[1] - old_hi[1]) / 2.0,
                 new_hi[2] - old_hi[2])
        if max(abs(c) for c in delta) < 1e-12:
            return
        self._moving_with_fixture = True
        try:
            for part in list(self.parts):
                support = self.part_supports.get(part.name)
                if support and support.get("locked") and support.get("fixture") == fixture.fixture_id:
                    self._apply_transform(part, translate_part(part, delta), "Move with fixture")
        finally:
            self._moving_with_fixture = False

    def _duplicate_table_item(self) -> None:
        import copy

        row = self.table_items_list.currentRow()
        items = self._table_items()
        if not 0 <= row < len(items):
            return
        kind, item = items[row]
        self._push_history("Duplicate")
        twin = copy.deepcopy(item)
        if kind == "clamp":
            twin.name = f"Clamp {len(self.table_clamps) + 1}"
            twin.x_mm += twin.width_mm + 5.0
            self.table_clamps.append(twin)
        else:
            twin.fixture_id = f"FIX_{len(self.fixture_manager.fixtures) + 1:02d}"
            twin.name = f"Fixture {len(self.fixture_manager.fixtures) + 1}"
            px, py, pz = twin.position_mm
            twin.position_mm = (px + twin.dimensions_mm[0] + 5.0, py, pz)
            self.fixture_manager.add_fixture(twin)
            self._refresh_fixtures_list()
        self._refresh_table_items()
        self._refresh_scene(reset_camera=False)

    def _remove_table_item(self) -> None:
        row = self.table_items_list.currentRow()
        items = self._table_items()
        if not 0 <= row < len(items):
            return
        kind, item = items[row]
        self._push_history("Remove clamp" if kind == "clamp" else "Remove fixture")
        if kind == "clamp":
            self.table_clamps.remove(item)
        else:
            self.fixture_manager.remove_fixture(item.fixture_id)
            for name, support in list(self.part_supports.items()):
                if support.get("fixture") == item.fixture_id:
                    del self.part_supports[name]
            self._refresh_fixtures_list()
        self._refresh_table_items()
        self._refresh_scene(reset_camera=False)

    def place_part_on_fixture(self, part, fixture, mode: str = "top", depth: float = 0.0, locked: bool = False) -> bool:
        """The part (or stock) sits on the fixture's top face, or inset by ``depth`` (from the fixture's top to
        the part's top); Lock keeps it with the fixture. The support is saved with the project."""
        from basicam.machine_table import centre_over, rest_offset
        from basicam.transforms import translate_part

        if part is None or fixture is None or part.mesh is None or not part.mesh.n_points:
            return False
        lo, hi = self._fixture_box_scene(fixture)
        b = part.mesh.bounds
        dz = rest_offset(b[4], b[5], hi[2], mode, depth)
        dx, dy = centre_over((b[0], b[2]), (b[1], b[3]), lo, hi)
        self.part_supports[part.name] = {"fixture": fixture.fixture_id, "mode": mode, "depth": float(depth),
                                         "locked": bool(locked)}
        self._moving_with_fixture = True
        try:
            self._apply_transform(part, translate_part(part, (dx, dy, dz)), "Place on fixture")
        finally:
            self._moving_with_fixture = False
        self._refresh_parts()
        self._refresh_scene(reset_camera=False)
        return True

    def _place_selected_on_fixture(self) -> None:
        part = next((p for p in self.parts if p.name == self.support_part_combo.currentText()), None)
        fixture_id = self.support_fixture_combo.currentData()
        fixture = next((f for f in self.fixture_manager.fixtures if f.fixture_id == fixture_id), None)
        if part is None or fixture is None:
            self.statusBar().showMessage("Choose a part and a fixture (place a fixture first).", 4000)
            return
        self.place_part_on_fixture(part, fixture, self.support_mode_combo.currentData() or "top",
                                   float(self.support_depth.value()), self.support_lock.isChecked())

    def rest_part_on_table(self, part) -> bool:
        """The part / billet rests on the table top (no table: refused with the reason)."""
        from basicam.transforms import translate_part

        spec = self._table_spec()
        if spec is None:
            self.statusBar().showMessage("This machine has no table modeled (Machine settings > Table).", 5000)
            return False
        if part is None or part.mesh is None or not part.mesh.n_points:
            return False
        top = spec.top_z_mm - float(self._wco()[2])
        self._apply_transform(part, translate_part(part, (0.0, 0.0, top - part.mesh.bounds[4])), "Rest on table")
        self._refresh_scene(reset_camera=False)
        return True

    def _rest_selected_on_table(self) -> None:
        part = next((p for p in self.parts if p.name == self.support_part_combo.currentText()), None)
        self.rest_part_on_table(part)

    def _draw_machine_table(self) -> None:
        """The table (neutral, slots as recesses), the clamps (keep-out red) and fixtures (transparent yellow)."""
        wco = self._wco()
        spec = self._table_spec()
        if spec is not None:
            blocks = [pv.Box(bounds=(b[0] - wco[0], b[1] - wco[0], b[2] - wco[1], b[3] - wco[1], b[4] - wco[2], b[5] - wco[2]))
                      for b in spec.solid_boxes()]
            if blocks:
                mesh = blocks[0]
                for extra in blocks[1:]:
                    mesh = mesh.merge(extra)
                self.plotter.add_mesh(mesh, color=theme_color("machine_table"), opacity=0.85, name="machine-table",
                                      pickable=False, render=False)
        direction = spec.slot_direction if spec is not None else "X"
        for index, clamp in enumerate(getattr(self, "table_clamps", [])):
            x0, x1, y0, y1, z0, z1 = clamp.box(direction)
            self.plotter.add_mesh(pv.Box(bounds=(x0 - wco[0], x1 - wco[0], y0 - wco[1], y1 - wco[1], z0 - wco[2], z1 - wco[2])),
                                  color=theme_color("keepout"), opacity=0.9, name=f"table-clamp-{index}", pickable=False,
                                  render=False)
        for index, fixture in enumerate(getattr(getattr(self, "fixture_manager", None), "fixtures", []) or []):
            if getattr(fixture, "keep_out", False) or not getattr(fixture, "enabled", True):
                continue
            lo, hi = self._fixture_box_scene(fixture)
            self.plotter.add_mesh(pv.Box(bounds=(lo[0], hi[0], lo[1], hi[1], lo[2], hi[2])), color=theme_color("fixture"),
                                  opacity=0.35, name=f"fixture-body-{index}", pickable=False, render=False)

    # --- v8 Block 8: patterns ------------------------------------------------------------------
    def _pattern_by_id(self, pattern_id: str):
        return next((p for p in getattr(self, "patterns", []) if p.pattern_id == pattern_id), None)

    def _pattern_of_copy(self, copy_id: str):
        """(pattern, position key) of a copy (a part name or a sketch feature id); None for anything else."""
        for spec in getattr(self, "patterns", []):
            for key, ids in spec.copies.items():
                if copy_id in ids:
                    return spec, key
        return None

    def _pattern_source_bounds(self, spec) -> tuple | None:
        """XY bounds (xmin, xmax, ymin, ymax) of the pattern's source (work coordinates / sketch uv)."""
        if spec.target == "part":
            part = next((p for p in self.parts if p.name in spec.sources), None)
            if part is None or part.mesh is None or not part.mesh.n_points:
                return None
            b = part.mesh.bounds
            return (b[0], b[1], b[2], b[3])
        feats = [self.sketch_workflow.get_feature(i) for i in spec.sources]
        feats = [f for f in feats if f is not None]
        if not feats:
            return None
        from basicam.sketch_solver import plane_for

        plane = plane_for(feats)
        uv = np.asarray([plane.world_to_uv(p) for f in feats for p in np.asarray(f.points, dtype=float)], dtype=float)
        return (float(uv[:, 0].min()), float(uv[:, 0].max()), float(uv[:, 1].min()), float(uv[:, 1].max()))

    def _pattern_source_point(self, spec) -> tuple[float, float]:
        b = self._pattern_source_bounds(spec)
        return ((b[0] + b[1]) / 2.0, (b[2] + b[3]) / 2.0) if b is not None else (0.0, 0.0)

    def _pattern_polygon(self, spec):
        """(centre, vertices) of the pattern's construction polygon, in the sketch's uv."""
        from basicam.sketch_solver import plane_for

        poly = self.sketch_workflow.get_feature(spec.polygon_id) if spec.polygon_id else None
        if poly is None or poly.kind != "Polygon" or poly.control_points is None:
            return None
        plane = plane_for([poly])
        pts = [tuple(map(float, plane.world_to_uv(p))) for p in np.asarray(poly.control_points, dtype=float)]
        return pts[0], pts[1:]

    def _pattern_placements(self, spec, include_skipped: bool = False):
        from basicam.patterns import placements

        return placements(spec, polygon=self._pattern_polygon(spec), source_point=self._pattern_source_point(spec),
                          include_skipped=include_skipped)

    @staticmethod
    def _pattern_source_key(spec) -> str | None:
        """The position the source itself stands on (no copy is made there)."""
        return {"rect": "0,0", "circular": "0"}.get(spec.kind)

    def _pattern_area(self, spec) -> tuple | None:
        """Where copies must stay (XY): the blank / stock holding the source part, else the table."""
        if spec.target != "part":
            return None
        source = next((p for p in self.parts if p.name in spec.sources), None)
        billet = self._assigned_billet(source) if source is not None else None
        for candidate in [billet, self.stock_part]:
            if candidate is not None and candidate is not source and candidate.mesh is not None and candidate.mesh.n_points:
                b = candidate.mesh.bounds
                return (b[0], b[1], b[2], b[3])
        spec_table = self._table_spec() if hasattr(self, "_table_spec") else None
        if spec_table is not None:
            (x0, y0, _z0), (x1, y1, _z1) = spec_table.bounds()
            wco = self._wco()
            return (x0 - wco[0], x1 - wco[0], y0 - wco[1], y1 - wco[1])
        return None

    def _pattern_obstacles(self) -> list[tuple]:
        """XY boxes copies may not touch: clamps, keep-out fixtures, fixtures and keep-out zones (work coords)."""
        wco = self._wco()
        out = []
        spec_table = self._table_spec() if hasattr(self, "_table_spec") else None
        direction = spec_table.slot_direction if spec_table is not None else "X"
        for clamp in getattr(self, "table_clamps", []):
            x0, x1, y0, y1, _z0, _z1 = clamp.box(direction)
            out.append((x0 - wco[0], x1 - wco[0], y0 - wco[1], y1 - wco[1]))
        for fixture in getattr(getattr(self, "fixture_manager", None), "fixtures", []) or []:
            if getattr(fixture, "keep_out", False):
                lo, hi = self._fixture_box_scene(fixture)
                out.append((lo[0], hi[0], lo[1], hi[1]))
        machine = getattr(self, "current_machine", None)
        for zone in getattr(machine, "keep_out_zones", []) or []:
            out.append((zone.min_xyz[0] - wco[0], zone.max_xyz[0] - wco[0], zone.min_xyz[1] - wco[1], zone.max_xyz[1] - wco[1]))
        return out

    def _remove_pattern_copies(self, spec) -> None:
        """Delete every copy the pattern made (parts, their sketches and operations, sketch features)."""
        from basicam.sketch_solver import delete_entities

        tag = spec.pattern_id
        for setup in self.setups:
            setup.operations = [op for op in setup.operations
                                if not str((op.process_params or {}).get("pattern", "")).startswith(tag + ":")]
        names = {i for ids in spec.copies.values() for i in ids}
        feature_ids = [f.feature_id for f in self.sketch_workflow.features if f.feature_id in names]
        if feature_ids:
            delete_entities(self.sketch_workflow, feature_ids)
        for sketch_id in [s for s, info in self.sketch_workflow.sketches.items() if info.get("pattern") == tag]:
            del self.sketch_workflow.sketches[sketch_id]
        self.parts = [p for p in self.parts if p.name not in names]
        spec.copies = {}

    def _copy_feature(self, feat, transform_uv, owner_sketch_id=None):
        """A new sketch entity: ``feat`` with its points moved by ``transform_uv`` (uv -> uv)."""
        import copy as _copy

        from basicam.sketch_solver import plane_for

        plane = plane_for([feat])
        manager = self.sketch_workflow

        def move(points):
            if points is None:
                return None
            out = []
            for p in np.asarray(points, dtype=float).reshape(-1, 3):
                u, v = transform_uv(*plane.world_to_uv(p))
                out.append(plane.uv_to_world(u, v))
            return np.asarray(out, dtype=float)

        twin = _copy.deepcopy(feat)
        number = manager._next_number()
        manager._counter = number
        twin.feature_id = f"sk_{number:03d}"
        twin.name = f"{feat.name} copy"
        twin.points = move(feat.points)
        twin.projected_points = move(feat.projected_points) if feat.projected_points is not None else None
        twin.control_points = move(feat.control_points) if getattr(feat, "control_points", None) is not None else None
        twin.dimensions = []  # the pattern sets where it is; its size follows the source by relation
        twin.assigned_operation_name = None
        if owner_sketch_id is not None:
            twin.owner_sketch_id = owner_sketch_id
        manager.features.append(twin)
        return twin

    def apply_pattern(self, spec) -> int:
        """(Re)make the pattern's copies from its spec; skipped positions stay empty. Returns the copies made."""
        from basicam.patterns import apply_placement, placement_matrix
        from basicam.transforms import apply_to_points, transform_part

        self._remove_pattern_copies(spec)
        if spec not in self.patterns:
            self.patterns.append(spec)
        source_key = self._pattern_source_key(spec)
        made = 0
        for placement in self._pattern_placements(spec):
            if placement.key == source_key:
                continue
            ids: list[str] = []
            if spec.target == "part":
                source = next((p for p in self.parts if p.name in spec.sources), None)
                if source is None:
                    break
                matrix = placement_matrix(placement)
                moved = transform_part(source, matrix)
                twin = copy.copy(source)
                twin.name = f"{source.name} [{placement.key}]"
                twin.mesh, twin.edge_mesh = moved.mesh, moved.edge_mesh
                twin.brep_shape, twin.solid_shape = moved.brep_shape, moved.solid_shape
                self.parts.append(twin)
                ids.append(twin.name)
                source_index = self.parts.index(source)
                new_index = len(self.parts) - 1
                # its sketches (and their entities) and the operations on them follow the copy
                renamed: dict[str, str] = {}
                for sid, info in list(self.sketch_workflow.sketches.items()):
                    if info.get("part_index") != source_index or info.get("pattern"):
                        continue
                    new_sid = f"{sid}_{spec.pattern_id}_{placement.key}".replace(",", "_")
                    self.sketch_workflow.sketches[new_sid] = dict(info, part_index=new_index, pattern=spec.pattern_id,
                                                                  name=f"{info.get('name', sid)} [{placement.key}]")
                    source_features = [f for f in self.sketch_workflow.features if f.owner_sketch_id == sid]
                    twin_by_source = {}
                    for feat in source_features:
                        twin_feat = self._copy_feature(feat, lambda u, v: (u, v), new_sid)
                        twin_feat.points = apply_to_points(matrix, feat.points)
                        if feat.control_points is not None:
                            twin_feat.control_points = apply_to_points(matrix, feat.control_points)
                        ids.append(twin_feat.feature_id)
                        renamed[feat.feature_id] = twin_feat.feature_id
                        renamed[feat.name] = twin_feat.name
                        twin_by_source[feat.feature_id] = twin_feat
                    for feat in source_features:
                        if feat.kind == "Polygon" and getattr(feat, "regular", True):
                            twin = twin_by_source.get(feat.feature_id)
                            if twin is not None:
                                twin.regular = True
                                twin.guide_id = renamed.get(getattr(feat, "guide_id", ""), "")
                for setup in self.setups:
                    extra = []
                    for op in setup.operations:
                        if (op.process_params or {}).get("pattern"):
                            continue
                        target = op.target
                        if target.startswith(f"{source.name} ·"):
                            target = twin.name + target[len(source.name):]
                        elif target in renamed:
                            target = renamed[target]
                        else:
                            continue
                        clone = copy.deepcopy(op)
                        clone.target = target
                        clone.name = f"{op.name} [{placement.key}]"
                        clone.process_params = dict(clone.process_params or {}, pattern=f"{spec.pattern_id}:{placement.key}")
                        extra.append(clone)
                    setup.operations.extend(extra)
            else:
                from basicam.patterns import trimmed_inner_radius

                for fid in spec.sources:
                    feat = self.sketch_workflow.get_feature(fid)
                    if feat is None:
                        continue

                    def move(u, v, p=placement):
                        return apply_placement(p, u, v)

                    twin = self._copy_feature(feat, move)
                    if feat.kind == "Slot" and twin.control_points is not None:
                        self._pattern_slot_options(spec, twin, placement, trimmed_inner_radius)
                    if feat.kind in ("Circle", "Curve"):
                        self.sketch_workflow.relations.append(Relation("equal_radius", [(feat.feature_id, None), (twin.feature_id, None)]))
                    ids.append(twin.feature_id)
            spec.copies[placement.key] = ids
            made += 1
        self._refresh_parts()
        self._refresh_operation_stack()
        self._refresh_sketch_tree()
        self._refresh_scene(reset_camera=False)
        return made

    def _pattern_slot_options(self, spec, slot, placement, trimmed_inner_radius) -> None:
        """Slots: turn each copy by the slot angle about its own centre; radiating copies trimmed where they
        would meet (the inner end moved out), or left to continue."""
        from basicam.patterns import placements as _placements
        from basicam.sketch_solver import plane_for
        from basicam.sketch_workflow import slot_is_square

        plane = plane_for([slot])
        c1, c2, a1s = (np.asarray(plane.world_to_uv(p), dtype=float) for p in np.asarray(slot.control_points, dtype=float)[:3])
        width = 2.0 * float(np.linalg.norm(a1s - c1))
        mid = (c1 + c2) / 2.0
        if abs(spec.slot_angle_deg) > 1e-9:
            a = math.radians(spec.slot_angle_deg)
            rot = np.array([[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]])
            c1, c2, a1s = (mid + rot @ (p - mid) for p in (c1, c2, a1s))
        if spec.trim and spec.kind in ("circular", "polygon"):
            centre = np.asarray(placement.pivot, dtype=float)
            others = _placements(spec, polygon=self._pattern_polygon(spec), source_point=self._pattern_source_point(spec))
            step = 360.0 / max(len(others), 1) if spec.kind == "polygon" else (
                spec.total_angle_deg / max(int(spec.count), 1))
            r_min = trimmed_inner_radius(width, step) + width / 2.0
            inner, outer = (c1, c2) if np.linalg.norm(c1 - centre) <= np.linalg.norm(c2 - centre) else (c2, c1)
            if np.linalg.norm(inner - centre) < r_min < np.linalg.norm(outer - centre):
                direction = (outer - centre) / (float(np.linalg.norm(outer - centre)) or 1.0)
                new_inner = centre + direction * r_min
                shift = new_inner - inner
                if inner is c1:
                    a1s = a1s + shift
                    c1 = new_inner
                else:
                    c2 = new_inner
        from basicam.sketch_workflow import sample_slot

        control, outline = sample_slot(np.asarray(plane.uv_to_world(*c1)), np.asarray(plane.uv_to_world(*c2)), width, plane,
                                       "square" if slot_is_square(slot) else "round", float(getattr(slot, "corner_radius", 0.0)))
        slot.control_points, slot.points = control, outline

    def _ask_pattern_delete(self, count: int) -> str:
        """Delete on pattern copies: "break", "off" or "" (cancel)."""
        box = QMessageBox(self)
        box.setWindowTitle("Delete pattern copies")
        box.setText(f"{count} selected cop{'y is' if count == 1 else 'ies are'} part of a pattern.")
        box.setInformativeText("Break the pattern: the copies become independent and the selected ones are deleted.\n"
                               "Turn off selected: the pattern stays; those positions become empty space.")
        brk = box.addButton("Break the pattern", QMessageBox.ButtonRole.DestructiveRole)
        off = box.addButton("Turn off selected", QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        return "break" if box.clickedButton() is brk else "off" if box.clickedButton() is off else ""

    def delete_pattern_copies(self, copy_ids: list[str]) -> bool:
        """Delete pressed on copies of a pattern: Break, or Turn off selected (True when handled)."""
        found = [hit for hit in (self._pattern_of_copy(i) for i in copy_ids) if hit is not None]
        if not found:
            return False
        spec = found[0][0]
        keys = {key for s, key in found if s is spec}
        choice = self._ask_pattern_delete(len(keys))
        if choice == "break":
            self._push_history("Break pattern")
            self.patterns = [p for p in self.patterns if p is not spec]
            doomed = {i for key in keys for i in spec.copies.get(key, [])}
            for setup in self.setups:  # the remaining copies' operations become ordinary operations
                for op in setup.operations:
                    if str((op.process_params or {}).get("pattern", "")).startswith(spec.pattern_id + ":"):
                        key = op.process_params["pattern"].split(":", 1)[1]
                        if key in keys:
                            op.process_params["pattern_doomed"] = True
                        op.process_params.pop("pattern", None)
                setup.operations = [op for op in setup.operations if not (op.process_params or {}).pop("pattern_doomed", False)]
            from basicam.sketch_solver import delete_entities

            features = [f.feature_id for f in self.sketch_workflow.features if f.feature_id in doomed]
            if features:
                delete_entities(self.sketch_workflow, features)
            self.parts = [p for p in self.parts if p.name not in doomed]
            for sid, info in self.sketch_workflow.sketches.items():
                if info.get("pattern") == spec.pattern_id:
                    info.pop("pattern", None)
            self._refresh_parts()
            self._refresh_operation_stack()
            self._refresh_sketch_tree()
            self._refresh_scene(reset_camera=False)
            self.statusBar().showMessage("Pattern broken: the copies are independent now.", 4000)
            return True
        if choice == "off":
            self.open_pattern_positions(spec, keys)
            return True
        return True  # cancelled: nothing deleted

    # the positions view: a bounding box and a node per position (hollow = switched off)
    def open_pattern_positions(self, spec, chosen=()) -> None:
        self._pattern_focus = {"spec": spec, "chosen": set(chosen)}
        self._draw_pattern_focus()
        bar = getattr(self, "_pattern_focus_bar", None)
        if bar is None:
            bar = QFrame(self.plotter.interactor)
            bar.setObjectName("patternFocusBar")
            bar.setAutoFillBackground(True)
            row = QHBoxLayout(bar)
            label = QLabel("Click positions (or drag a box) to switch them off / on, then Confirm.")
            row.addWidget(label)
            confirm = QPushButton("Confirm")
            confirm.clicked.connect(self.confirm_pattern_positions)
            cancel = QPushButton("Cancel")
            cancel.clicked.connect(self.close_pattern_positions)
            row.addWidget(confirm)
            row.addWidget(cancel)
            self._pattern_focus_bar = bar
        bar.adjustSize()
        bar.move(12, 12)
        bar.show()

    def close_pattern_positions(self) -> None:
        self._pattern_focus = None
        for name in ("pattern-focus-box", "pattern-focus-on", "pattern-focus-off", "pattern-focus-chosen"):
            self.plotter.remove_actor(name, render=False)
        bar = getattr(self, "_pattern_focus_bar", None)
        if bar is not None:
            bar.hide()
        self._refresh_scene(reset_camera=False)

    def _pattern_node_points(self, spec) -> dict:
        """Position key -> world point of its node (the source's centre moved there)."""
        from basicam.patterns import apply_placement

        sx, sy = self._pattern_source_point(spec)
        z = 0.0
        plane = None
        if spec.target == "part":
            part = next((p for p in self.parts if p.name in spec.sources), None)
            z = float(part.mesh.bounds[5]) if part is not None and part.mesh is not None and part.mesh.n_points else 0.0
        else:
            from basicam.sketch_solver import plane_for

            feats = [f for f in (self.sketch_workflow.get_feature(i) for i in spec.sources) if f is not None]
            plane = plane_for(feats) if feats else None
        out = {}
        for p in self._pattern_placements(spec, include_skipped=True):
            u, v = apply_placement(p, sx, sy)
            out[p.key] = np.asarray(plane.uv_to_world(u, v) if plane is not None else (u, v, z), dtype=float)
        return out

    def _draw_pattern_focus(self) -> None:
        focus = getattr(self, "_pattern_focus", None)
        if not focus:
            return
        spec = focus["spec"]
        nodes = self._pattern_node_points(spec)
        if not nodes:
            return
        pts = np.vstack(list(nodes.values()))
        lo, hi = pts.min(axis=0) - 2.0, pts.max(axis=0) + 2.0
        self.plotter.add_mesh(pv.Box(bounds=(lo[0], hi[0], lo[1], hi[1], lo[2] - 0.5, hi[2] + 0.5)), color=theme_color("highlight"),
                              opacity=0.12, name="pattern-focus-box", pickable=False, render=False)
        groups = {"on": [], "off": [], "chosen": []}
        for key, point in nodes.items():
            groups["chosen" if key in focus["chosen"] else ("off" if key in spec.skipped else "on")].append(point)
        style = {"on": ("highlight", True), "off": ("muted", False), "chosen": ("selection", True)}
        for name, points in groups.items():
            actor = f"pattern-focus-{name}"
            if not points:
                self.plotter.remove_actor(actor, render=False)
                continue
            colour, solid = style[name]
            if solid:
                self.plotter.add_points(np.vstack(points), color=theme_color(colour), point_size=14,
                                        render_points_as_spheres=True, name=actor, pickable=False, render=False)
            else:  # switched off: hollow rings
                rings = pv.PolyData(np.vstack(points)).glyph(geom=pv.Disc(inner=0.6, outer=1.0, c_res=24),
                                                             scale=False, orient=False)
                self.plotter.add_mesh(rings, color=theme_color(colour), name=actor, pickable=False, render=False)
        self.plotter.render()

    def pattern_focus_choose(self, keys, add: bool = True) -> None:
        """Clicking / box-selecting nodes: they are chosen (or un-chosen) for switching."""
        focus = getattr(self, "_pattern_focus", None)
        if not focus:
            return
        for key in keys:
            if add and key not in focus["chosen"]:
                focus["chosen"].add(key)
            elif not add:
                focus["chosen"].discard(key)
        self._draw_pattern_focus()

    def _pattern_focus_keys_in_rect(self, a: QPoint, b: QPoint) -> list[str]:
        focus = getattr(self, "_pattern_focus", None)
        if not focus:
            return []
        scale = self.plotter.interactor.devicePixelRatioF()
        height = self.plotter.render_window.GetSize()[1]
        x0, x1 = sorted((a.x() * scale, b.x() * scale))
        y0, y1 = sorted((height - a.y() * scale, height - b.y() * scale))
        out = []
        for key, point in self._pattern_node_points(focus["spec"]).items():
            dx, dy, _ = self._project_world_point(point)
            if x0 - 6 <= dx <= x1 + 6 and y0 - 6 <= dy <= y1 + 6:
                out.append(key)
        return out

    def confirm_pattern_positions(self) -> list[str]:
        """Switch the chosen positions: on -> off (empty space), off -> on unless something now sits there.
        Returns the keys that were refused."""
        from basicam.patterns import apply_placement

        focus = getattr(self, "_pattern_focus", None)
        if not focus:
            return []
        spec = focus["spec"]
        refused = []
        reasons = []
        skipped = set(spec.skipped)
        source_key = self._pattern_source_key(spec)
        for key in sorted(focus["chosen"]):
            if key == source_key:
                refused.append(key)
                reasons.append("The pattern's source position cannot be switched off; move or delete the source.")
                continue
            if key not in skipped:
                skipped.add(key)
                continue
            # back on: refused if anything is placed there now
            blocker = self._pattern_position_blocker(spec, key, apply_placement)
            if blocker:
                refused.append(key)
                reasons.append(f"Position {key} stays off: {blocker} is there now.")
                continue
            skipped.discard(key)
        self._push_history("Pattern positions")
        spec.skipped = sorted(skipped)
        self.apply_pattern(spec)
        self.close_pattern_positions()
        if reasons:  # after the refresh, so it stays on screen
            self.terminal_core.log("warning", " ".join(reasons)) if hasattr(self, "terminal_core") else None
            self.statusBar().showMessage(" ".join(reasons), 8000)
        return refused

    def _pattern_position_blocker(self, spec, key: str, apply_placement) -> str:
        """The name of something placed where the position ``key`` would put a copy ("" when it is free)."""
        placement = next((p for p in self._pattern_placements(spec, include_skipped=True) if p.key == key), None)
        bounds = self._pattern_source_bounds(spec)
        if placement is None or bounds is None:
            return ""
        corners = [apply_placement(placement, x, y) for x in bounds[:2] for y in bounds[2:]]
        xs, ys = [c[0] for c in corners], [c[1] for c in corners]
        box = (min(xs), max(xs), min(ys), max(ys))
        mine = {i for ids in spec.copies.values() for i in ids} | set(spec.sources)
        if spec.target == "part":
            for part in self.parts:
                if part.name in mine or part.role is PartRole.STOCK or part.mesh is None or not part.mesh.n_points:
                    continue
                b = part.mesh.bounds
                if box[0] < b[1] - 1e-6 and b[0] < box[1] - 1e-6 and box[2] < b[3] - 1e-6 and b[2] < box[3] - 1e-6:
                    return part.name
            return ""
        from basicam.sketch_solver import plane_for

        for feat in self.sketch_workflow.features:
            if feat.feature_id in mine or is_construction_entity(feat) or len(feat.points) == 0:
                continue
            plane = plane_for([feat])
            uv = np.asarray([plane.world_to_uv(p) for p in np.asarray(feat.points, dtype=float)], dtype=float)
            if box[0] < uv[:, 0].max() and uv[:, 0].min() < box[1] and box[2] < uv[:, 1].max() and uv[:, 1].min() < box[3]:
                return feat.name
        return ""

    # the Batch pattern panel ------------------------------------------------------------------
    def _build_pattern_box(self) -> QWidget:
        box = QGroupBox("Batch pattern")
        layout = QVBoxLayout(box)
        top = QFormLayout()
        self.pattern_kind = QComboBox()
        self.pattern_kind.addItem("Rectangular", "rect")
        self.pattern_kind.addItem("Circular", "circular")
        self.pattern_kind.addItem("Polygon", "polygon")
        self.pattern_kind.currentIndexChanged.connect(self._pattern_kind_changed)
        top.addRow("Pattern", self.pattern_kind)
        self.pattern_target = QComboBox()
        self.pattern_target.addItem("The selected part", "part")
        self.pattern_target.addItem("The selected sketch entities", "feature")
        top.addRow("Copies of", self.pattern_target)
        layout.addLayout(top)
        self.pattern_rect_box = QWidget()
        rect = QFormLayout(self.pattern_rect_box)
        rect.setContentsMargins(0, 0, 0, 0)
        self.pattern_spacing = [self._double_spin(20.0, 0.0, 10000.0, 3) for _ in range(2)]
        self.pattern_counts = []
        for _ in range(2):
            spin = QSpinBox()
            spin.setRange(1, 10000)
            spin.valueChanged.connect(self._update_pattern_total)
            self.pattern_counts.append(spin)
        self.pattern_last = []
        for _ in range(2):
            spin = QSpinBox()
            spin.setRange(0, 10000)
            spin.valueChanged.connect(self._update_pattern_total)
            self.pattern_last.append(spin)
        rect.addRow("Spacing X", self.pattern_spacing[0])
        rect.addRow("Spacing Y", self.pattern_spacing[1])
        rect.addRow("Copies in X", self.pattern_counts[0])
        rect.addRow("Copies in Y", self.pattern_counts[1])
        rect.addRow("Last row count", self.pattern_last[0])
        rect.addRow("Last column count", self.pattern_last[1])
        self.pattern_last[0].setToolTip("An extra, shorter row after the full rows (0 = none), for an exact total.")
        self.pattern_last[1].setToolTip("An extra, shorter column after the full columns (0 = none).")
        mouse = QPushButton("Set spacing and fill with the mouse")
        mouse.clicked.connect(self.start_pattern_mouse)
        fit = QPushButton("Fit to blank")
        fit.clicked.connect(self.fit_pattern_to_blank)
        rect.addRow(mouse)
        rect.addRow(fit)
        layout.addWidget(self.pattern_rect_box)
        self.pattern_round_box = QWidget()
        rnd = QFormLayout(self.pattern_round_box)
        rnd.setContentsMargins(0, 0, 0, 0)
        self.pattern_centre = [self._double_spin(0.0, -10000.0, 10000.0, 3) for _ in range(2)]
        rnd.addRow("Center X", self.pattern_centre[0])
        rnd.addRow("Center Y", self.pattern_centre[1])
        self.pattern_count = QSpinBox()
        self.pattern_count.setRange(1, 1000)
        self.pattern_count.setValue(6)
        self.pattern_count.valueChanged.connect(self._update_pattern_total)
        rnd.addRow("Copies", self.pattern_count)
        self.pattern_angle = self._double_spin(360.0, -360.0, 360.0, 2)
        rnd.addRow("Total angle", self.pattern_angle)
        self.pattern_polygon = QComboBox()
        rnd.addRow("Construction polygon", self.pattern_polygon)
        self.pattern_vertices = QListWidget()
        self.pattern_vertices.setMaximumHeight(90)
        rnd.addRow("Vertices", self.pattern_vertices)
        self.pattern_centre_on = QCheckBox("A copy at the center")
        rnd.addRow("", self.pattern_centre_on)
        self.pattern_rotate = QCheckBox("Turn the copies")
        self.pattern_rotate.setChecked(True)
        rnd.addRow("", self.pattern_rotate)
        self.pattern_slot_angle = self._double_spin(0.0, -180.0, 180.0, 2)
        self.pattern_slot_angle.setToolTip("Slots: turn each copy about its own center so they no longer all point at the center.")
        rnd.addRow("Slot angle", self.pattern_slot_angle)
        self.pattern_trim = QCheckBox("Trim slots where they meet")
        self.pattern_trim.setToolTip("Radiating slots are cut short where they would meet; off: they continue past each other.")
        rnd.addRow("", self.pattern_trim)
        self.pattern_polygon.currentIndexChanged.connect(self._fill_pattern_vertices)
        layout.addWidget(self.pattern_round_box)
        self.pattern_total = QLabel("Total: 1")
        layout.addWidget(self.pattern_total)
        buttons = QHBoxLayout()
        apply = QPushButton("Apply")
        apply.setObjectName("primaryButton")
        apply.clicked.connect(self.apply_pattern_from_panel)
        positions = QPushButton("Switch positions on / off")
        positions.clicked.connect(lambda: self.open_pattern_positions(self._editing_pattern) if self._editing_pattern else None)
        buttons.addWidget(apply)
        buttons.addWidget(positions)
        layout.addLayout(buttons)
        self.pattern_list = QComboBox()
        self.pattern_list.currentIndexChanged.connect(self._load_pattern_into_panel)
        layout.addWidget(QLabel("Edit a pattern"))
        layout.addWidget(self.pattern_list)
        self._editing_pattern = None
        self._pattern_kind_changed()
        return box

    def _pattern_kind_changed(self, *_args) -> None:
        kind = self.pattern_kind.currentData()
        self.pattern_rect_box.setVisible(kind == "rect")
        self.pattern_round_box.setVisible(kind != "rect")
        for widget in (self.pattern_centre[0], self.pattern_centre[1], self.pattern_count, self.pattern_angle):
            gate_control(widget, kind == "circular", "Only for a circular pattern.")
        for widget in (self.pattern_polygon, self.pattern_vertices, self.pattern_centre_on):
            gate_control(widget, kind == "polygon", "Only for a polygon pattern.")
        if kind == "polygon":
            self.pattern_polygon.blockSignals(True)
            self.pattern_polygon.clear()
            for feat in self.sketch_workflow.features:
                if feat.kind == "Polygon" and feat.construction:
                    self.pattern_polygon.addItem(feat.name, feat.feature_id)
            self.pattern_polygon.blockSignals(False)
            self._fill_pattern_vertices()
        self._update_pattern_total()

    def _fill_pattern_vertices(self, *_args) -> None:
        self.pattern_vertices.clear()
        poly = self.sketch_workflow.get_feature(self.pattern_polygon.currentData() or "")
        count = len(poly.control_points) - 1 if poly is not None and poly.control_points is not None else 0
        for i in range(count):
            item = QListWidgetItem(f"Vertex {i + 1}")
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            self.pattern_vertices.addItem(item)

    def _pattern_spec_from_panel(self):
        from basicam.patterns import PatternSpec

        kind = self.pattern_kind.currentData() or "rect"
        target = self.pattern_target.currentData() or "part"
        if target == "part":
            row = self.parts_list.currentRow()
            sources = [self.parts[row].name] if 0 <= row < len(self.parts) else []
        else:
            sources = self._selected_sketch_feature_ids() or ([self.active_sketch_id] if self.active_sketch_id else [])
        spec = self._editing_pattern if self._editing_pattern is not None else PatternSpec()
        spec.kind, spec.target = kind, target
        if not (self._editing_pattern is not None and spec.sources):
            spec.sources = sources
        spec.spacing_x, spec.spacing_y = (float(s.value()) for s in self.pattern_spacing)
        spec.count_x, spec.count_y = (int(s.value()) for s in self.pattern_counts)
        spec.last_row_count = min(int(self.pattern_last[0].value()), spec.count_x)
        spec.last_col_count = min(int(self.pattern_last[1].value()), spec.count_y)
        spec.centre = (float(self.pattern_centre[0].value()), float(self.pattern_centre[1].value()))
        spec.count = int(self.pattern_count.value())
        spec.total_angle_deg = float(self.pattern_angle.value())
        spec.rotate_copies = self.pattern_rotate.isChecked()
        spec.polygon_id = self.pattern_polygon.currentData() or ""
        spec.vertex_on = [self.pattern_vertices.item(i).checkState() == Qt.CheckState.Checked
                          for i in range(self.pattern_vertices.count())]
        spec.centre_on = self.pattern_centre_on.isChecked()
        spec.slot_angle_deg = float(self.pattern_slot_angle.value())
        spec.trim = self.pattern_trim.isChecked()
        return spec

    def _update_pattern_total(self, *_args) -> None:
        if not hasattr(self, "pattern_total"):
            return
        from basicam.patterns import PatternSpec, total

        kind = self.pattern_kind.currentData() or "rect"
        probe = PatternSpec(kind=kind, count_x=int(self.pattern_counts[0].value()), count_y=int(self.pattern_counts[1].value()),
                            last_row_count=min(int(self.pattern_last[0].value()), int(self.pattern_counts[0].value())),
                            last_col_count=min(int(self.pattern_last[1].value()), int(self.pattern_counts[1].value())),
                            count=int(self.pattern_count.value()),
                            skipped=list(self._editing_pattern.skipped) if self._editing_pattern is not None else [])
        if kind == "polygon":
            on = sum(1 for i in range(self.pattern_vertices.count())
                     if self.pattern_vertices.item(i).checkState() == Qt.CheckState.Checked)
            self.pattern_total.setText(f"Total: {on + (1 if self.pattern_centre_on.isChecked() else 0)}")
            return
        self.pattern_total.setText(f"Total: {total(probe)}")

    def _cap_pattern_counts(self, spec) -> str:
        """Typed counts beyond the blank / table are clamped to the computed maximum (with the reason)."""
        from basicam.patterns import clamp_count, max_rect_counts

        if spec.kind != "rect":
            return ""
        source = self._pattern_source_bounds(spec)
        area = self._pattern_area(spec)
        if source is None or area is None:
            return ""
        max_x, max_y = max_rect_counts(source, (spec.spacing_x, spec.spacing_y), area)
        notes = []
        spec.count_x, note_x = clamp_count(spec.count_x, max_x, "count in X")
        spec.count_y, note_y = clamp_count(spec.count_y, max_y, "count in Y")
        notes += [n for n in (note_x, note_y) if n]
        if spec.last_row_count and max_y is not None and spec.count_y + 1 > max_y:
            spec.last_row_count = 0
            notes.append("No room for a last row inside the blank.")
        if spec.last_col_count and max_x is not None and spec.count_x + 1 > max_x:
            spec.last_col_count = 0
            notes.append("No room for a last column inside the blank.")
        return " ".join(notes)

    def apply_pattern_from_panel(self):
        spec = self._pattern_spec_from_panel()
        if not spec.sources:
            self.statusBar().showMessage("Select the part (Parts list) or the sketch entities to pattern first.", 5000)
            return None
        if spec.kind == "polygon" and self._pattern_polygon(spec) is None:
            self._offer_construction_polygon(spec)
            if self._pattern_polygon(spec) is None:
                return None
        note = self._cap_pattern_counts(spec)
        self._push_history("Pattern")
        made = self.apply_pattern(spec)
        self._editing_pattern = spec
        self._refresh_pattern_list()
        self.statusBar().showMessage(f"Pattern: {made + 1} in all. {note}".strip(), 6000)
        return spec

    def _offer_construction_polygon(self, spec) -> None:
        """No construction polygon yet: ask for one (centre at the source, a vertex, the number of sides)."""
        sides, ok = QInputDialog.getInt(self, "Construction polygon",
                                        "There is no construction polygon to pattern around. Make one around the "
                                        "selection with this many sides?", 6, 3, 64)
        if not ok:
            return
        self.make_construction_polygon(spec, sides)

    def make_construction_polygon(self, spec, sides: int, radius: float | None = None):
        from basicam.sketch_solver import plane_for

        feats = [f for f in (self.sketch_workflow.get_feature(i) for i in spec.sources) if f is not None]
        if not feats:
            return None
        plane = plane_for(feats)
        cx, cy = self._pattern_source_point(spec)
        b = self._pattern_source_bounds(spec)
        r = float(radius) if radius else max(b[1] - b[0], b[3] - b[2], 1.0) * 2.0
        centre = np.asarray(plane.uv_to_world(cx - r, cy), dtype=float)
        vertex = np.asarray(plane.uv_to_world(cx, cy), dtype=float)
        control, outline = sample_polygon(centre, vertex, int(sides), plane)
        self._push_history("Add construction polygon")
        poly = self.sketch_workflow.create_feature("Polygon", plane.name, outline, construction=True, variant=f"{int(sides)} sides",
                                                   control_points=control)
        spec.polygon_id = poly.feature_id
        if len(spec.vertex_on) != int(sides):
            spec.vertex_on = [True] * int(sides)
        return poly

    def fit_pattern_to_blank(self) -> None:
        """The most whole copies the blank holds at the current spacing (no clamp or keep-out touched)."""
        from basicam.patterns import fill_rect

        spec = self._pattern_spec_from_panel()
        source = self._pattern_source_bounds(spec)
        area = self._pattern_area(spec)
        if source is None or area is None:
            self.statusBar().showMessage("No blank or table to fit to: set the stock or the machine table first.", 5000)
            return
        fill_rect(spec, source, (area[1], area[3]), area, self._pattern_obstacles())
        for spin, value in zip(self.pattern_counts, (spec.count_x, spec.count_y)):
            spin.setValue(int(value))

    def _refresh_pattern_list(self) -> None:
        if not hasattr(self, "pattern_list"):
            return
        self.pattern_list.blockSignals(True)
        self.pattern_list.clear()
        self.pattern_list.addItem("(new pattern)", "")
        for spec in self.patterns:
            label = {"rect": "Rectangular", "circular": "Circular", "polygon": "Polygon"}.get(spec.kind, spec.kind)
            self.pattern_list.addItem(f"{label} of {', '.join(spec.sources)}", spec.pattern_id)
        index = self.pattern_list.findData(self._editing_pattern.pattern_id) if self._editing_pattern is not None else 0
        self.pattern_list.setCurrentIndex(max(index, 0))
        self.pattern_list.blockSignals(False)

    def _load_pattern_into_panel(self, *_args) -> None:
        spec = self._pattern_by_id(self.pattern_list.currentData() or "")
        self._editing_pattern = spec
        if spec is None:
            return
        self.pattern_kind.setCurrentIndex(max(0, self.pattern_kind.findData(spec.kind)))
        self.pattern_target.setCurrentIndex(max(0, self.pattern_target.findData(spec.target)))
        for spin, value in zip(self.pattern_spacing, (spec.spacing_x, spec.spacing_y)):
            spin.setValue(float(value))
        for spin, value in zip(self.pattern_counts, (spec.count_x, spec.count_y)):
            spin.setValue(int(value))
        for spin, value in zip(self.pattern_last, (spec.last_row_count, spec.last_col_count)):
            spin.setValue(int(value))
        for spin, value in zip(self.pattern_centre, spec.centre):
            spin.setValue(float(value))
        self.pattern_count.setValue(int(spec.count))
        self.pattern_angle.setValue(float(spec.total_angle_deg))
        self.pattern_rotate.setChecked(bool(spec.rotate_copies))
        self.pattern_centre_on.setChecked(bool(spec.centre_on))
        self.pattern_slot_angle.setValue(float(spec.slot_angle_deg))
        self.pattern_trim.setChecked(bool(spec.trim))
        self._update_pattern_total()

    # the mouse sets the spacing, then fills the area ---------------------------------------------
    def start_pattern_mouse(self) -> None:
        spec = self._pattern_spec_from_panel()
        source = self._pattern_source_bounds(spec)
        if spec.target != "part" or source is None:
            self.statusBar().showMessage("Select the part to pattern first (Parts list).", 4000)
            return
        part = next((p for p in self.parts if p.name in spec.sources), None)
        self._pattern_mouse = {"stage": "spacing", "spec": spec, "source": source, "z": float(part.mesh.bounds[4])}
        self.statusBar().showMessage("Move the mouse to set the spacing (one copy in X and one in Y), click to fix it; "
                                     "then move to fill and click to apply. Esc cancels.", 8000)

    def pattern_mouse_move(self, world) -> None:
        from basicam.patterns import PatternSpec, fill_rect

        state = getattr(self, "_pattern_mouse", None)
        if not state:
            return
        spec, (x0, x1, y0, y1) = state["spec"], state["source"]
        wx, wy = float(world[0]), float(world[1])
        if state["stage"] == "spacing":
            spec.spacing_x = max(abs(wx - x0), x1 - x0)
            spec.spacing_y = max(abs(wy - y0), y1 - y0)
            for spin, value in zip(self.pattern_spacing, (spec.spacing_x, spec.spacing_y)):
                spin.setValue(float(value))
            ghost = PatternSpec(count_x=2, count_y=2, spacing_x=spec.spacing_x, spacing_y=spec.spacing_y, skipped=["1,1"])
        else:
            spec.skipped = []
            fill_rect(spec, state["source"], (wx, wy), self._pattern_area(spec), self._pattern_obstacles())
            for spin, value in zip(self.pattern_counts, (spec.count_x, spec.count_y)):
                spin.setValue(int(value))
            ghost = spec
        self._draw_pattern_ghosts(ghost, state)

    def pattern_mouse_click(self, world):
        state = getattr(self, "_pattern_mouse", None)
        if not state:
            return None
        self.pattern_mouse_move(world)
        if state["stage"] == "spacing":
            state["stage"] = "fill"
            return None
        self._pattern_mouse = None
        self.plotter.remove_actor("pattern-ghosts", render=False)
        spec = state["spec"]
        self._push_history("Pattern")
        self.apply_pattern(spec)
        self._editing_pattern = spec
        self._refresh_pattern_list()
        return spec

    def _draw_pattern_ghosts(self, spec, state) -> None:
        from basicam.patterns import placement_matrix, rect_placements
        from basicam.transforms import transform_mesh

        part = next((p for p in self.parts if p.name in state["spec"].sources), None)
        if part is None or part.mesh is None:
            return
        meshes = [transform_mesh(part.mesh, placement_matrix(p)) for p in rect_placements(spec) if p.key != "0,0"]
        if not meshes:
            self.plotter.remove_actor("pattern-ghosts", render=False)
            return
        merged = meshes[0]
        for extra in meshes[1:]:
            merged = merged.merge(extra)
        self.plotter.add_mesh(merged, color=theme_color("highlight"), opacity=0.3, name="pattern-ghosts", pickable=False,
                              render=True)

    def _draw_keep_out_fixtures(self) -> None:
        """KEEP OUT fixtures drawn in the keep-out colour (a running job's at its place on the machine)."""
        manager = getattr(self, "fixture_manager", None)
        for index, fixture in enumerate(getattr(manager, "fixtures", []) or []):
            if not getattr(fixture, "keep_out", False) or not getattr(fixture, "enabled", True):
                continue
            px, py, pz = fixture.position_mm
            dx, dy, dz = fixture.dimensions_mm
            if getattr(fixture, "machine_absolute", False):
                wco = tuple(float(v) for v in self.motion_guard.work_offset())
                px, py, pz = px - wco[0], py - wco[1], pz - wco[2]
            box = pv.Box(bounds=(px - dx / 2, px + dx / 2, py - dy / 2, py + dy / 2, pz, pz + max(dz, 0.1)))
            self.plotter.add_mesh(box, color=theme_color("keepout"), style="wireframe", line_width=2.0,
                                  name=f"keep-out-fixture-{index}", pickable=False)

    # ------------------------------------------------------------ workflow tabs (v5 Block 2)
    def _new_workflow_tab(self, then=None):
        """A new, empty workflow in a new viewport tab (no machine control; its own file and autosave)."""
        tab = BasiCAMWindow(secondary_host=self)
        tab.setWindowFlags(Qt.WindowType.Widget)
        tab._configure_as_secondary()
        self.secondary_workflows.append(tab)
        index = self.workflow_tabs.addTab(tab, f"Workflow {len(self.secondary_workflows) + 1}")
        self.workflow_tabs.setCurrentIndex(index)
        if then is not None:
            QTimer.singleShot(0, self, lambda: then(tab))
        return tab

    def _configure_as_secondary(self) -> None:
        if hasattr(self, "header_frame"):
            self.header_frame.hide()  # the main window's header (mode, theme) serves every tab
        self.set_ui_mode("design")
        for action in self.menuBar().actions():
            if action.menu() is not None and action.menu().title() not in WORKFLOW_MENUS:
                action.setVisible(False)  # Machine, Options, Window and Help belong to the main window
        for name in ("kill_dock", "terminal", "machine_dock"):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.hide()
        self.statusBar().hide()

    def _close_secondary_session(self) -> None:
        import shutil

        try:
            self.session_manager.mark_clean_exit()
        except Exception:
            pass
        shutil.rmtree(self.session_manager.cache_dir, ignore_errors=True)

    def _close_workflow_tab(self, index: int) -> bool:
        if index <= 0:
            return False
        tab = self.workflow_tabs.widget(index)
        if getattr(tab, "_project_dirty", False):
            answer = QMessageBox.question(
                self, "Close workflow",
                f"{self.workflow_tabs.tabText(index).rstrip(' *')} has unsaved changes. Save it first?",
                QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Save)
            if answer == QMessageBox.StandardButton.Cancel:
                return False
            if answer == QMessageBox.StandardButton.Save:
                tab.save_project_bcam()
                if getattr(tab, "_project_dirty", False):
                    return False
        self.workflow_tabs.removeTab(index)
        if tab in self.secondary_workflows:
            self.secondary_workflows.remove(tab)
        tab.close()
        tab.deleteLater()
        return True

    def _on_workflow_tab_changed(self, index: int) -> None:
        self._secondary_tab_current = index > 0
        if getattr(self, "ui_mode", "design") != "machine":
            self.cam_tabs_dock.setVisible(index <= 0)  # each workflow tab has its own workflow panels
        if hasattr(self, "command_actions"):
            self._apply_machine_visibility()

    def _set_workflow_shortcuts(self, active: bool) -> None:
        """While another workflow tab is shown, this window's per-workflow shortcuts are off (the tab's own
        commands take the same keys; two live copies would make every key ambiguous)."""
        actions = []
        for action in self.menuBar().actions():
            menu = action.menu()
            if menu is not None and menu.title() in WORKFLOW_MENUS:
                stack = [menu]
                while stack:
                    current = stack.pop()
                    for item in current.actions():
                        if item.menu() is not None:
                            stack.append(item.menu())
                        elif not item.isSeparator():
                            actions.append(item)
        for action in actions:
            saved = action.property("savedShortcut")
            if not active and not action.shortcut().isEmpty():
                action.setProperty("savedShortcut", action.shortcut().toString())
                action.setShortcut(QKeySequence())
            elif active and saved:
                action.setShortcut(QKeySequence(str(saved)))
                action.setProperty("savedShortcut", None)

    def _sync_mode_buttons(self) -> None:
        switch = getattr(self, "mode_switch", None)
        if switch is not None:
            switch.blockSignals(True)
            switch.setChecked(getattr(self, "ui_mode", "design") == "machine")
            switch.blockSignals(False)
            switch.update()

    def _set_machine_tab_visible(self, title: str, visible: bool) -> None:
        tabs = getattr(self, "machine_tabs", None)
        if tabs is None:
            return
        for index in range(tabs.count()):
            if tabs.tabText(index) == title:
                tabs.setTabVisible(index, visible)

    def _toggle_terminal_collapsed(self, collapsed: bool) -> None:
        self.terminal.set_collapsed(bool(collapsed), manual=True)

    def _program_running(self) -> bool:
        if getattr(self, "program_running", False):
            return True
        state = self.grbl_status.state.casefold() if self.grbl_status is not None else ""
        return state in {"run", "hold", "hold:0", "hold:1"} and bool(getattr(self, "streaming_program", False))

    def _terminal_status_lines(self) -> list[str]:
        """Status report; every line is a comment so nothing printed can be executed."""
        lines = [f"Last result: {self.terminal_core.last_result}"]
        if self.grbl_controller is None:
            lines.append("Machine: not connected (simulation only)")
        else:
            caps = self.grbl_capabilities
            version = caps.version if caps is not None else "unidentified"
            lines.append(f"Machine: {getattr(self.grbl_controller, 'port', 'serial')} · GRBL {version}")
            if self.grbl_status is not None:
                lines.append(f"Controller state: {self.grbl_status.state}")
                if self.grbl_status.machine_position:
                    x, y, z = self.grbl_status.machine_position[:3]
                    lines.append(f"Machine XYZ: {x:.3f}, {y:.3f}, {z:.3f} mm")
                if self.grbl_status.pins:
                    lines.append(f"Input pins: {self.grbl_status.pins}")
            lines.append(f"Position verified: {'yes' if self.position_verified else 'no'}")
            for raw in [line for line in self.grbl_identification_lines if line.startswith(("[VER", "[OPT", "[GC:"))][-3:]:
                lines.append(f"Controller: {raw}")
        lines.append(f"Tool: {self.tool_name.currentText() if hasattr(self, 'tool_name') else '-'}")
        setup = self.setups[self.active_setup_index] if self.setups else None
        if setup is not None:
            ops = setup.operations
            lines.append(f"Setup: {setup.name} · {len(ops)} operation(s)")
            lines.append(f"Operation: {ops[-1].name if ops else 'none'}")
        lines.append(f"Program running: {'yes' if self._program_running() else 'no'}")
        return ["; " + line.replace("\n", " ") for line in lines]

    def _console_motion_check(self, command: str) -> tuple[bool, str]:
        """Motion guard for console lines (called by CommandValidator before the confirmation)."""
        if command.upper().startswith("$H"):
            return True, ""
        if not self.preflight_complete:
            return False, "Finish the preflight check before sending motion."
        violations = self.motion_guard.check_line(command)
        if violations:
            self.motion_guard.report(violations, "Console")
            return False, violations[0].text()
        return True, ""

    def _send_machine_line(self, command: str) -> None:
        if self.grbl_controller is None or self.grbl_capabilities is None:
            self.terminal_core.log("warning", "No machine connected; nothing was sent.")
            return
        try:
            self.terminal_core.log("command", command)
            self.grbl_controller.send_line(command)
            self.terminal_core.record_success(f"Sent: {command}")
        except Exception as error:
            self.terminal_core.log("error", f"Local error: {error}")

    def _send_console_command(self, command: str | None = None, view=None) -> None:
        if command is None or isinstance(command, bool):
            command = self.console_input.text()
        view = view or self.console_view
        command = command.strip()
        if not command:
            return
        self.terminal_core.add_history(command)
        validator = CommandValidator(motion_check=getattr(self, "_console_motion_check", None))
        result = validator.validate(
            command,
            connected=self.grbl_controller is not None and self.grbl_capabilities is not None,
            running=self._program_running(),
            position_verified=self.position_verified,
        )
        if result.action == "help":
            self.terminal_core.log("info", command)
            for line in CommandValidator.HELP_TEXT:
                self.terminal_core.log("info", line)
            view.clear_input()
            return
        if result.action == "status":
            self.terminal_core.log("info", command)
            for line in self._terminal_status_lines():
                self.terminal_core.log("info", line)
            if self.grbl_controller is not None:
                try:  # read-only diagnostics; responses arrive through the poll loop
                    self.grbl_controller.send_realtime(b"?")
                    if not self._program_running():
                        self.grbl_controller.send_line("$G")
                    self.terminal_core.log("info", "; Queried controller status and parser state (read-only).")
                except Exception as error:
                    self.terminal_core.log("error", f"; Diagnostic query failed: {error}")
            view.clear_input()
            return
        if result.action == "refuse":
            self.terminal_core.log("warning", f"{command}: {result.message}")
            self.statusBar().showMessage(result.message, 6000)
            return
        if result.action == "realtime":
            if result.realtime == b"\x18":
                self._reset_machine_controller()  # keeps its confirmation
            else:
                self._send_realtime(result.realtime, command)
            view.clear_input()
            return
        if command.upper() == "$X":
            self._unlock_machine()  # keeps its confirmation
            view.clear_input()
            return
        if result.moves:
            answer = QMessageBox.question(
                self,
                "Send motion command",
                "This command may move an axis or start the spindle. Verify the work area is clear.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self._send_machine_line(command)
        view.clear_input()

    def _jog_axis(self, axis: str, sign: int, preflight: bool = False, distance: float | None = None,
                  feed: float | None = None) -> bool:
        """One jog of one axis (menus, keyboard): the pad's step and feed unless given."""
        pad = self.preflight_pad if preflight and hasattr(self, "preflight_pad") else getattr(self, "jog_pad", None)
        axis = axis.upper()
        step = pad.increment_mm(axis) if pad is not None else self.jog_distance.value()
        distance = (step if distance is None else abs(float(distance))) * sign
        if feed is None:
            feed = pad.feed_for({axis: sign}) if pad is not None else self.jog_feed.value()
        return self._jog_moves({axis: distance}, float(feed), preflight=preflight, pad=pad)

    def _jog_moves(self, moves: dict, feed: float, preflight: bool = False, checked: bool = False, pad=None) -> bool:
        """v9 Block 4: the one jog path for every pad, menu and key. Refusals show their reason on the pad.

        * The readiness gate (connected, identified, not in alarm, Idle / Jog; outside the Preflight tab
          the preflight must be done). Homing is never required to jog.
        * Endstop locks: a direction that hit an endstop stays locked until Reset; the other way is free.
        * With a verified position, jogs outside the Preflight tab are also checked by the motion guard
          (travel, soft limits, keep-outs). Preflight jogs are free: the guard's findings are shown as a
          note but do not stop the jog. Without a verified position nothing can be checked, so the jog is
          free and the pad says so."""
        pad = pad if pad is not None else (self.preflight_pad if preflight and hasattr(self, "preflight_pad")
                                           else getattr(self, "jog_pad", None))
        if not checked:
            result = self.readiness("preflight_jog" if preflight else "jog")
            if not result.allowed:
                self._refuse(result, "Jog")
                if pad is not None:
                    pad.show_refusal(self._why(result))
                return False
        axes = self.grbl_capabilities.axes if self.grbl_capabilities is not None else "XYZ"
        missing = [a for a in moves if a.upper() not in axes]
        if missing:
            self._refuse(readiness_rules.Readiness(False, f"The controller has no {', '.join(missing)} axis.", ""), "Jog")
            return False
        try:
            moves = {a.upper(): float(d) for a, d in moves.items() if abs(float(d)) > 0}
            if not moves:
                return False
            locked = self._endstop_refusal(moves)
            if locked:
                self._refuse(readiness_rules.Readiness(False, locked, "Reset"), "Jog")
                if pad is not None:
                    pad.show_refusal(locked)
                return False
            note = ""
            if self.position_verified:
                violations = self.motion_guard.check_jog_moves(moves)
                if not preflight:
                    if not self.motion_guard.report(violations, "Jog"):
                        if pad is not None:
                            pad.show_refusal("Refused by the motion guard; see the terminal.")
                        return False
                elif violations:
                    note = "Note: " + violations[0].text() + " (preflight jogs are not stopped; endstops still lock)."
            else:
                note = "Position not verified: travel and keep-outs are not checked; endstops lock the direction hit."
            if len(moves) == 1:
                axis, distance = next(iter(moves.items()))
                self.grbl_controller.jog(axis, distance, feed, axes=axes, max_distance=self._jog_cap(axis))
            else:
                self.grbl_controller.jog_multi(moves, feed, axes=axes, caps={a: self._jog_cap(a) for a in moves})
            words = " ".join(f"{a}{d:.4f}" for a, d in moves.items())
            self._expect_ok(f"$J {words}")
            self._last_jog = ({a: (1 if d > 0 else -1) for a, d in moves.items()}, self._clock())
            dialog = getattr(self, "_preflight_dialog", None)
            for axis, distance in moves.items():
                if axis in "XYZ":
                    self._record_relative_move(axis, distance)
                if preflight and dialog is not None and _alive(dialog):
                    dialog.note_move(axis, 1 if distance > 0 else -1)
            self._console_log(f"> $J=G91 G21 {words} F{feed:.1f}")
            if pad is not None:
                pad.show_refusal(note)
            return True
        except Exception as error:
            self._console_log(f"Jog rejected: {error}")
            if pad is not None:
                pad.show_refusal(f"Jog rejected: {error}")
            return False

    def make_jog_pad(self) -> JogPad:
        """Another jog pad (soft-limit wizard): same jog path, settings and flips as the Jog tab's."""
        pad = self._new_jog_pad(preflight=False)
        pad.apply_state(self.jog_pad.state())
        self.extra_pads = [p for p in getattr(self, "extra_pads", []) if _alive(p)] + [pad]
        self._set_machine_controls()
        return pad

    def _jog_hold(self, axis: str, sign: int, feed: float, preflight: bool = False, pad=None) -> bool:
        """Hold to move: one long jog, cancelled (0x85) on release. With a verified position outside the
        Preflight tab, to the farthest target the motion guard accepts; otherwise the full travel."""
        result = self.readiness("preflight_jog" if preflight else "jog")
        if not result.allowed:
            self._refuse(result, "Jog")
            if pad is not None:
                pad.show_refusal(self._why(result))
            return False
        distance = self._jog_cap(axis)
        if self.position_verified and not preflight:
            floor = pad.increment_mm(axis) if pad is not None else 1.0
            while distance >= floor and self.motion_guard.check_jog_moves({axis: sign * distance}):
                distance /= 2.0
            if distance < floor:
                self._refuse(readiness_rules.Readiness(False, f"No room to move {axis}{'+' if sign > 0 else '−'}.", ""), "Jog")
                return False
        return self._jog_moves({axis: sign * distance}, feed, preflight=preflight, checked=True, pad=pad)

    def _jog_cancel(self) -> None:
        if self.grbl_controller is not None:
            try:
                self.grbl_controller.send_realtime(b"\x85")
                self.terminal_core.log("command", "Jog cancel (0x85)")
            except Exception as error:  # noqa: BLE001
                self.terminal_core.log("error", f"Jog cancel failed: {error}")

    # ------------------------------------------------------------ endstop locks (v9 Block 4)
    def _endstop_refusal(self, moves: dict) -> str:
        for axis, distance in moves.items():
            sign = 1 if distance > 0 else -1
            if getattr(self, "endstop_locks", {}).get(axis) == sign:
                return (f"{axis}{'+' if sign > 0 else '−'} is locked: the {axis} endstop was hit moving that way. "
                        f"Jog {axis} the other way, or press Reset to clear the lock.")
        return ""

    def _lock_endstops(self, axes) -> None:
        """Lock each axis in the direction it was last jogged (only after a recent jog: a switch pressed by
        hand or during the limit-switch test locks nothing)."""
        last, at = getattr(self, "_last_jog", ({}, -1e9))
        if self._clock() - at > ENDSTOP_LOCK_WINDOW_S:
            return
        locks = self.endstop_locks
        for axis in axes:
            sign = last.get(axis)
            if sign and locks.get(axis) != sign:
                locks[axis] = sign
                self.terminal_core.log("warning", f"Endstop hit: {axis}{'+' if sign > 0 else '−'} is locked. Jog {axis} "
                                                  "the other way, or press Reset to clear the lock.")
        self._refresh_lock_labels()

    def _update_endstop_locks(self, pins: str) -> None:
        axes = self.grbl_capabilities.axes if self.grbl_capabilities is not None else "XYZ"
        active = {a for a in str(pins or "").upper() if a in axes}
        newly = active - getattr(self, "_limit_pins_seen", set())
        self._limit_pins_seen = active
        homing = getattr(self, "homing_in_progress", False) or (
            self.grbl_status is not None and self.grbl_status.state.casefold() == "home")
        if newly and not homing:
            self._lock_endstops(sorted(newly))

    def clear_endstop_locks(self) -> bool:
        had = bool(getattr(self, "endstop_locks", {}))
        self.endstop_locks = {}
        self._last_jog = ({}, -1e9)
        if had:
            self.terminal_core.log("info", "Endstop locks cleared.")
        self._refresh_lock_labels()
        return had

    def _refresh_lock_labels(self) -> None:
        locks = getattr(self, "endstop_locks", {})
        text = ("Endstop lock: " + ", ".join(f"{a}{'+' if s > 0 else '−'}" for a, s in sorted(locks.items()))
                + " (Reset clears)") if locks else ""
        for strip in getattr(self, "control_strips", []):
            strip.set_locks(text)

    def go_to_work_zero_xy(self) -> bool:
        """Pad centre: Z up to a safe height, then X0 Y0 in work coordinates (asks; guarded)."""
        result = self.readiness("goto")
        if not result.allowed:
            self._refuse(result, "Go to work zero")
            return False
        if self.last_wco is None or self.current_machine is None:
            self._refuse(readiness_rules.Readiness(False, "The work zero is not known yet.", "Zero work"), "Go to work zero")
            return False
        safe_z = self._z_top(2.0)
        # v4 Block 5: at the pad's jog feeds, not at the controller's full rapid rate
        z_feed, xy_feed = self.jog_pad.feed_for({"Z": 1}), self.jog_pad.feed_for({"X": 1})
        wcs = self._part_zero_wcs()
        lines = [f"G53 G1 Z{safe_z:.3f} F{z_feed:.1f}", wcs, f"G90 G1 X0 Y0 F{xy_feed:.1f}"]
        answer = QMessageBox.question(
            self, "Go to work zero", "Raise Z to a safe height, then move to work X0 Y0?\n\n" + "\n".join(lines),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        from basicam.motion_guard import GuardState

        wco = tuple(float(v) for v in self.last_wco)
        start = GuardState(position=self.motion_guard.position(), work_offsets={"G54": wco, wcs: wco})
        violations = self.motion_guard.check_program_text("\n".join(lines), start=start)
        if not self.motion_guard.report(violations, "Go to work zero"):
            return False
        for line in lines:
            self._send_machine_line(line)
            self._expect_ok(line)
        return True

    def _feed_maxima(self) -> tuple[float | None, float | None]:
        """Largest allowed jog feeds (mm/min): the controller's max rates where reported, else the profile's."""
        settings = getattr(self, "grbl_settings", {}) or {}
        machine = getattr(self, "current_machine", None)
        xy = [float(settings[k]) for k in (110, 111) if settings.get(k)]
        z = [float(settings[112])] if settings.get(112) else []
        if machine is not None:
            xy += [float(v) for v in machine.max_feed_mm_min[:2] if v]
            z += [float(machine.max_feed_mm_min[2])] if machine.max_feed_mm_min[2] else []
        return (min(xy) if xy else None, min(z) if z else None)

    def _apply_feed_caps(self) -> None:
        """v4 Block 5: pad feeds never exceed the maximum rates; new machines get the capped defaults."""
        if not hasattr(self, "jog_pad"):
            return
        machine = getattr(self, "current_machine", None)
        xy_max, z_max = self._feed_maxima()
        xy_default, z_default = capped_feeds(getattr(self, "grbl_settings", {}),
                                             machine.max_feed_mm_min if machine is not None else None)
        for pad in [self.jog_pad] + [p for p in getattr(self, "extra_pads", []) if _alive(p)]:
            pad.set_feed_limits(xy_max, z_max)
            pad.apply_default_feeds(xy_default, z_default)

    def _kill_retract_feed(self) -> float:
        """KILL's Z retract feed: 600 mm/min, never more than half the controller's Z max rate."""
        settings = getattr(self, "grbl_settings", {}) or {}
        feed = KILL_Z_FEED_MM_MIN
        if settings.get(112):
            feed = min(feed, 0.5 * float(settings[112]))
        return max(1.0, feed)

    def _jog_flips(self) -> dict[str, bool]:
        machine = getattr(self, "current_machine", None)
        return {"X": bool(getattr(machine, "jog_flip_x", False)), "Y": bool(getattr(machine, "jog_flip_y", False))}

    def _apply_jog_flips(self) -> None:
        flips = self._jog_flips()
        for pad in [self.jog_pad] + [p for p in getattr(self, "extra_pads", []) if _alive(p)]:
            for axis, on in flips.items():
                pad.set_flip(axis, on)

    def set_jog_flip(self, axis: str, on: bool) -> None:
        """Flip an axis's jog arrows on the current machine (saved; pads and keyboard follow)."""
        machine = self.current_machine
        if machine is None:
            return
        setattr(machine, f"jog_flip_{axis.lower()}", bool(on))
        self.machine_store.save(machine)
        self._apply_jog_flips()
        self.terminal_core.log("info", f"{axis} jog arrows {'flipped' if on else 'normal'} on {machine.name}.")

    def _z_top(self, margin: float) -> float:
        """Highest Z a move may go to: the hard top minus ``margin``, or the Z soft limit if it is lower
        (the soft limit is enforced unless that direction is released)."""
        machine = self.current_machine
        hard_top = machine.hard_bounds("Z")[1] - margin
        limit = machine.soft_limits.get("Z")
        released = bool(limit and limit.released_max and self.motion_guard.release_allowed())
        soft_top = machine.soft_bounds("Z")[1]
        if soft_top is not None and not released:
            return min(hard_top, soft_top - 0.01)
        return hard_top

    def go_to_z_top(self) -> bool:
        """Pad Z ⌂: raise Z to the top of its travel minus the margin. Never moves Z down (asks; guarded)."""
        result = self.readiness("goto")
        if not result.allowed:
            self._refuse(result, "Raise Z")
            return False
        if self.current_machine is None:
            return False
        top = self._z_top(KILL_Z_STOP_MARGIN_MM)
        z_now = self.motion_guard.position()[2]
        if z_now >= top - 1e-6:
            self.statusBar().showMessage("Z is already at the top.", 4000)
            return True
        answer = QMessageBox.question(
            self, "Raise Z", f"Raise Z to the top of its travel (machine Z {top:.3f})?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        return self._jog_moves({"Z": top - z_now}, self.jog_pad.feed_for({"Z": 1}))

    def _jog_cap(self, axis: str) -> float:
        """Largest single jog: the axis travel from the machine profile (the guard checks every target)."""
        machine = self.current_machine
        if machine is not None:
            spec = next((a for a in machine.axis_specs() if a.name == axis), None)
            if spec is not None:
                if getattr(spec, "kind", "linear") == "rotary":
                    return 360.0
                return max(abs(float(spec.maximum) - float(spec.minimum)), 1.0)
        settings = getattr(self, "grbl_settings", {}) or {}
        index = "XYZ".find(axis.upper())
        if index >= 0 and settings.get(130 + index):  # no profile: the controller's max travel
            return max(float(settings[130 + index]), 1.0)
        return 25.0

    # ------------------------------------------------------------ readiness gate (v3 Block 8)
    def _readiness_context(self) -> readiness_rules.ReadinessContext:
        caps = self.grbl_capabilities
        status = self.grbl_status
        state = status.state if status is not None else ""
        machine = self.current_machine
        has_switches = bool(getattr(machine, "has_homing_switches", True)) if machine is not None else True
        homing_enabled = bool(self.grbl_settings.get(22, 1.0)) if 22 in self.grbl_settings else has_switches
        axes = caps.axes if caps is not None else "XYZ"
        lowered = state.casefold()
        at_rest = lowered == "idle" or lowered.startswith("alarm")
        hs = getattr(self, "handshake", None)
        return readiness_rules.ReadinessContext(
            connected=self.grbl_controller is not None,
            identified=caps is not None,
            firmware=getattr(caps, "firmware", "grbl") if caps is not None else "grbl",
            state=state.split(":")[0] if lowered.startswith("alarm") else state,
            alarm_code=getattr(self, "_last_alarm_code", None),
            position_verified=bool(self.position_verified),
            preflight_complete=bool(self.preflight_complete),
            program_running=bool(self._program_running()) and self.tool_change_waiting() is None,
            homing_enabled=homing_enabled,
            has_homing_switches=has_switches,
            limit_pins_active=bool(at_rest and status is not None and all_limits_active(status.pins, axes)),
            axes_match=bool(getattr(self, "_axes_match", True)),
            handshake_failed=bool(hs is not None and hs.state == "failed"),
            setup_mode=self._in_setup_mode(),
        )

    def readiness(self, action: str) -> readiness_rules.Readiness:
        return readiness_rules.machine_readiness(action, self._readiness_context())

    @staticmethod
    def _why(result) -> str:
        return result.reason + (f" Next: {result.next_step}." if result.next_step else "")

    def _refuse(self, result, title: str) -> None:
        text = f"{title} refused: {self._why(result)}"
        self.terminal_core.log("warning", text)
        self.statusBar().showMessage(text, 6000)

    def _build_ready_checklist(self, layout) -> None:
        box = QGroupBox("Ready checklist")
        grid = QGridLayout(box)
        grid.setContentsMargins(6, 4, 6, 4)
        self.checklist_rows: dict[str, tuple[QLabel, QPushButton]] = {}
        for row, (key, label) in enumerate(readiness_rules.CHECKLIST):
            text = QLabel(f"○  {label}")
            button = QPushButton("")
            button.setAutoDefault(False)
            button.clicked.connect(lambda *_a, k=key: self._checklist_action(k))
            grid.addWidget(text, row, 0)
            grid.addWidget(button, row, 1)
            self.checklist_rows[key] = (text, button)
        self.ready_checklist = box
        layout.addWidget(box)

    def _refresh_ready_checklist(self) -> None:
        rows = getattr(self, "checklist_rows", None)
        if not rows:
            return
        items = readiness_rules.checklist(self._readiness_context())
        nxt = readiness_rules.first_unmet(items)
        self._checklist_actions = {key: action for key, _l, _d, action in items}
        for key, label, done, action in items:
            text, button = rows[key]
            mark = "✓" if done else ("➜" if key == nxt else "○")
            text.setText(f"{mark}  {label}")
            colour = theme_color("ok") if done else (theme_color("accent_text") if key == nxt else theme_color("muted"))
            text.setStyleSheet(f"color: {colour};" + (" font-weight: 700;" if key == nxt else ""))
            button.setText(action)
            on_panel = action in CHECKLIST_ACTIONS_ON_PANEL  # v4 Block 10: the panel's own control is used
            button.setVisible(bool(action) and not done and key == nxt and not on_panel)
            if on_panel and not done and key == nxt:
                text.setText(f"{mark}  {label}: use {action} here" if action != "Connect" else f"{mark}  {label}: Connect at the left")
            text.setVisible(nxt is not None or key == "ready")  # one line once everything is ready
        if nxt is not None and self.grbl_controller is not None:
            result = self.readiness("stream")
            if not result.allowed:
                self.machine_status_label.setToolTip(self._why(result))

    def _checklist_action(self, key: str) -> None:
        action = getattr(self, "_checklist_actions", {}).get(key, "")
        handlers = {
            "Connect": self._toggle_machine_connection,
            "Test connection": lambda: self.test_connection(),
            "Unlock": self._unlock_machine,
            "Home": self._home_machine,
            "Verify position": lambda: self.position_verified_box.setChecked(True),
            "Run preflight": self._start_preflight,
            "Limit-switch test": self.open_limit_switch_test,
        }
        handler = handlers.get(action)
        if handler is not None:
            handler()

    def _maybe_start_preflight(self) -> None:
        """The preflight starts by itself once the controller is identified (after every connect)."""
        if getattr(self, "_preflight_pending", False) and self.readiness("preflight").allowed:
            self._preflight_pending = False
            self._start_preflight()

    def _expect_ok(self, command: str) -> None:
        self._await_ok = (getattr(self, "_await_ok", []) + [(command, self._clock())])[-20:]

    def _ack_received(self, line: str) -> None:
        pending = getattr(self, "_await_ok", [])
        if pending and (line == "ok" or line.lower().startswith("error")):
            command, _sent = pending.pop(0)
            if command == "$H":
                # GRBL answers $H only when the cycle has finished (v4 Block 1)
                self._homing_ok = line == "ok"
                if line != "ok":
                    self.homing_in_progress = False

    def _check_missing_ok(self) -> None:
        pending = getattr(self, "_await_ok", [])
        if not pending or self._program_running():
            return
        state = self.grbl_status.state.casefold() if self.grbl_status is not None else ""
        command, sent_at = pending[0]
        if command == "$H" and self._clock() - sent_at <= HOMING_TIMEOUT_S:
            return  # $H is answered when the cycle ends, which can take a minute
        if state == "idle" and self._clock() - sent_at > 2.0:
            pending.pop(0)
            self.terminal_core.log("warning", f"No reply ('ok') to {command} within 2 s; check the terminal.")

    # ------------------------------------------------------------ Advanced G-code mode (Block 12)
    def _advanced_gcode_allowed(self) -> bool:
        return bool(self.safety.allows("advanced_gcode_mode")) and not self.safety.beginner_mode

    def _refresh_advanced_gcode_action(self) -> None:
        allowed = self._advanced_gcode_allowed()
        for widget in (getattr(self, "advanced_gcode_action", None), getattr(self, "advanced_editor_button", None)):
            if widget is not None:
                widget.setEnabled(allowed)

    def open_advanced_gcode(self, text: str | None = None) -> AdvancedEditorWindow | None:
        if not self._advanced_gcode_allowed():
            QMessageBox.information(
                self, "Advanced G-code",
                self._why_no_advanced_gcode(),
            )
            return None
        if isinstance(text, bool):
            text = None
        if text is None:
            prepared = self._prepare_gcode() if self.operations else None
            text = prepared[0] if prepared else ""
        window = AdvancedEditorWindow(self, text)
        self.advanced_editor = window
        window.show()
        return window

    def _machine_and_spindle_stopped(self) -> bool:
        if self.grbl_controller is None or self.grbl_status is None:
            return not self._program_running()
        state = self.grbl_status.state.casefold()
        spindle = self.grbl_status.spindle_rpm or 0.0
        return state in {"idle", "alarm", "hold:0", "door:0", "sleep"} and spindle <= 0.0

    def start_program_stream(self, lines: list[str], label: str, start_line: int = 1, editor=None, start_state=None, confirm: bool = True) -> bool:
        """Stream a program with a full motion-guard pre-check before the first line is sent."""
        if self._program_running():
            QMessageBox.warning(self, label, "A program is already running.")
            return False
        if self._in_setup_mode():
            self._refuse(readiness_rules.Readiness(False, readiness_rules.SETUP_MODE_REASON, "Machine mode"), label)
            return False
        if self.grbl_controller is None or self.grbl_capabilities is None:
            QMessageBox.warning(self, label, "Connect a GRBL controller first.")
            return False
        if not (self.preflight_complete and self.position_verified):
            QMessageBox.warning(self, label, "Finish the preflight check and verify the machine position first.")
            return False
        violations = self.motion_guard.check_program_text("\n".join(lines), start_state or self.motion_guard.start_state())
        if violations:
            self.motion_guard.report(violations, label)
            return False
        machine = getattr(self, "current_machine", None)
        if machine is not None:
            pins = self.grbl_status.pins if getattr(self, "grbl_status", None) is not None else ""
            absent = missing_required(machine.aux_output_list(), getattr(self, "_program_aux_kinds", []), pins)
            if absent:
                self.terminal_core.log("error", f"{label} refused: required auxiliary not running: {', '.join(absent)}.")
                QMessageBox.warning(self, label, "Required auxiliary not running: " + ", ".join(absent) + ".")
                return False
        if confirm:  # production-run repeats were confirmed once, at the start of the run
            dialog = StartDisclaimerDialog(label, f"{label}: {len(lines)} lines from line {start_line}.", self)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return False
        program = [l for l in lines]
        self.stream_lines = program
        self._tool_change_state = None
        self._tool_change_stops = self._compute_tool_change_stops(program)  # v10 Block 5
        first_tool = self._program_first_tool(program)  # v10 Block 9: the tool that runs first
        if first_tool:
            self.loaded_tool_name = first_tool
        self.stream_held_at = self._stream_release = self._stream_skip = None
        self._spindle_run_started()  # v10 Block 10
        self.stream_index = 0
        self.stream_source_offset = start_line - 1
        self.stream_waiting = False
        self.program_running = True
        self.streaming_program = True
        self.gcode_progress = {"label": label, "start_line": start_line, "acked": 0, "lines": len(program)}
        self.cycle_estimator = None
        self.terminal_core.log("info", f"{label}: streaming {len(program)} lines.")
        self._start_job_lock()
        if self._pump_capable():
            # v5 Block 2: the pump thread streams; a busy window can no longer starve the controller
            self.program_pump = self._make_pump(program, start_line)
            self.program_pump.start()
        else:
            self._stream_next()
        self._set_machine_controls()
        return True

    def _make_pump(self, program: list[str], first_number: int) -> ProgramPump:
        if getattr(self.grbl_controller, "engine", None) is None:
            return ProgramPump(self.grbl_controller, program, prepare=self._prepare_stream_line,
                               first_number=first_number, gate=self._stream_gate)
        from basicam.rust_serial import RustProgramPump, rx_buffer_bytes

        return RustProgramPump(self.grbl_controller, program, prepare=self._prepare_stream_line, first_number=first_number,
                               stops=self._tool_change_stops, single_block=self.single_block_enabled,
                               rx_buffer=rx_buffer_bytes(self.grbl_capabilities.options))

    def _pump_capable(self) -> bool:
        """Real serial controllers (they carry the port lock) stream on the pump thread."""
        return getattr(self.grbl_controller, "lock", None) is not None and hasattr(self.grbl_controller, "read_lines")

    def _prepare_stream_line(self, code: str) -> str:
        return scale_feed_line(code, self.stream_feed_scale, machine_max_feed(self.grbl_settings, self.current_machine))

    def _drain_pump(self) -> list[str]:
        """Window side of the pump: what it received, what it sent, and its end."""
        pump = self.program_pump
        for index, text in pump.drain_sent():
            self.terminal_core.log("command", f"[{self.stream_source_offset + index + 1}] {text}")
        lines = pump.drain_received()
        self.stream_index = pump.index
        if self.gcode_progress is not None:
            self.gcode_progress["acked"] = self.stream_source_offset + pump.index
        if pump.done is not None:
            if pump.error:
                self.terminal_core.log("error", f"Stream stopped at line {self.stream_source_offset + pump.index + 1}: {pump.error}")
            done = bool(pump.done)
            QTimer.singleShot(0, self, lambda: self._finish_stream(done) if self.program_pump is pump else None)
        return lines

    def _stream_next(self) -> None:
        """Send the next non-empty line (F words scaled beyond 200% when the gate allows)."""
        while self.stream_index < len(self.stream_lines):
            raw = self.stream_lines[self.stream_index]
            code = re.sub(r"\([^)]*\)", "", raw).split(";", 1)[0].strip()
            if code and getattr(self, "_stream_skip", None) == self.stream_index:
                self._stream_skip = self._stream_release = None  # v10 Block 5: the dialog replaced this M0
                self.stream_index += 1
                continue
            if code and getattr(self, "_stream_release", None) != self.stream_index and (
                    getattr(self, "stream_held_at", None) == self.stream_index or self._stream_gate(self.stream_index, raw)):
                self.stream_held_at = self.stream_index  # v10 Blocks 5 / 7: hold before this line
                self._check_tool_change_hold()
                self._refresh_single_block()
                return
            if code:
                self._stream_release = None
                line = scale_feed_line(code, self.stream_feed_scale, machine_max_feed(self.grbl_settings, self.current_machine))
                try:
                    self.grbl_controller.send_line(line)
                except Exception as error:
                    self.terminal_core.log("error", f"Stream stopped: {error}")
                    self._finish_stream(False)
                    return
                self.terminal_core.log("command", f"[{self.stream_source_offset + self.stream_index + 1}] {line}")
                self.stream_waiting = True
                return
            self.stream_index += 1
        self._finish_stream(True)

    def _stream_ack(self, line: str) -> None:
        if getattr(self, "program_pump", None) is not None:
            return  # the pump thread handles acknowledgements
        if not getattr(self, "streaming_program", False) or not getattr(self, "stream_waiting", False):
            return
        if line.lower() == "ok":
            self.stream_waiting = False
            self.stream_index += 1
            self.gcode_progress["acked"] = self.stream_source_offset + self.stream_index
            self._stream_next()
        elif line.lower().startswith(("error", "alarm")):
            self.terminal_core.log("error", f"Stream stopped at line {self.stream_source_offset + self.stream_index + 1}: {line}")
            self._finish_stream(False)

    def _finish_stream(self, completed: bool) -> None:
        pump = getattr(self, "program_pump", None)
        if pump is not None:
            pump.stop()
            pump.join(0.5)
            self.stream_index = pump.index
            self.program_pump = None
        self.program_running = False
        self.streaming_program = False
        self.stream_waiting = False
        self._clear_tool_change()
        self.stream_held_at = None
        self._refresh_single_block()
        self._record_usage(list(getattr(self, "stream_lines", []))[: getattr(self, "stream_index", 0)])
        if completed and getattr(self, "production", None) is not None:
            QTimer.singleShot(0, self._production_next)
        elif not completed:
            self.production = None  # a stopped run never loops on its own
        self._mark_dirty()  # progress is saved with the project for a resume suggestion
        self.terminal_core.log("info" if completed else "warning", "Program finished." if completed else
                               f"Program stopped; resume is suggested from line {self.gcode_progress.get('acked', 0) + 1}.")
        if completed or self._pause_state in ("", "paused"):
            self.background_job = self.background_job and self._machine_busy()
        self._show_kill_and_terminal_for_mode()
        self._set_machine_controls()

    def stop_program_stream(self) -> None:
        if getattr(self, "program_pump", None) is not None:
            self.program_pump.stop()
        if self.grbl_controller is not None:
            self._send_realtime(b"!", "Feed hold (!)")
        if getattr(self, "streaming_program", False):
            self._finish_stream(False)

    def preview_program_segments(self, segments: list, label: str) -> None:
        self.toolpath_player.set_segments(segments)
        self._segments_key = self._toolpath_state_key()  # shown until the job changes
        self.cycle_estimator = None
        self.render_toolpath_preview()
        self._update_cycle_estimate()
        self.terminal_core.log("info", f"Preview: {label} ({len(segments)} moves).")

    def show_section_setup_sheet(self, program, start: int, end: int) -> str:
        estimate = CycleEstimator(program.segments(start, end), self.current_machine).total(self.speed_multiplier)
        text = self.build_setup_sheet(program, start, end, estimate)
        if hasattr(self, "setup_sheet_preview"):
            self.setup_sheet_preview.setPlainText(text)
        return text

    def resume_program_at(self, program, line: int, editor=None) -> bool:
        """Check the tool, ask about the home location, then stream preamble + remaining lines."""
        info = program.info(line)
        if info is None:
            return False
        estimate = format_duration(CycleEstimator(program.segments(line), self.current_machine).total(self.speed_multiplier))
        dialog = ResumeDialog(line, info.operation, info.tool, estimate, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return False
        if dialog.wants_new_home():
            self.machine_dock.show()
            self.machine_dock.raise_()
            self.terminal_core.log("warning", "Set the new home (Zero work), then choose Resume code here again.")
            return False
        safe_z = float(getattr(self.active_setup, "safe_z_mm", 5.0)) + max((p.position[2] for p in program.lines[:line]), default=0.0)
        preamble = build_resume_preamble(program, line, safe_z, manual_spindle=self.manual_spindle_box.isChecked())
        remaining = [l.text for l in program.lines[line - 1 :]]
        self.terminal_core.log("info", f"Resume at line {line}: preamble {len(preamble)} lines + {len(remaining)} program lines.")
        return self.start_program_stream(preamble + remaining, "Resume code here", start_line=line, editor=editor)

    # ------------------------------------------------------------ keyboard machine control (Block 11)
    def _on_keyboard_control_toggled(self, enabled: bool) -> None:
        self.keyboard_control.reset()
        self.keyboard_prompt.setText("Keyboard control on: viewport or Machine tab must have focus." if enabled else "")
        if enabled:
            self.ghost_tool_pose = tuple(self.tracked_work_pos)
        else:
            self.ghost_tool_pose = None
            self.ghost_path = None
        self._refresh_scene(reset_camera=False)

    def _keyboard_machine_active(self) -> bool:
        if self._in_setup_mode():
            return False  # v5 Block 1: no keyboard jogging in Setup mode
        if not getattr(self, "keyboard_control_toggle", None) or not self.keyboard_control_toggle.isChecked():
            return False
        if self.keyboard_virtual_box.isChecked():
            return True
        state = self.grbl_status.state.casefold() if self.grbl_status is not None else ""
        return bool(self.grbl_controller is not None and self.grbl_capabilities is not None and self.preflight_complete
                    and self.position_verified and state in {"idle", "jog"})

    def _qt_key_name(self, event) -> str:
        key = event.key()
        names = {
            Qt.Key.Key_Left: "Left", Qt.Key.Key_Right: "Right", Qt.Key.Key_Up: "Up", Qt.Key.Key_Down: "Down",
            Qt.Key.Key_PageUp: "PageUp", Qt.Key.Key_PageDown: "PageDown", Qt.Key.Key_Home: "Home", Qt.Key.Key_End: "End",
            Qt.Key.Key_Escape: "Escape", Qt.Key.Key_Return: "Enter", Qt.Key.Key_Enter: "Enter",
            Qt.Key.Key_Backspace: "Backspace", Qt.Key.Key_Plus: "+", Qt.Key.Key_Minus: "-", Qt.Key.Key_Period: ".",
        }
        return names.get(key, event.text())

    def _handle_machine_key(self, event) -> bool:
        """Route a key to the keyboard state machine; returns True when consumed."""
        name = self._qt_key_name(event)
        if not name:
            return False
        mods = event.modifiers()
        control = self.keyboard_control
        control.inches = self.units.display is LengthUnit.INCHES
        control.step_for = self.jog_pad.increment_mm  # v3 Block 9: the pad's per-axis increments
        control.flip = self._jog_flips()  # v4 Block 4: the machine's flipped arrows apply to the keyboard too
        control.jog_feed = self.jog_pad.feed_for({"X": 1})
        control.cut_feed = self.feed.value() if hasattr(self, "feed") else control.cut_feed
        control.spindle_on = bool(self.grbl_status and self.grbl_status.spindle_rpm)
        result = control.handle(
            name, shift=bool(mods & Qt.KeyboardModifier.ShiftModifier), ctrl=bool(mods & Qt.KeyboardModifier.ControlModifier)
        )
        if result.action == "none":
            return name in ("Left", "Right", "Up", "Down", "PageUp", "PageDown", "Enter", "Escape")
        self.keyboard_prompt.setText(result.message)
        if result.action == "preview" and result.request is not None:
            self._preview_keyboard_move(result.request)
        elif result.action == "cancel":
            self.ghost_path = None
            self.ghost_tool_pose = tuple(self.tracked_work_pos)
            self._refresh_scene(reset_camera=False)
        elif result.action == "send" and result.request is not None:
            self._send_keyboard_move(result.request)
        elif result.action == "home":
            if self.keyboard_virtual_box.isChecked():
                self.terminal_core.log("info", "Virtual: home ignored (nothing sent).")
            else:
                self._home_machine()
        elif result.action == "stop":
            if not self.keyboard_virtual_box.isChecked():
                self._send_realtime(b"!", "Feed hold (!) from End key")
            self.ghost_path = None
        return True

    def _send_rotary_jog(self, request: MoveRequest) -> bool:
        """[ and ] turn the rotary axis; guarded like every move (rotary limits, swing into keep-outs)."""
        from basicam.motion_guard import check_joint_move

        machine = getattr(self, "current_machine", None)
        letter = self._rotary_letter()
        if machine is None or letter not in machine.axis_names():
            self.statusBar().showMessage("This machine has no rotary axis.", 3000)
            return False
        here = getattr(self, "rotary_position", {}) or {}
        x, y, z = (tuple(self.tracked_work_pos) + (0.0, 0.0, 0.0))[:3]
        start = {"X": x, "Y": y, "Z": z, letter: float(here.get(letter, 0.0))}
        end = dict(start, **{letter: start[letter] + float(request.distance)})
        violations = check_joint_move(machine, self.motion_guard.tool(), start, end)
        if not self.motion_guard.report(violations, "Keyboard rotary move"):
            return False
        if not self.keyboard_virtual_box.isChecked():
            if self.grbl_controller is None:
                self.terminal_core.log("warning", "No machine connected; nothing was sent.")
                return False
            self.grbl_controller.send_line(f"$J=G91 {letter}{float(request.distance):.3f} F{float(request.feed) * 10.0:.0f}")
        self.rotary_position = dict(here, **{letter: end[letter]})
        self.terminal_core.log("info", f"Rotary {letter}{float(request.distance):+.3f}° -> {end[letter]:.3f}°")
        return True

    def _preview_keyboard_move(self, request: MoveRequest) -> None:
        if request.axis not in ("X", "Y", "Z"):
            self.statusBar().showMessage(f"Rotary {self._rotary_letter()} {request.distance:+.3f}° (Enter sends)", 3000)
            return
        start = tuple(self.tracked_work_pos)
        end = list(start)
        end[{"X": 0, "Y": 1, "Z": 2}[request.axis]] += request.distance
        self.ghost_tool_pose = tuple(end)
        self.ghost_path = (start, tuple(end))
        self._refresh_scene(reset_camera=False)

    def _send_keyboard_move(self, request: MoveRequest) -> bool:
        """Guard, confirm, then send (real) or move the ghost (virtual); always logged."""
        if request.axis not in ("X", "Y", "Z"):
            return self._send_rotary_jog(request)
        if self._is_lathe() and request.axis in ("X", "Z"):
            from basicam.cam_dynamics_post import ToolpathSegment

            x, _y, z = (tuple(self.tracked_work_pos) + (0.0, 0.0, 0.0))[:3]
            scale = 0.5 if getattr(self.current_machine, "diameter_mode", True) else 1.0
            nx, nz = (x + request.distance, z) if request.axis == "X" else (x, z + request.distance)
            move = ToolpathSegment("cut" if request.is_cut else "rapid", (x * scale, 0.0, z), (nx * scale, 0.0, nz), request.feed, 0,
                                   {"lathe": True, "tool": getattr(self.motion_guard.tool(), "name", "")})
            problems = self.lathe_violations([move])
            if problems:
                for problem in problems:
                    self.terminal_core.log("error", f"Keyboard move refused: {problem.text}")
                self.statusBar().showMessage(problems[0].text, 5000)
                return False
        virtual = self.keyboard_virtual_box.isChecked()
        if virtual:  # the ghost only: checked by the motion guard against the tracked position
            violations = self.motion_guard.check_jog(request.axis, request.distance)
            if not self.motion_guard.report(violations, "Keyboard move"):
                self.ghost_path = None
                self.ghost_tool_pose = tuple(self.tracked_work_pos)
                self._refresh_scene(reset_camera=False)
                return False
        label = f"{request.axis}{request.distance:+.3f} mm at F{request.feed:.0f}" + (" (cut)" if request.is_cut else "")
        if self.extra_keyboard_confirm:
            answer = QMessageBox.question(self, "Keyboard move", f"Move {label}?")
            if answer != QMessageBox.StandardButton.Yes:
                return False
        if not virtual:
            if self.grbl_controller is None:
                self.terminal_core.log("warning", "No machine connected; nothing was sent.")
                return False
            # v9 Block 4: the same jog path as the pads (gate, endstop locks, guard when the position is known)
            tabs = getattr(self, "machine_tabs", None)
            preflighting = tabs is not None and tabs.currentIndex() == getattr(self, "preflight_tab_index", -1)
            if not self._jog_moves({request.axis: request.distance}, float(request.feed), preflight=preflighting):
                self.ghost_path = None
                self.ghost_tool_pose = tuple(self.tracked_work_pos)
                self._refresh_scene(reset_camera=False)
                return False
        else:
            self._record_relative_move(request.axis, request.distance)
        self.terminal_core.log("command" if not virtual else "info", ("Virtual: " if virtual else "Keyboard: ") + label)
        self.ghost_tool_pose = tuple(self.tracked_work_pos)
        self.ghost_path = None
        self._refresh_scene(reset_camera=False)
        return True

    def _draw_ghost_tool(self) -> None:
        if self.ghost_tool_pose is None:
            return
        index = self.tool_name.currentIndex() if hasattr(self, "tool_name") else -1
        if not 0 <= index < len(self.tools):
            return
        if not self._vm_on():
            mesh = create_tool_mesh(self.tools[index]).translate(self.ghost_tool_pose, inplace=False)
            self.plotter.add_mesh(mesh, color=theme_color("highlight"), opacity=0.35, name="ghost-tool", pickable=False)
        if self.ghost_path is not None:
            self.plotter.add_mesh(
                pv.Line(self.ghost_path[0], self.ghost_path[1]), color=theme_color("toolpath_cut"),
                line_width=3, name="ghost-path", pickable=False,
            )

    def _send_realtime(self, command: bytes, description: str) -> None:
        if self.grbl_controller is None:
            return
        try:
            self.grbl_controller.send_realtime(command)
            self.terminal_core.log("command", description)
        except Exception as error:
            self._console_log(f"Controller error: {error}")

    def _home_machine(self) -> None:
        result = self.readiness("home")
        if not result.allowed:
            self._refuse(result, "Home")
            return
        answer = QMessageBox.warning(
            self,
            "Home machine",
            "Homing moves the machine toward its configured switches. Clear the work area and confirm the machine's homing setup is correct.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.homing_in_progress = True
            self._homing_ok = False
            self._homing_seen_home = False
            self._homing_started_at = self._clock()
            self.position_verified = False
            self.position_verified_box.setChecked(False)
            self._send_machine_line("$H")
            self._expect_ok("$H")
            self._set_machine_controls()

    def _place_kill_dock(self) -> None:
        """Keep the KILL dock below the visible right-hand panel (Machine panel or workflow tabs)."""
        dock = getattr(self, "kill_dock", None)
        if dock is None:
            return
        right = Qt.DockWidgetArea.RightDockWidgetArea
        # the bottom-right corner belongs to the right column, so the terminal ends where the KILL starts
        # (restoreState of an older layout resets this)
        self.setCorner(Qt.Corner.BottomRightCorner, right)
        if not self._kill_and_terminal_wanted():
            dock.hide()  # v5 Block 1: Setup mode with no job running has no KILL
            return
        above = None
        for candidate in (getattr(self, "machine_dock", None), getattr(self, "cam_tabs_dock", None)):
            if candidate is not None and not candidate.isHidden() and not candidate.isFloating() \
                    and self.dockWidgetArea(candidate) == right:
                above = candidate
                break
        terminal = getattr(self, "terminal", None)
        self._kill_beside_terminal = False
        if above is not None:
            a, k = above.geometry(), dock.geometry()
            in_place = (self.dockWidgetArea(dock) == right and not dock.isHidden()
                        and abs(a.left() - k.left()) <= 2 and abs(a.width() - k.width()) <= 2 and k.top() > a.top())
            if not in_place:
                width = above.width() if above.isVisible() and above.width() > 100 else 0
                self.splitDockWidget(above, dock, Qt.Orientation.Vertical)
                if width:
                    self.resizeDocks([above], [width], Qt.Orientation.Horizontal)
        elif terminal is not None and not terminal.isHidden() and not terminal.isFloating():
            # no right-hand panel open: KILL sits at the right end of the terminal row instead
            self.splitDockWidget(terminal, dock, Qt.Orientation.Horizontal)
            self._kill_beside_terminal = True
        elif self.dockWidgetArea(dock) != right:
            self.addDockWidget(right, dock)
        dock.show()
        self._request_kill_fit()

    def _queue_place_kill_dock(self, *_args) -> None:
        if not getattr(self, "_kill_place_queued", False):
            self._kill_place_queued = True

            def run() -> None:
                self._kill_place_queued = False
                self._place_kill_dock()

            QTimer.singleShot(0, self, run)

    def _request_kill_fit(self) -> None:
        """A resize, mode switch or terminal change: fit the KILL again (fresh retries)."""
        self._kill_fit_retries = 0
        QTimer.singleShot(0, self, self._fit_kill_dock)

    def _fit_kill_dock(self) -> None:
        """As tall as the terminal (a tenth of the window when it is closed or collapsed)."""
        dock = getattr(self, "kill_dock", None)
        if dock is None or getattr(self, "_fitting_kill", False):
            return
        self._fitting_kill = True
        try:
            terminal = getattr(self, "terminal", None)
            height = 0
            if terminal is not None and terminal.isVisible() and not terminal.isFloating() \
                    and not getattr(terminal, "collapsed", False):
                # same height as the terminal: both end at the status bar, so their top edges line up
                height = terminal.height()
            # pinned sizes: the dock layout must honour them at once (resizeDocks only settles lazily)
            if getattr(self, "_kill_beside_terminal", False):
                width = max(120, self.width() // 10)
                dock.setMinimumHeight(0)
                dock.setMaximumHeight(16777215)
                dock.setFixedWidth(width)
                return
            if height < 60:
                height = max(60, self.height() // 10)
            height = min(height, max(60, self.height() // 2))
            dock.setMinimumWidth(0)
            dock.setMaximumWidth(16777215)
            if dock.minimumHeight() != height or dock.maximumHeight() != height:
                dock.setFixedHeight(height)
        finally:
            self._fitting_kill = False

    # ------------------------------------------------------------ manual cut (v4 Block 9)
    def _manual_cut_values(self, tool, material: str) -> CutValues:
        rec = self.feeds_speeds_calc.recommend(
            material=material, tool_diameter_mm=float(getattr(tool, "diameter_mm", 6.0) or 6.0),
            flutes=max(1, int(getattr(tool, "flute_count", 2) or 2)), operation_kind="Rough",
            max_rpm=self.spindle_rpm_limits()[1])
        return CutValues(float(rec.feed_mm_min), float(rec.plunge_mm_min), int(rec.rpm), float(rec.stepdown_mm))

    def _manual_cut_position(self):
        status = self.grbl_status
        if status is None or not (status.machine_position or status.work_position):
            return None
        machine = tuple(float(v) for v in self.motion_guard.position())
        wco = tuple(float(v) for v in (self.last_wco or (0.0, 0.0, 0.0)))
        work = tuple(machine[i] - wco[i] for i in range(3))
        return work, machine

    def _manual_cut_check(self, move, tool) -> list[tuple[str | None, str]]:
        moves = {axis: value for axis, value in zip("XYZ", move) if abs(value) > 1e-9}
        if not moves:
            return []
        return [(v.axis, v.message) for v in self.motion_guard.check_jog_moves(moves, tool=tool)]

    def run_manual_cut(self, move, values: CutValues, tool=None) -> bool:
        """One simultaneous G91 G1 move (decision 4). Readiness gate and guard first; the spindle is
        switched on automatically when the controller runs it, otherwise Check spindle asks first."""
        result = self.readiness("console_motion")
        if not result.allowed:
            self._refuse(result, "Manual cut")
            return False
        moves = {axis: value for axis, value in zip("XYZ", move) if abs(value) > 1e-9}
        if not moves:
            return False
        violations = self.motion_guard.check_jog_moves(moves, tool=tool)
        if not self.motion_guard.report(violations, "Manual cut"):
            return False
        machine = self.current_machine
        traits = self.machine_traits()
        controlled = bool(getattr(machine, "spindle_controlled", True))
        spindle_line = self.spindle_on_line(values.rpm) if "spindle" in traits and controlled and values.rpm > 0 else ""
        spinup = float(getattr(machine, "spindle_spinup_s", 2.0) or 0.0) if spindle_line else 0.0
        lines = cut_lines(tuple(move), values, spindle_line, spinup)
        if "spindle" in traits and not controlled:
            answer = QMessageBox.question(
                self, "Check spindle",
                f"Is the spindle running at {values.rpm} rpm?\n\nSwitch it on by hand now if not. "
                "The cut is sent only after you confirm:\n\n" + "\n".join(lines),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel)
        else:
            note = "" if "spindle" in traits else "\n\nThe laser beam stays off for a manual move."
            answer = QMessageBox.question(
                self, "Manual cut", "Send this cut to the controller?\n\n" + "\n".join(lines) + note,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel)
        if answer != QMessageBox.StandardButton.Yes:
            return False
        for line in lines:
            self._send_machine_line(line)
            self._expect_ok(line)
        for axis, value in moves.items():
            self._record_relative_move(axis, value)
        self.terminal_core.log("info", "Manual cut sent: " + " | ".join(lines))
        return True

    def _homing_finished(self) -> None:
        """A homing cycle ended (Idle after $H's ok): the position is verified, and each axis's two
        ends are measured from where it homed (v4 Block 2), replacing the profile's guess."""
        self.terminal_core.log("info", "Homing finished; machine position verified.")
        self.clear_endstop_locks()  # homing touched every switch on purpose
        machine = getattr(self, "current_machine", None)
        status = self.grbl_status
        if machine is None or status is None or not status.machine_position:
            return
        home = dict(zip("XYZ", (float(v) for v in status.machine_position[:3])))
        ends = ends_from_homing(home, self.grbl_settings, machine.travel_mm)
        for line in machine.apply_measured_ends(ends):
            self.terminal_core.log("info", line)
        if ends and hasattr(self, "axis_ends_label"):
            self.axis_ends_label.setText("Axis ends (from homing): " + "; ".join(
                f"{a} {lo:.1f} to {hi:.1f}" for a, (lo, hi, _side) in ends.items()))
            self.axis_ends_label.setVisible(True)
        try:
            self.machine_store.save(machine)
        except Exception as error:  # the ends still apply for this session
            self.terminal_core.log("warning", f"Could not save the measured axis ends: {error}")

    def _set_position_verified(self, checked: bool) -> None:
        if not checked:
            self.position_verified = False
            self._set_machine_controls()
            return
        result = self.readiness("verify")
        if not result.allowed:
            self._refuse(result, "Verify position")
            self.position_verified_box.blockSignals(True)
            self.position_verified_box.setChecked(False)
            self.position_verified_box.blockSignals(False)
            return
        machine = self.current_machine
        if machine is not None and not getattr(machine, "has_homing_switches", True):
            ok = self.verify_position_without_switches()
            if not ok:
                self.position_verified_box.blockSignals(True)
                self.position_verified_box.setChecked(False)
                self.position_verified_box.blockSignals(False)
            self._set_machine_controls()
            self._maybe_start_preflight()
            return
        answer = QMessageBox.question(
            self,
            "Verify machine position",
            "Confirm that the machine is homed or that you have independently verified its current work position.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.position_verified = True
        else:
            self.position_verified_box.blockSignals(True)
            self.position_verified_box.setChecked(False)
            self.position_verified_box.blockSignals(False)
        self._set_machine_controls()
        self._maybe_start_preflight()

    def verify_position_without_switches(self, choice: str | None = None, typed=None) -> bool:
        """No homing switches: the owner says where the tool is; the guard then places the hard-limit
        envelope with a user position offset (cleared on reset, alarm and disconnect)."""
        machine = self.current_machine
        status = self.grbl_status
        reported = tuple(status.machine_position[:3]) if status is not None and status.machine_position else (0.0, 0.0, 0.0)
        corner = tuple((machine.hard_bounds(a)[1] if machine.homing_direction == "max" else machine.hard_bounds(a)[0])
                       for a in "XYZ")
        if choice is None:
            options = ["At the machine's home corner", "At the work zero I set", "At machine coordinates I type"]
            if self.last_wco is None:
                options.remove("At the work zero I set")
            choice, ok = QInputDialog.getItem(self, "Verify position", "Where is the tool now?", options, 0, False)
            if not ok:
                return False
        if choice.startswith("At the machine's home corner"):
            target = corner
        elif choice.startswith("At the work zero"):
            if self.last_wco is None:
                return False
            target = tuple(float(v) for v in self.last_wco)
        else:
            if typed is None:
                values = []
                for axis in "XYZ":
                    value, ok = QInputDialog.getDouble(self, "Verify position", f"Machine {axis} (mm):", 0.0, -100000.0, 100000.0, 3)
                    if not ok:
                        return False
                    values.append(value)
                typed = values
            target = tuple(float(v) for v in typed)
        self.user_position_offset = tuple(target[i] - reported[i] for i in range(3))
        self.position_verified = True
        self.position_verified_box.blockSignals(True)
        self.position_verified_box.setChecked(True)
        self.position_verified_box.blockSignals(False)
        self.terminal_core.log("info", f"Position set by you: machine X{target[0]:.3f} Y{target[1]:.3f} Z{target[2]:.3f}.")
        self._update_dro_readout()
        return True

    def _clear_user_position(self) -> None:
        if getattr(self, "user_position_offset", None) is not None:
            self.user_position_offset = None
            self.terminal_core.log("warning", "The position you set was cleared; verify it again before moving.")

    def _unlock_machine(self) -> None:
        result = self.readiness("unlock")
        if not result.allowed:
            self._refuse(result, "Unlock")
            return
        answer = QMessageBox.warning(
            self,
            "Unlock GRBL alarm",
            "$X clears the GRBL alarm lock and can bypass a limit-related lockout. Inspect the machine and clear the fault before continuing.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self._send_machine_line("$X")

    def _reset_machine_controller(self) -> None:
        """v9 Block 4: Reset (on every control strip). Always clears the endstop locks. If the controller is
        in alarm or moving it is also soft-reset (Ctrl-X) and, when it then reports its alarm, unlocked ($X),
        so the axes can be jogged off an endstop straight away. Idle with no alarm: only the locks."""
        had_locks = self.clear_endstop_locks()
        if self.grbl_controller is None:
            self._set_machine_controls()
            return
        state = (self.grbl_status.state if self.grbl_status is not None else "").casefold()
        alarm = state.startswith("alarm")
        moving = state in ("run", "jog", "home") or state.startswith("hold") or state.startswith("door")
        if not (alarm or moving):
            self.statusBar().showMessage("Endstop locks cleared." if had_locks else
                                         "Nothing to reset: the controller is idle and no axis is locked.", 5000)
            self._set_machine_controls()
            return
        what = "clear its alarm" if alarm else "stop the current motion"
        answer = QMessageBox.warning(
            self,
            "Reset controller",
            f"Soft-reset the controller to {what}, then unlock it ($X) so the axes can be jogged?\n\n"
            "Inspect the machine first. The machine position must be homed or verified again before programs run; "
            "jogging works straight away. This is not an emergency stop (use KILL).",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._clear_user_position()
        self.position_verified = False
        self.position_verified_box.setChecked(False)
        self._send_realtime(b"\x18", "Soft reset (Ctrl-X)")
        self._unlock_after_reset_at = self._clock()
        self._set_machine_controls()

    def _unlock_after_reset(self, status) -> None:
        """After Reset: the first status report that still shows an alarm gets $X; Idle needs nothing."""
        since = getattr(self, "_unlock_after_reset_at", None)
        if since is None:
            return
        if self._clock() - since > RESET_UNLOCK_WINDOW_S:
            self._unlock_after_reset_at = None
            return
        state = status.state.casefold()
        if state.startswith("alarm") and self._clock() - since >= 0.2:
            self._unlock_after_reset_at = None
            self._send_machine_line("$X")
        elif state == "idle":
            self._unlock_after_reset_at = None

    # ------------------------------------------------------------------
    # Undo / redo (15 steps), layered delete, and part cut/copy/paste
    # ------------------------------------------------------------------
    HISTORY_LIMIT = 50  # replaced per instance from the "history/limit" setting

    def _history_snapshot(self) -> dict:
        def _dc(value):
            try:
                return copy.deepcopy(value)
            except Exception:
                return value

        stock_index = self.parts.index(self.stock_part) if self.stock_part in self.parts else None
        return {
            "parts": [copy.copy(part) for part in self.parts],
            "stock_index": stock_index,
            "stock_imported": self.stock_imported,
            "stock_note": self.stock_note,
            "setups": _dc(self.setups),
            "active_setup_index": self.active_setup_index,
            "sketch_workflow": _dc(self.sketch_workflow),
            "sketch_entities": _dc(self.sketch_entities),
            "active_sketch_id": self.active_sketch_id,
            "patterns": _dc(getattr(self, "patterns", [])),
        }

    def _history_restore(self, snap: dict) -> None:
        self.parts = list(snap["parts"])
        index = snap["stock_index"]
        self.stock_part = self.parts[index] if index is not None and index < len(self.parts) else None
        self.stock_mesh = self.stock_part.mesh if self.stock_part is not None else None
        self.stock_imported = snap["stock_imported"]
        self.stock_note = snap["stock_note"]
        self.setups = snap["setups"]
        self.active_setup_index = min(snap["active_setup_index"], max(len(self.setups) - 1, 0))
        self.sketch_workflow = snap["sketch_workflow"]
        self.sketch_entities = snap["sketch_entities"]
        self.patterns = list(snap.get("patterns", []))
        if hasattr(self, "pattern_list"):
            self._editing_pattern = None
            self._refresh_pattern_list()
        self.active_sketch_id = snap["active_sketch_id"]
        self.selected_cells.clear()
        self.selected_features.clear()
        self.selected_feature = None
        self.stock_status.setText(
            f"Stock · {self.stock_part.name}" if self.stock_part is not None else "No stock geometry"
        )
        has_ops = self._has_any_operations()
        self.generate_action.setEnabled(has_ops)
        self.export_button.setEnabled(has_ops)
        self._refresh_parts()
        self._refresh_note_targets()
        self._refresh_operation_stack()
        self._refresh_sketch_tree()
        self._refresh_scene(reset_camera=False)

    def _push_history(self, label: str) -> None:
        """Call BEFORE a user action changes the workspace."""
        if getattr(self, "_history_suspended", False):
            return
        if not hasattr(self, "_undo_stack"):
            self._undo_stack: list[tuple[str, dict]] = []
            self._redo_stack: list[tuple[str, dict]] = []
        self._undo_stack.append((label, self._history_snapshot()))
        if len(self._undo_stack) > self.HISTORY_LIMIT:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self._refresh_history_action_states()
        self._mark_dirty()
        if self._edit_lock_active():
            QTimer.singleShot(0, self, lambda: self._enforce_job_lock(label))  # checked after the edit
        if hasattr(self, "session_manager"):
            self.session_manager.record_change(1)
            QTimer.singleShot(0, self._autosave_if_due)  # after the edit has been applied

    def record_workspace_edit(self, label: str, before_snapshot=None) -> None:
        # Legacy hook used by older code paths; the caller has already changed state,
        # so it cannot capture "before". Kept as a no-op to avoid recording a wrong state.
        self._refresh_history_action_states()

    def _refresh_history_action_states(self) -> None:
        undo = getattr(self, "_undo_stack", [])
        redo = getattr(self, "_redo_stack", [])
        if hasattr(self, "undo_action"):
            self.undo_action.setEnabled(bool(undo))
            self.undo_action.setText(f"Undo {undo[-1][0]}" if undo else "Undo")
        if hasattr(self, "redo_action"):
            self.redo_action.setEnabled(bool(redo))
            self.redo_action.setText(f"Redo {redo[-1][0]}" if redo else "Redo")

    def undo_workspace(self) -> None:
        undo = getattr(self, "_undo_stack", [])
        if not undo:
            self.statusBar().showMessage("Nothing to undo.", 2500)
            return
        label, snap = undo.pop()
        self._redo_stack.append((label, self._history_snapshot()))
        self._history_restore(snap)
        self._refresh_history_action_states()
        self.statusBar().showMessage(f"Undid: {label}", 3500)

    def redo_workspace(self) -> None:
        redo = getattr(self, "_redo_stack", [])
        if not redo:
            self.statusBar().showMessage("Nothing to redo.", 2500)
            return
        label, snap = redo.pop()
        self._undo_stack.append((label, self._history_snapshot()))
        self._history_restore(snap)
        self._refresh_history_action_states()
        self.statusBar().showMessage(f"Redid: {label}", 3500)

    # --- layered delete: one layer per key press ---------------------------------
    def delete_layered(self) -> None:
        """Delete one layer of the current selection per press.

        Order for a sketch with an assigned tool: tool operation, then the sketch, then the
        selected object. A press never removes more than one layer.
        """
        feat = (
            self.sketch_workflow.get_feature(self.active_sketch_id)
            if self.active_sketch_id
            else None
        )
        if feat is not None and self._pattern_of_copy(feat.feature_id) is not None:
            ids = self._selected_sketch_feature_ids() or [feat.feature_id]
            if self.delete_pattern_copies(ids):
                return
        if feat is not None:
            op_name = getattr(feat, "assigned_operation_name", None)
            if op_name:
                self._delete_operation_by_name(op_name, feat)
                return
            self._delete_sketch_feature(feat)
            return
        if 0 <= self.parts_list.currentRow() < len(self.parts):
            rows = sorted({i.row() for i in self.parts_list.selectedIndexes()} | {self.parts_list.currentRow()})
            names = [self.parts[r].name for r in rows if 0 <= r < len(self.parts)]
            if any(self._pattern_of_copy(n) is not None for n in names) and self.delete_pattern_copies(names):
                return
            self._push_history(f"Delete {self.parts[self.parts_list.currentRow()].name}")
            self.delete_selected_part()
            return
        self.statusBar().showMessage("Nothing selected to delete.", 2500)

    def _delete_operation_by_name(self, op_name: str, feat=None) -> None:
        for setup in self.setups:
            for index, operation in enumerate(setup.operations):
                if operation.name == op_name:
                    self._push_history(f"Delete tool operation {op_name}")
                    setup.operations.pop(index)
                    for i, op in enumerate(setup.operations, start=1):
                        op.name = f"{i:02d} · {op.kind}"
                    if feat is not None:
                        feat.assigned_operation_name = None
                        for attr in ("assigned_setup_name", "assigned_setup_color"):
                            if hasattr(feat, attr):
                                setattr(feat, attr, None)
                    has_ops = self._has_any_operations()
                    self.generate_action.setEnabled(has_ops)
                    self.export_button.setEnabled(has_ops)
                    self._refresh_operation_stack()
                    self._refresh_sketch_tree()
                    self._refresh_scene(reset_camera=False)
                    self.statusBar().showMessage(
                        f"Removed tool operation {op_name}. Press Delete again to remove the sketch.", 4000
                    )
                    return
        if feat is not None:  # assignment pointed at an operation that no longer exists
            self._push_history("Clear stale tool assignment")
            feat.assigned_operation_name = None
            self._refresh_sketch_tree()

    def _entity_names(self, ids) -> list[str]:
        names = []
        for eid in ids:
            feat = self.sketch_workflow.get_feature(eid)
            names.append(feat.name if feat else eid)
        return names

    def _history_depth(self) -> int:
        return len(getattr(self, "_undo_stack", []))

    def _delete_sketch_feature(self, feat) -> None:
        """Delete with cascade: dependents turn red; one undo step per cascade step."""
        manager = self.sketch_workflow
        deps = dependents_of(manager, feat.feature_id)
        if deps:
            dialog = CascadeDeleteDialog(feat.name, self._entity_names(deps), self)
            dialog.exec()
            if dialog.choice != "continue":
                return
        start_depth = self._history_depth()
        self._push_history(f"Delete sketch {feat.name}")
        broken = delete_entities(self.sketch_workflow, [feat.feature_id])
        self._after_sketch_delete()
        self.statusBar().showMessage(f"Deleted sketch {feat.name}.", 3500)
        step = 1
        while broken:
            self.terminal_core.log("error", "Broken sketch entities: " + ", ".join(self._entity_names(broken)))
            dialog = CascadeStepDialog(self._entity_names(broken), step, self)
            dialog.exec()
            if dialog.choice == "undo_step":
                self.undo_workspace()
                step -= 1
                broken = broken_ids(self.sketch_workflow) if step > 0 else []
            elif dialog.choice == "undo_all":
                while self._history_depth() > start_depth:
                    self.undo_workspace()
                broken = []
            elif dialog.choice == "continue":
                self._push_history("Delete broken entities")
                broken = delete_entities(self.sketch_workflow, broken)
                self._after_sketch_delete()
                step += 1
            else:  # fix by hand: entities stay red; saving and generation are refused until fixed
                break

    def _after_sketch_delete(self) -> None:
        features = self.sketch_workflow.features
        self.active_sketch_id = features[-1].feature_id if features else None
        self._refresh_sketch_tree()
        self._refresh_scene(reset_camera=False)

    def _check_assignment_memory(self) -> None:
        """When a tooled sketch was changed and is fully defined again, ask whether to keep its tools."""
        if getattr(self, "_assignment_check_busy", False) or not hasattr(self, "assignment_ledger"):
            return
        ledger = self.assignment_ledger
        ask = ledger.observe(self.sketch_workflow.features, self.setups)
        if not ask:
            return
        self._assignment_check_busy = True
        try:
            for fid in ask:
                feat = self.sketch_workflow.get_feature(fid)
                ops = ledger.operations.get(fid, [])
                if feat is None or not ops:
                    ledger.forget(fid)
                    continue
                dialog = RetainAssignmentsDialog(feat.name, ops, self)
                dialog.exec()
                if dialog.choice == "no":
                    self._push_history("Remove changed sketch assignments")
                    for setup in self.setups:
                        setup.operations = [op for op in setup.operations if op.target not in (feat.name, feat.feature_id)]
                    ledger.forget(fid)
                    self._refresh_operation_stack_only()
                elif dialog.choice == "check":
                    self._walk_check_assignments([feat.name, feat.feature_id])
                    ledger.confirm(feat, self.setups)
                else:
                    ledger.confirm(feat, self.setups)
        finally:
            self._assignment_check_busy = False

    def _walk_check_assignments(self, target_ids: list[str]) -> None:
        """Confirm each operation from the first assignment of this sketch downward."""
        for s_idx, o_idx in check_assignments_walk(target_ids, self.setups):
            op = self.setups[s_idx].operations[o_idx]
            answer = QMessageBox.question(
                self, "Check assignments",
                f"{op.name}\nTool: {op.tool} · Ø{op.tool_diameter_mm:g} mm\nTarget: {op.target}\n\nIs this tool still right?",
            )
            if answer != QMessageBox.StandardButton.Yes:
                self._jump_to_operation((s_idx, o_idx))
                self.terminal_core.log("warning", f"Check assignments stopped at {op.name}: change its tool, then continue.")
                return
        self.terminal_core.log("info", "All tool assignments for the changed sketch were confirmed.")

    def _refresh_operation_stack_only(self) -> None:
        busy = getattr(self, "_assignment_check_busy", False)
        self._assignment_check_busy = True
        try:
            self._refresh_operation_stack()
        finally:
            self._assignment_check_busy = busy

    def _set_future_operation(self, future: bool) -> None:
        ids = self._selected_entity_ids()
        feats = [f for f in (self.sketch_workflow.get_feature(i) for i in ids) if f is not None]
        if not feats:
            return
        self._push_history("Future operation" if future else "Clear future operation")
        for feat in feats:
            feat.status = "future" if future else ""
        self._refresh_sketch_tree()

    def _solve_sketches(self) -> dict:
        """Re-solve every sketch after an edit; keeps the last good state of each sketch."""
        manager = self.sketch_workflow
        if getattr(manager, "last_good", None) is None:
            manager.last_good = LastGoodStateStore()
        return solve_all(manager, manager.last_good, hold=getattr(self, "_dimension_hold", ()) or ())

    def _revert_sketch_errors(self) -> bool:
        """Esc in the error state: revert each broken sketch to its last good state (or offer to delete it)."""
        manager = self.sketch_workflow
        bad_owners = [owner for owner, feats in sketch_groups(manager).items() if any(f.has_error for f in feats)]
        if not bad_owners:
            return False
        self._push_history("Revert sketch error")
        for owner in bad_owners:
            if manager.last_good is not None and manager.last_good.has(owner):
                manager.last_good.revert(manager, owner)
                self.terminal_core.log("info", f"Reverted {manager.sketches.get(owner, {}).get('name', owner)} to its last good state.")
            else:
                name = manager.sketches.get(owner, {}).get("name", owner)
                dialog = DeleteBadSketchDialog(name, self)
                dialog.exec()
                if dialog.choice == "delete":
                    ids = [f.feature_id for f in manager.features if (f.owner_sketch_id or f"_solo_{f.feature_id}") == owner]
                    delete_entities(manager, ids)
        self._after_sketch_delete()
        return True

    # --- cut / copy / paste -----------------------------------------------------
    def _focus_text_widget(self):
        widget = QApplication.focusWidget()
        if isinstance(widget, (QLineEdit, QTextEdit, QPlainTextEdit)):
            return widget
        return None

    def _selected_part_indexes(self) -> list[int]:
        rows = sorted({self.parts_list.row(item) for item in self.parts_list.selectedItems()})
        return [row for row in rows if 0 <= row < len(self.parts)]

    def copy_selection(self) -> None:
        text_widget = self._focus_text_widget()
        if text_widget is not None:
            text_widget.copy()
            return
        indexes = self._selected_part_indexes()
        if not indexes:
            self.statusBar().showMessage("Select a part to copy.", 2500)
            return
        self._part_clipboard = [self._clone_part(self.parts[i]) for i in indexes]
        self.statusBar().showMessage(f"Copied {len(indexes)} part(s).", 2500)

    def cut_selection(self) -> None:
        text_widget = self._focus_text_widget()
        if text_widget is not None:
            text_widget.cut()
            return
        indexes = self._selected_part_indexes()
        if not indexes:
            return
        self._part_clipboard = [self._clone_part(self.parts[i]) for i in indexes]
        self._push_history(f"Cut {len(indexes)} part(s)")
        self._history_suspended = True
        try:
            for index in sorted(indexes, reverse=True):
                self.parts_list.setCurrentRow(index)
                self.delete_selected_part()
        finally:
            self._history_suspended = False
        self.statusBar().showMessage(f"Cut {len(indexes)} part(s).", 2500)

    def paste_selection(self) -> None:
        text_widget = self._focus_text_widget()
        if text_widget is not None:
            if hasattr(text_widget, "paste"):
                text_widget.paste()
            return
        clipboard = getattr(self, "_part_clipboard", [])
        if not clipboard:
            self.statusBar().showMessage("Nothing to paste.", 2500)
            return
        self._push_history(f"Paste {len(clipboard)} part(s)")
        for template in clipboard:
            part = self._clone_part(template)
            existing = {p.name for p in self.parts}
            base = template.name.removesuffix(" (copy)")
            part.name = f"{base} (copy)"
            number = 2
            while part.name in existing:
                part.name = f"{base} (copy {number})"
                number += 1
            if part.role is PartRole.STOCK:
                part.role = PartRole.TARGET
            self.parts.append(part)
        self._refresh_parts()
        self.parts_list.setCurrentRow(len(self.parts) - 1)
        self._refresh_note_targets()
        self._refresh_scene(reset_camera=False)
        self.statusBar().showMessage(f"Pasted {len(clipboard)} part(s).", 2500)

    @staticmethod
    def _clone_part(part):
        clone = copy.copy(part)
        for attr in ("mesh", "edge_mesh"):
            value = getattr(part, attr, None)
            if value is not None:
                setattr(clone, attr, value.copy(deep=True))
        return clone

    # ------------------------------------------------------------------
    # Kill sequence: stop X/Y motion, retract Z, stop a GRBL-controlled spindle.
    # Software stop only: NOT a substitute for the machine's physical E-stop.
    # ------------------------------------------------------------------
    def _kill_machine(self) -> None:
        """Immediate (no confirmation) multi-step stop.

        1. Feed hold (!) decelerates every axis to a stop, so X and Y stop moving.
        2. Soft reset (Ctrl-X) flushes queued motion and switches the spindle output off.
        3. If the controller is left in an alarm lock that was caused by the reset itself
           (and no limit switch is active), it is unlocked ($X) so Z can move.
        4. A GRBL-controlled spindle is sent M5 (skipped when "Manual spindle speed" or
           "Spindle already running" is checked: that spindle is run by hand).
        5. Z jogs up by KILL_Z_RETRACT_MM, or less if the machine's Z stop is nearer
           (travel is only checked when the position was verified before the kill).
        """
        if self.grbl_controller is None:
            return
        if getattr(self, "program_pump", None) is not None:
            self.program_pump.stop()  # nothing more is sent after KILL
        self._pause_state = "" if self._pause_state in ("", "paused") else "failed"
        if getattr(self, "_kill_stage", None) is not None:
            self._send_realtime(b"!", "KILL (repeat): feed hold")
            return
        try:
            self.grbl_controller.send_realtime(b"!")
            self._console_log("> KILL: feed hold (!)")
        except Exception as error:
            self._console_log(f"Kill command error (feed hold): {error}")
            # Still try the reset below so motion is flushed even if the hold failed.
        self._kill_was_verified = bool(self.position_verified)
        self._kill_manual_spindle = bool(
            getattr(self, "manual_spindle_box", None) is not None and self.manual_spindle_box.isChecked()
            or not bool(getattr(getattr(self, "current_machine", None), "spindle_controlled", True))  # v4 Block 6
        )
        self._kill_mpos_z = None
        self._kill_stage = "hold"
        self._kill_deadline = time.monotonic() + KILL_HOLD_TIMEOUT_S
        self._kill_stage_started = time.monotonic()
        self.position_verified = False
        self.homing_in_progress = False
        self.position_verified_box.blockSignals(True)
        self.position_verified_box.setChecked(False)
        self.position_verified_box.blockSignals(False)
        self.statusBar().showMessage(
            "KILL: stopping motion. Software stop only: use the physical E-stop in an emergency.", 10000
        )
        self._set_machine_controls()
        QTimer.singleShot(KILL_POLL_MS, self._kill_step)

    def _kill_finish(self, message: str) -> None:
        self._kill_stage = None
        self._console_log(f"KILL: {message}")
        self.statusBar().showMessage(f"KILL: {message}", 15000)
        self._set_machine_controls()

    def _kill_state(self) -> str:
        return self.grbl_status.state.casefold() if self.grbl_status is not None else ""

    def _kill_step(self) -> None:
        stage = getattr(self, "_kill_stage", None)
        if stage is None:
            return
        controller = self.grbl_controller
        if controller is None:
            self._kill_finish("controller disconnected during kill sequence.")
            return
        now = time.monotonic()
        state = self._kill_state()
        try:
            if stage == "hold":
                if state.startswith("hold") or state in {"idle"} or state.startswith("alarm") or now > self._kill_deadline:
                    if self.grbl_status is not None and self.grbl_status.machine_position:
                        self._kill_mpos_z = float(self.grbl_status.machine_position[2])
                    controller.send_realtime(b"\x18")
                    self._console_log("> KILL: soft reset (Ctrl-X)")
                    self._kill_stage = "reset"
                    self._kill_stage_started = now
                    self._kill_deadline = now + KILL_RESET_TIMEOUT_S
            elif stage == "reset":
                # Give the controller time to reboot and report a fresh status.
                if now - self._kill_stage_started >= KILL_RESET_SETTLE_S:
                    if state == "idle":
                        self._kill_stage = "retract"
                    elif state.startswith("alarm"):
                        if self._kill_unlock_allowed():
                            controller.send_line("$X")
                            self._console_log("> KILL: $X (alarm caused by the reset)")
                            self._kill_stage = "unlock"
                            self._kill_stage_started = now
                            self._kill_deadline = now + KILL_UNLOCK_TIMEOUT_S
                        else:
                            self._kill_finish(
                                "stopped, but Z was NOT retracted: controller is in an alarm that was not "
                                "caused by the reset (or a limit switch is active). Clear the fault, then jog Z up."
                            )
                            return
                if self._kill_stage == "reset" and now > self._kill_deadline:
                    self._kill_finish("stopped, but the controller did not report a status after reset. Z NOT retracted.")
                    return
            elif stage == "unlock":
                if state == "idle":
                    self._kill_stage = "retract"
                elif now > self._kill_deadline:
                    self._kill_finish("stopped, but the alarm did not clear. Z NOT retracted.")
                    return
            if self._kill_stage == "retract":
                self._kill_do_retract(controller)
                return
            if self._kill_stage == "retract_wait":
                if (state == "idle" and now - self._kill_stage_started > 0.4) or now > self._kill_deadline:
                    self._kill_finish(self._kill_summary)
                    return
        except Exception as error:
            self._kill_finish(f"error during kill sequence: {error}")
            return
        QTimer.singleShot(KILL_POLL_MS, self._kill_step)

    def _kill_unlock_allowed(self) -> bool:
        """Only auto-unlock an alarm that the reset itself caused, and never with a limit switch active."""
        pins = (self.grbl_status.pins or "") if self.grbl_status is not None else ""
        if any(axis in pins.upper() for axis in "XYZ"):
            return False
        codes = re.findall(r"ALARM:(\d+)", "\n".join(self.grbl_identification_lines[-20:]), flags=re.IGNORECASE)
        if codes and int(codes[-1]) not in KILL_UNLOCKABLE_ALARMS:
            return False
        return True

    loaded_tool_name = ""  # v10 Block 9: the tool in the spindle (run start / tool change), "" = unknown

    def _program_first_tool(self, program: list[str]) -> str:
        for raw in program:
            match = re.search(r"Tool:\s*(.+?)\s*\)?\s*$", str(raw))
            if match and str(raw).lstrip().startswith((";", "(")):
                return match.group(1)
        return ""

    def _loaded_tool_definition(self):
        """The tool in the spindle: the one the running program / last tool change loaded, else the tool chosen
        in the operation editor (so an unknown tool errs on the side of not lifting an undercut cutter)."""
        name = self.loaded_tool_name or (self.tool_name.currentText() if hasattr(self, "tool_name") else "")
        for tool in getattr(self, "tools", []) or []:
            if tool.name == name:
                return tool
        return None

    def undercut_tool_loaded(self) -> bool:
        from basicam.cut_direction import is_undercut_tool

        return is_undercut_tool(self._loaded_tool_definition())

    def _kill_do_retract(self, controller) -> None:
        notes: list[str] = []
        if not self._kill_manual_spindle:
            controller.send_line("M5")
            self._console_log("> KILL: M5 (spindle stop)")
            notes.append("spindle stopped")
        else:
            notes.append("manual spindle left to you")
        if self.undercut_tool_loaded():  # v10 Block 9: an undercut tool is never lifted inside material
            from basicam.cut_direction import UNDERCUT_BACK_OUT

            self._console_log("> KILL: undercut tool loaded, Z NOT retracted")
            self.statusBar().showMessage(UNDERCUT_BACK_OUT, 20000)
            self._kill_summary = "X/Y stopped; Z NOT retracted (undercut tool); " + "; ".join(notes) + ". " + UNDERCUT_BACK_OUT
            self._kill_stage = "retract_wait"
            self._kill_stage_started = time.monotonic()
            self._kill_deadline = time.monotonic()
            QTimer.singleShot(KILL_POLL_MS, self._kill_step)
            return
        distance = KILL_Z_RETRACT_MM
        if self._kill_was_verified and self._kill_mpos_z is not None:
            z_top = self.current_machine.z_top() if self.current_machine is not None else KILL_Z_MACHINE_TOP_MM
            headroom = z_top - self._kill_mpos_z - KILL_Z_STOP_MARGIN_MM
            distance = max(0.0, min(KILL_Z_RETRACT_MM, headroom))
            if distance < 0.1:
                self._kill_summary = "X/Y stopped; Z already at its stop; " + "; ".join(notes) + "."
                self._kill_stage = "retract_wait"
                self._kill_stage_started = time.monotonic()
                self._kill_deadline = time.monotonic()
                QTimer.singleShot(KILL_POLL_MS, self._kill_step)
                return
        else:
            notes.append("position unverified: Z retracted without a travel check")
        controller.jog("Z", distance, self._kill_retract_feed())
        self._record_relative_move("Z", distance)
        self._console_log(f"> KILL: $J=G91 G21 Z{distance:.3f} F{self._kill_retract_feed():.0f}")
        self._kill_summary = f"X/Y stopped; Z retracted {distance:.1f} mm; " + "; ".join(notes) + "."
        self._kill_stage = "retract_wait"
        self._kill_stage_started = time.monotonic()
        self._kill_deadline = time.monotonic() + distance / self._kill_retract_feed() * 60.0 + 3.0
        QTimer.singleShot(KILL_POLL_MS, self._kill_step)

    def _update_spindle_controls(self, connected: bool, identified: bool) -> None:
        """v9 Block 4: every control strip shows the same spindle state. On / Off is one toggle; the speed
        is edited separately and applied with Set speed. Off works whenever connected (except during a
        program: Feed hold or KILL); On through the gate (the Preflight tab's own gate in its strip)."""
        if not hasattr(self, "spindle_group"):
            return
        machine = getattr(self, "current_machine", None)
        overrides = bool(connected and identified and self.overrides_enable.isChecked())
        for button in getattr(self, "override_buttons", []):
            gate_control(button, overrides, "Turn on Enable overrides first." if connected and identified else NOT_CONNECTED)
        gate_control(self.overrides_enable, bool(connected and identified), NOT_CONNECTED)
        self.stop_program_button.setEnabled(self._program_running())
        running = self._spindle_running()
        reverse = bool(getattr(machine, "spindle_reverse", False))
        low, high = self.spindle_rpm_limits()
        laser = "laser" in self.machine_traits()
        status = self.grbl_status
        rpm = getattr(status, "spindle_rpm", None) if status is not None else None
        if not connected:
            state_text = "Spindle off"
        elif rpm:
            state_text = f"Running {rpm:.0f} rpm"
        elif running:
            state_text = "On (commanded)"
        else:
            state_text = "Spindle off"
        stop_ok = bool(connected) and not self._program_running()
        gates = {False: self.readiness("spindle"), True: self.readiness("preflight_spindle")}
        for strip in getattr(self, "control_strips", []):
            toggle = strip.spindle_toggle
            toggle.blockSignals(True)
            toggle.setChecked(running)
            toggle.blockSignals(False)
            toggle.setText("Spindle ON" if running else "Spindle OFF")
            start = gates[strip.preflight]
            if running:
                gate_control(toggle, stop_ok, "A program is running: use Feed hold or KILL.")
            else:
                gate_control(toggle, start.allowed, self._why(start))
            toggle.setStyleSheet(f"QPushButton#spindleToggle {{ border: 2px solid "
                                 f"{theme_color('spindle_on') if running else theme_color('spindle_off')}; }}")
            strip.rpm.blockSignals(True)
            strip.rpm.setRange(max(1, low), max(1, high))
            strip.rpm.setValue(int(getattr(self, "_spindle_rpm_value", strip.rpm.value())))
            strip.rpm.blockSignals(False)
            gate_control(strip.set_speed_button, bool(running and stop_ok),
                 "A program is running." if running else "The spindle is off; the speed is used when it starts.")
            gate_control(strip.direction, reverse and not running, "Stop the spindle first." if reverse else
                 "This machine's spindle only turns clockwise (Machine > Machines...).")
            if not reverse:
                strip.direction.setCurrentIndex(0)
            strip.state_label.setText(state_text)
            strip.spindle_group.setTitle("Laser" if laser else "Spindle")
            gate_control(strip.laser_button, bool(connected and identified), NOT_CONNECTED)
        if hasattr(self, "dro_widget"):
            self.dro_widget.set_spindle(rpm or 0.0, bool(connected) and running)

    def _spindle_kind(self) -> str:
        """How preflight checks the spindle: "laser", "spindle" (controller-switched), "manual" or ""."""
        traits = self.machine_traits()
        if "laser" in traits:
            return "laser"
        if "spindle" not in traits:
            return ""
        machine = getattr(self, "current_machine", None)
        return "spindle" if bool(getattr(machine, "spindle_controlled", True)) else "manual"

    def _strip_laser_test(self, strip=None) -> bool:
        """The laser test fire from any control strip; in the preflight it offers the laser tick."""
        if not self.test_fire():
            return False
        dialog = getattr(self, "_preflight_dialog", None)
        if dialog is not None and _alive(dialog):
            dialog.spindle_test_done()
        return True

    def spindle_rpm_limits(self) -> tuple[int, int]:
        """(min, max) rpm: the machine profile's range, narrowed by the controller's $31 / $30."""
        machine = getattr(self, "current_machine", None)
        low = int(getattr(machine, "spindle_min_rpm", 0) or 0)
        high = int(getattr(machine, "spindle_max_rpm", 24000) or 24000)
        settings = getattr(self, "grbl_settings", {}) or {}
        if settings.get(30):
            high = min(high, int(settings[30]))
        if settings.get(31):
            low = max(low, int(settings[31]))
        return low, max(low, high)

    def _clamp_rpm(self, rpm: float) -> int:
        low, high = self.spindle_rpm_limits()
        return int(min(max(rpm, low), high))

    def spindle_on_line(self, rpm: float, reverse: bool = False) -> str:
        machine = getattr(self, "current_machine", None)
        code = "M4" if reverse and bool(getattr(machine, "spindle_reverse", False)) else "M3"
        return f"{code} S{self._clamp_rpm(rpm)}"

    def _start_spindle(self, strip=None) -> bool:
        """Spindle On: through the gate (the Preflight tab's own gate for its strip); rpm clamped."""
        strip = strip or getattr(self, "main_control_strip", None)
        preflight = bool(getattr(strip, "preflight", False))
        result = self.readiness("preflight_spindle" if preflight else "spindle")
        if not result.allowed:
            self._refuse(result, "Spindle on")
            return False
        rpm = strip.rpm.value() if strip is not None else self.spindle_rpm.value()
        reverse = (strip.direction if strip is not None else self.spindle_direction).currentIndex() == 1
        line = self.spindle_on_line(rpm, reverse)
        self._send_machine_line(line)
        self._expect_ok(line)
        self._spindle_commanded_on = True
        dialog = getattr(self, "_preflight_dialog", None)
        if dialog is not None and _alive(dialog):
            dialog.note_spindle(True)
        return True

    def _stop_spindle(self) -> bool:
        """Spindle Off: always allowed while connected, except during a program (use Feed hold or KILL)."""
        if self.grbl_controller is None:
            return False
        if self._program_running():
            self._refuse(readiness_rules.Readiness(False, "A program is running.", "Feed hold or KILL"), "Spindle off")
            return False
        self._send_machine_line("M5")
        self._spindle_commanded_on = False
        dialog = getattr(self, "_preflight_dialog", None)
        if dialog is not None and _alive(dialog):
            dialog.note_spindle(False)
        return True

    def _spindle_toggled(self, strip_or_on, on: bool | None = None) -> None:
        """The Spindle On / Off toggle of any strip (``_spindle_toggled(on)`` is the Jog tab's); a refused
        start or stop puts every toggle back."""
        if on is None:
            strip, on = None, bool(strip_or_on)
        else:
            strip = strip_or_on
        self._start_spindle(strip) if on else self._stop_spindle()
        self._update_spindle_controls(self.grbl_controller is not None, self.grbl_capabilities is not None)

    def _spindle_speed_edited(self, strip, rpm: int) -> None:
        """Editing the speed never switches the spindle; every strip shows the same value."""
        self._spindle_rpm_value = int(rpm)
        for other in getattr(self, "control_strips", []):
            if other is not strip:
                other.rpm.blockSignals(True)
                other.rpm.setValue(int(rpm))
                other.rpm.blockSignals(False)

    def _set_spindle_speed(self, strip=None) -> bool:
        """Set speed: while the spindle runs, send the new S word (live speed change); otherwise the value
        is kept for the next start."""
        strip = strip or getattr(self, "main_control_strip", None)
        rpm = self._clamp_rpm(strip.rpm.value() if strip is not None else self.spindle_rpm.value())
        self._spindle_rpm_value = rpm
        if self.grbl_controller is None or not self._spindle_running():
            self.statusBar().showMessage(f"Spindle speed {rpm} rpm will be used at the next start.", 4000)
            return False
        if self._program_running():
            self._refuse(readiness_rules.Readiness(False, "A program is running.", "Spindle override"), "Set speed")
            return False
        self._send_machine_line(f"S{rpm}")
        self._expect_ok(f"S{rpm}")
        return True

    def _spindle_override(self, code: bytes, description: str) -> None:
        if self.grbl_controller is None or self.grbl_capabilities is None:
            return
        if not self.overrides_enable.isChecked():
            self._refuse(readiness_rules.Readiness(False, "Overrides are off.", "Enable overrides"), "Override")
            return
        self._send_realtime(code, description)

    def _send_override(self, code: bytes, description: str) -> None:
        """Feed / rapid override (GRBL real-time); only while Enable overrides is ticked (v6 Block 1)."""
        if self.grbl_controller is None or self.grbl_capabilities is None:
            return
        if not self.overrides_enable.isChecked():
            self._refuse(readiness_rules.Readiness(False, "Overrides are off.", "Enable overrides"), "Override")
            return
        self._send_realtime(code, description)

    def _overrides_toggled(self, on: bool) -> None:
        if not on and self.grbl_controller is not None and self.grbl_capabilities is not None:
            for code, text in ((b"\x90", "Feed override 100 %"), (b"\x95", "Rapid override 100 %"),
                               (b"\x99", "Spindle override 100 %")):
                self._send_realtime(code, text)
        self._set_machine_controls()

    # ------------------------------------------------------------ machine panel helpers (v6 Blocks 1-2)
    MACHINE_ACTION_TEXT = {"home": "Home ($H)", "unlock": "Unlock alarm ($X)", "reset": "Soft reset", "hold": "Feed hold"}

    def _add_machine_actions_row(self, layout, keys) -> dict:
        """Home / Unlock / Soft reset / Feed hold in a row; the Preflight tab and every manual-control tab
        get one (a deliberate exception to "one of each control", owner decision v6)."""
        row = QHBoxLayout()
        made = {}
        handlers = {"home": self._home_machine, "unlock": self._unlock_machine,
                    "reset": self._reset_machine_controller, "hold": lambda: self._send_realtime(b"!", "Feed hold")}
        for key in keys:
            button = QPushButton(self.MACHINE_ACTION_TEXT[key])
            button.clicked.connect(lambda _c=False, f=handlers[key]: f())
            row.addWidget(button)
            made[key] = button
            self.machine_action_copies.append((button, key))
        layout.addLayout(row)
        return made

    def _update_motor_hold(self, connected: bool, identified: bool) -> None:
        value = self.grbl_settings.get(1) if identified else None
        if value is None:
            self.motor_hold_label.setText("Motor hold ($1): unknown until the controller reports its settings.")
            self.motor_hold_button.setVisible(False)
            return
        if int(value) >= 255:
            self.motor_hold_label.setText("Motor hold ($1=255): the motors stay powered between moves.")
            self.motor_hold_button.setVisible(False)
        else:
            self.motor_hold_label.setText(f"Motor hold ($1={int(value)}): the motors release {int(value)} ms after each "
                                          "move, so the axes can go limp (it looks like the machine fell asleep).")
            self.motor_hold_button.setVisible(True)
            result = self.readiness("console_setting")
            gate_control(self.motor_hold_button, result.allowed, self._why(result))

    def keep_motors_powered(self) -> bool:
        """$1=255 after confirmation, through the console-settings gate; remembered on the machine."""
        result = self.readiness("console_setting")
        if not result.allowed:
            self._refuse(result, "Keep motors powered")
            return False
        answer = QMessageBox.question(
            self, "Keep motors powered",
            "Set $1=255 on the controller? The stepper motors then stay powered between moves (they hold position and "
            "may run warm). You can set $1 back from the console.")
        if answer != QMessageBox.StandardButton.Yes:
            return False
        self._send_machine_line("$1=255")
        self.grbl_controller.send_line("$$")
        self.grbl_settings[1] = 255.0
        if self.current_machine is not None:
            self.current_machine.motor_hold = True
            self.machine_store.save(self.current_machine)
        self._set_machine_controls()
        return True

    def reconnect_lost_port(self) -> bool:
        lost = getattr(self, "_lost_port", None)
        if not lost or self.grbl_controller is not None:
            return False
        port, baud = lost
        self._cancel_auto_reconnect()
        ok = bool(self._open_controller(port, baud))
        if ok:
            self._lost_port = None
            self.terminal_core.log("info", f"Reconnected to {port}.")
        self._set_machine_controls()
        return ok

    def _update_preflight_status(self, connected: bool, identified: bool) -> None:
        label = getattr(self, "preflight_status_label", None)
        if label is None:
            return
        dialog = getattr(self, "_preflight_dialog", None)
        running = dialog is not None and _alive(dialog)
        if not connected:
            text = "Connect the machine to start the preflight."
        elif not identified:
            text = "Waiting for the controller to identify itself."
        elif self.preflight_complete:
            text = "Preflight complete: manual control works in every tab."
        else:
            jog = self.readiness("preflight_jog")
            home = self.readiness("home")
            parts = ["Preflight in progress:" if running else "Start the preflight:"]
            parts.append("jog and spindle " + ("free." if jog.allowed else "blocked: " + self._why(jog)))
            parts.append("Home: " + ("allowed." if home.allowed else self._why(home)))
            text = " ".join(parts)
        label.setText(text)
        self.preflight_start_button.setText("Start preflight again" if running or self.preflight_complete else "Start preflight")
        gate_control(self.preflight_start_button, bool(connected and identified), NOT_CONNECTED)

    def _add_gated_tab(self, tabs, page, title: str) -> int:
        """A machine tab that can always be opened and looked at; until the preflight is complete its
        controls are greyed out under a preview banner (v7 Block 1)."""
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        banner = QFrame()
        banner.setObjectName("previewBanner")
        row = QHBoxLayout(banner)
        row.setContentsMargins(8, 4, 8, 4)
        text = QLabel("Preview: these controls work once the preflight is complete (the Preflight tab's own controls always work).")
        text.setWordWrap(True)
        row.addWidget(text, 1)
        go = QPushButton("Go to Preflight")
        go.clicked.connect(lambda *_: self.machine_tabs.setCurrentIndex(self.preflight_tab_index))
        row.addWidget(go)
        layout.addWidget(banner)
        scroll = self._scroll_wrap(page)
        layout.addWidget(scroll, 1)
        if not hasattr(self, "gated_tabs"):
            self.gated_tabs: list[tuple[QWidget, QWidget, QWidget]] = []
        self.gated_tabs.append((container, banner, page))
        return tabs.addTab(container, title)

    def _update_machine_tab_gating(self) -> None:
        """Until the preflight is complete the other machine tabs can be opened and looked at, but their
        controls are greyed out under a preview banner, their titles muted and the Preflight tab
        highlighted green (owner, v6 / v7). KILL is outside the tabs and never greyed."""
        tabs = getattr(self, "machine_tabs", None)
        index = getattr(self, "preflight_tab_index", None)
        if tabs is None or index is None:
            return
        done = bool(self.preflight_complete)
        for container, banner, page in getattr(self, "gated_tabs", []):
            page.setEnabled(done)
            page.setProperty("whyDisabled", "" if done else "Complete the preflight first (Preflight tab).")
            banner.setVisible(not done)
            i = tabs.indexOf(container)
            if i >= 0:
                tabs.setTabEnabled(i, True)
                tabs.setTabToolTip(i, "" if done else "Complete the preflight first (Preflight tab).")
                tabs.highlight_bar.set_muted(i, not done)
        tabs.highlight_bar.set_highlighted(index, not done)
        tabs.setTabText(index, "Preflight" if done else "Preflight (to do)")

    def _save_probe_settings(self, present: bool, plate_mm: float, unit: str) -> None:
        machine = self.current_machine
        if machine is None:
            return
        machine.probe_present, machine.probe_plate_mm, machine.probe_unit = bool(present), float(plate_mm), unit
        self.machine_store.save(machine)

    def _show_key_bindings(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("Key bindings")
        make_working_window(dialog)
        form = QFormLayout(dialog)
        editors: dict[str, QKeySequenceEdit] = {}
        for name, action in self.command_actions.items():
            editor = QKeySequenceEdit(action.shortcut(), dialog)
            editors[name] = editor
            label = action.text()
            if not self.command_available(name):
                label += " (not available on this machine)"
                gate_control(editor, False, "Not available on this machine.")
            form.addRow(label, editor)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            for name, editor in editors.items():
                sequence = editor.keySequence()
                self.command_actions[name].setShortcut(sequence)
                self.settings.setValue(
                    f"keybinds/{name}",
                    sequence.toString(QKeySequence.SequenceFormat.PortableText),
                )

    def _show_preferences(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("Preferences")
        make_working_window(dialog)
        form = QFormLayout(dialog)
        display_mode = QComboBox()
        display_mode.addItems(
            list(DISPLAY_MODES)
        )
        display_mode.setCurrentText(self.display_mode.currentText())
        form.addRow("Default display", display_mode)
        sensitivity = QDoubleSpinBox()
        sensitivity.setRange(0.1, 2.0)
        sensitivity.setSingleStep(0.05)
        sensitivity.setValue(self.orbit_sensitivity)
        form.addRow("Orbit sensitivity", sensitivity)
        parallel = QCheckBox("Orthographic projection")
        parallel.setChecked(bool(self.plotter.camera.GetParallelProjection()))
        form.addRow("Camera", parallel)
        history_limit = QSpinBox()
        history_limit.setRange(5, 500)
        history_limit.setValue(int(self.HISTORY_LIMIT))
        history_limit.setToolTip("Number of undo steps kept; applies immediately.")
        form.addRow("Undo history", history_limit)
        mode_combo = QComboBox()
        mode_combo.addItems([experience.LABELS[m] for m in experience.MODES])
        mode_combo.setCurrentText(experience.LABELS[self.safety.mode])
        mode_combo.setToolTip("How much of the program is shown, and whether safety overrides can be switched on.")
        form.addRow("Experience", mode_combo)
        mode_about = QLabel(experience.ABOUT[self.safety.mode])
        mode_about.setObjectName("mutedText")
        mode_about.setWordWrap(True)
        mode_combo.currentIndexChanged.connect(lambda i: mode_about.setText(experience.ABOUT[experience.MODES[i]]))
        form.addRow("", mode_about)
        grid_font = QSpinBox()
        grid_font.setRange(6, 48)
        grid_font.setSuffix(" px")
        grid_font.setValue(self._grid_font_px())
        grid_font.setToolTip("On-screen size of the grid numbers; stays the same when zooming.")
        form.addRow("Interface font · grid numbers", grid_font)
        dwg_row = QHBoxLayout()
        dwg_path = QLineEdit(str(self.settings.value("import/dwg_converter", "") or ""))
        dwg_path.setPlaceholderText("ODAFileConverter.exe")
        dwg_path.setToolTip("The free ODA File Converter, needed to import DWG files.")
        dwg_browse = QPushButton("Browse...")
        dwg_browse.clicked.connect(
            lambda: dwg_path.setText(QFileDialog.getOpenFileName(dialog, "ODA File Converter", "", "Programs (*.exe);;All files (*)")[0] or dwg_path.text())
        )
        dwg_row.addWidget(dwg_path, 1)
        dwg_row.addWidget(dwg_browse)
        form.addRow("DWG converter", dwg_row)
        part_gap = QDoubleSpinBox()
        part_gap.setRange(0.0, 1000.0)
        part_gap.setDecimals(2)
        part_gap.setSuffix(" mm")
        part_gap.setValue(self._part_gap_mm())
        part_gap.setToolTip("Gap left between a newly imported part and the parts already in the workspace.")
        form.addRow("Import · gap beside parts", part_gap)
        snap_px = QSpinBox()
        snap_px.setRange(2, 50)
        snap_px.setSuffix(" px")
        snap_px.setValue(int(round(self._snap_radius_px())))
        snap_px.setToolTip("How close the cursor must be, on screen, to snap to a point, edge or vertex.")
        form.addRow("Sketch · snap radius", snap_px)
        show_all_types = QCheckBox("Show options for all machine types")
        show_all_types.setChecked(self._show_all_machine_options())
        show_all_types.setToolTip("Show lathe, laser, rotary and other options even when the loaded machine cannot use them.")
        form.addRow("Machine options", show_all_types)
        sheet_top = QCheckBox("Sheet and plate top at Z0")
        sheet_top.setChecked(self._sheet_top_at_z0())
        sheet_top.setToolTip("On: Z = 0 is the top of a sheet or plate (usual for laser, plasma and waterjet). Off: the bottom.")
        form.addRow("Stock", sheet_top)
        colour_group, pending_colours = self._build_colour_overrides_group(dialog)
        form.addRow(colour_group)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._set_history_limit(history_limit.value())
            self.settings.setValue("interface/grid_font_px", grid_font.value())
            self.settings.setValue("import/dwg_converter", dwg_path.text().strip())
            set_dwg_converter(dwg_path.text().strip())
            self.settings.setValue("import/part_gap_mm", float(part_gap.value()))
            self.settings.setValue("sketch/snap_radius_px", int(snap_px.value()))
            self.settings.setValue("stock/sheet_top_at_z0", sheet_top.isChecked())
            self.settings.setValue("ui/show_all_machine_types", show_all_types.isChecked())
            self._apply_machine_visibility()
            for token, value in pending_colours.items():
                self.settings.setValue(f"colors/{token}", value)
            self._apply_theme()
            mode = experience.MODES[mode_combo.currentIndex()]
            if mode != self.safety.mode:
                self.set_experience_mode(mode)
            self.display_mode.setCurrentText(display_mode.currentText())
            self.orbit_sensitivity = sensitivity.value()
            self.settings.setValue("view/orbit_sensitivity", self.orbit_sensitivity)
            self.plotter.camera.SetParallelProjection(parallel.isChecked())
            self.settings.setValue("view/parallel_projection", parallel.isChecked())
            self.plotter.render()

    OVERRIDABLE_COLOURS = (
        ("face", "Part faces"), ("edge", "Part edges"), ("highlight", "Highlight"), ("selection", "Selection"),
        ("toolpath_cut", "Cutting moves"), ("toolpath_rapid", "Rapid moves"), ("grid", "Grid"),
        ("viewport_bg", "Viewport background"), ("accent", "Accent"), ("warning", "Warning"), ("error", "Error"),
    )

    def _build_colour_overrides_group(self, parent):
        """Colour override buttons; returns (group, pending dict filled on change). Red only for Error."""
        group = QGroupBox("Colors")
        grid = QGridLayout(group)
        pending: dict[str, str] = {}

        def paint(button, value):
            button.setText(value)
            button.setStyleSheet(f"background: {value}; color: #101010;")

        def choose(token, button):
            current = QColor(pending.get(token, theme_color(token)))
            chosen = QColorDialog.getColor(current, parent, "Choose color")
            if not chosen.isValid():
                return
            value = chosen.name()
            if token not in ("error", "keepout") and is_red(value):
                QMessageBox.information(parent, "Colors", "Red is reserved for errors; choose another color.")
                return
            pending[token] = value
            paint(button, value)

        for row, (token, title) in enumerate(self.OVERRIDABLE_COLOURS):
            grid.addWidget(QLabel(title), row // 2, (row % 2) * 2)
            button = QPushButton()
            paint(button, theme_color(token))
            button.clicked.connect(lambda _=False, t=token, b=button: choose(t, b))
            grid.addWidget(button, row // 2, (row % 2) * 2 + 1)
        reset = QPushButton("Reset colors")
        reset.setToolTip("Return every color to the default palette when you press Save.")

        def reset_all():
            for token, _title in self.OVERRIDABLE_COLOURS:
                pending[token] = ""

        reset.clicked.connect(reset_all)
        grid.addWidget(reset, (len(self.OVERRIDABLE_COLOURS) + 1) // 2, 0, 1, 4)
        return group, pending

    def _set_history_limit(self, limit: int) -> None:
        self.HISTORY_LIMIT = max(1, int(limit))
        self.settings.setValue("history/limit", self.HISTORY_LIMIT)
        self.history_manager.max_steps = self.HISTORY_LIMIT
        stack = getattr(self, "_undo_stack", None)
        if stack is not None and len(stack) > self.HISTORY_LIMIT:
            del stack[: len(stack) - self.HISTORY_LIMIT]
        self._refresh_history_action_states()

    def run_first_run_if_needed(self):
        """Start-up: the first-run wizard, only until it has been finished once."""
        from basicam.first_run import should_show_first_run_wizard

        if should_show_first_run_wizard(self.settings):
            return self.run_first_time_setup()
        return None

    def run_first_time_setup(self):
        """v10 Block 11: theme, safety rules, then (optionally) Machine setup."""
        from basicam.first_run import FirstRunWizard

        wizard = FirstRunWizard(self.settings, self, apply_theme=lambda theme: self.theme_toggle.setChecked(theme == "light"))
        wizard.accepted.connect(lambda w=wizard: self._first_run_finished(w))
        self._first_run_wizard = wizard
        wizard.open()
        return wizard

    def _first_run_finished(self, wizard) -> None:
        self.apply_experience_mode()  # refresh the menus for the answer
        self.terminal_core.log("info", "First-time setup saved (Help > Run first-time setup again to change it).")
        if not wizard.setup_machine:
            return
        if self.current_machine is not None:
            self.open_machine_setup()
        else:
            self.open_machine_inventory()  # add the machine first; Machine setup follows on connect

    @property
    def extra_keyboard_confirm(self) -> bool:
        """Extra confirmation for keyboard operations; forced on in Beginner mode."""
        if self.safety.beginner_mode:
            return True
        return bool(self.settings.value("ui/extra_keyboard_confirm", True, type=bool))

    def _set_extra_keyboard_confirm(self, enabled: bool) -> None:
        self.settings.setValue("ui/extra_keyboard_confirm", bool(enabled))

    def _show_advanced_settings(self) -> None:
        if self.safety.beginner_mode:
            QMessageBox.information(self, "Settings > Advanced", "Not available in Beginner mode.")
            return
        AdvancedSettingsDialog(self.safety, self).exec()
        set_mesh_tolerance(mesh_tolerance_setting(self.settings))
        self._refresh_advanced_gcode_action()

    def _fill_language_menu(self) -> None:
        from basicam import localization as loc

        menu = self.language_menu
        menu.clear()
        chosen = str(self.settings.value(loc.LANGUAGE_KEY, loc.DEFAULT_LOCALE) or loc.DEFAULT_LOCALE)
        packs = loc.available()
        if chosen not in {p.locale for p in packs}:
            chosen = loc.DEFAULT_LOCALE  # its pack is gone
        for pack in packs:
            action = menu.addAction(pack.name)
            action.setCheckable(True)
            action.setChecked(pack.locale == chosen)
            action.triggered.connect(lambda _c=False, code=pack.locale: self.set_language(code))
        menu.addSeparator()
        menu.addAction("Install language pack...", self._install_language_pack)

    def set_language(self, locale: str) -> None:
        from basicam import localization as loc

        self.settings.setValue(loc.LANGUAGE_KEY, locale)
        if locale != loc.active_locale():
            QMessageBox.information(self, "Language", "The language changes the next time BasiCAM CNC starts.")

    def _install_language_pack(self) -> None:
        from basicam import localization as loc

        path, _ = QFileDialog.getOpenFileName(self, "Install language pack", start_dir(self.settings, "language"), "Language packs (*.json *.qm)")
        remember_dir(self.settings, "language", path)
        if not path:
            return
        try:
            pack = loc.install_pack(path)
        except (loc.PackError, OSError) as exc:
            QMessageBox.warning(self, "Install language pack", str(exc))
            return
        self.terminal_core.log("info", f"Language pack installed: {pack.name} ({pack.locale}).")
        self.set_language(pack.locale)

    def _show_job_information(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle("Job information")
        form = QFormLayout(dialog)
        name = QLineEdit(self.project_name_label.text())
        notes = QTextEdit(str(self.settings.value("job/notes", "")))
        notes.setFixedHeight(120)
        form.addRow("Job name", name)
        form.addRow("Job notes", notes)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.project_name_label.setText(name.text().strip() or "Untitled job")
            self.settings.setValue("job/name", self.project_name_label.text())
            self.settings.setValue("job/notes", notes.toPlainText())

    def _build_header(self) -> QWidget:
        header = QFrame()
        header.setObjectName("header")
        self.header_frame = header
        layout = QHBoxLayout(header)
        layout.setContentsMargins(18, 12, 18, 12)
        layout.setSpacing(12)
        # the brand is never cut off: it keeps the width and height of its text
        brand = QLabel("BasiCAM CNC")
        brand.setObjectName("brand")
        subtitle = QLabel("PART SETUP  /  TOOL PLANNING")
        subtitle.setObjectName("eyebrow")
        brand_col = QVBoxLayout()
        brand_col.setSpacing(2)
        brand_col.setContentsMargins(0, 0, 0, 0)
        brand_col.addWidget(brand)
        brand_col.addWidget(subtitle)
        self.brand_labels = (brand, subtitle)
        layout.addLayout(brand_col)
        # the controls wrap onto a second row on a narrow window instead of being cut off or covered
        controls = QWidget()
        controls.setObjectName("headerControls")
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        controls.setSizePolicy(policy)
        controls_layout = FlowLayout(controls, spacing=12, align_right=True)
        self.header_controls = controls
        # v5 Block 2: a job running in the background, shown in Setup mode (one click back to Machine mode)
        self.background_job_label = QPushButton("")
        self.background_job_label.setObjectName("backgroundJobButton")
        self.background_job_label.setToolTip("A job is running on the machine. Click to return to Machine mode.")
        self.background_job_label.clicked.connect(lambda *_: self.set_ui_mode("machine"))
        self.background_job_label.hide()
        controls_layout.addWidget(self.background_job_label)
        layout.addWidget(controls, 1)
        # Setup | Machine slide switch (the "design" layout is shown as Setup)
        self.mode_switch = ToggleSwitch("Setup", "Machine")
        self.mode_switch.setObjectName("modeSwitch")
        self.mode_switch.setToolTip("Setup: parts, sketches, operations. Machine: controls, console, preview, manual cuts.")
        self.mode_switch.toggled.connect(lambda on: self.set_ui_mode("machine" if on else "design"))
        controls_layout.addWidget(self.mode_switch)
        # Connection state (full text, never covered)
        self.machine_badge = QLabel("")
        self.machine_badge.hide()
        self.machine_state_indicator = QLabel("Disconnected / simulation only")
        self.machine_state_indicator.setObjectName("machineStateIndicator")
        self.machine_state_indicator.setToolTip("Machine connection state; open Window > Machine & Console for details.")
        controls_layout.addWidget(self.machine_state_indicator)
        tools_button = QPushButton("Tool inventory")
        tools_button.clicked.connect(self.open_tool_library)
        controls_layout.addWidget(tools_button)
        # light / dark slide switch, top right
        self.theme_toggle = ToggleSwitch("☾ Dark", "☀ Light")
        self.theme_toggle.setObjectName("themeToggle")
        self.theme_toggle.setChecked(theme_mode(self.settings) == "light")
        self.theme_toggle.toggled.connect(self._set_light_mode)
        controls_layout.addWidget(self.theme_toggle)
        return header

    def _set_light_mode(self, light: bool) -> None:
        self.settings.setValue("view/theme", "light" if light else "dark")
        self._apply_theme()

    def _build_project_panel(self) -> QWidget:
        panel = self._panel()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 16, 14, 14)
        layout.setSpacing(12)
        layout.addWidget(self._section_label("PROJECT"))
        self.project_name_label = QLabel(str(self.settings.value("job/name", "Untitled job")))
        self.project_name_label.setObjectName("panelTitle")
        layout.addWidget(self.project_name_label)

        layout.addWidget(self._section_label("PARTS"))
        self.parts_list = QListWidget()
        self.parts_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.parts_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.parts_list.customContextMenuRequested.connect(self._show_parts_context_menu)
        self.parts_list.currentRowChanged.connect(self._select_part_row)
        layout.addWidget(self.parts_list, 1)
        add_part = QPushButton("＋  Import part")
        add_part.setVisible(False)  # use File > Import part
        add_part.clicked.connect(self.import_part)
        layout.addWidget(add_part)

        layout.addWidget(self._divider())
        layout.addWidget(self._section_label("STOCK ENVELOPE · MM"))
        stock_form = QFormLayout()
        stock_form.setContentsMargins(0, 0, 0, 0)
        stock_form.setHorizontalSpacing(8)
        stock_form.setVerticalSpacing(8)
        self.stock_dimensions: dict[str, QDoubleSpinBox] = {}
        for axis, value in (("X", 100), ("Y", 80), ("Z", 20)):
            field = self._double_spin(value, 0.1, 2000, 1)
            self.stock_dimensions[axis] = field
            stock_form.addRow(f"{axis} size", field)
        layout.addLayout(stock_form)
        self.stock_material = QComboBox()
        self.stock_material.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.stock_material.setMinimumContentsLength(12)  # long names must not push the panel wider than its place
        store = getattr(self, "material_store", None)
        self.stock_material.addItems(
            store.names() if store is not None else [
                "Unspecified", "Wood (soft)", "Wood (hard)", "Plastic", "Aluminum", "Brass",
                "Bronze", "Mild steel", "Stainless steel", "Other",
            ]
        )
        self.stock_material.currentTextChanged.connect(self._apply_recommended_defaults)
        layout.addWidget(self.stock_material)
        self.stock_kind_label = QLabel("Stock type: block (from part bounds)")
        self.stock_kind_label.setObjectName("mutedText")
        self.stock_kind_label.setWordWrap(True)
        layout.addWidget(self.stock_kind_label)
        stock_actions = QGridLayout()  # two rows, so the panel stays narrow (v4 Block 11)
        create_stock = QPushButton("Create box")
        create_stock.clicked.connect(self.create_stock_box)
        stock_actions.addWidget(create_stock, 0, 0)
        define_stock = QPushButton("Stock...")
        define_stock.setToolTip("Define the stock type and size: block, sheet, plate, bar or tube.")
        define_stock.clicked.connect(self.define_stock)
        stock_actions.addWidget(define_stock, 0, 1)
        import_stock = QPushButton("Import billet")
        import_stock.clicked.connect(self.open_stock)
        stock_actions.addWidget(import_stock, 1, 0, 1, 2)
        stock_actions.addWidget(QLabel("Billet for"), 2, 0)
        self.billet_target_combo = QComboBox()
        self.billet_target_combo.setToolTip("The part this billet belongs to; it moves with that part.")
        self.billet_target_combo.currentIndexChanged.connect(self._billet_target_changed)
        stock_actions.addWidget(self.billet_target_combo, 2, 1)
        layout.addLayout(stock_actions)
        self.stock_status = QLabel("No stock geometry")
        self.stock_status.setObjectName("mutedText")
        self.stock_status.setWordWrap(True)
        layout.addWidget(self.stock_status)

        layout.addStretch(1)
        return panel

    def _build_view_panel(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        toolbar = QFrame()
        toolbar.setObjectName("subToolbar")
        toolbar_layout = QHBoxLayout(toolbar)
        toolbar_layout.setContentsMargins(12, 8, 12, 8)
        view_label = QLabel("MODEL VIEW")
        view_label.setObjectName("eyebrow")
        toolbar_layout.addWidget(view_label)
        toolbar_layout.addStretch(1)
        fit_button = QPushButton("Fit")
        fit_button.clicked.connect(self._fit_view)
        toolbar_layout.addWidget(fit_button)
        self.view_combo = QComboBox()
        _shrinkable_combo(self.view_combo)
        self.view_combo.addItems(["Isometric", "Front", "Back", "Left", "Right", "Top", "Bottom"])
        self.view_combo.currentTextChanged.connect(self.set_standard_view)
        toolbar_layout.addWidget(self.view_combo)
        self.display_mode = QComboBox()
        _shrinkable_combo(self.display_mode)
        self.display_mode.addItems(
            list(DISPLAY_MODES)
        )
        self.display_mode.currentTextChanged.connect(self._on_display_mode_changed)
        self.lighting_button = QPushButton("Lighting…")
        self.lighting_button.setToolTip("Adjust light brightness, contrast and direction to make faces easier to tell apart.")
        self.lighting_button.clicked.connect(self._show_lighting_panel)
        toolbar_layout.addWidget(self.lighting_button)
        toolbar_layout.addWidget(self.display_mode)
        self.grid_toggle = QPushButton("Grid")
        self.grid_toggle.setCheckable(True)
        self.grid_toggle.setChecked(True)
        self.grid_toggle.toggled.connect(self._toggle_grid)
        toolbar_layout.addWidget(self.grid_toggle)
        self.through_toggle = QPushButton("Select through")
        self.through_toggle.setCheckable(True)
        self.through_toggle.setToolTip(
            "When enabled, box selection includes geometry behind the visible surface."
        )
        self.through_toggle.setEnabled(False)
        toolbar_layout.addWidget(self.through_toggle)
        layout.addWidget(self._hscroll(toolbar))  # scrolls sideways instead of widening the window (v4 Block 11)

        self.plotter = QtInteractor(panel)
        use_front_right_view(self.plotter)  # v11 Block 1
        self.plotter.set_background(theme_color("viewport_bg"))
        self.plotter.show_grid(color=theme_color("grid"), xtitle="X", ytitle="Y", ztitle="Z")
        self.plotter.interactor.SetInteractorStyle(vtkInteractorStyleUser())
        self.plotter.interactor.setMouseTracking(True)
        self.plotter.interactor.installEventFilter(self)
        self.cell_picker = vtkCellPicker()
        self.cell_picker.SetTolerance(0.003)
        layout.addWidget(self.plotter.interactor, 1)
        self.normal_button = QPushButton("Normal", self.plotter.interactor)
        self.normal_button.setToolTip("Look straight at the selected face or curve (N)")
        self.normal_button.clicked.connect(self.view_normal_to_selected)
        self.orient_button = QPushButton("Axes", self.plotter.interactor)
        self.orient_button.setToolTip("Assign the work origin and axes from a picked point and edge (Position tab).")
        self.orient_button.clicked.connect(self._show_axes_assignment)
        self._style_view_overlay()
        for overlay_button in (self.normal_button, self.orient_button):
            overlay_button.show()
        self.orientation_widget = vtkCameraOrientationWidget()
        self.orientation_widget.SetParentRenderer(self.plotter.renderer)
        self.orientation_widget.SetInteractor(self.plotter.render_window.GetInteractor())
        self.orientation_widget.AnimateOff()
        self.orientation_widget.SetEnabled(True)
        self.triad_labels = TriadLabels(self.orientation_widget, self.plotter.renderer)
        self._style_orientation_triad()

        footer = QFrame()
        footer.setObjectName("viewFooter")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(12, 9, 12, 9)
        footer_layout.setSpacing(8)
        self.measure_button = QPushButton("Measure")
        self.measure_button.clicked.connect(self.start_measurement)
        footer_layout.addWidget(self.measure_button)
        self.measure_result = QLabel("Select Measure, then pick two points")
        self.measure_result.setObjectName("mutedText")
        self.measure_result.setWordWrap(True)
        _shrinkable(self.measure_result)
        footer_layout.addWidget(self.measure_result, 1)
        footer_layout.addWidget(QLabel("Display"))
        self.display_button = QPushButton("mm")
        self.display_button.setCheckable(True)
        self.display_button.setFixedWidth(58)
        self.display_button.setToolTip("Changes labels only; model size is unchanged.")
        self.display_button.clicked.connect(self._toggle_display_unit)
        footer_layout.addWidget(self.display_button)
        footer_layout.addWidget(QLabel("Import as"))
        self.import_button = QPushButton("mm")
        self.import_button.setCheckable(True)
        self.import_button.setFixedWidth(58)
        self.import_button.setToolTip(
            "Reinterprets imported coordinates and scales model geometry."
        )
        self.import_button.clicked.connect(self._toggle_import_unit)
        footer_layout.addWidget(self.import_button)
        layout.addWidget(footer)
        return panel

    # ------------------------------------------------------------------
    # CAM workflow tabs (Sketch, Operations, Notes, Preview & G-code)
    # ------------------------------------------------------------------
    @staticmethod
    def _scroll_wrap(widget: QWidget) -> QScrollArea:
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setWidget(widget)
        return area

    @staticmethod
    def _hscroll(widget: QWidget) -> QScrollArea:
        """A one-row bar that scrolls sideways when the window is narrow."""
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(widget)
        area.setFixedHeight(widget.sizeHint().height() + area.horizontalScrollBar().sizeHint().height())
        return area

    def _install_workflow_tabs(self) -> None:
        tabs = self.cam_tabs
        tabs.insertTab(0, self._scroll_wrap(self._build_sketch_tab()), "Sketch")
        tabs.insertTab(1, self._scroll_wrap(self._build_operation_panel()), "Operations")
        # existing order is now: Sketch, Operations, Tools & Speeds, Fixtures, Sim & Post, Setup & Export
        tabs.insertTab(3, self._build_notes_tab(), "Notes")
        tabs.insertTab(5, self._scroll_wrap(self._build_preview_gcode_tab()), "Preview && G-code")
        tabs.insertTab(1, self._scroll_wrap(self._build_position_tab()), "Position")
        # v4 Block 11: every workflow page scrolls, so none sets the window's minimum size (wrapped
        # here, after the pages were built and extended)
        for index in range(tabs.count()):
            page = tabs.widget(index)
            if not isinstance(page, QScrollArea):
                title = tabs.tabText(index)
                tabs.removeTab(index)
                tabs.insertTab(index, self._scroll_wrap(page), title)
        tabs.setCurrentIndex(0)
        self.cam_tabs_dock.setMinimumWidth(320)
        self.resizeDocks([self.cam_tabs_dock], [430], Qt.Orientation.Horizontal)
        self._refresh_notes_list()
        self._update_sketch_tab_state(False)

    def _style_orientation_triad(self) -> None:
        """The orientation triad uses the theme's axis colours (X red, Y green, Z blue, or the colour-vision
        variant), like the DRO and the origin axes (v6 Block 3)."""
        widget = getattr(self, "orientation_widget", None)
        if widget is None:
            return
        rep = widget.GetRepresentation()
        for setter, token in ((rep.SetXAxisColor, "axis_x"), (rep.SetYAxisColor, "axis_y"), (rep.SetZAxisColor, "axis_z")):
            value = theme_color(token).lstrip("#")
            setter(*(int(value[i:i + 2], 16) / 255.0 for i in (0, 2, 4)))
        # v7 Block 8: the triad grows with Large text
        from basicam.theme import FONT

        scale = float(FONT["scale"])
        size = int(round(120 * scale))
        try:
            rep.SetSize(size, size)
        except TypeError:
            pass
        # v11 Block 1: bold outlined letters, no shadow (white on black, or black on white in light mode)
        rgb = {token: tuple(c / 255.0 for c in self._hex_to_rgb(theme_color(token)))
               for token in ("triad_label", "triad_label_outline")}
        self.triad_labels.style(rgb["triad_label"], rgb["triad_label_outline"], int(round(17 * scale)), 2.0 * scale)

    def _style_view_overlay(self) -> None:
        """Normal / Axes over the 3D view: theme colours, sized to their (bold) text."""
        for overlay_button in (getattr(self, "normal_button", None), getattr(self, "orient_button", None)):
            if overlay_button is None:
                continue
            overlay_button.setStyleSheet(
                f"QPushButton{{background:{COLORS['panel_alt']};color:{COLORS['text']};"
                f"border:1px solid {COLORS['line']};border-radius:4px;padding:2px 8px;font-size:11px;"
                f"font-weight:700;min-height:0}}"
                f"QPushButton:hover{{border-color:{COLORS['accent']}}}"
            )
            overlay_button.ensurePolished()
            hint = overlay_button.sizeHint()
            overlay_button.setFixedSize(max(58, hint.width()), max(24, hint.height()))
        self._position_view_overlay()

    def _position_view_overlay(self) -> None:
        """Place Normal / Orient just under the VTK orientation cube (top right)."""
        if not hasattr(self, "orient_button") or not hasattr(self, "orientation_widget"):
            return
        interactor = self.plotter.interactor
        try:
            rep = self.orientation_widget.GetRepresentation()
            size = rep.GetSize()[0]
            pad = rep.GetPadding()
            dpr = interactor.devicePixelRatioF() or 1.0
            cube = int(size / dpr)
            pad_x, pad_y = int(pad[0] / dpr), int(pad[1] / dpr)
        except Exception:
            cube, pad_x, pad_y = 120, 10, 10
        left = interactor.width() - pad_x - cube
        top = pad_y + cube + 4
        right_edge = interactor.width() - 4
        left = min(left, right_edge - self.normal_button.width() - self.orient_button.width() - 4)
        self.normal_button.move(max(4, left), top)
        self.orient_button.move(max(4, left) + self.normal_button.width() + 4, top)
        self.normal_button.raise_()
        self.orient_button.raise_()

    # --- Sketch tab -------------------------------------------------------------------
    SKETCH_TOOLS = (
        ("Point", "Point", ("Click",)),
        ("Line", "Line", ("Two point",)),
        ("Rectangle", "Rectangle", ("Corner", "Center", "3 point")),
        ("Circle", "Circle", ("Center", "3 point")),
        ("Curve", "Curve", ("3 point arc", "Center arc")),
        ("Spline", "Spline", ("Fit points",)),
        ("Slot", "Slot", ("Round ends", "Square ends")),
        ("Polygon", "Polygon", ("6 sides", "3 sides", "4 sides", "5 sides", "8 sides")),
        ("Centerline", "Centerline", ("Two point",)),
    )
    SNAP_OPTIONS = ("Grid", "Endpoint", "Midpoint", "Center", "Intersection", "On surface")

    def _build_sketch_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        layout.addWidget(self._section_label("SKETCH"))
        session_row = QHBoxLayout()
        self.sketch_mode = QPushButton("New sketch")
        self.sketch_mode.setObjectName("primaryButton")
        self.sketch_mode.setCheckable(True)
        self.sketch_mode.setToolTip("Start a sketch, then pick a plane or select a face first.")
        self.sketch_mode.toggled.connect(self._toggle_sketch_mode)
        self.sketch_mode.toggled.connect(self._update_sketch_tab_state)
        session_row.addWidget(self.sketch_mode, 1)
        self.clear_sketch_btn = QPushButton("Clear sketch")
        self.clear_sketch_btn.setToolTip("Remove every entity in the sketch being edited")
        self.clear_sketch_btn.clicked.connect(self.clear_sketch)
        self.clear_sketch_btn.setVisible(False)  # only while a sketch is being edited
        session_row.addWidget(self.clear_sketch_btn)
        layout.addLayout(session_row)

        plane_row = QHBoxLayout()
        plane_row.addWidget(QLabel("Plane"))
        self.work_plane = QComboBox()
        self.work_plane.addItems(["XY plane", "XZ plane", "YZ plane"])
        self.work_plane.currentTextChanged.connect(self.set_work_plane)
        plane_row.addWidget(self.work_plane, 1)
        self.use_face_button = QPushButton("Use selected face")
        self.use_face_button.setToolTip("Lock the sketch to the face or curved surface selected in the viewer")
        self.use_face_button.clicked.connect(self._sketch_use_selected_face)
        plane_row.addWidget(self.use_face_button)
        layout.addLayout(plane_row)
        self.sketch_status = QLabel("Click New sketch, then pick a plane or select a face.")
        self.sketch_status.setObjectName("mutedText")
        self.sketch_status.setWordWrap(True)
        layout.addWidget(self.sketch_status)
        self.sketch_hint = QLabel(  # v7 Block 4: the SOLIDWORKS conventions, in one line
            "Line: click, click to chain; drag for one line; double-click, Esc or right-click ends; type a length + "
            "Enter; clicking a point or model corner starts there; Ctrl turns automatic relations off.")
        self.sketch_hint.setObjectName("mutedText")
        self.sketch_hint.setWordWrap(True)
        layout.addWidget(self.sketch_hint)
        self.text_button = QPushButton("Add text...")
        self.text_button.setToolTip("Engrave, pocket or cut out text in any installed font, on a flat face or the work plane.")
        self.text_button.clicked.connect(lambda: self.open_text_tool())
        layout.addWidget(self.text_button)

        # ---- drawing tools (enabled only while a sketch is active)
        self.sketch_kind = QComboBox()
        self.sketch_kind.addItems([tool[1] for tool in self.SKETCH_TOOLS] + ["Construction line"])
        self.sketch_kind.hide()
        self.sketch_tools_box = QGroupBox("Draw")
        tools_layout = QVBoxLayout(self.sketch_tools_box)
        grid = QGridLayout()
        grid.setSpacing(6)
        self.sketch_tool_group = QButtonGroup(self)
        self.sketch_tool_group.setExclusive(True)
        self.sketch_tool_buttons: dict[str, QPushButton] = {}
        for index, (label, kind, _variants) in enumerate(self.SKETCH_TOOLS):
            button = QPushButton(label)
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, k=kind: self._select_sketch_tool(k))
            self.sketch_tool_group.addButton(button)
            self.sketch_tool_buttons[kind] = button
            grid.addWidget(button, index // 3, index % 3)
        tools_layout.addLayout(grid)
        variant_row = QHBoxLayout()
        variant_row.addWidget(QLabel("Mode"))
        self.sketch_variant = QComboBox()
        variant_row.addWidget(self.sketch_variant, 1)
        self.finish_spline_btn = QPushButton("Finish spline")
        self.finish_spline_btn.clicked.connect(self._finish_pending_spline)
        self.finish_spline_btn.hide()
        variant_row.addWidget(self.finish_spline_btn)
        # v8 Block 3: a square-ended slot's corner radius (0 = sharp, at most half the width; remembered)
        self.slot_corner_label = QLabel("Corner R")
        self.slot_corner_radius = QDoubleSpinBox()
        self.slot_corner_radius.setRange(0.0, 1000.0)
        self.slot_corner_radius.setDecimals(3)
        self.slot_corner_radius.setSuffix(" mm")
        self.slot_corner_radius.setValue(float(self.settings.value("sketch/slot_corner_radius", 0.0, type=float)))
        self.slot_corner_radius.setToolTip("Square slot ends: corner radius, 0 = sharp; at most half the slot width.")
        self.slot_corner_radius.valueChanged.connect(lambda v: self.settings.setValue("sketch/slot_corner_radius", float(v)))
        variant_row.addWidget(self.slot_corner_label)
        variant_row.addWidget(self.slot_corner_radius)
        self.sketch_variant.currentTextChanged.connect(self._on_sketch_variant_changed)
        tools_layout.addLayout(variant_row)
        self.smart_dimension_btn = QPushButton("Smart Dimension")
        self.smart_dimension_btn.setCheckable(True)
        self.smart_dimension_btn.setToolTip(
            "Pick one or two entities, then click where the dimension goes and type its value (D)."
        )
        self.smart_dimension_btn.toggled.connect(self._toggle_dimension_tool)
        tools_layout.addWidget(self.smart_dimension_btn)
        layout.addWidget(self.sketch_tools_box)
        layout.addWidget(self._build_modify_group())

        # ---- options: construction + snaps
        self.sketch_options_box = QGroupBox("Options")
        options_layout = QVBoxLayout(self.sketch_options_box)
        self.sketch_construction_toggle = QCheckBox("Construction")
        self.sketch_construction_toggle.setToolTip(
            "Applies to the selected sketch entities and to new ones. Points cannot be construction."
        )
        self.sketch_construction_toggle.toggled.connect(self._apply_construction_to_selection)
        options_layout.addWidget(self.sketch_construction_toggle)
        snap_grid = QGridLayout()
        self.snap_toggles: dict[str, QCheckBox] = {}
        for index, name in enumerate(self.SNAP_OPTIONS):
            box = QCheckBox(name)
            box.setChecked(self.settings.value(f"sketch/snap_{name}", name != "On surface", type=bool))
            box.toggled.connect(lambda checked, n=name: self.settings.setValue(f"sketch/snap_{n}", checked))
            self.snap_toggles[name] = box
            snap_grid.addWidget(box, index // 3, index % 3)
        options_layout.addWidget(QLabel("Snap"))
        options_layout.addLayout(snap_grid)
        layout.addWidget(self.sketch_options_box)

        # ---- dimensions
        self.sketch_dimension_box = QGroupBox("Dimension  (hotkey D)")
        dim_layout = QHBoxLayout(self.sketch_dimension_box)
        self.dimension_input = QLineEdit()
        self.dimension_input.setPlaceholderText('e.g. 12.5 mm, 1/2 in, 3 ft, 2.4 cm, 1 1/4"')
        self.dimension_input.returnPressed.connect(self._apply_dimension_text)
        dim_layout.addWidget(self.dimension_input, 1)
        apply_dim = QPushButton("Apply")
        apply_dim.clicked.connect(self._apply_dimension_text)
        dim_layout.addWidget(apply_dim)
        layout.addWidget(self.sketch_dimension_box)

        # ---- visibility
        visibility_row = QHBoxLayout()
        self.sketch_visible = QCheckBox("Show sketches")
        self.sketch_visible.setChecked(True)
        self.sketch_visible.toggled.connect(lambda _checked: self._refresh_scene(reset_camera=False))
        visibility_row.addWidget(self.sketch_visible)
        self.construction_visible = QCheckBox("Show construction")
        self.construction_visible.setChecked(True)
        self.construction_visible.toggled.connect(lambda _checked: self._refresh_scene(reset_camera=False))
        visibility_row.addWidget(self.construction_visible)
        layout.addLayout(visibility_row)

        # ---- feature tree (right-click an entity to assign a tool operation)
        layout.addWidget(self._divider())
        tree_header = QHBoxLayout()
        tree_header.addWidget(self._section_label("SKETCH / FEATURE TREE"))
        self.revert_sketch_btn = QPushButton("Revert")
        self.revert_sketch_btn.setToolTip("Revert last sketch edit or error")
        self.revert_sketch_btn.clicked.connect(self.revert_sketch_change)
        tree_header.addWidget(self.revert_sketch_btn)
        layout.addLayout(tree_header)
        self.sketch_tree = QTreeWidget()
        self.sketch_tree.setHeaderLabels(["Feature / Dimension", "State"])
        self.sketch_tree.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.sketch_tree.setMinimumHeight(160)
        self.sketch_tree.itemClicked.connect(self._on_sketch_tree_clicked)
        self.sketch_tree.itemDoubleClicked.connect(self._on_sketch_tree_double_clicked)
        layout.addWidget(self.sketch_tree, 1)
        tree_buttons = QHBoxLayout()
        define_btn = QPushButton("Define / Dim")
        define_btn.setToolTip("Define or edit dimensions for the selected sketch feature")
        define_btn.clicked.connect(self.edit_selected_sketch_dimensions)
        tree_buttons.addWidget(define_btn)
        target_btn = QPushButton("Target op")
        target_btn.setToolTip("Use the selected sketch feature as the target of a new operation")
        target_btn.clicked.connect(self.assign_selected_sketch_to_target)
        tree_buttons.addWidget(target_btn)
        dxf_btn = QPushButton("DXF")
        dxf_btn.setToolTip("Export sketches as DXF")
        dxf_btn.clicked.connect(self.export_sketches_dxf_dialog)
        tree_buttons.addWidget(dxf_btn)
        layout.addLayout(tree_buttons)
        self.sketch_error_banner = QLabel("")
        self.sketch_error_banner.setObjectName("warningText")
        self.sketch_error_banner.setWordWrap(True)
        self.sketch_error_banner.hide()
        layout.addWidget(self.sketch_error_banner)
        layout.addWidget(self._build_relations_panel())
        self._select_sketch_tool("Line")
        return tab

    # ------------------------------------------------------------ Modify tools (v2 Block 7)
    def _build_modify_group(self) -> QGroupBox:
        box = QGroupBox("Modify")
        grid = QGridLayout(box)
        grid.setSpacing(6)
        self.modify_buttons: dict[str, QPushButton] = {}
        entries = (
            ("trim", "Trim", "Click a segment between intersections to remove it; drag across segments to trim several."),
            ("extend", "Extend", "Click near a line end to extend it to the next entity."),
            ("offset", "Offset...", "Offset the selected lines, rectangle or circle."),
            ("mirror", "Mirror", "Mirror the selected entities about the selected centerline."),
            ("fillet", "Fillet...", "Round the corner of two selected lines."),
            ("chamfer", "Chamfer...", "Cut the corner of two selected lines."),
            ("convert", "Convert Entities", "Copy the selected model face's outline into the sketch, tied to the model."),
            ("move", "Move/Copy...", "Move or copy the selected entities by a distance."),
            ("fully_define", "Fully Define", "Add the relations and dimensions this sketch still needs."),
        )
        for index, (key, label, tip) in enumerate(entries):
            button = QPushButton(label)
            button.setToolTip(tip)
            if key in ("trim", "extend"):
                button.setCheckable(True)
                button.toggled.connect(lambda on, k=key: self._set_modify_mode(k if on else None))
            else:
                button.clicked.connect(lambda _c=False, k=key: self._run_modify(k))
            self.modify_buttons[key] = button
            grid.addWidget(button, index // 3, index % 3)
        self._modify_mode: str | None = None
        return box

    def _set_modify_mode(self, mode: str | None) -> None:
        self._modify_mode = mode
        for key in ("trim", "extend"):
            button = self.modify_buttons.get(key)
            if button is not None and button.isChecked() != (key == mode):
                button.blockSignals(True)
                button.setChecked(key == mode)
                button.blockSignals(False)
        if mode:
            group = self.sketch_tool_group
            if group.checkedButton() is not None:
                group.setExclusive(False)
                group.checkedButton().setChecked(False)
                group.setExclusive(True)
            self.pending_sketch_points.clear()
            self.sketch_chain.reset()
            if getattr(self, "smart_dimension_btn", None) is not None:
                self.smart_dimension_btn.setChecked(False)

    def _editable_features(self) -> list:
        return [f for f in self.sketch_workflow.features if self.sketch_workflow.can_edit(f)]

    def _apply_edit(self, result, label: str) -> list:
        """Apply a sketch_tools.EditResult as one undo step; returns the new entities."""
        if result is None or result.empty:
            if result is not None and result.message:
                self.statusBar().showMessage(result.message, 4000)
            return []
        manager = self.sketch_workflow
        self._push_history(label)
        deleted = set(result.delete)
        if deleted:
            manager.features = [f for f in manager.features if f.feature_id not in deleted]
            manager.relations = [r for r in manager.relations if not (set(r.entity_ids()) & deleted)]
        for entity_id, points in result.replace.items():
            feat = manager.get_feature(entity_id)
            if feat is not None:
                feat.points = np.asarray(points, dtype=float)
        for id_a, id_b in getattr(result, "unlink", []):
            pair = {id_a, id_b}
            manager.relations = [
                r for r in manager.relations
                if not (r.kind == "coincident" and set(r.entity_ids()) == pair)
            ]
        plane = manager.active_plane
        plane_label = plane.name if plane else self.work_plane.currentText()
        created = []
        for entity in result.add:
            feat = manager.create_feature(
                entity.kind, plane_label, entity.points, construction=entity.construction,
                parent_feature_id=None, variant=entity.variant, control_points=entity.control_points,
                text=getattr(entity, "text", None),
            )
            if entity.construction and entity.kind == "Point":
                feat.construction = True  # kept reference corners (fillet / chamfer) never get machined
            feat.regular = bool(getattr(entity, "regular", True))
            created.append(feat)

        def resolve(entity_id: str) -> str:
            if entity_id.startswith("new:"):
                return created[int(entity_id[4:])].feature_id
            return entity_id

        for entity, feat in zip(result.add, created):
            for dim in entity.dimensions:
                dim.target_ids = [resolve(t) for t in dim.target_ids] or [feat.feature_id]
                dim.dim_id = f"{feat.feature_id}_{dim.dim_id}"
                feat.dimensions.append(dim)
            if getattr(entity, "guide_id", ""):
                feat.guide_id = resolve(entity.guide_id)
        for relation in result.relations:
            relation.refs = [(resolve(e), i) for e, i in relation.refs]
            manager.relations.append(relation)
        if getattr(result, "join_ends", False):
            from basicam.sketch_solver import reference_points

            touched = created + [f for f in (manager.get_feature(i) for i in result.replace) if f is not None]
            for new in created:
                if new.construction:
                    continue
                for other in touched:
                    if other is new or other.construction:
                        continue
                    for ia, pa in enumerate(reference_points(new)):
                        for ib, pb in enumerate(reference_points(other)):
                            if float(np.linalg.norm(np.asarray(pa) - np.asarray(pb))) < 1e-6:
                                manager.relations.append(Relation("coincident", [(new.feature_id, ia), (other.feature_id, ib)]))
        if created:
            self.active_sketch_id = created[-1].feature_id
        self._refresh_sketch_tree()
        self._refresh_scene(reset_camera=False)
        if result.message:
            self.statusBar().showMessage(result.message, 4000)
        return created

    def _modify_click(self, press: QPoint, release: QPoint) -> None:
        from basicam import sketch_tools as tools

        features = self._editable_features()
        moved = (release - press).manhattanLength() >= self.drag_threshold
        if self._modify_mode == "trim" and moved:
            a, b = self._world_at_work_plane(press), self._world_at_work_plane(release)
            if a is not None and b is not None:
                self._apply_edit(tools.power_trim(features, [a, b]), "Power trim")
            return
        pick = self._sketch_pick_at(release)
        world = self._world_at_work_plane(release)
        target = self.sketch_workflow.get_feature(pick.entity_id) if pick is not None else None
        if target is None or world is None or target not in features:
            self.statusBar().showMessage("Click a line of the sketch being edited.", 3000)
            return
        others = [f for f in features if f is not target]
        if self._modify_mode == "trim":
            self._apply_edit(tools.trim(target, world, others), "Trim")
        elif self._modify_mode == "extend":
            self._apply_edit(tools.extend(target, world, others), "Extend")

    def _ask_length(self, title: str, prompt: str, default: str = "") -> float | None:
        text, ok = QInputDialog.getText(self, title, prompt, text=default)
        if not ok or not text.strip():
            return None
        from basicam.sketch_dimensions import parse_dimension_expression

        return parse_dimension_expression(text, 25.4 if self.units.display is LengthUnit.INCHES else 1.0)

    def _run_modify(self, key: str):
        from basicam import sketch_tools as tools

        manager = self.sketch_workflow
        selected = [f for f in (manager.get_feature(i) for i in self._selected_entity_ids()) if f is not None and manager.can_edit(f)]
        if key == "fully_define":
            features = self._editable_features()
            if not features:
                return None
            relations, dims = tools.fully_define(features, [r for r in manager.relations if set(r.entity_ids()) & {f.feature_id for f in features}])
            result = tools.EditResult(relations=relations)
            if not relations and not dims:
                self.statusBar().showMessage("The sketch is already fully defined.", 3000)
                return None
            self._push_history("Fully define sketch")
            for owner, dim in dims:
                feat = manager.get_feature(owner)
                if feat is not None:
                    feat.dimensions.append(dim)
            manager.relations.extend(result.relations)
            self._refresh_sketch_tree()
            self._refresh_scene(reset_camera=False)
            return result
        if key == "convert":
            part_faces: dict[int, set[int]] = {}
            for part_index, feature_id in self.selected_features:
                part_faces.setdefault(part_index, set()).add(feature_id)
            if not part_faces:
                self.statusBar().showMessage("Select a model face first, then Convert Entities.", 4000)
                return None
            plane = manager.active_plane
            if plane is None:
                self.set_work_plane(self.work_plane.currentText())
                plane = manager.active_plane
            merged = tools.EditResult()
            for part_index, feature_ids in part_faces.items():
                mesh = self.parts[part_index].mesh
                ids = np.asarray(mesh.cell_data.get("feature_id", np.arange(mesh.n_cells)))
                cells = np.flatnonzero(np.isin(ids, list(feature_ids)))
                piece = tools.convert_entities(tools.face_loop_segments(mesh, cells), part_index, plane)
                offset = len(merged.add)
                for relation in piece.relations:
                    relation.refs = [(f"new:{int(e[4:]) + offset}" if e.startswith("new:") else e, i) for e, i in relation.refs]
                merged.add.extend(piece.add)
                merged.relations.extend(piece.relations)
            return self._apply_edit(merged, "Convert entities")
        if not selected:
            self.statusBar().showMessage("Select entities of the sketch being edited in the tree first.", 4000)
            return None
        if key == "offset":
            distance = self._ask_length("Offset entities", "Offset distance (negative = other side):", "2")
            if distance is None or distance == 0:
                return None
            return self._apply_edit(tools.offset_entities(selected, abs(distance), 1 if distance > 0 else -1), "Offset entities")
        if key == "mirror":
            centre = next((f for f in selected if f.kind == "Construction line"), None)
            if centre is None:
                self.statusBar().showMessage("Select a centerline together with the entities to mirror.", 4000)
                return None
            return self._apply_edit(tools.mirror([f for f in selected if f is not centre], centre), "Mirror")
        if key in ("fillet", "chamfer"):
            lines = [f for f in selected if f.kind == "Line"][:2]
            if len(lines) < 2:
                self.statusBar().showMessage("Select two lines that meet at a corner.", 4000)
                return None
            value = self._ask_length(key.capitalize(), "Radius:" if key == "fillet" else "Distance:", "2")
            if value is None or value <= 0:
                return None
            fn = tools.fillet if key == "fillet" else tools.chamfer
            return self._apply_edit(fn(lines[0], lines[1], value), key.capitalize())
        if key == "move":
            text, ok = QInputDialog.getText(self, "Move / copy", "Move by dx, dy, dz (add 'copy' to copy):", text="10, 0, 0")
            if not ok:
                return None
            copy = "copy" in text.lower()
            try:
                delta = [float(v) for v in text.lower().replace("copy", "").split(",")[:3]]
            except ValueError:
                return None
            delta += [0.0] * (3 - len(delta))
            return self._apply_edit(
                tools.move_copy(selected, delta, copy, self.sketch_workflow.features),
                "Copy entities" if copy else "Move entities",
            )
        return None

    # ------------------------------------------------------------ Relations panel (v2 Block 5)
    RELATION_GLYPHS = {
        "coincident": "C", "horizontal": "H", "vertical": "V", "parallel": "//", "perpendicular": "_|_",
        "tangent": "T", "equal": "=", "concentric": "Co", "midpoint": "M", "fix": "Fix",
        "anchor_origin": "O", "anchor_model": "A", "collinear": "Col", "symmetric": "Sym",
        "on_edge": "E", "on_curve": "On", "equal_radius": "R=",
    }

    def _build_relations_panel(self) -> QWidget:
        box = QGroupBox("Relations")
        layout = QVBoxLayout(box)
        self.sketch_solve_status = QLabel("")
        self.sketch_solve_status.setObjectName("mutedText")
        self.sketch_solve_status.setWordWrap(True)
        layout.addWidget(self.sketch_solve_status)
        self.relations_selection_only = QCheckBox("Selected entities only")
        self.relations_selection_only.toggled.connect(lambda _c: self._refresh_relations_panel())
        layout.addWidget(self.relations_selection_only)
        self.relations_list = QTreeWidget()
        self.relations_list.setHeaderLabels(["Relation", "Entities", "State"])
        self.relations_list.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.relations_list.setMinimumHeight(110)
        self.relations_list.itemSelectionChanged.connect(self._on_relation_selected)
        layout.addWidget(self.relations_list, 1)
        row = QHBoxLayout()
        delete_rel = QPushButton("Delete")
        delete_rel.clicked.connect(self.delete_selected_relations)
        delete_all = QPushButton("Delete all")
        delete_all.setToolTip("Delete every relation listed above.")
        delete_all.clicked.connect(lambda: self.delete_selected_relations(all_listed=True))
        self.repick_relation_btn = QPushButton("Re-pick")
        self.repick_relation_btn.setToolTip("Attach a dangling model reference to a new vertex or edge: click it in the view.")
        self.repick_relation_btn.clicked.connect(self.repick_selected_relation)
        for button in (delete_rel, delete_all, self.repick_relation_btn):
            row.addWidget(button)
        layout.addLayout(row)
        add_row = QHBoxLayout()
        self.relation_kind_combo = QComboBox()
        for kind in RELATION_KINDS:
            if kind not in ("on_edge", "anchor_model"):
                self.relation_kind_combo.addItem(kind.replace("_", " ").capitalize(), kind)
        add_button = QPushButton("Add")
        add_button.setToolTip("Add this relation between the entities selected in the tree.")
        add_button.clicked.connect(lambda: self._add_relation(self.relation_kind_combo.currentData()))
        add_row.addWidget(self.relation_kind_combo, 1)
        add_row.addWidget(add_button)
        layout.addLayout(add_row)
        self._repick_relation_id: str | None = None
        return box

    def _relation_state(self, relation, results: dict) -> str:
        if getattr(relation, "dangling", False):
            return "Dangling"
        owner = None
        for entity_id in relation.entity_ids():
            feat = self.sketch_workflow.get_feature(entity_id)
            if feat is not None:
                owner = feat.owner_sketch_id or "_"
                break
        result = results.get(owner) if owner is not None else None
        if result is None:
            return "Not solved"
        if relation.rel_id in result.conflicting_ids:
            return "Conflicting"
        if result.state == "error":
            return "Not solved"
        return "Satisfied"

    def _refresh_relations_panel(self) -> None:
        if not hasattr(self, "relations_list"):
            return
        results = getattr(self, "_last_solve_results", {}) or {}
        manager = self.sketch_workflow
        selected = set(self._selected_entity_ids()) if self.relations_selection_only.isChecked() else None
        self.relations_list.blockSignals(True)
        self.relations_list.clear()
        for relation in manager.relations:
            ids = relation.entity_ids()
            if selected is not None and not (set(ids) & selected):
                continue
            names = []
            for entity_id in ids:
                feat = manager.get_feature(entity_id)
                names.append(feat.name.split("·")[-1].strip() if feat is not None else f"{entity_id} (deleted)")
            state = self._relation_state(relation, results)
            item = QTreeWidgetItem([relation.kind.replace("_", " "), ", ".join(names), state])
            item.setData(0, Qt.ItemDataRole.UserRole, relation.rel_id)
            if state in ("Conflicting",):
                item.setForeground(2, QColor(theme_color("error")))
            elif state in ("Dangling", "Not solved"):
                item.setForeground(2, QColor(theme_color("warning")))
            self.relations_list.addTopLevelItem(item)
        self.relations_list.blockSignals(False)
        active = manager.active_owner or next(iter(results), None)
        if active is not None and hasattr(self, "sketch_solve_status"):
            name = manager.sketches.get(active, {}).get("name", "Sketch")
            self.sketch_solve_status.setText(sketch_status_text(name, results.get(active)))

    def _selected_relation_ids(self) -> list[str]:
        return [item.data(0, Qt.ItemDataRole.UserRole) for item in self.relations_list.selectedItems()]

    def _on_relation_selected(self) -> None:
        ids = set()
        for rel_id in self._selected_relation_ids():
            relation = next((r for r in self.sketch_workflow.relations if r.rel_id == rel_id), None)
            if relation is not None:
                ids.update(relation.entity_ids())
        self.highlight_feature_ids = {("sketch", entity_id, -1) for entity_id in ids}
        self._refresh_scene(reset_camera=False)

    def delete_selected_relations(self, all_listed: bool = False) -> int:
        if all_listed:
            ids = [self.relations_list.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole) for i in range(self.relations_list.topLevelItemCount())]
        else:
            ids = self._selected_relation_ids()
        if not ids:
            return 0
        self._push_history("Delete relations")
        before = len(self.sketch_workflow.relations)
        self.sketch_workflow.relations = [r for r in self.sketch_workflow.relations if r.rel_id not in set(ids)]
        self.highlight_feature_ids = set()
        self._refresh_sketch_tree()
        self._refresh_scene(reset_camera=False)
        return before - len(self.sketch_workflow.relations)

    def repick_selected_relation(self) -> None:
        ids = self._selected_relation_ids()
        relation = next((r for r in self.sketch_workflow.relations if r.rel_id in ids and r.kind in ("anchor_model", "on_edge")), None)
        if relation is None:
            self.statusBar().showMessage("Select a model reference (anchor or on edge) in the Relations list.", 4000)
            return
        self._repick_relation_id = relation.rel_id
        self.statusBar().showMessage("Click a model vertex (anchor) or edge (on edge) in the view.", 6000)

    def _finish_repick(self, snap) -> bool:
        """Attach the relation being re-picked to the clicked model vertex / edge."""
        relation = next((r for r in self.sketch_workflow.relations if r.rel_id == self._repick_relation_id), None)
        self._repick_relation_id = None
        if relation is None or snap is None or snap.kind not in ("ModelVertex", "ModelEdge"):
            self.statusBar().showMessage("No model vertex or edge there; re-pick canceled.", 4000)
            return False
        self._push_history("Re-pick model reference")
        if snap.kind == "ModelVertex":
            relation.kind, relation.value = "anchor_model", [float(c) for c in snap.point]
        else:
            relation.kind, relation.value = "on_edge", np.asarray(snap.segment, dtype=float).reshape(-1).tolist()
        relation.part_index, relation.dangling = snap.part_index, False
        self._refresh_sketch_tree()
        self._refresh_scene(reset_camera=False)
        self.statusBar().showMessage("Model reference re-attached.", 3000)
        return True

    def _relation_glyphs(self) -> tuple[np.ndarray, list[str]]:
        """Glyph positions and labels: one per relation, at its entity's midpoint (spec B6)."""
        from basicam.sketch_solver import reference_points

        manager = self.sketch_workflow
        positions, labels, stacked = [], [], {}
        for relation in manager.relations:
            if not relation.refs:
                continue
            entity_id, index = relation.refs[0]
            feat = manager.get_feature(entity_id)
            if feat is None or len(feat.points) == 0:
                continue
            if index is not None:
                refs = reference_points(feat)
                anchor = np.asarray(refs[min(index, len(refs) - 1)], dtype=float)
            else:
                pts = np.asarray(feat.points, dtype=float)
                anchor = pts[len(pts) // 2] if feat.kind not in ("Line", "Construction line") else pts.mean(axis=0)
            key = tuple(np.round(anchor, 6))
            count = stacked.get(key, 0)
            stacked[key] = count + 1
            positions.append(anchor)
            labels.append(("  " * count) + self.RELATION_GLYPHS.get(relation.kind, relation.kind[:2]))
        return (np.asarray(positions, dtype=float).reshape(-1, 3), labels)

    # --- v8 Block 4: drag to snap ---------------------------------------------------------------
    def _drag_snap_world(self, position: QPoint, feat_id: str, ctrl: bool = False):
        """The cursor on the plane, snapped as when drawing (not to the dragged entity); Ctrl: no snap."""
        self._snap_exclude = {feat_id}
        self._snap_disabled = bool(ctrl)
        try:
            world = self._world_at_work_plane(position)
        finally:
            self._snap_exclude = ()
            self._snap_disabled = False
        self._drag_snap = None if ctrl else self._last_snap
        return world

    def _drop_sketch_point(self) -> Relation | None:
        """Release after a drag: on a snap target, add the matching relation (same undo step as the drag)."""
        snap = getattr(self, "_drag_snap", None)
        self._drag_snap = None
        if snap is None or self.dragging_sketch is None:
            return None
        feat = self.sketch_workflow.get_feature(self.dragging_sketch[0])
        if feat is None:
            return None
        index = self._ref_index_at(feat, snap.point, tolerance=1e-3)
        relation = self._relation_from_snap(feat, index, snap) if index is not None else None
        if relation is not None:
            self.sketch_workflow.relations.append(relation)
            self.statusBar().showMessage(f"Dropped on {snap.label or snap.kind}: {relation.kind.replace('_', ' ')} added.", 4000)
        return relation

    def _start_line_move(self, position: QPoint) -> bool:
        pick = self._sketch_pick_at(position, 8.0)
        feat = self.sketch_workflow.get_feature(pick.entity_id) if pick is not None and pick.point_index is None else None
        if feat is None or feat.kind not in ("Line", "Construction line") or len(feat.points) < 2:
            return False
        self._snap_disabled = True
        try:
            grab = self._world_at_work_plane(position)
        finally:
            self._snap_disabled = False
        if grab is None:
            return False
        self._push_history("Move sketch line")
        self._line_move = {"fid": feat.feature_id, "grab": np.asarray(grab, dtype=float),
                           "start": np.array(feat.points, dtype=float, copy=True), "snap": None}
        self.active_sketch_id = feat.feature_id
        return True

    def _update_line_move(self, position: QPoint, ctrl: bool = False) -> None:
        """Move the whole line with the cursor; it snaps by whichever end or its midpoint reaches a target."""
        move = getattr(self, "_line_move", None)
        if not move:
            return
        self._snap_disabled = True
        try:
            world = self._world_at_work_plane(position)
        finally:
            self._snap_disabled = False
        if world is None:
            return
        start = move["start"]
        delta = np.asarray(world, dtype=float) - move["grab"]
        move["snap"] = None
        if not ctrl:
            vertices, edges = self._model_snap_sources()
            best = None
            for label, point in (("end0", start[0]), ("end1", start[-1]), ("mid", (start[0] + start[-1]) / 2.0)):
                candidate = point + delta
                _pt, snap, _c = self.sketch_workflow.resolve_snap(
                    candidate, tolerance=self._snap_radius_px() * self._mm_per_pixel(candidate),
                    model_vertices=vertices, model_edges=edges, exclude_ids={move["fid"]})
                if snap is None or snap.kind in ("OnCurve", "ModelEdge"):
                    continue  # whole-line moves snap by points
                gap = float(np.linalg.norm(np.asarray(snap.point, dtype=float) - candidate))
                if best is None or gap < best[0]:
                    best = (gap, label, snap, np.asarray(snap.point, dtype=float) - point)
            if best is not None:
                delta = best[3]
                move["snap"] = (best[1], best[2])
        feat = self.sketch_workflow.get_feature(move["fid"])
        if feat is None:
            return
        before = np.array(feat.points, dtype=float, copy=True)
        feat.points = start + delta
        if not self._drag_sketch_point(feat.feature_id, 0, feat.points[0]):
            feat.points = before
        self._refresh_sketch_tree()
        self._refresh_scene(reset_camera=False)

    def _finish_line_move(self) -> None:
        move = getattr(self, "_line_move", None)
        self._line_move = None
        if not move or not move.get("snap"):
            self._refresh_scene(reset_camera=False)
            return
        label, snap = move["snap"]
        feat = self.sketch_workflow.get_feature(move["fid"])
        if feat is None:
            return
        relation = None
        if label in ("end0", "end1"):
            relation = self._relation_from_snap(feat, 0 if label == "end0" else 1, snap)
        elif snap.entity_id:  # the midpoint dropped on a sketch point
            other = self.sketch_workflow.get_feature(snap.entity_id)
            index = self._ref_index_at(other, snap.point, tolerance=1e-3) if other is not None else None
            if index is not None:
                relation = Relation("midpoint", [(other.feature_id, index), (feat.feature_id, None)])
        if relation is not None:
            self.sketch_workflow.relations.append(relation)
            self.statusBar().showMessage(f"Dropped on {snap.label or snap.kind}: {relation.kind.replace('_', ' ')} added.", 4000)
        self._refresh_sketch_tree()
        self._refresh_scene(reset_camera=False)

    def _dof_hint(self, feat_id: str) -> str:
        """What is still free on an entity: its degrees of freedom and which motions (v8 Block 4)."""
        from basicam.sketch_solver import free_motions

        feat = self.sketch_workflow.get_feature(feat_id)
        if feat is None:
            return ""
        if feat.has_error:
            return f"{feat.name}: {feat.error_message or 'cannot be solved'}."
        if feat.state == "defined":
            return f"{feat.name} is fully defined: its relations and dimensions hold it, so it cannot be dragged."
        owner = feat.owner_sketch_id or "_"
        result = (getattr(self, "_last_solve_results", {}) or {}).get(owner)
        key = (feat_id, id(result))
        cache = getattr(self, "_dof_hint_cache", {})
        if key in cache:
            return cache[key]
        group = [f for f in self.sketch_workflow.features if (f.owner_sketch_id or "_") == owner]
        ids = {f.feature_id for f in group}
        relations = [r for r in self.sketch_workflow.relations if set(r.entity_ids()) & ids]
        count = (result.entity_dof.get(feat_id) if result is not None else None) or 0
        motions = free_motions(group, relations, feat_id)
        what = ", ".join(motions) if motions else "its shape"
        text = (f"{feat.name}: under defined, {count} degree{'s' if count != 1 else ''} of freedom free ({what}). "
                "Drag it onto the model or other geometry to snap it, or add dimensions.")
        self._dof_hint_cache = {key: text}
        return text

    def _show_dof_hint(self, position: QPoint) -> None:
        pick = self._sketch_pick_at(position, 8.0)
        feat_id = pick.entity_id if pick is not None else None
        if feat_id == getattr(self, "_dof_hint_shown", None):
            return
        self._dof_hint_shown = feat_id
        if feat_id is not None:
            self.statusBar().showMessage(self._dof_hint(feat_id), 6000)

    def _drag_sketch_point(self, feat_id: str, display_index: int, new_point) -> bool:
        """Drag to explore: re-solve with the dragged point held at the cursor (spec B8)."""
        from basicam.sketch_solver import SketchSolver, plane_for, reference_points

        manager = self.sketch_workflow
        feat = manager.get_feature(feat_id)
        if feat is None:
            return False
        group = [f for f in manager.features if (f.owner_sketch_id or "_") == (feat.owner_sketch_id or "_")]
        ids = {f.feature_id for f in group}
        relations = [r for r in manager.relations if set(r.entity_ids()) & ids]
        refs = reference_points(feat)
        handle = np.asarray(feat.points[min(display_index, len(feat.points) - 1)], dtype=float)
        ref_index = int(np.argmin([float(np.linalg.norm(np.asarray(r) - handle)) for r in refs])) if refs else 0
        solver = SketchSolver()
        before = solver.solve(group, relations, apply=False)
        if before.state == "defined" and before.dof == 0:
            self.statusBar().showMessage(
                f"{feat.name} is fully defined: its dimensions and relations hold it in place.", 3000
            )
            return False
        plane = plane_for(group)
        result = solver.solve(group, relations, dragged=(feat_id, ref_index, plane.world_to_uv(np.asarray(new_point, dtype=float))))
        if result.state == "error":
            self.statusBar().showMessage(result.message or "Could not move there.", 3000)
            return False
        return True

    # ------------------------------------------------------------ Position tab (Block 8)
    def _build_position_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        layout.addWidget(self._section_label("POSITION SELECTED PART"))
        self.position_points: list[np.ndarray] = []
        self.position_preview: TransformResult | None = None

        move_box = QGroupBox("Translate")
        move_form = QFormLayout(move_box)
        self.move_mode = QComboBox()
        self.move_mode.addItems(["Relative", "Absolute"])
        self.move_mode.setToolTip("Relative moves by the amounts; Absolute puts the pivot at the coordinates.")
        move_form.addRow("Mode", self.move_mode)
        self.move_xyz = [self._double_spin(0.0, -100000.0, 100000.0, 3) for _ in range(3)]
        for axis, spin in zip("XYZ", self.move_xyz):
            move_form.addRow(f"{axis} · mm", spin)
        layout.addWidget(move_box)

        rot_box = QGroupBox("Rotate")
        rot_form = QFormLayout(rot_box)
        self.rotate_angle = self._double_spin(0.0, -360.0, 360.0, 3)
        rot_form.addRow("Angle · °", self.rotate_angle)
        self.rotate_axis = QComboBox()
        self.rotate_axis.addItems(["Z", "X", "Y", "Two picked points"])
        rot_form.addRow("Axis", self.rotate_axis)
        self.pivot_mode = QComboBox()
        self.pivot_mode.addItems(["Selection center", "Last picked point", "Origin"])
        rot_form.addRow("Pivot", self.pivot_mode)
        layout.addWidget(rot_box)

        row = QHBoxLayout()
        preview = QPushButton("Preview move")
        preview.setToolTip("Show the result as a ghost before applying.")
        preview.clicked.connect(lambda: self._position_preview(self._position_matrix()))
        apply_btn = QPushButton("Apply")
        apply_btn.setObjectName("primaryButton")
        apply_btn.setToolTip("Move the part (one undo step); sketches and stock on it follow.")
        apply_btn.clicked.connect(self._position_apply)
        reset = QPushButton("Reset")
        reset.setToolTip("Clear the typed values, picked points and preview.")
        reset.clicked.connect(self._position_reset)
        for button in (preview, apply_btn, reset):
            row.addWidget(button)
        layout.addLayout(row)

        pick_box = QGroupBox("Picked points")
        pick_layout = QVBoxLayout(pick_box)
        self.pick_point_button = QPushButton("Pick points")
        self.pick_point_button.setCheckable(True)
        self.pick_point_button.setToolTip("Click points on the model; the last two are used by rotation axis, alignment and axes.")
        self.pick_point_button.toggled.connect(self._toggle_position_picking)
        pick_layout.addWidget(self.pick_point_button)
        self.picked_label = QLabel("No points picked")
        self.picked_label.setObjectName("mutedText")
        self.picked_label.setWordWrap(True)
        pick_layout.addWidget(self.picked_label)
        self.drag_move_button = QPushButton("Move by dragging")
        self.drag_move_button.setCheckable(True)
        self.drag_move_button.setToolTip("Drag a model in the view; it snaps to other models' vertices. Esc cancels.")
        pick_layout.addWidget(self.drag_move_button)
        self.carry_billet_box = QCheckBox("Move the part's billet with it")
        self.carry_billet_box.setChecked(True)
        pick_layout.addWidget(self.carry_billet_box)
        layout.addWidget(pick_box)

        align_box = QGroupBox("Align (one undoable step each)")
        align_form = QFormLayout(align_box)
        self.align_mode = QComboBox()
        self.align_mode.addItems([
            "Face to face", "Vertex to vertex", "Face to plane", "Point to coordinates", "Point to sketch point",
        ])
        self.align_mode.setToolTip(
            "Faces: select a face on the part, then a target face (Ctrl+click). Vertices/points: pick points. "
            "Plane: choose it below."
        )
        align_form.addRow("Mode", self.align_mode)
        self.align_plane = QComboBox()
        self.align_plane.addItems(["XY plane", "XZ plane", "YZ plane"])
        align_form.addRow("Plane", self.align_plane)
        self.align_offset = self._double_spin(0.0, -10000.0, 10000.0, 3)
        align_form.addRow("Offset · mm", self.align_offset)
        self.align_flip = QCheckBox("Flip")
        self.align_flip.setToolTip("Point the aligned face the other way.")
        align_form.addRow("", self.align_flip)
        align_row = QHBoxLayout()
        align_preview = QPushButton("Preview alignment")
        align_preview.clicked.connect(lambda: self._position_preview(self._alignment_matrix()))
        align_apply = QPushButton("Align")
        align_apply.setToolTip("Apply the alignment as one undoable move.")
        align_apply.clicked.connect(lambda: self._apply_matrix(self._alignment_matrix(), "Align part"))
        align_row.addWidget(align_preview)
        align_row.addWidget(align_apply)
        align_form.addRow(align_row)
        layout.addWidget(align_box)

        self.frame_group = QGroupBox("Work origin and axes")
        frame_form = QFormLayout(self.frame_group)
        frame_note = QLabel("Pick the origin point, then a second point along the X edge. Z stays as close to up as possible.")
        frame_note.setWordWrap(True)
        frame_form.addRow(frame_note)
        self.frame_flip = QCheckBox("Reverse X")
        frame_form.addRow("", self.frame_flip)
        frame_row = QHBoxLayout()
        frame_preview = QPushButton("Preview axes")
        frame_preview.clicked.connect(self._preview_work_frame)
        frame_apply = QPushButton("Apply axes")
        frame_apply.setToolTip("Set the active setup's work coordinate frame (undoable).")
        frame_apply.clicked.connect(self._apply_work_frame)
        frame_row.addWidget(frame_preview)
        frame_row.addWidget(frame_apply)
        frame_form.addRow(frame_row)
        self.frame_label = QLabel("Work frame: machine axes")
        self.frame_label.setObjectName("mutedText")
        self.frame_label.setWordWrap(True)
        frame_form.addRow(self.frame_label)
        layout.addWidget(self.frame_group)
        layout.addWidget(self._build_pattern_box())  # v8 Block 8
        layout.addStretch(1)
        return tab

    def _position_part_index(self) -> int | None:
        row = self.parts_list.currentRow() if hasattr(self, "parts_list") else -1
        if 0 <= row < len(self.parts):
            return row
        if self.selected_features:
            return sorted(self.selected_features)[0][0]
        return 0 if len(self.parts) == 1 else None

    def _position_pivot(self, part) -> np.ndarray:
        mode = self.pivot_mode.currentText()
        if mode == "Last picked point" and self.position_points:
            return self.position_points[-1]
        if mode == "Origin":
            return np.zeros(3)
        return part_center(part)

    def _position_matrix(self) -> np.ndarray | None:
        index = self._position_part_index()
        if index is None:
            self.statusBar().showMessage("Select a part to position.", 4000)
            return None
        part = self.parts[index]
        values = np.array([s.value() for s in self.move_xyz])
        if self.move_mode.currentText() == "Absolute":
            matrix = matrix_translate(values - self._position_pivot(part))
        else:
            matrix = matrix_translate(values)
        if abs(self.rotate_angle.value()) > 1e-12:
            axis_name = self.rotate_axis.currentText()
            if axis_name == "Two picked points":
                if len(self.position_points) < 2:
                    self.statusBar().showMessage("Pick two points to define the rotation axis.", 4000)
                    return None
                axis, pivot = self.position_points[-1] - self.position_points[-2], self.position_points[-2]
            else:
                axis = {"X": (1, 0, 0), "Y": (0, 1, 0), "Z": (0, 0, 1)}[axis_name]
                pivot = self._position_pivot(part)
            matrix = matrix @ matrix_rotate(axis, self.rotate_angle.value(), pivot)
        return matrix

    def _feature_face(self, part_index: int, feature_id: int) -> tuple[np.ndarray, np.ndarray] | None:
        mesh = self.parts[part_index].mesh
        if mesh is None or mesh.n_cells == 0:
            return None
        cells = (
            np.flatnonzero(mesh.cell_data["feature_id"] == feature_id)
            if "feature_id" in mesh.cell_data
            else np.array([feature_id])
        )
        if cells.size == 0:
            return None
        sub = mesh.extract_cells(cells).extract_surface().compute_normals(cell_normals=True, point_normals=False)
        normal = np.asarray(sub.cell_data["Normals"]).mean(axis=0)
        return np.asarray(sub.points).mean(axis=0), normal / max(np.linalg.norm(normal), 1e-12)

    def _alignment_matrix(self) -> np.ndarray | None:
        index = self._position_part_index()
        if index is None:
            self.statusBar().showMessage("Select a part to align.", 4000)
            return None
        mode = self.align_mode.currentText()
        offset, flip = self.align_offset.value(), self.align_flip.isChecked()
        faces = sorted(self.selected_features)
        if mode in ("Face to face", "Face to plane"):
            own = [f for f in faces if f[0] == index]
            if not own:
                self.statusBar().showMessage("Select a face on the part to move.", 4000)
                return None
            face = self._feature_face(*own[0])
            if face is None:
                return None
            if mode == "Face to plane":
                normal = {"XY plane": (0, 0, 1), "XZ plane": (0, 1, 0), "YZ plane": (1, 0, 0)}[self.align_plane.currentText()]
                return align_faces_matrix(face[0], face[1], (0, 0, 0), normal, offset, flip)
            others = [f for f in faces if f != own[0]]
            if not others:
                self.statusBar().showMessage("Ctrl+click a target face as well.", 4000)
                return None
            target = self._feature_face(*others[0])
            return align_faces_matrix(face[0], face[1], target[0], target[1], offset, flip) if target else None
        if mode == "Vertex to vertex":
            picks = getattr(self, "position_vertex_picks", [])
            if len(picks) < 2:
                self.statusBar().showMessage("Pick a vertex on the model to move, then the target vertex.", 4000)
                return None
            (_m, moving), (_t, target) = picks[-2], picks[-1]
            return matrix_translate(np.asarray(target) - np.asarray(moving) + np.array([0, 0, offset]))
        if not self.position_points:
            self.statusBar().showMessage("Pick a reference point on the part first.", 4000)
            return None
        reference = self.position_points[-1]
        if mode == "Point to coordinates":
            target = np.array([s.value() for s in self.move_xyz])
        else:
            feat = self.sketch_workflow.get_feature(self.active_sketch_id) if self.active_sketch_id else None
            if feat is None:
                self.statusBar().showMessage("Select a sketch entity as the target.", 4000)
                return None
            target = np.asarray(feat.points[0], dtype=float)
        return matrix_translate(target - reference + np.array([0, 0, offset]))

    def _position_preview(self, matrix: np.ndarray | None) -> None:
        index = self._position_part_index()
        picks = getattr(self, "position_vertex_picks", [])
        if getattr(self, "align_mode", None) is not None and self.align_mode.currentText() == "Vertex to vertex" \
                and len(picks) >= 2:
            index = picks[-2][0]  # the model whose vertex was picked first moves
        self._position_preview_for(index, matrix)

    def _position_preview_for(self, index: int | None, matrix: np.ndarray | None) -> None:
        self.plotter.remove_actor("position-preview", render=False)
        if matrix is None or index is None:
            self.plotter.render()
            return
        ghost = transform_mesh(self.parts[index].mesh, matrix)
        self.plotter.add_mesh(ghost, color=theme_color("highlight"), opacity=0.3, name="position-preview", pickable=False)
        self.plotter.render()

    def _position_apply(self) -> None:
        self._apply_matrix(self._position_matrix(), "Move part")

    def _apply_matrix(self, matrix: np.ndarray | None, label: str) -> None:
        index = self._position_part_index()
        carry = True
        picks = getattr(self, "position_vertex_picks", [])
        if getattr(self, "align_mode", None) is not None and self.align_mode.currentText() == "Vertex to vertex" \
                and len(picks) >= 2 and label == "Align part":
            index = picks[-2][0]  # the model whose vertex was picked first moves (v7 Block 3)
            target = self.parts[picks[-1][0]]
            carry = target is not self._assigned_billet(self.parts[index]) and target.role is not PartRole.STOCK
            if picks[-1][0] == index:
                self.statusBar().showMessage("Pick the target vertex on a different model.", 4000)
                return
        if matrix is None or index is None:
            return
        self._apply_transform(self.parts[index], transform_part(self.parts[index], matrix), label, carry_billet=carry)
        self.position_vertex_picks = []
        self._draw_position_markers()

    def _position_reset(self) -> None:
        self.position_vertex_picks = []
        self._draw_position_markers()
        for spin in self.move_xyz:
            spin.setValue(0.0)
        self.rotate_angle.setValue(0.0)
        self.position_points.clear()
        self.picked_label.setText("No points picked")
        self.plotter.remove_actor("position-preview", render=False)
        self._clear_frame_preview()
        self.plotter.render()

    def _toggle_position_picking(self, enabled: bool) -> None:
        """v7 Block 3: picks are handled by the window's own click handling (the PyVista picker competed
        with it), snapping to real vertices; see _position_pick_click."""
        self._position_picking = bool(enabled)
        if enabled:
            self.statusBar().showMessage("Click a corner (vertex) of the model to move, then the target corner.", 6000)

    VERTEX_SNAP_PX = 15.0

    def _part_vertices(self, part_index: int) -> np.ndarray:
        """Real vertices of a part: its B-rep vertices, else the corners of its feature edges (cached)."""
        part = self.parts[part_index]
        key = (id(part.mesh), id(part.brep_shape))
        cache = getattr(self, "_vertex_cache", {})
        if key in cache:
            return cache[key]
        points = None
        shape = part.brep_shape if part.brep_shape is not None else part.solid_shape
        if shape is not None:
            try:
                from OCP.BRep import BRep_Tool
                from OCP.TopAbs import TopAbs_VERTEX
                from OCP.TopExp import TopExp_Explorer
                from OCP.TopoDS import TopoDS

                found = []
                explorer = TopExp_Explorer(shape, TopAbs_VERTEX)
                while explorer.More():
                    p = BRep_Tool.Pnt_s(TopoDS.Vertex_s(explorer.Current()))
                    found.append((p.X(), p.Y(), p.Z()))
                    explorer.Next()
                if found:
                    points = np.unique(np.round(np.asarray(found, dtype=float), 6), axis=0)
            except Exception:
                points = None
        if points is None and part.mesh is not None and part.mesh.n_points:
            edges = part.edge_mesh if part.edge_mesh is not None and part.edge_mesh.n_points else \
                part.mesh.extract_feature_edges(boundary_edges=True, feature_edges=True, manifold_edges=False,
                                                non_manifold_edges=False, feature_angle=30.0)
            points = np.unique(np.round(np.asarray(edges.points, dtype=float), 6), axis=0) if edges.n_points else \
                np.asarray(part.mesh.points, dtype=float)
        points = points if points is not None else np.zeros((0, 3))
        cache[key] = points
        self._vertex_cache = cache
        return points

    def _snap_vertex(self, position, exclude=None):
        """(part index, vertex) of the real vertex nearest the cursor within VERTEX_SNAP_PX, or None."""
        scale = self.plotter.interactor.devicePixelRatioF()
        height = self.plotter.render_window.GetSize()[1]
        click = np.array([position.x() * scale, height - position.y() * scale])
        candidates = []
        picked = self._pick_at(position)
        indexes = []
        if picked is not None and self.dataset_part_indexes.get(picked[0]) is not None:
            indexes.append(self.dataset_part_indexes[picked[0]])
        indexes += [i for i in range(len(self.parts)) if i not in indexes]
        for index in indexes:
            if exclude is not None and index == exclude:
                continue
            verts = self._part_vertices(index)
            if not len(verts):
                continue
            display = np.asarray(self._project_world_points(verts), dtype=float)[:, :2]
            distances = np.linalg.norm(display - click, axis=1)
            best = int(np.argmin(distances))
            candidates.append((float(distances[best]), index, verts[best]))
            if index == (indexes[0] if picked is not None else None) and distances[best] <= self.VERTEX_SNAP_PX * scale:
                break  # the part under the cursor wins
        candidates = [c for c in candidates if c[0] <= self.VERTEX_SNAP_PX * scale]
        if not candidates:
            return None
        _d, index, vertex = min(candidates, key=lambda c: c[0])
        return index, np.asarray(vertex, dtype=float)

    def _position_pick_click(self, position) -> bool:
        hit = self._snap_vertex(position)
        if hit is None:
            self.statusBar().showMessage("No vertex there: click closer to a corner of a model.", 4000)
            return False
        index, vertex = hit
        picks = getattr(self, "position_vertex_picks", [])
        picks = (picks + [(index, vertex)])[-4:]
        self.position_vertex_picks = picks
        self._on_position_point(vertex)
        self._draw_position_markers()
        names = [f"{self.parts[i].name} ({p[0]:.3f}, {p[1]:.3f}, {p[2]:.3f})" for i, p in picks[-2:]]
        step = "Now click the target vertex on the other model." if len(picks) % 2 else "Align moves the first onto the second."
        self.picked_label.setText("Picked: " + "  →  ".join(names) + f"\n{step}")
        return True

    def _plane_point(self, position, origin, normal):
        ray = self._viewport_ray(position)
        if ray is None:
            return None
        near, far = ray
        direction = far - near
        denom = float(np.dot(direction, normal))
        if abs(denom) < 1e-12:
            return None
        t = float(np.dot(origin - near, normal)) / denom
        return near + t * direction

    def _start_part_drag(self, position) -> bool:
        picked = self._pick_at(position)
        index = self.dataset_part_indexes.get(picked[0]) if picked is not None else None
        if index is None:
            return False
        start = np.asarray(self.cell_picker.GetPickPosition(), dtype=float)
        camera = self.plotter.renderer.GetActiveCamera()
        normal = np.asarray(camera.GetDirectionOfProjection(), dtype=float)
        verts = self._part_vertices(index)
        grab = verts[int(np.argmin(np.linalg.norm(verts - start, axis=1)))] if len(verts) else start
        self._part_drag = {"index": index, "start": start, "normal": normal, "grab": np.asarray(grab), "delta": np.zeros(3),
                           "snap_part": None}
        self.drag_mode = "part_move"
        return True

    def _update_part_drag(self, position) -> None:
        drag = getattr(self, "_part_drag", None)
        if drag is None:
            return
        point = self._plane_point(position, drag["start"], drag["normal"])
        if point is None:
            return
        delta = point - drag["start"]
        snap = self._snap_vertex(position, exclude=drag["index"])
        drag["snap_part"] = None
        if snap is not None:
            delta = snap[1] - drag["grab"]  # the grabbed corner lands on the other model's vertex
            drag["snap_part"] = snap[0]
        drag["delta"] = delta
        self._position_preview_for(drag["index"], matrix_translate(delta))
        self.statusBar().showMessage(f"Move {delta[0]:+.3f}, {delta[1]:+.3f}, {delta[2]:+.3f} mm"
                                     + (" (snapped to a vertex)" if snap is not None else "") + ". Esc cancels.", 2000)

    def _finish_part_drag(self) -> None:
        drag = getattr(self, "_part_drag", None)
        self.drag_mode = ""
        self._part_drag = None
        self.plotter.remove_actor("position-preview", render=False)
        if drag is None or float(np.linalg.norm(drag["delta"])) < 1e-9:
            self.plotter.render()
            return
        part = self.parts[drag["index"]]
        target = self.parts[drag["snap_part"]] if drag["snap_part"] is not None else None
        carry = bool(self.carry_billet_box.isChecked()) and not (target is not None and target.role is PartRole.STOCK)
        self._apply_transform(part, transform_part(part, matrix_translate(drag["delta"])), "Drag part", carry_billet=carry)

    def _cancel_part_drag(self) -> None:
        self._part_drag = None
        self.drag_mode = ""
        self.plotter.remove_actor("position-preview", render=False)
        self.plotter.render()

    def _draw_position_markers(self) -> None:
        for k in range(4):
            self.plotter.remove_actor(f"position-pick-{k}", render=False)
        size = max(self._scene_extent() * 0.008, 0.4)
        for k, (_i, point) in enumerate(getattr(self, "position_vertex_picks", [])[-2:]):
            self.plotter.add_mesh(pv.Sphere(radius=size, center=point), color=theme_color("highlight"),
                                  name=f"position-pick-{k}", pickable=False)
        self.plotter.render()

    def _on_position_point(self, point) -> None:
        if point is None:
            return
        self.position_points.append(np.asarray(point, dtype=float))
        self.position_points = self.position_points[-4:]
        shown = "; ".join(f"({p[0]:.2f}, {p[1]:.2f}, {p[2]:.2f})" for p in self.position_points[-2:])
        self.picked_label.setText(f"Last points: {shown}")

    def _work_frame_from_picks(self) -> Frame | None:
        if len(self.position_points) < 2:
            self.statusBar().showMessage("Pick the origin, then a point along the X edge.", 4000)
            return None
        origin, along = self.position_points[-2], self.position_points[-1]
        return frame_from_origin_and_edge(origin, along - origin, flip=self.frame_flip.isChecked())

    def _preview_work_frame(self) -> None:
        frame = self._work_frame_from_picks()
        self._clear_frame_preview()
        if frame is None:
            return
        size = max(self._scene_extent() * 0.15, 10.0)
        for axis, color in ((frame.x_axis, "axis_x"), (frame.y_axis, "axis_y"), (frame.z_axis, "axis_z")):
            actor = self.plotter.add_mesh(
                pv.Line(frame.origin, frame.origin + axis * size), color=theme_color(color), line_width=4,
                name=f"frame-preview-{color}", pickable=False,
            )
            set_line_offset(actor, AXIS_OFFSET_UNITS)  # never under coincident model edges (v8 Block 1)
        self.plotter.render()

    def _clear_frame_preview(self) -> None:
        for color in ("axis_x", "axis_y", "axis_z"):
            self.plotter.remove_actor(f"frame-preview-{color}", render=False)

    def _apply_work_frame(self) -> None:
        frame = self._work_frame_from_picks()
        if frame is None:
            return
        self._push_history("Assign work axes")
        self.active_setup.work_frame = frame.to_dict()
        o = frame.origin
        self.frame_label.setText(f"Work frame origin ({o[0]:.2f}, {o[1]:.2f}, {o[2]:.2f}); X along the picked edge.")
        self.terminal_core.log("info", f"Work frame set for {self.active_setup.name}.")
        self._refresh_scene(reset_camera=False)

    def _select_sketch_tool(self, kind: str) -> None:
        self.sketch_kind.setCurrentText(kind)
        button = self.sketch_tool_buttons.get(kind)
        if button is not None and not button.isChecked():
            button.setChecked(True)
        variants = next((v for _l, k, v in self.SKETCH_TOOLS if k == kind), ("Default",))
        self.sketch_variant.blockSignals(True)
        self.sketch_variant.clear()
        self.sketch_variant.addItems(list(variants))
        if kind == "Slot":  # v8 Block 3: the end style is remembered
            self.sketch_variant.setCurrentText(str(self.settings.value("sketch/slot_ends", "Round ends")))
        self.sketch_variant.blockSignals(False)
        self.finish_spline_btn.setVisible(kind == "Spline")
        self.pending_sketch_points.clear()
        self.sketch_chain.reset()
        self._click_snaps.clear()
        self._slot_from_line = None
        self._on_sketch_variant_changed(self.sketch_variant.currentText())
        if kind == "Slot":
            self._start_slot_from_selected_line()

    def _on_sketch_variant_changed(self, variant: str) -> None:
        variant = source_text(variant)
        slot = hasattr(self, "sketch_kind") and self.sketch_kind.currentText() == "Slot"
        if slot and variant:
            self.settings.setValue("sketch/slot_ends", variant)
        square = bool(slot and str(variant).startswith("Square"))
        for widget in (getattr(self, "slot_corner_label", None), getattr(self, "slot_corner_radius", None)):
            if widget is not None:
                widget.setVisible(square)

    def _selected_sketch_feature_ids(self) -> list[str]:
        return [
            item.data(0, Qt.ItemDataRole.UserRole)[1]
            for item in self.sketch_tree.selectedItems()
            if item.data(0, Qt.ItemDataRole.UserRole) and item.data(0, Qt.ItemDataRole.UserRole)[0] == "feature"
        ]

    def _start_slot_from_selected_line(self) -> bool:
        """v8 Block 3: a selected sketch line + Slot: the line becomes the slot's centre line; the next
        click sets the width from the mouse's distance to it."""
        ids = self._selected_sketch_feature_ids()
        line = self.sketch_workflow.get_feature(ids[0]) if len(ids) == 1 else None
        if line is None or line.kind not in ("Line", "Construction line") or len(line.points) < 2:
            return False
        self._slot_from_line = line.feature_id
        self.pending_sketch_points[:] = [np.asarray(line.points[0], dtype=float), np.asarray(line.points[-1], dtype=float)]
        self._click_snaps = [None, None]
        self.statusBar().showMessage("Slot from the selected line: move the mouse to set the width, click to lock it.", 6000)
        return True

    def _slot_corner_mm(self) -> float:
        box = getattr(self, "slot_corner_radius", None)
        return float(box.value()) if box is not None else 0.0

    def _update_sketch_tab_state(self, editing: bool) -> None:
        """Tools are only live while a sketch is being edited on a plane or face."""
        for widget in (self.sketch_tools_box, self.sketch_options_box, self.sketch_dimension_box):
            widget.setEnabled(bool(editing))
        self.use_face_button.setEnabled(True)
        self.clear_sketch_btn.setVisible(bool(editing))
        plane = self.sketch_workflow.active_plane
        if editing:
            where = plane.name if plane is not None else self.work_plane.currentText()
            self.sketch_status.setText(f"Sketching on {where}. Pick a tool and click in the viewer.")
        else:
            self.sketch_status.setText("Click New sketch, then pick a plane or select a face.")

    def _apply_construction_to_selection(self, construction: bool) -> None:
        """Construction applies to the selected entities (not points) and to new ones."""
        ids = [
            item.data(0, Qt.ItemDataRole.UserRole)[1]
            for item in self.sketch_tree.selectedItems()
            if item.data(0, Qt.ItemDataRole.UserRole) and item.data(0, Qt.ItemDataRole.UserRole)[0] == "feature"
        ]
        if len(ids) <= 1:  # single selection follows the active entity (tree click or last drawn)
            ids = [self.active_sketch_id] if self.active_sketch_id else ids
        targets = [f for f in (self.sketch_workflow.get_feature(i) for i in ids) if f is not None and f.kind != "Point"]
        targets = [f for f in targets if f.construction != bool(construction)]
        if not targets:
            return
        self._push_history("Toggle construction")
        for feat in targets:
            self.sketch_workflow.set_construction(feat.feature_id, construction)
        self._refresh_sketch_tree()
        self._refresh_scene(reset_camera=False)

    def _sketch_use_selected_face(self) -> None:
        if not self.sketch_mode.isChecked():
            self.sketch_mode.setChecked(True)  # starts the sketch on the current selection
        else:
            self.start_sketch_on_selection()
            self._update_sketch_tab_state(True)

    def _focus_dimension_input(self) -> None:
        self.cam_tabs.setCurrentIndex(0)
        if self.sketch_dimension_box.isEnabled():
            self.dimension_input.setFocus()
            self.dimension_input.selectAll()
        else:
            self.statusBar().showMessage("Start a sketch (New sketch) before entering dimensions.", 3000)

    def _apply_dimension_text(self) -> None:
        """Enter confirms: parse the typed length (mm, cm, m, in, ft, fractions) and apply it."""
        text = self.dimension_input.text().strip()
        if not text:
            return
        inches = self.units.display is LengthUnit.INCHES
        millimeters = parse_length_to_mm(text, 25.4 if inches else 1.0)
        if millimeters is None:
            self.statusBar().showMessage(
                f"Could not read '{text}'. Try 12.5 mm, 1/2 in, 1 1/4\", 3 ft, 2.4 cm.", 5000
            )
            return
        unit_text, sig_figs = describe_length_text(text, self.units.display.value)
        payloads = [
            item.data(0, Qt.ItemDataRole.UserRole)
            for item in self.sketch_tree.selectedItems()
            if item.data(0, Qt.ItemDataRole.UserRole)
        ]
        current = self.sketch_tree.currentItem()
        if not payloads and current is not None and current.data(0, Qt.ItemDataRole.UserRole):
            payloads = [current.data(0, Qt.ItemDataRole.UserRole)]
        if not payloads and self.active_sketch_id:
            payloads = [("feature", self.active_sketch_id, "")]
        entity_ids = list(dict.fromkeys(p[1] for p in payloads if p[0] == "feature"))
        if not payloads:
            self.statusBar().showMessage(
                "Select an entity, two entities, or a dimension, then type its value and press Enter.", 4500
            )
            return
        self._push_history("Edit sketch dimension")
        plan = None
        if len(entity_ids) == 2:
            from basicam.sketch_dimensions import Pick, infer_dimension, refine_plan

            feats = [self.sketch_workflow.get_feature(i) for i in entity_ids]
            if all(f is not None for f in feats):
                plan = infer_dimension([Pick(f.feature_id, f.kind) for f in feats])
                plan = refine_plan(plan, self._features_by_id()) if plan is not None else None
        if plan is not None and plan.kind in ("Angle", "PointLine"):
            # Same inference as Smart Dimension: two lines -> angle (parallel: distance), point + line.
            value = float(text) if plan.kind == "Angle" and _is_plain_number(text) else millimeters
            self._dim_plan = plan
            self._pending_dimension = {"plan": plan, "offset": [0.0, 0.0], "measured": None}
            ok = self._commit_dimension(str(value) if plan.kind == "Angle" else f"{millimeters}mm") is not None
        elif len(entity_ids) == 2:
            ok = self.sketch_workflow.set_pair_distance(entity_ids[0], entity_ids[1], millimeters, unit_text, sig_figs) is not None
        elif payloads[0][0] == "dim":
            _kind, feature_id, dim_id = payloads[0]
            feat = self.sketch_workflow.get_feature(feature_id)
            ok = self.sketch_workflow.update_dimension_value(feature_id, dim_id, millimeters)
            for dim in feat.dimensions if feat else []:
                if dim.dim_id == dim_id:
                    dim.unit_text, dim.sig_figs = unit_text, sig_figs
        else:
            ok = self.sketch_workflow.set_entity_dimension(entity_ids[0], millimeters, unit_text, sig_figs) is not None
            if not ok:
                feat = self.sketch_workflow.get_feature(entity_ids[0])
                if feat is not None and not self.sketch_workflow.can_edit(feat):
                    self.statusBar().showMessage("That entity belongs to another sketch; edit it inside its own sketch.", 5000)
        self._refresh_sketch_tree()
        self._refresh_scene(reset_camera=False)
        shown = millimeters / 25.4 if inches else millimeters
        unit = self.units.display.value
        if ok:
            self.dimension_input.clear()
            self.statusBar().showMessage(f"Dimension set to {shown:.4g} {unit} ({millimeters:.4g} mm).", 4000)
        else:
            self.sketch_error_banner.setText("That dimension caused a sketch error. Fix the value or click Revert.")
            self.sketch_error_banner.show()

    # --- Esc: back out one layer per press ------------------------------------------------
    def escape_layered(self) -> None:
        if getattr(self, "_pattern_mouse", None):
            self._pattern_mouse = None
            self.plotter.remove_actor("pattern-ghosts", render=True)
            self.statusBar().showMessage("Pattern canceled.", 2000)
            return
        if getattr(self, "_pattern_focus", None):
            self.close_pattern_positions()
            return
        if getattr(self, "_table_placing", None):
            self._cancel_table_placing()
            return
        if getattr(self, "drag_mode", "") == "part_move":
            self._cancel_part_drag()
            self.statusBar().showMessage("Move canceled.", 2000)
            return
        if getattr(self, "_pending_dimension", None) is not None or getattr(self, "_editing_dimension", None) is not None:
            self._reject_dimension_modify()
            return
        if getattr(self, "_dim_picks", None):
            self._cancel_dimension()
            self.statusBar().showMessage("Dimension canceled.", 2000)
            return
        if self._dimension_tool_active():
            self.smart_dimension_btn.setChecked(False)
            return
        if getattr(self, "_modify_mode", None):
            self._set_modify_mode(None)
            return
        if self.sketch_workflow.has_errors() and self._revert_sketch_errors():
            self.statusBar().showMessage("Sketch error reverted.", 3000)
            return
        if self.pending_sketch_points or self.sketch_chain.active:
            self.pending_sketch_points.clear()
            self._slot_from_line = None
            self.sketch_chain.reset()
            self._click_snaps.clear()
            self._typed_value = ""
            self._hide_sketch_readout()
            self._refresh_scene(reset_camera=False)
            self.statusBar().showMessage("Canceled the sketch entity in progress.", 2500)
            return
        if self._sketch_tool_active():
            group = self.sketch_tool_group
            group.setExclusive(False)
            group.checkedButton().setChecked(False)
            group.setExclusive(True)
            self._hide_sketch_readout()
            self.statusBar().showMessage("Left the drawing tool.", 2000)
            return
        if self.dimension_input.text():
            self.dimension_input.clear()
            self.plotter.interactor.setFocus()
            self.statusBar().showMessage("Dimension entry cleared.", 2000)
            return
        if self.feature_pick_active:
            self.feature_pick_active = False
            self.pick_feature_button.setChecked(False)
            self.pick_feature_button.setText("Pick sketch feature")
            self.statusBar().showMessage("Canceled picking.", 2000)
            return
        if self.measure_active:
            self.measure_active = False
            self.measure_points.clear()
            self.measure_result.setText("Select Measure, then pick two points")
            self._refresh_scene(reset_camera=False)
            self.statusBar().showMessage("Measurement canceled.", 2000)
            return
        if self.sketch_mode.isChecked():
            self.sketch_mode.setChecked(False)
            self.statusBar().showMessage("Finished sketch.", 2000)
            return
        if self.selected_cells or self.selected_features or self.selected_feature:
            self.selected_cells.clear()
            self.selected_features.clear()
            self.selected_feature = None
            self._refresh_scene(reset_camera=False)
            self.statusBar().showMessage("Selection cleared.", 2000)
            return
        focus = QApplication.focusWidget()
        if focus is not None and focus is not self.plotter.interactor:
            self.plotter.interactor.setFocus()
            return
        self.statusBar().showMessage("Nothing to cancel.", 1500)

    # --- sketch tool hotkeys -----------------------------------------------------------------
    def _sketch_hotkey(self, kind: str, variant: str | None = None) -> None:
        if not self.sketch_mode.isChecked():
            self.sketch_mode.setChecked(True)  # starts on the selected face, else the chosen plane
        self.cam_tabs.setCurrentIndex(0)
        self._select_sketch_tool(kind)
        if variant:
            position = self.sketch_variant.findText(variant)
            if position >= 0:
                self.sketch_variant.setCurrentIndex(position)

    # --- Notes tab ----------------------------------------------------------------------
    def _build_notes_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        layout.addWidget(self._section_label("NOTES · HOVER IN VIEW"))
        self.note_target = QComboBox()
        self.note_target.currentIndexChanged.connect(self._load_note_target)
        layout.addWidget(self.note_target)
        self.note_editor = QTextEdit()
        self.note_editor.setPlaceholderText("Add setup, inspection, or feature notes…")
        self.note_editor.setMinimumHeight(110)
        layout.addWidget(self.note_editor)
        save_note = QPushButton("Save note")
        save_note.clicked.connect(self.save_note)
        layout.addWidget(save_note)
        layout.addWidget(self._divider())
        layout.addWidget(self._section_label("NOTE TREE"))
        self.notes_list = QTreeWidget()
        self.notes_list.setHeaderLabels(["Target", "Note"])
        self.notes_list.setToolTip("Hover a note to highlight its target; double-click to select the target.")
        self.notes_list.setMouseTracking(True)
        self.notes_list.itemClicked.connect(self._on_note_item_clicked)
        self.notes_list.itemEntered.connect(self._on_note_item_hovered)
        self.notes_list.viewportEntered.connect(lambda: self._set_note_highlight(None))
        self.notes_list.itemDoubleClicked.connect(self._jump_to_note_target)
        layout.addWidget(self.notes_list, 1)
        return tab

    def _set_note_highlight(self, payload) -> None:
        new = {tuple(payload)} if payload else set()
        if new == self.highlight_feature_ids:
            return
        self.highlight_feature_ids = new
        self._draw_note_highlight()
        self._draw_sketch_entities()
        self.plotter.render()

    def _on_note_item_hovered(self, item, _column: int = 0) -> None:
        self._set_note_highlight(item.data(0, Qt.ItemDataRole.UserRole))

    def _draw_note_highlight(self) -> None:
        """Overlay the part/feature named by the hovered note (sketches are drawn in _draw_sketch_entities)."""
        self.plotter.remove_actor("note-highlight", render=False)
        for kind, index, feature_id in self.highlight_feature_ids:
            if kind not in {"part", "feature"} or not isinstance(index, int) or not 0 <= index < len(self.parts):
                continue
            mesh = self.parts[index].mesh
            if mesh is None or mesh.n_cells == 0:
                continue
            if kind == "feature" and "feature_id" in mesh.cell_data:
                cells = np.flatnonzero(mesh.cell_data["feature_id"] == feature_id)
            elif kind == "feature":
                cells = np.array([feature_id]) if 0 <= feature_id < mesh.n_cells else np.array([], dtype=int)
            else:
                cells = np.arange(mesh.n_cells)
            if cells.size == 0:
                continue
            overlay = mesh.extract_cells(cells)
            self.plotter.add_mesh(overlay, color=theme_color("highlight"), opacity=0.6, name="note-highlight", pickable=False)

    def _jump_to_note_target(self, item, _column: int = 0) -> None:
        payload = item.data(0, Qt.ItemDataRole.UserRole)
        if not payload:
            return
        kind, index, feature_id = payload
        if kind == "sketch":
            self.active_sketch_id = index
            self.cam_tabs.setCurrentIndex(0)
            self._refresh_sketch_tree()
            self._refresh_scene(reset_camera=False)
        elif kind == "feature" and isinstance(index, int) and 0 <= index < len(self.parts):
            self.selected_features = {(index, feature_id)}
            self.selected_feature = (index, feature_id)
            self.known_feature_targets.add((index, feature_id))
            self.operation_target = f"{self.parts[index].name} · Feature {feature_id + 1}"
            self._refresh_scene(reset_camera=False)
        elif kind == "part" and isinstance(index, int) and 0 <= index < len(self.parts):
            self.parts_list.setCurrentRow(index)
        self.statusBar().showMessage(f"Selected note target: {item.text(0)}", 4000)

    def _open_note_for(self, payload: tuple) -> None:
        """Show the Notes tab with the given target loaded in the editor."""
        self._refresh_note_targets()
        position = self.note_target.findData(payload)
        if position >= 0:
            self.note_target.setCurrentIndex(position)
        notes_index = next((i for i in range(self.cam_tabs.count()) if self.cam_tabs.tabText(i) == "Notes"), -1)
        if notes_index >= 0:
            self.cam_tabs.setCurrentIndex(notes_index)
        self.note_editor.setFocus()

    def _refresh_notes_list(self) -> None:
        if not hasattr(self, "notes_list"):
            return
        self.notes_list.clear()
        for index, part in enumerate(self.parts):
            if getattr(part, "note", ""):
                item = QTreeWidgetItem([f"Part · {part.name}", part.note.splitlines()[0][:80]])
                item.setData(0, Qt.ItemDataRole.UserRole, ("part", index, -1))
                self.notes_list.addTopLevelItem(item)
            for feature_id, note in sorted(getattr(part, "feature_notes", {}).items()):
                if note:
                    item = QTreeWidgetItem([f"Feature {feature_id + 1} · {part.name}", note.splitlines()[0][:80]])
                    item.setData(0, Qt.ItemDataRole.UserRole, ("feature", index, feature_id))
                    self.notes_list.addTopLevelItem(item)
        for feat in self.sketch_workflow.features:
            note = self.sketch_notes.get(feat.feature_id, "")
            if note:
                item = QTreeWidgetItem([f"Sketch · {feat.name}", note.splitlines()[0][:80]])
                item.setData(0, Qt.ItemDataRole.UserRole, ("sketch", feat.feature_id, -1))
                self.notes_list.addTopLevelItem(item)

    def _on_note_item_clicked(self, item, _column: int = 0) -> None:
        payload = item.data(0, Qt.ItemDataRole.UserRole)
        position = self.note_target.findData(payload)
        if position >= 0:
            self.note_target.setCurrentIndex(position)

    # --- Preview & G-code tab -----------------------------------------------------------
    def _build_preview_gcode_tab(self) -> QWidget:
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)
        layout.addWidget(self._section_label("PREVIEW CUTS"))
        for text, slot in (
            ("Show / refresh 3D toolpath preview", self.render_toolpath_preview),
            ("Clear 3D toolpath preview", self.clear_toolpath_preview),
            ("Play / pause simulation", self._on_toggle_sim_playback),
            ("Preview tool in scene", self.render_tool_preview),
        ):
            button = QPushButton(text)
            button.clicked.connect(slot)
            layout.addWidget(button)
        layout.addWidget(self._new_vm_checkbox())
        layout.addWidget(self._section_label("CYCLE TIME"))
        self.cycle_current_label = QLabel("Current operation: -")
        self.cycle_current_label.setWordWrap(True)
        self.cycle_current_label.setToolTip("Elapsed and remaining time of the operation at the run or preview position.")
        layout.addWidget(self.cycle_current_label)
        self.cycle_total_label = QLabel("Estimated total: generate or preview a program")
        self.cycle_total_label.setWordWrap(True)
        self.cycle_total_label.setToolTip(
            "Remaining distance / feed at the current speed multiplier; rapids at the machine rate; "
            "+2 min per tool change, +7 min per reposition."
        )
        layout.addWidget(self.cycle_total_label)
        self.cycle_timer = QTimer(self)
        self.cycle_timer.setInterval(1000)
        self.cycle_timer.timeout.connect(self._update_cycle_estimate)
        self.cycle_timer.start()
        layout.addWidget(self._divider())
        layout.addWidget(self._section_label("G-CODE"))
        checklist = QPushButton("G-code checklist…")
        checklist.clicked.connect(self.show_gcode_readiness)
        layout.addWidget(checklist)
        self.export_button = QPushButton("Generate G-code…")
        self.export_button.setObjectName("primaryButton")
        self.export_button.setEnabled(self._has_any_operations())
        self.export_button.clicked.connect(self.export_gcode)
        layout.addWidget(self.export_button)
        self.advanced_editor_button = QPushButton("Open in advanced editor")
        self.advanced_editor_button.setToolTip("Open the generated program in the Advanced G-code editor (gate required).")
        self.advanced_editor_button.clicked.connect(lambda: self.open_advanced_gcode())
        self.advanced_editor_button.setEnabled(self._advanced_gcode_allowed())
        layout.addWidget(self.advanced_editor_button)
        layout.addStretch(1)
        return tab

    def _build_operation_panel(self) -> QWidget:
        panel = self._panel()
        panel.setMinimumWidth(290)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 16, 14, 14)
        layout.setSpacing(11)
        layout.addWidget(self._section_label("NEW OPERATION"))
        self.operation_kind = QComboBox()
        self.operation_kind.addItems(["Rough", "Finish", "Pocket", "Profile", "Trace", "Drill", "Ream", "Tap", "Cut", "Engrave",
                                      "Face", "Rough turn", "Finish turn", "Groove", "Part off", "Center drill", "Thread"])
        layout.addWidget(self.operation_kind)
        side_row = QHBoxLayout()
        self.profile_side_label = QLabel("Profile side")
        self.profile_side = QComboBox()
        self.profile_side.addItems(["Outside", "Inside", "On"])
        self.profile_side.setToolTip("Outside or Inside: the tool runs beside the line by its radius; On: centered on it.")
        side_row.addWidget(self.profile_side_label)
        side_row.addWidget(self.profile_side, 1)
        layout.addLayout(side_row)
        self.peck_depth = QDoubleSpinBox()
        self.peck_depth.setRange(0.0, 100.0)
        self.peck_depth.setDecimals(3)
        self.peck_depth.setSuffix(" mm")
        self.peck_depth.setToolTip("Drill: depth of each peck before retracting to clear chips (about 1x the drill diameter).")
        self.peck_depth_label = QLabel("Peck depth")
        self.peck_toggle = QCheckBox("Peck drilling")
        self.peck_toggle.setToolTip("On: G83, retract after each peck to clear chips. Off: G81, one plunge to depth.")
        self.peck_toggle.toggled.connect(self._peck_toggled)
        peck_row = QHBoxLayout()
        peck_row.addWidget(self.peck_toggle)
        peck_row.addWidget(self.peck_depth_label)
        peck_row.addWidget(self.peck_depth, 1)
        layout.addLayout(peck_row)
        self.peck_depth.setEnabled(False)
        self.predrilled_box = QCheckBox("Hole already drilled / second operation")
        self.predrilled_box.setToolTip("Tap / ream without a drill operation on the same hole earlier in the stack.")
        layout.addWidget(self.predrilled_box)
        self.wrap_rotary = QCheckBox("Wrap on the rotary axis")
        self.wrap_rotary.setToolTip("Draw the sketch unwrapped (Y = distance around the stock); it is wrapped onto the round stock.")
        layout.addWidget(self.wrap_rotary)
        self.operation_kind_note = QLabel("")
        self.operation_kind_note.setObjectName("warningLabel")
        self.operation_kind_note.setVisible(False)
        layout.addWidget(self.operation_kind_note)
        self.operation_kind.currentTextChanged.connect(self._update_operation_kind_note)
        self.operation_kind.currentTextChanged.connect(self._update_contour_fields)
        self._update_contour_fields(self.operation_kind.currentText())
        self.target_label = QLabel("Target: Whole part")
        self.target_label.setObjectName("mutedText")
        self.target_label.setWordWrap(True)
        layout.addWidget(self.target_label)
        self.pick_feature_button = QPushButton("Pick sketch feature")
        self.pick_feature_button.setCheckable(True)
        self.pick_feature_button.clicked.connect(self.start_feature_pick)
        layout.addWidget(self.pick_feature_button)

        form = QFormLayout()
        self.operation_form = form
        form.setContentsMargins(0, 0, 0, 0)
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(8)
        self.tool_name = QComboBox()
        self.tool_name.setEditable(False)
        self._refresh_tool_combo()
        self.tool_name.currentIndexChanged.connect(self._apply_tool_to_operation)
        form.addRow("Tool Type", self.tool_name)
        self.tool_description = QLabel("")
        self.tool_description.setObjectName("mutedText")
        self.tool_description.setWordWrap(True)
        form.addRow("", self.tool_description)
        self.tool_preview_plotter = QtInteractor()
        self.tool_preview_plotter.set_background(theme_color("viewport_bg"))
        self.tool_preview_plotter.interactor.setFixedHeight(150)
        self.tool_preview_plotter.interactor.setToolTip("3D envelope of the selected inventory tool.")
        form.addRow("", self.tool_preview_plotter.interactor)
        self.tool_diameter = self._double_spin(6, 0.1, 100, 2)
        self.tool_diameter_label = QLabel("Diameter (mm)")
        form.addRow(self.tool_diameter_label, self.tool_diameter)
        self.spindle = self._int_spin(6000, 0, 60000)
        form.addRow("Spindle · rpm", self.spindle)
        self.manual_spindle_box = QCheckBox("Manual spindle speed")
        self.manual_spindle_box.toggled.connect(self._on_manual_spindle_toggled)
        form.addRow("", self.manual_spindle_box)
        self.recommended_rpm_label = QLabel("Recommended RPM: --")
        self.recommended_rpm_label.setObjectName("mutedText")
        self.recommended_rpm_label.setWordWrap(True)
        self.recommended_rpm_label.hide()
        form.addRow("", self.recommended_rpm_label)

        speed_row_widget = QWidget()
        speed_row = QHBoxLayout(speed_row_widget)
        speed_row.setContentsMargins(0, 0, 0, 0)
        self.speed_slider = QSlider(Qt.Orientation.Horizontal)
        self.speed_slider.setRange(-100, 100)
        self.speed_slider.setValue(multiplier_to_slider(1.0))
        self.speed_slider.valueChanged.connect(self._on_speed_slider_changed)
        speed_row.addWidget(self.speed_slider, 1)
        self.speed_factor_label = QLabel("1.00x")
        self.speed_factor_label.setFixedWidth(48)
        speed_row.addWidget(self.speed_factor_label)
        form.addRow("Speed/feed ×", speed_row_widget)


        self.feed = self._double_spin(450, 0.1, 50000, 1)
        form.addRow("Feed · mm/min", self.feed)
        self.finish_quality = QComboBox()
        self.finish_quality.addItems(["Draft", "Standard", "Fine"])
        self.finish_quality.setCurrentText("Standard")
        self.finish_quality.setToolTip("Sets the default overlap between passes.")
        self.finish_quality.currentTextChanged.connect(self._apply_default_overlap)
        form.addRow("Finish quality", self.finish_quality)
        self.overlap = self._double_spin(50, 0, 90, 0)
        self.overlap.setSuffix(" %")
        self.overlap.setToolTip(
            "Share of the tool diameter that each pass overlaps the previous one.\n"
            "Defaults: Draft 40%, Standard 50%, Fine 70%; hard materials +10% (lighter radial cut)."
        )
        self.overlap.valueChanged.connect(self._on_overlap_edited)
        form.addRow("Overlap", self.overlap)
        self.stepdown = self._double_spin(2, 0.01, 100, 2)
        form.addRow("Pass depth · mm", self.stepdown)
        self.depth = self._double_spin(8, 0.01, 1000, 2)
        form.addRow("End depth · mm", self.depth)

        self.tool_diameter.valueChanged.connect(self._apply_recommended_defaults)
        self.operation_kind.currentTextChanged.connect(self._apply_recommended_defaults)
        self.direction = QComboBox()
        self.direction.addItems(["Conventional", "Climb", "Climb finish only"])
        self.direction.setToolTip("Climb finish only: conventional roughing passes, then a climb finishing pass.")
        form.addRow("Cut direction", self.direction)
        layout.addLayout(form)

        entry_box = QGroupBox("Depth and entry")
        entry_form = QFormLayout(entry_box)
        self.first_pass_count = self._int_spin(0, 0, 20)
        self.first_pass_count.setToolTip("Light passes that even the face before roughing starts.")
        entry_form.addRow("First passes", self.first_pass_count)
        self.first_pass_depth = self._double_spin(0.5, 0.01, 50, 3)
        entry_form.addRow("First pass depth · mm", self.first_pass_depth)
        self.final_pass_depth = self._double_spin(0.0, 0.0, 50, 3)
        self.final_pass_depth.setToolTip("Depth of the last, finishing pass; 0 for none.")
        entry_form.addRow("Final pass depth · mm", self.final_pass_depth)
        self.ramp_mode = QComboBox()
        self.ramp_mode.addItems(["Plunge", "Angle", "Length"])
        self.ramp_mode.setToolTip("How the tool enters each layer: straight down, or ramping along the path.")
        entry_form.addRow("Entry", self.ramp_mode)
        self.ramp_angle = self._double_spin(3.0, 0.5, 45.0, 2)
        entry_form.addRow("Ramp angle · °", self.ramp_angle)
        self.ramp_length = self._double_spin(10.0, 0.1, 500.0, 2)
        entry_form.addRow("Ramp length · mm", self.ramp_length)
        self.lead_in = self._double_spin(0.0, 0.0, 100.0, 2)
        entry_form.addRow("Lead-in · mm", self.lead_in)
        self.lead_out = self._double_spin(0.0, 0.0, 100.0, 2)
        entry_form.addRow("Lead-out · mm", self.lead_out)
        self.approach_clearance = self._double_spin(1.0, 0.0, 50.0, 2)
        self.approach_clearance.setToolTip("Down at the approach feed to this height above the material, then at the plunge feed.")
        entry_form.addRow("Approach clearance · mm", self.approach_clearance)
        self.approach_feed = self._double_spin(0.0, 0.0, 20000.0, 0)
        self.approach_feed.setSpecialValueText("Machine default")
        self.approach_feed.setToolTip("Feed down to the clearance height (0 = the machine's max Z rate).")
        entry_form.addRow("Approach feed · mm/min", self.approach_feed)
        self.overtravel = self._double_spin(0.0, 0.0, 100.0, 2)
        self.overtravel.setToolTip("Run on past the end of the path so the tool fully clears the edge before Z lifts.")
        entry_form.addRow("Overtravel · mm", self.overtravel)
        entry_defaults = QPushButton("Defaults from material")
        entry_defaults.setToolTip("Fill these from the stock material, finish quality and tool diameter.")
        entry_defaults.clicked.connect(self._apply_entry_defaults)
        entry_form.addRow(entry_defaults)
        layout.addWidget(entry_box)
        trace_btn = QPushButton("Assign tool...")
        trace_btn.setToolTip("Pick a tool for the selected face or surface: a toolpath sketch is generated outside the surface (rough, then 3-axis finish).")
        trace_btn.clicked.connect(lambda: self.assign_tool_to_surface())
        layout.addWidget(trace_btn)

        add_operation = QPushButton("Add operation to stack")
        add_operation.setObjectName("primaryButton")
        add_operation.setToolTip("Add an operation with these settings to the active setup.")
        add_operation.clicked.connect(self.add_operation)
        op_buttons = QHBoxLayout()
        op_buttons.addWidget(add_operation, 1)
        duplicate_operation = QPushButton("Duplicate")
        duplicate_operation.setToolTip("Copy the selected operation (or the last one) to the end of its setup.")
        duplicate_operation.clicked.connect(self.duplicate_operation)
        op_buttons.addWidget(duplicate_operation)
        assign_many = QPushButton("Assign to selection")
        assign_many.setToolTip("Copy the selected operation once for every selected feature or sketch.")
        assign_many.clicked.connect(self.assign_operation_to_selection)
        op_buttons.addWidget(assign_many)
        layout.addLayout(op_buttons)
        layout.addWidget(self._divider())
        layout.addWidget(self._divider())
        setup_header = QHBoxLayout()
        setup_header.addWidget(self._section_label("SETUPS & OPERATION STACK"))
        add_setup_btn = QPushButton("+ New setup")
        add_setup_btn.clicked.connect(self._add_new_setup)
        setup_header.addWidget(add_setup_btn)
        layout.addLayout(setup_header)

        setup_meta_row = QHBoxLayout()
        self.setup_orientation_combo = QComboBox()
        self.setup_orientation_combo.addItems(
            ["Top (+Z)", "Bottom (-Z)", "Front (-Y)", "Back (+Y)", "Left (-X)", "Right (+X)", "Custom face"]
        )
        self.setup_orientation_combo.currentTextChanged.connect(self._on_setup_orientation_changed)
        setup_meta_row.addWidget(self.setup_orientation_combo, 1)

        use_picked_btn = QPushButton("From selection")
        use_picked_btn.setToolTip("Set active setup orientation & origin from selected face/feature")
        use_picked_btn.clicked.connect(self._apply_selection_to_active_setup)
        setup_meta_row.addWidget(use_picked_btn)
        layout.addLayout(setup_meta_row)
        layout.addWidget(self._section_label("OPERATION STACK"))

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        stack_contents = OperationDropArea(self._drop_operation)
        stack_contents.setToolTip("Drag an operation card onto another position to reorder the stack.")
        self.operation_stack_area = stack_contents
        self.operation_stack = QVBoxLayout(stack_contents)
        self.operation_stack.setContentsMargins(0, 0, 0, 0)
        self.operation_stack.setSpacing(6)
        self.stack_empty = QLabel("No operations yet")
        self.stack_empty.setObjectName("mutedText")
        self.stack_empty.setWordWrap(True)
        self.operation_stack.addWidget(self.stack_empty)
        self.warning_label = QLabel("")
        self.warning_label.setObjectName("warningText")
        self.warning_label.setWordWrap(True)
        self.operation_stack.addWidget(self.warning_label)
        self.operation_stack.addStretch(1)
        scroll.setWidget(stack_contents)
        layout.addWidget(scroll, 1)

        self._apply_tool_to_operation(self.tool_name.currentIndex())
        self._update_operation_form_visibility()
        return panel

    def open_part(self) -> None:
        target = self._open_target("part", "the part")
        if target is None:
            return
        if target == "tab":
            self._new_workflow_tab(lambda tab: tab.open_part())
            return
        if target == "instance":
            self.import_as_new_instance()
            return
        paths = self._choose_part_paths("Open part(s) in new workspace")
        if paths:
            self._load_part_paths(paths, replace_workspace=True)

    def import_part(self) -> None:
        target = self._open_target("part", "the part")
        if target is None:
            return
        if target == "tab":
            self._new_workflow_tab(lambda tab: tab.import_part())
            return
        if target == "instance":
            self.import_as_new_instance()
            return
        paths = self._choose_part_paths("Import part(s) into current workspace")
        if paths:
            self._load_part_paths(paths, replace_workspace=False)

    def _choose_part_paths(self, title: str) -> list[str]:
        extensions = " ".join(f"*{suffix}" for suffix in sorted(SUPPORTED_SUFFIXES))
        paths, _ = QFileDialog.getOpenFileNames(
            self, title, start_dir(self.settings, "part"), f"Supported now ({extensions});;All files (*.*)"
        )
        if paths:
            remember_dir(self.settings, "part", paths[0])
        return list(paths)

    def _choose_part_path(self, title: str) -> str:
        extensions = " ".join(f"*{suffix}" for suffix in sorted(SUPPORTED_SUFFIXES))
        path, _ = QFileDialog.getOpenFileName(
            self,
            title,
            start_dir(self.settings, "part"),
            f"Supported now ({extensions});;All files (*.*)",
        )
        remember_dir(self.settings, "part", path)
        return path

    def _load_part_path(self, path: str, replace_workspace: bool) -> None:
        self._load_part_paths([path], replace_workspace)

    def _part_gap_mm(self) -> float:
        try:
            return max(0.0, float(self.settings.value("import/part_gap_mm", 10.0)))
        except (TypeError, ValueError):
            return 10.0

    def _place_new_geometry(self, geometry, part_name: str):
        """First part: bounding-box corner at 0,0,0. Later parts: beside the existing parts (+X)."""
        others = [
            p for p in self.parts
            if p.role is not PartRole.STOCK and p.mesh is not None and p.mesh.n_points > 0
        ]
        if not others:
            placed = place_at_origin(geometry)
            where = "with its bounding-box corner at 0,0,0"
        else:
            corner = geometry_min_corner(geometry)
            max_x = max(float(p.mesh.bounds[1]) for p in others)
            placed = offset_geometry(
                geometry, (max_x + self._part_gap_mm() - corner[0], -corner[1], -corner[2])
            )
            where = "beside the existing parts"
        if any(abs(value) > 1e-9 for value in placed.placement_offset):
            unit = self.units.display.value
            moved = ", ".join(format_length(value, unit) for value in placed.placement_offset)
            self.terminal_core.log("info", f"Placed {part_name} {where} (moved {moved}).")
        return placed

    def _load_part_paths(self, paths: list[str], replace_workspace: bool) -> list:
        """Import one or more parts. Several parts: ask about material and thickness afterwards."""
        with self._scene_held():  # v11 Block 4: one scene rebuild when everything is in place
            return self._import_parts(paths, replace_workspace)

    def _import_parts(self, paths: list[str], replace_workspace: bool) -> list:
        paths = [str(p) for p in paths if p]
        if not paths:
            return []
        default_name = Path(paths[0]).stem if len(paths) == 1 else f"{len(paths)} parts"
        meta = self._prompt_import_metadata(default_name, replace_workspace)
        if meta is None:
            return []
        job_name, part_name, material_name, keep_file_coordinates = meta
        self.project_name_label.setText(job_name)
        self.settings.setValue("job/name", job_name)
        if self.stock_material.findText(material_name) >= 0:
            self.stock_material.setCurrentText(material_name)
        unit_factor = 25.4 if self.units.imported_as is LengthUnit.INCHES else 1.0
        loaded = []
        sizes = [max(Path(p).stat().st_size, 1) if Path(p).exists() else 1 for p in paths]
        for number, path in enumerate(paths):
            span = (sum(sizes[:number]) / sum(sizes), sum(sizes[:number + 1]) / sum(sizes))
            try:
                loaded.append((path, load_with_progress(path, unit_factor, self, span=span)))
            except ImportCancelled:
                self.statusBar().showMessage("Import canceled.", 4000)
                return []
            except Exception as error:
                self._critical_box(self, "Import failed", f"{Path(path).name}: {error}")
        if not loaded:
            return []
        self._push_history(f"Import {part_name}")
        if replace_workspace:
            self._reset_workspace()
        new_parts = []
        unsupported: list[str] = []
        first_parts = not any(p.role is not PartRole.STOCK and p.mesh is not None and p.mesh.n_points for p in self.parts)
        for path, geometry in loaded:
            name = part_name if len(loaded) == 1 else Path(path).stem
            if not keep_file_coordinates:
                geometry = self._place_new_geometry(geometry, name)
            part = PartModel(
                name,
                geometry.mesh,
                Path(path),
                imported=True,
                brep_shape=geometry.brep_shape,
                solid_shape=geometry.solid_shape,
                edge_mesh=geometry.edge_mesh,
                solid_conversion_message=geometry.solid_conversion_message,
                native_brep=geometry.native_brep,
                role=PartRole.TARGET,
            )
            part.material = material_name
            part.placement_offset = tuple(float(v) for v in getattr(geometry, "placement_offset", (0.0, 0.0, 0.0)))
            part.kept_file_coordinates = bool(keep_file_coordinates)
            self.parts.append(part)
            new_parts.append(part)
            unsupported.extend(getattr(geometry, "unsupported", None) or [])
        if first_parts and not keep_file_coordinates:
            self._set_part_zero_on_import(new_parts)
        if len(new_parts) > 1:
            self._ask_part_materials(new_parts, material_name)
        for part in new_parts:
            self._check_bed_fit(part)
        self._refresh_parts()
        self.parts_list.setCurrentRow(len(self.parts) - 1)
        self._refresh_note_targets()
        self._refresh_scene()
        if len(loaded) == 1:
            geometry = loaded[0][1]
            status = f"Imported {Path(loaded[0][0]).name} as {geometry.geometry_type.lower()}"
            if geometry.solid_conversion_message:
                status += f" · {geometry.solid_conversion_message}"
        else:
            status = f"Imported {len(loaded)} parts"
        self.statusBar().showMessage(status, 8000)
        if unsupported:
            message = "Not imported (unsupported entities): " + ", ".join(sorted(set(unsupported)))
            self.terminal_core.log("warning", message)
            QMessageBox.information(self, "Some entities were not imported", message)
        if len(new_parts) > 1:
            self._offer_nesting(new_parts)
        return new_parts

    def _ask_part_zero(self, bounds) -> str:
        """The five-point dialog; Cancel keeps the suggested point."""
        last = str(self.settings.value("import/part_zero", DEFAULT_PART_ZERO) or DEFAULT_PART_ZERO)
        unit = self.units.display.value
        size = tuple(format_length(bounds[2 * i + 1] - bounds[2 * i], unit) for i in (0, 1))
        dialog = PartZeroDialog(size, self._part_zero_wcs(), self._sheet_top_at_z0(), last, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return last if last in PART_ZERO_CHOICES else DEFAULT_PART_ZERO
        self.settings.setValue("import/part_zero", dialog.choice())
        return dialog.choice()

    def _set_part_zero_on_import(self, parts: list) -> None:
        """Put the chosen point of the first parts' bounding box at part zero, and plan where that is on the
        machine for the active work offset. A work offset reported by a controller is never changed here."""
        from basicam.importers import ImportedGeometry, offset_geometry

        bounds = bounds_union([p.mesh.bounds for p in parts if p.mesh is not None and p.mesh.n_points])
        if bounds is None:
            return
        choice, top = self._ask_part_zero(bounds), self._sheet_top_at_z0()
        point = part_zero_point(bounds, choice, top)
        for part in parts:
            moved = offset_geometry(ImportedGeometry(part.mesh, part.brep_shape, part.solid_shape, part.edge_mesh,
                                                     placement_offset=part.placement_offset), tuple(-v for v in point))
            part.mesh, part.edge_mesh = moved.mesh, moved.edge_mesh
            part.brep_shape, part.solid_shape = moved.brep_shape, moved.solid_shape
            part.placement_offset = moved.placement_offset
        size = [bounds[2 * i + 1] - bounds[2 * i] for i in range(3)]
        corner = planned_corner(size, getattr(self, "current_machine", None), self._table_spec())
        label = f"{PART_ZERO_CHOICES[choice][0].lower()}, {'top' if top else 'bottom'} face"
        self.active_setup.part_zero_mpos = tuple(float(corner[i] + point[i] - bounds[2 * i]) for i in range(3))
        self.active_setup.part_zero_note = f"{label} of the part"
        self.active_setup.part_zero_planned = True
        self.terminal_core.log("info", f"Part zero ({self._part_zero_wcs()}): {label} of the part.")

    def _ask_part_materials(self, parts: list, default_material: str) -> None:
        names = [p.name for p in parts]
        materials = self.material_store.names()
        shared = SharedMaterialDialog(names, materials, default_material, self, library=self.material_store.list())
        if shared.exec() != QDialog.DialogCode.Accepted:
            return
        if shared.same:
            for part in parts:
                part.material = shared.material.currentText()
                part.thickness_mm = float(shared.thickness.value())
            return
        table = PartMaterialsDialog(names, materials, default_material, self, library=self.material_store.list())
        if table.exec() != QDialog.DialogCode.Accepted:
            return
        for part, values in zip(parts, table.values()):
            part.material = values["material"]
            part.thickness_mm = values["thickness_mm"]
            part.quantity = values["quantity"]
            part.allow_rotation = values["allow_rotation"]

    def _offer_nesting(self, parts: list) -> None:
        """Offer "Nest on stock now" once nesting exists (roadmap Block 16)."""
        nest = getattr(self, "nest_parts", None)
        if nest is None:
            return
        reply = QMessageBox.question(
            self, "Nest parts", "Nest the opened parts on the stock now?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.nest_parts_with_dialog(parts)

    def export_part(self) -> None:
        """Export the selected part, or every part, as STL or STEP; anything not exported is listed."""
        if not self.parts:
            QMessageBox.information(self, "Export part", "There is nothing to export.")
            return
        row = self.parts_list.currentRow()
        targets = [self.parts[row]] if 0 <= row < len(self.parts) else list(self.parts)
        name = targets[0].name if len(targets) == 1 else "workspace"
        path, _ = QFileDialog.getSaveFileName(self, "Export part", start_dir(self.settings, "export_part", f"{name}.step"),
                                              "STEP (*.step *.stp);;STL (*.stl)")
        if not path:
            return
        remember_dir(self.settings, "export_part", path)
        try:
            saved, skipped = export_parts(targets, path)
        except Exception as error:
            self._critical_box(self, "Export failed", str(error))
            return
        self.terminal_core.log("info", f"Exported {len(targets) - len(skipped)} part(s) to {saved}")
        if skipped:
            message = "Not exported:\n" + "\n".join(skipped)
            self.terminal_core.log("warning", message.replace("\n", "; "))
            QMessageBox.information(self, "Export part", message)
        else:
            self.statusBar().showMessage(f"Exported {saved.name}", 5000)

    def _reset_workspace(self) -> None:
        self.parts.clear()
        self.stock_part = None
        self.stock_mesh = None
        self.stock_imported = False
        self.setups = [
            MachiningSetup(name="Setup 1", orientation="Top (+Z)", color=SETUP_PALETTE[0])
        ]
        self.active_setup_index = 0
        self.sketch_workflow = SketchWorkflowManager()
        self.sketch_entities.clear()
        self.pending_sketch_points.clear()
        self.active_sketch_id = None
        self.dragging_sketch = None
        if hasattr(self, "sketch_tree"):
            self._refresh_sketch_tree()
        self.stock_mesh = None
        self.stock_part = None
        self.stock_imported = False
        self.stock_note = ""
        self.dataset_part_indexes.clear()
        self.stock_dataset_keys.clear()
        self.selected_cells.clear()
        self.selected_features.clear()
        self.selected_feature = None
        self.known_feature_targets.clear()
        self.operation_target = "Whole part"
        self.target_label.setText("Target: Whole part")
        self.stock_status.setText("No stock geometry")
        self.generate_action.setEnabled(False)
        self.export_button.setEnabled(False)
        self._refresh_parts()
        self._refresh_note_targets()
        self._refresh_operation_stack()
        self._refresh_scene(reset_camera=False)

    def open_stock(self) -> None:
        target = self._open_target("stock", "the stock")
        if target is None:
            return
        if target == "tab":
            self._new_workflow_tab(lambda tab: tab.open_stock())
            return
        extensions = " ".join(f"*{suffix}" for suffix in sorted(SUPPORTED_SUFFIXES))
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Import stock geometry",
            start_dir(self.settings, "stock"),
            f"Supported formats ({extensions});;All files (*.*)",
        )
        remember_dir(self.settings, "stock", path)
        if not path:
            return
        scale = 25.4 if self.units.imported_as is LengthUnit.INCHES else 1.0
        try:
            geometry = load_with_progress(path, scale, self, "Importing stock")
        except Exception as error:
            self._critical_box(self, "Stock import failed", str(error))
            return
        part_name = Path(path).name
        target = self._billet_target(geometry.mesh.bounds)
        geometry = self._place_billet(geometry, target)
        self._set_stock_geometry(
            part_name,
            geometry.mesh,
            Path(path),
            imported=True,
            brep_shape=geometry.brep_shape,
            solid_shape=geometry.solid_shape,
            edge_mesh=geometry.edge_mesh,
            native_brep=geometry.native_brep,
            conversion_message=geometry.solid_conversion_message,
        )
        self.stock_part.stock_for = target.name if target is not None else ""
        self._refresh_billet_assignment()

    def create_stock_box(self) -> None:
        """Add stock block(s) that fully bound the target part(s); never replaces a part.

        If some (but not all) parts are selected, one box bounds that selection. If nothing or
        everything is selected, each part gets its own box.
        """
        targets = [
            (i, p) for i, p in enumerate(self.parts)
            if p.role is not PartRole.STOCK and p.mesh is not None and p.mesh.n_cells > 0
        ]
        if not targets:
            QMessageBox.information(self, "Create box", "Import a part first, then create its stock box.")
            return
        selected = set(self._selected_part_indexes()) | set(self.selected_cells.keys())
        chosen = [(i, p) for i, p in targets if i in selected]
        if not chosen or len(chosen) == len(targets):
            groups = [[(i, p)] for i, p in targets]
        else:
            groups = [chosen]

        self._push_history("Create stock box")
        # Drop stock boxes made earlier so repeated clicks do not stack duplicates.
        self.parts = [
            p for p in self.parts
            if not (p.role is PartRole.STOCK and not p.imported and p.name.startswith("Stock ·"))
        ]
        material = self.stock_material.currentText() if hasattr(self.stock_material, "currentText") else ""
        first_box = None
        for group in groups:
            bounds = np.array([part.mesh.bounds for _, part in group], dtype=float)
            xmin, ymin, zmin = bounds[:, 0::2].min(axis=0)
            xmax, ymax, zmax = bounds[:, 1::2].max(axis=0)
            box = pv.Cube(
                center=((xmin + xmax) / 2, (ymin + ymax) / 2, (zmin + zmax) / 2),
                x_length=max(xmax - xmin, 1e-3),
                y_length=max(ymax - ymin, 1e-3),
                z_length=max(zmax - zmin, 1e-3),
            )
            label = group[0][1].name if len(group) == 1 else f"{len(group)} parts"
            stock = PartModel(f"Stock · {label}", box)
            stock.role = PartRole.STOCK
            stock.imported = False
            self.parts.append(stock)
            if first_box is None:
                first_box = stock
        self.stock_part = first_box
        self.stock_mesh = first_box.mesh
        self.stock_imported = False
        sx, sy, sz = (first_box.mesh.bounds[1] - first_box.mesh.bounds[0],
                      first_box.mesh.bounds[3] - first_box.mesh.bounds[2],
                      first_box.mesh.bounds[5] - first_box.mesh.bounds[4])
        for axis, value in zip("XYZ", (sx, sy, sz)):
            self.stock_dimensions[axis].setValue(float(value))
        self.stock_status.setText(
            f"{len(groups)} stock box(es) · {material}".rstrip(" ·")
        )
        self.stock_spec = None
        self._refresh_stock_kind_label()
        self._refresh_parts()
        self._refresh_note_targets()
        self._refresh_scene()

    def _refresh_stock_kind_label(self) -> None:
        spec = getattr(self, "stock_spec", None)
        if spec is None:
            self.stock_kind_label.setText("Stock type: block (from part bounds)")
            return
        unit = self.units.display.value
        sx, sy, sz = spec.size()
        if spec.kind in ("bar", "tube"):
            text = f"Stock type: {spec.kind} · Ø{format_length(spec.diameter, unit)} × {format_length(spec.length, unit)}"
            if spec.kind == "bar":
                text += f" · {spec.bar_shape}"
            else:
                text += f" · wall {format_length(spec.wall, unit)}"
        else:
            text = (
                f"Stock type: {spec.kind} · {format_length(sx, unit)} × {format_length(sy, unit)}"
                f" × {format_length(sz, unit)}"
            )
        self.stock_kind_label.setText(text + f" · {spec.material}")

    def _sheet_top_at_z0(self) -> bool:
        return bool(self.settings.value("stock/sheet_top_at_z0", False, type=bool))

    def define_stock(self) -> None:
        """Stock dialog: block, sheet / plate, bar or tube."""
        spec = self.stock_spec
        if spec is None:
            dims = self._stock_dims_mm()
            spec = StockSpec(
                kind="block", length=dims["X"], width=dims["Y"], thickness=dims["Z"],
                material=self.stock_material.currentText(),
            )
        dialog = StockDialog(spec, self.material_store.names(), self, library=self.material_store.list())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.apply_stock_spec(dialog.spec())

    def apply_stock_spec(self, spec: StockSpec) -> None:
        QTimer.singleShot(0, self, self._apply_machine_visibility)  # sheet / plate stock shows nesting
        spec.top_at_z0 = self._sheet_top_at_z0()
        mesh = build_stock_mesh(spec)
        self._set_stock_geometry(f"Stock · {spec.kind}", mesh, None, imported=False)
        self.stock_spec = spec
        for axis, value in zip("XYZ", spec.size()):
            self.stock_dimensions[axis].setValue(float(value))
        if self.stock_material.findText(spec.material) >= 0:
            self.stock_material.setCurrentText(spec.material)
        self.stock_status.setText(f"Stock · {spec.kind}")
        self._refresh_stock_kind_label()
        if spec.is_flat and self.current_machine is not None:
            sx, sy, _sz = spec.size()
            axes = [a for a in fit_report((sx, sy, 0.0), self.current_machine) if a in ("X", "Y")]
            if axes:
                message = (
                    f"The {spec.kind} is larger than the work area of {self.current_machine.name} in "
                    f"{', '.join(axes)}. Only the part inside the work area can be cut; reposition the "
                    f"{spec.kind} for the rest."
                )
                self.terminal_core.log("warning", message)
                self.statusBar().showMessage(message, 8000)

    # ------------------------------------------------------------ billet assignment (v7 Block 3)
    def _target_parts(self) -> list:
        return [p for p in self.parts if p.role is not PartRole.STOCK and p.mesh is not None and p.mesh.n_points]

    def _billet_target(self, raw_bounds):
        """The part a newly imported billet belongs to: the selected part, else the part its file
        coordinates overlap most (compared in the part's own file coordinates), else the last imported."""
        targets = self._target_parts()
        if not targets:
            return None
        row = self.parts_list.currentRow() if hasattr(self, "parts_list") else -1
        if 0 <= row < len(self.parts) and self.parts[row] in targets:
            return self.parts[row]
        raw = np.asarray(raw_bounds, dtype=float)

        def overlap(part) -> float:
            b = np.asarray(part.mesh.bounds, dtype=float) - np.repeat(np.asarray(part.placement_offset, dtype=float), 2)
            sizes = [max(0.0, min(raw[2 * i + 1], b[2 * i + 1]) - max(raw[2 * i], b[2 * i])) for i in range(3)]
            return sizes[0] * sizes[1] * max(sizes[2], 1e-9)

        best = max(targets, key=overlap)
        return best if overlap(best) > 0 else targets[-1]

    def _place_billet(self, geometry, target):
        """Same coordinates as its part (the part's import move is applied to the billet too); if they still
        do not overlap, the billet goes around the part: part centred in X / Y, tops flush."""
        if target is None or getattr(target, "kept_file_coordinates", False):
            return geometry
        offset = tuple(float(v) for v in getattr(target, "placement_offset", (0.0, 0.0, 0.0)))
        if any(abs(v) > 1e-9 for v in offset):
            geometry = offset_geometry(geometry, offset)
        billet = np.asarray(geometry.mesh.bounds, dtype=float)
        part = np.asarray(target.mesh.bounds, dtype=float)
        overlaps = all(min(billet[2 * i + 1], part[2 * i + 1]) - max(billet[2 * i], part[2 * i]) > 1e-6 for i in range(3))
        if not overlaps:
            shift = ((part[0] + part[1]) / 2 - (billet[0] + billet[1]) / 2,
                     (part[2] + part[3]) / 2 - (billet[2] + billet[3]) / 2,
                     part[5] - billet[5])
            geometry = offset_geometry(geometry, shift)
            self.terminal_core.log("info", f"Billet placed around {target.name}: centered in X / Y, tops flush "
                                           f"(moved {shift[0]:.3f}, {shift[1]:.3f}, {shift[2]:.3f} mm).")
        else:
            self.terminal_core.log("info", f"Billet assigned to {target.name} in the same coordinates.")
        return geometry

    def _refresh_billet_assignment(self) -> None:
        combo = getattr(self, "billet_target_combo", None)
        if combo is None:
            return
        stock = self.stock_part
        combo.blockSignals(True)
        combo.clear()
        combo.addItem("(none)", "")
        for part in self._target_parts():
            combo.addItem(part.name, part.name)
        current = getattr(stock, "stock_for", "") if stock is not None else ""
        index = combo.findData(current)
        combo.setCurrentIndex(index if index >= 0 else 0)
        gate_control(combo, stock is not None, "Assign stock to the part first.")
        combo.blockSignals(False)

    def _billet_target_changed(self, _index: int) -> None:
        if self.stock_part is None:
            return
        self._push_history("Assign billet")
        self.stock_part.stock_for = str(self.billet_target_combo.currentData() or "")

    def _assigned_billet(self, part):
        stock = self.stock_part
        if stock is not None and part is not stock and getattr(stock, "stock_for", "") == part.name:
            return stock
        return None

    def _set_stock_geometry(
        self,
        name: str,
        mesh: pv.PolyData,
        source_path: Path | None,
        *,
        imported: bool,
        brep_shape: object | None = None,
        solid_shape: object | None = None,
        edge_mesh: pv.PolyData | None = None,
        native_brep: bool = False,
        conversion_message: str = "",
    ) -> None:
        self._push_history("Set stock")
        if self.stock_part is None:
            self.stock_part = PartModel(name, mesh)
            self.parts.append(self.stock_part)
        self.stock_part.name = name
        self.stock_part.mesh = mesh
        self.stock_part.source_path = source_path
        self.stock_part.imported = imported
        self.stock_part.brep_shape = brep_shape
        self.stock_part.solid_shape = solid_shape
        self.stock_part.edge_mesh = edge_mesh
        self.stock_part.native_brep = native_brep
        self.stock_part.solid_conversion_message = conversion_message
        self.stock_part.role = PartRole.STOCK
        self.stock_mesh = mesh
        self.stock_imported = imported
        self._refresh_parts()
        self._refresh_note_targets()
        self._refresh_scene()

    def _refresh_parts(self) -> None:
        self._refresh_billet_assignment()
        if hasattr(self, "table_items_list"):
            self._refresh_table_items()  # v8 Block 7: the part / fixture pickers
        current_row = self.parts_list.currentRow()
        self.parts_list.blockSignals(True)
        self.parts_list.clear()
        for index, part in enumerate(self.parts):
            item = QListWidgetItem(f"{part.role.value}  ·  {part.geometry_type}  ·  {part.name}")
            item.setData(Qt.ItemDataRole.UserRole, index)
            tooltip = f"{part.name}\nType: {part.geometry_type}"
            if part.solid_conversion_message:
                tooltip += f"\n{part.solid_conversion_message}"
            item.setToolTip(tooltip)
            self.parts_list.addItem(item)
        if self.parts:
            self.parts_list.setCurrentRow(min(max(current_row, 0), len(self.parts) - 1))
        self.parts_list.blockSignals(False)
        if self.parts:
            self._select_part_row(self.parts_list.currentRow())

    def _select_part_row(self, row: int) -> None:
        if 0 <= row < len(self.parts):
            self._select_whole_object(row)

    def _show_parts_context_menu(self, position: QPoint) -> None:
        item = self.parts_list.itemAt(position)
        if item is None:
            return
        self.parts_list.setCurrentItem(item)
        menu = QMenu(self.parts_list)
        select_action = menu.addAction("Select whole object")
        delete_action = menu.addAction("Delete object")
        role_menu = menu.addMenu("Set role")
        role_actions = {role_menu.addAction(role.value): role for role in PartRole}
        selected_action = menu.exec(self.parts_list.mapToGlobal(position))
        if selected_action == select_action:
            self._select_whole_object(self.parts_list.row(item))
        elif selected_action == delete_action:
            self.delete_selected_part()
        elif selected_action in role_actions:
            self._set_part_role(self.parts_list.row(item), role_actions[selected_action])

    def _set_part_role(self, part_index: int, role: PartRole) -> None:
        if not 0 <= part_index < len(self.parts):
            return
        part = self.parts[part_index]
        if role is PartRole.STOCK:
            if self.stock_part is not None and self.stock_part is not part:
                self.stock_part.role = PartRole.TARGET
            self.stock_part = part
            self.stock_mesh = part.mesh
            self.stock_imported = part.imported
            self.stock_status.setText(f"Stock · {part.name}")
        elif self.stock_part is part:
            self.stock_part = None
            self.stock_mesh = None
            self.stock_imported = False
            self.stock_status.setText("No stock geometry")
        part.role = role
        self._refresh_parts()
        self._refresh_scene(reset_camera=False)
        self.statusBar().showMessage(f"{part.name} role set to {role.value}", 4000)

    def _select_whole_object(self, part_index: int) -> None:
        if not 0 <= part_index < len(self.parts):
            return
        part = self.parts[part_index]
        self.selected_cells = {part_index: set(range(part.mesh.n_cells))}
        self.selected_feature = None
        self.selected_features.clear()
        self.operation_target = f"{part.name} · Whole object"
        self.target_label.setText(f"Target: {self.operation_target}")
        note_data = ("part", part_index, -1)
        note_index = self.note_target.findData(note_data)
        if note_index >= 0:
            self.note_target.setCurrentIndex(note_index)
        self.statusBar().showMessage(f"Selected whole object: {part.name}", 3000)
        self._refresh_scene(reset_camera=False)

    def delete_selected_part(self) -> None:
        index = self.parts_list.currentRow()
        if not 0 <= index < len(self.parts):
            return
        removed = self.parts.pop(index)
        dangling = mark_part_deleted(self.sketch_workflow.relations, index)
        if dangling:
            self.terminal_core.log(
                "warning",
                f"{dangling} sketch reference(s) to {removed.name} are now dangling; "
                "re-pick a vertex or edge in the Relations panel, or undo.",
            )
            self._solve_sketches()
        if removed is self.stock_part:
            self.stock_part = None
            self.stock_mesh = None
            self.stock_imported = False
            self.stock_status.setText("No stock geometry")
        removed_operation_count = sum(
            operation.target.startswith(f"{removed.name} ·") for operation in self.operations
        )
        for setup in self.setups:
            setup.operations = [
                operation
                for operation in setup.operations
                if not operation.target.startswith(f"{removed.name} ·")
            ]
            for op_num, operation in enumerate(setup.operations, start=1):
                operation.name = f"{op_num:02d} · {operation.kind}"
        self.known_feature_targets = {
            (part_index - 1 if part_index > index else part_index, feature_id)
            for part_index, feature_id in self.known_feature_targets
            if part_index != index
        }
        self.selected_cells = {
            (part_index - 1 if part_index > index else part_index): cells
            for part_index, cells in self.selected_cells.items()
            if part_index != index
        }
        self.selected_feature = None
        self.selected_features = {
            (part_index - 1 if part_index > index else part_index, feature_id)
            for part_index, feature_id in self.selected_features
            if part_index != index
        }
        self.operation_target = "Whole part"
        self.target_label.setText("Target: Whole part")
        self._refresh_parts()
        self._refresh_note_targets()
        self._refresh_operation_stack()
        self._refresh_scene(reset_camera=False)
        message = f"Deleted {removed.name}"
        if removed_operation_count:
            message += f" and {removed_operation_count} assigned operation(s)"
        self.statusBar().showMessage(message, 5000)

    @staticmethod
    def _hex_to_rgb(hex_color: str, fallback: tuple[int, int, int] = (194, 223, 84)) -> tuple[int, int, int]:
        qcolor = QColor(hex_color)
        if not qcolor.isValid():
            return fallback
        return (qcolor.red(), qcolor.green(), qcolor.blue())

    def _setup_colors_by_feature(self) -> dict[int, str]:
        """Face id -> colour of the first setup with an operation on that face."""
        colors: dict[int, str] = {}
        for setup in self.setups:
            for op in setup.operations:
                match = re.search(r"Feature (\d+)$", op.target or "")
                if match:
                    colors.setdefault(int(match.group(1)), setup.color)
        return colors

    def _cached_mesh(self, kind: str, mesh: pv.PolyData, build):
        """``build(mesh)``, kept until the mesh changes (v11 Block 4: normals and edges of a large part are
        not worked out again at every scene refresh)."""
        cache = self.__dict__.setdefault("_display_cache", {})
        alive = {self._vtk_address(p.mesh) for p in self.parts if p.mesh is not None}
        for key in [k for k in cache if k[1] not in alive]:
            del cache[key]
        key = (kind, self._vtk_address(mesh))
        stamp = (mesh.GetMTime(), mesh.n_cells, tuple(mesh.bounds))
        if key not in cache or cache[key][0] != stamp:
            cache[key] = (stamp, build(mesh))
        return cache[key][1]

    def _build_smooth_display_mesh(self, mesh: pv.PolyData, smooth: bool) -> pv.PolyData:
        return self._cached_mesh(f"surface-{bool(smooth)}", mesh, lambda m: self._smooth_display_mesh(m, smooth))

    def _smooth_display_mesh(self, mesh: pv.PolyData, smooth: bool) -> pv.PolyData:
        display_mesh = mesh.copy(deep=True)
        if smooth and display_mesh.n_points > 0 and display_mesh.n_cells > 0:
            try:
                display_mesh = display_mesh.compute_normals(
                    cell_normals=False,
                    point_normals=True,
                    split_vertices=False,
                    feature_angle=45.0,
                    auto_orient_normals=True,
                    inplace=False,
                )
            except Exception:
                pass
        return display_mesh

    def _record_relative_move(self, axis: str, delta: float) -> None:
        axis_idx = {"X": 0, "Y": 1, "Z": 2}.get(axis.upper())
        if axis_idx is not None:
            self.tracked_work_pos[axis_idx] += float(delta)
        self._update_dro_readout()

    JOG_STEPS_MM = {"medium": 1.0, "fine": 0.1, "large": 10.0}
    JOG_STEPS_IN = {"medium": 0.1, "fine": 0.01, "large": 1.0}

    def _view_is_square(self, tolerance_deg: float = 2.0) -> bool:
        """Arrow jogging only when the camera is within ~2 degrees of normal to a principal or selected face."""
        cam = self.plotter.camera
        d = np.asarray(cam.focal_point, dtype=float) - np.asarray(cam.position, dtype=float)
        d /= max(np.linalg.norm(d), 1e-12)
        normals = [np.eye(3)[i] for i in range(3)]
        if self.selected_features:
            face = self._feature_face(*sorted(self.selected_features)[0])
            if face is not None:
                normals.append(face[1])
        limit = math.cos(math.radians(tolerance_deg))
        return any(abs(float(np.dot(d, n))) >= limit for n in normals)

    def _screen_axes(self) -> tuple[np.ndarray, np.ndarray]:
        cam = self.plotter.camera
        d = np.asarray(cam.focal_point, dtype=float) - np.asarray(cam.position, dtype=float)
        d /= max(np.linalg.norm(d), 1e-12)
        up = np.asarray(cam.up, dtype=float)
        up = up - np.dot(up, d) * d
        up /= max(np.linalg.norm(up), 1e-12)
        right = np.cross(d, up)

        def snap(v):
            index = int(np.argmax(np.abs(v)))
            out = np.zeros(3)
            out[index] = math.copysign(1.0, v[index])
            return out if abs(v[index]) > 0.999 else v

        return snap(right), snap(up)

    def _jog_step_mm(self, modifiers) -> float:
        size = "medium"
        if modifiers & Qt.KeyboardModifier.ControlModifier:
            size = "fine"
        elif modifiers & Qt.KeyboardModifier.ShiftModifier:
            size = "large"
        if self.units.display is LengthUnit.INCHES:
            return self.JOG_STEPS_IN[size] * 25.4
        return self.JOG_STEPS_MM[size]

    def _confirm_keyboard_move(self, key: str) -> bool:
        """Extra confirmation for keyboard operations (once per selection within 10 s)."""
        if not self.extra_keyboard_confirm:
            return True
        last = getattr(self, "_keyboard_confirmed", None)
        if last is not None and last[0] == key and time.monotonic() - last[1] < 10.0:
            self._keyboard_confirmed = (key, time.monotonic())
            return True
        answer = QMessageBox.question(self, "Keyboard move", f"Move {key} with the arrow keys?")
        if answer != QMessageBox.StandardButton.Yes:
            return False
        self._keyboard_confirmed = (key, time.monotonic())
        return True

    def _jog_selection(self, dx: int, dy: int, step_mm: float) -> bool:
        """Arrow keys: move the selected part (or sketch entity) in the screen plane."""
        if not self._view_is_square():
            self.statusBar().showMessage("Arrow moves need a view square to a face (within 2°); use a standard view.", 4000)
            return False
        right, up = self._screen_axes()
        delta = (right * dx + up * dy) * step_mm
        index = self._position_part_index() if self.parts else None
        if index is not None and (self.parts_list.currentRow() >= 0 or len(self.parts) == 1):
            part = self.parts[index]
            if not self._confirm_keyboard_move(part.name):
                return False
            self._apply_transform(part, transform_part(part, matrix_translate(delta)), "Move part")
            return True
        feat = self.sketch_workflow.get_feature(self.active_sketch_id) if self.active_sketch_id else None
        if feat is not None and self.sketch_workflow.can_edit(feat):
            if not self._confirm_keyboard_move(feat.name):
                return False
            self._push_history("Move sketch entity")
            feat.points = np.asarray(feat.points, dtype=float) + delta
            if feat.projected_points is not None:
                feat.projected_points = np.asarray(feat.projected_points, dtype=float) + delta
            self._refresh_sketch_tree()
            self._refresh_scene(reset_camera=False)
            return True
        self.statusBar().showMessage("Select a part or sketch entity to move.", 3000)
        return False

    def _apply_transform(self, part, result: TransformResult, label: str = "Move part", carry_billet: bool = True) -> None:
        """Replace the part's geometry with new transformed geometry; dependents follow (one undo step).
        ``carry_billet``: the part's assigned billet (and stock boxes containing it) move with it; off when
        the part is being aligned onto the billet itself (v7 Block 3)."""
        support = (getattr(self, "part_supports", {}) or {}).get(part.name)
        if support and support.get("locked") and not getattr(self, "_moving_with_fixture", False):
            self.statusBar().showMessage(f"{part.name} is locked to its fixture: move the fixture, or untick Lock "
                                         "to fixture first.", 5000)
            return
        self._push_history(label)
        index = self.parts.index(part)
        old_mesh = part.mesh
        old_bounds = np.asarray(old_mesh.bounds, dtype=float) if old_mesh is not None and old_mesh.n_points else None
        m = result.matrix
        part.mesh, part.edge_mesh = result.mesh, result.edge_mesh
        part.brep_shape, part.solid_shape = result.brep_shape, result.solid_shape
        if part is self.stock_part:
            self.stock_mesh = part.mesh
        # stock boxes that contained the part follow it, and its assigned billet (v7 Block 3)
        billet = self._assigned_billet(part)
        if carry_billet and billet is not None and billet.mesh is not None and billet.mesh.n_points:
            ob = np.asarray(billet.mesh.bounds, dtype=float)
            contains = old_bounds is not None and all(
                ob[2 * i] <= old_bounds[2 * i] + 1e-6 and ob[2 * i + 1] >= old_bounds[2 * i + 1] - 1e-6 for i in range(3))
            if not contains:  # a containing billet is moved by the loop below
                moved = transform_part(billet, m)
                billet.mesh, billet.edge_mesh = moved.mesh, moved.edge_mesh
                billet.brep_shape, billet.solid_shape = moved.brep_shape, moved.solid_shape
                self.stock_mesh = billet.mesh
        if carry_billet and old_bounds is not None and part is not self.stock_part:
            for other in self.parts:
                if other is part or other.role is not PartRole.STOCK or other.mesh is None or not other.mesh.n_points:
                    continue
                ob = np.asarray(other.mesh.bounds, dtype=float)
                if all(ob[2 * i] <= old_bounds[2 * i] + 1e-6 and ob[2 * i + 1] >= old_bounds[2 * i + 1] - 1e-6 for i in range(3)):
                    moved = transform_part(other, m)
                    other.mesh, other.edge_mesh = moved.mesh, moved.edge_mesh
                    other.brep_shape, other.solid_shape = moved.brep_shape, moved.solid_shape
                    if other is self.stock_part:
                        self.stock_mesh = other.mesh
        # sketches drawn on this part, and anchors to its geometry
        manager = self.sketch_workflow
        owners = {sid for sid, info in manager.sketches.items() if info.get("part_index") == index}
        for feat in manager.features:
            if feat.owner_sketch_id in owners:
                feat.points = apply_to_points(m, feat.points)
                if feat.projected_points is not None:
                    feat.projected_points = apply_to_points(m, feat.projected_points)
        model_reference_shift(manager.relations, index, lambda point: apply_to_point(m, point))
        if old_mesh is not None and old_mesh.n_points:
            verts = np.asarray(old_mesh.points)
            for rel in manager.relations:
                if rel.part_index is not None:
                    continue  # moved above by part index
                if rel.value and rel.kind in ("anchor_model", "fix"):
                    if float(np.min(np.linalg.norm(verts - np.asarray(rel.value), axis=1))) < 1e-6:
                        rel.value = apply_to_point(m, rel.value).tolist()
        self.plotter.remove_actor("position-preview", render=False)
        self._check_bed_fit(part)
        self._refresh_sketch_tree()
        self._refresh_scene(reset_camera=False)
        self.statusBar().showMessage(f"{label}: {part.name}", 3000)

    def _part_zero_wcs(self) -> str:
        """The active setup's work offset (G54-G59): where its part zero lives on the controller."""
        from basicam.work_zero import normalise_wcs

        setups = getattr(self, "setups", None) or []
        index = int(getattr(self, "active_setup_index", 0) or 0)
        setup = setups[index] if 0 <= index < len(setups) else None
        return normalise_wcs(getattr(setup, "work_offset", "G54") if setup is not None else "G54")

    def _part_zero_allowed(self, title: str) -> bool:
        """v10 Block 3: setting part zero needs manual control (preflight done), not a verified position."""
        if self.grbl_controller is None:
            return True  # offline: only the local reference changes
        result = self.readiness("set_zero")
        if not result.allowed:
            self._refuse(result, title)
            return False
        return True

    def _record_part_zero(self, note: str) -> None:
        """Store the part zero (machine coordinates) on the active setup."""
        self._update_dro_readout()
        setups = getattr(self, "setups", None) or []
        index = int(getattr(self, "active_setup_index", 0) or 0)
        if not 0 <= index < len(setups):
            return
        setup = setups[index]
        setup.part_zero_mpos = tuple(float(v) for v in (self.zero_reference_mpos or (0.0, 0.0, 0.0)))
        setup.part_zero_note = note
        setup.part_zero_planned = False
        if hasattr(self, "plotter"):
            self._refresh_scene(reset_camera=False)  # the grid (machine zero) moves with the part zero

    def zero_work_axes(self, axes: str = "XYZ") -> bool:
        """Set part zero on some axes at the current position (G10 L20 P<n> of the active setup's
        work offset); the others keep theirs."""
        from basicam.work_zero import set_zero_command

        axes = "".join(a for a in "XYZ" if a in axes.upper())
        if not axes:
            return False
        if not self._part_zero_allowed("Set part zero"):
            return False
        if axes == "XYZ":
            self._set_work_zero_reference()
            return True
        current = list(self.zero_reference_mpos or (0.0, 0.0, 0.0))
        if self.grbl_status and self.grbl_status.machine_position:
            for axis in axes:
                index = "XYZ".index(axis)
                current[index] = float(self.grbl_status.machine_position[index])
                self.tracked_work_pos[index] = 0.0
        self.zero_reference_mpos = tuple(current)
        self.work_origin_set = True
        wcs = self._part_zero_wcs()
        if self.grbl_controller is not None:
            self._send_machine_line(set_zero_command(axes, wcs))
            self._send_machine_line(wcs)  # the program and the DRO use this part zero
        self._record_part_zero(f"{', '.join(axes)} zeroed at the tool ({wcs})")
        return True

    def set_part_zero_at(self, axis: str, target_mpos: float, note: str) -> bool:
        """Make machine coordinate ``target_mpos`` the part zero on ``axis`` without moving (edge finder,
        centre of two edges): G10 L20 P<n> <axis><current - target>."""
        from basicam.work_zero import zero_at

        axis = str(axis).upper()
        if axis not in "XYZ" or len(axis) != 1:
            return False
        if not self._part_zero_allowed("Set part zero"):
            return False
        status = self.grbl_status
        if status is None or not status.machine_position:
            self._refuse(readiness_rules.Readiness(False, "No machine position from the controller yet.", "Wait"),
                         "Set part zero")
            return False
        index = "XYZ".index(axis)
        current_mpos = float(status.machine_position[index])
        reference = list(self.zero_reference_mpos or (0.0, 0.0, 0.0))
        reference[index] = float(target_mpos)
        self.zero_reference_mpos = tuple(reference)
        self.work_origin_set = True
        wcs = self._part_zero_wcs()
        if self.grbl_controller is not None:
            self._send_machine_line(zero_at(axis, current_mpos, float(target_mpos), wcs))
            self._send_machine_line(wcs)
        self._record_part_zero(note)
        return True

    def open_edge_finder(self):
        """Jog tab > Edge finder...: record two edges, the middle (or one edge) becomes part zero."""
        from basicam.edge_finder_dialog import EdgeFinderDialog

        dialog = getattr(self, "edge_finder_dialog", None)
        if dialog is None:
            dialog = EdgeFinderDialog(self, self._edge_finder_position, self.set_part_zero_at)
            self.edge_finder_dialog = dialog
        dialog.show()
        dialog.raise_()
        return dialog

    def _edge_finder_position(self) -> tuple | None:
        status = self.grbl_status
        if status is None or not status.machine_position:
            return None
        return tuple(float(v) for v in status.machine_position[:3])

    def run_current_program(self) -> bool:
        """Program row: post the project's operations and stream them through the guarded path."""
        if not self.operations:
            self.statusBar().showMessage("There are no operations to run.", 4000)
            return False
        prepared = self._prepare_gcode()
        if not prepared or not prepared[0]:
            return False
        return bool(self.start_program_stream(prepared[0].splitlines(), "Run program"))

    def _set_work_zero_reference(self) -> None:
        if self.grbl_status and self.grbl_status.machine_position:
            self.zero_reference_mpos = tuple(float(v) for v in self.grbl_status.machine_position)
        else:
            self.zero_reference_mpos = (0.0, 0.0, 0.0)
        self.tracked_work_pos = [0.0, 0.0, 0.0]
        self.work_origin_set = True
        wcs = self._part_zero_wcs()
        if self.grbl_controller is not None:
            from basicam.work_zero import set_zero_command

            self._send_machine_line(set_zero_command("XYZ", wcs))
            self._send_machine_line(wcs)
        self._record_part_zero(f"X, Y, Z zeroed at the tool ({wcs})")

    def _update_dro_readout(self) -> None:
        if not hasattr(self, "dro_widget"):
            return
        if self.grbl_status and self.grbl_status.machine_position:
            mx, my, mz = self.grbl_status.machine_position
            zx, zy, zz = self.zero_reference_mpos or (0.0, 0.0, 0.0)
            dx, dy, dz = mx - zx, my - zy, mz - zz
            self.tracked_work_pos = [dx, dy, dz]
            source = "MPos"
            if getattr(self, "user_position_offset", None) is not None:
                source = "position set by you"
        else:
            dx, dy, dz = self.tracked_work_pos
            source = "est"
        status = self.grbl_status
        machine = None
        if status is not None and status.machine_position:
            machine = dict(zip("XYZ", status.machine_position[:3]))
            machine.update({n: v for n, v in (getattr(status, "axis_values", ()) or ()) if n not in "XYZ"})
        axes = self.grbl_capabilities.axes if self.grbl_capabilities is not None else "XYZ"
        self.dro_widget.set_axes(axes)
        work = {"X": dx, "Y": dy, "Z": dz}
        if machine:
            work.update({n: v for n, v in machine.items() if n not in "XYZ"})
        wcs = self._part_zero_wcs() if hasattr(self, "setups") else "G54"
        self.dro_widget.set_position(work, machine, f"{wcs} part zero · {source}" if source else wcs)
        if hasattr(self, "jog_pad"):
            self.jog_pad.set_position(f"X {dx:+.3f}  Y {dy:+.3f}  Z {dz:+.3f} mm ({source})")

    def closeEvent(self, event) -> None:
        if getattr(self, "secondary_host", None) is not None:
            self._close_secondary_session()
            super().closeEvent(event)
            return
        for tab in list(getattr(self, "secondary_workflows", [])):
            if not self._close_workflow_tab(self.workflow_tabs.indexOf(tab)):
                event.ignore()
                return
        self.save_window_layout()
        app = QApplication.instance()
        if app is not None and getattr(self, "window_fitter", None) is not None:
            app.removeEventFilter(self.window_fitter)
        self._cancel_auto_reconnect()
        self._usb_keep_awake_off()  # v10 Block 1: put the USB power setting back
        self.handle_clean_shutdown()
        super().closeEvent(event)

    def save_window_layout(self) -> None:
        """Docks and toolbars, plus the un-maximised size, for the next start."""
        self.settings.setValue("window/state", self.saveState())
        self.settings.setValue(f"window/state_{getattr(self, 'ui_mode', 'design')}", self.saveState())
        normal = self.normalGeometry()
        if normal.isValid():
            self.settings.setValue("window/normal", [normal.x(), normal.y(), normal.width(), normal.height()])

    def restore_window_layout(self) -> None:
        """Restore docks and toolbars and the last normal size; the window still opens maximised."""
        state = self.settings.value("window/state")
        if state:
            try:
                self.restoreState(state)
            except TypeError:
                pass
        self._place_kill_dock()  # a saved layout also restores the dock corners: the KILL takes its corner back
        normal = self.settings.value("window/normal")
        try:
            x, y, w, h = (int(v) for v in normal)
        except (TypeError, ValueError):
            x = y = None
            w, h = 1500, 930
        if x is not None:
            self.move(x, y)
        fit_to_screen(self, (w, h))

    def show_main_window(self) -> None:
        """Start-up: maximised (title bar and taskbar stay usable), with the saved layout."""
        self.restore_window_layout()
        self.set_ui_mode(str(self.settings.value("ui/mode", "design") or "design"))  # v4 Block 8
        self.showMaximized()
        QTimer.singleShot(0, self, self.keep_inside_work_area)  # v4 Block 11

    def keep_inside_work_area(self) -> bool:
        """The frame never reaches under the taskbar: if it extends past the screen's work area (for
        example a minimum size the screen cannot hold), fall back to a normal window fitted to it.
        Returns True when it had to refit."""
        from basicam.window_fit import available_rect

        area = available_rect(self)
        frame = self.frameGeometry()
        if area.contains(frame) or (frame.width() <= 0 or frame.height() <= 0):
            return False
        if self.isMaximized():
            self.showNormal()
        fit_to_screen(self, (area.width(), area.height()))
        return True
    def _scene_extent(self) -> float:
        extent = 0.0
        for part in self.parts:
            if part.mesh is not None and part.mesh.n_cells > 0:
                b = np.asarray(part.mesh.bounds, dtype=float)
                extent = max(extent, float(np.linalg.norm([b[1] - b[0], b[3] - b[2], b[5] - b[4]])))
        return extent if extent > 0 else 100.0

    def _axis_colors(self) -> tuple[str, str, str]:
        # Colour-blind palette (Okabe-Ito) is applied through the theme; X is orange, never red.
        return (theme_color("axis_x"), theme_color("axis_y"), theme_color("axis_z"))

    def _toggle_colorblind_axes(self, enabled: bool) -> None:
        """The older on / off colour-blind switch: Deuteranopia or Normal (v6 Block 4)."""
        self.set_vision_mode("deuteranopia" if enabled else "normal")

    def set_vision_mode(self, key: str) -> None:
        """Accessibility > Colour vision: Normal, Deuteranopia or Protanopia; every colour follows."""
        key = key if key in VISION_MODES else "normal"
        self.settings.setValue("access/vision", key)
        self.settings.setValue("view/colorblind_axes", key != "normal")  # older key, kept in step
        action = getattr(self, "vision_actions", {}).get(key)
        if action is not None and not action.isChecked():
            action.setChecked(True)
        self._apply_theme()

    def set_large_text(self, on: bool) -> None:
        self.settings.setValue("access/large_text", bool(on))
        self._apply_theme()

    def set_brightness_contrast(self, brightness: int | None = None, contrast: int | None = None) -> None:
        if brightness is not None:
            self.settings.setValue("access/brightness", int(brightness))
        if contrast is not None:
            self.settings.setValue("access/contrast", int(contrast))
        self._apply_theme()

    def _show_brightness_contrast(self):
        """Non-modal: the sliders change the whole window live; Reset returns both to 0."""
        from PySide6.QtWidgets import QSlider

        existing = getattr(self, "_brightness_dialog", None)
        if existing is not None and _alive(existing):
            existing.show()
            existing.raise_()
            return existing
        dialog = QDialog(self)
        dialog.setWindowTitle("Brightness and contrast")
        dialog.setModal(False)
        form = QFormLayout(dialog)
        sliders = {}
        for key, title in (("brightness", "Brightness"), ("contrast", "Contrast")):
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(-50, 50)
            slider.setValue(int(float(self.settings.value(f"access/{key}", 0) or 0)))
            value = QLabel(str(slider.value()))
            slider.valueChanged.connect(lambda v, lab=value: lab.setText(str(v)))
            slider.valueChanged.connect(lambda v, k=key: self.set_brightness_contrast(**{k: v}))
            row = QHBoxLayout()
            row.addWidget(slider, 1)
            row.addWidget(value)
            form.addRow(title, row)
            sliders[key] = slider
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Reset | QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Reset).clicked.connect(
            lambda: [s.setValue(0) for s in sliders.values()])
        buttons.rejected.connect(dialog.close)
        form.addRow(buttons)
        dialog.sliders = sliders
        self._brightness_dialog = dialog
        dialog.show()
        return dialog

    def _apply_theme(self) -> None:
        activate_theme(self.settings)
        self.setStyleSheet(self._stylesheet())
        for tab in getattr(self, "secondary_workflows", []):
            tab._apply_theme()
        if hasattr(self, "main_kill_button"):
            self.main_kill_button.fit_to_host()  # restyles with the active palette
        if hasattr(self, "dro_widget"):
            self.dro_widget.set_font_px(font_px(22))  # restyles too (large text, colours)
        self._style_orientation_triad()  # the origin axes follow with the scene refresh below
        if hasattr(self, "machine_tabs"):
            self.machine_tabs.highlight_bar.update()
        if hasattr(self, "manual_cut_tab"):
            self.manual_cut_tab.set_error_color(theme_color("error"))
        if hasattr(self, "terminal_core"):
            self._sync_terminal_colors()
            for view in (getattr(getattr(self, "terminal", None), "view", None), getattr(self, "console_view", None)):
                if view is not None:
                    view.recolor()
        self._style_view_overlay()
        self._refresh_ready_checklist()  # its row colours come from the palette
        for switch in (getattr(self, "mode_switch", None), getattr(self, "theme_toggle", None)):
            if switch is not None:
                switch.update()
        self.plotter.set_background(theme_color("viewport_bg"))
        if hasattr(self, "tool_preview_plotter"):
            self.tool_preview_plotter.set_background(theme_color("viewport_bg"))
            self._refresh_tool_preview()  # v7 Block 9: redrawn in the new theme's tool colours
        self._update_status_indicator(
            self.grbl_controller is not None,
            self.grbl_capabilities is not None,
            self.grbl_status.state if self.grbl_status is not None else "",
        )
        self._refresh_operation_stack()
        self._refresh_scene(reset_camera=False)

    @staticmethod
    def _sync_terminal_colors() -> None:
        from basicam import terminal as terminal_module

        terminal_module.LEVEL_COLORS.update(
            {"warning": theme_color("warning"), "error": theme_color("error"), "info": theme_color("terminal_text"),
             "command": theme_color("terminal_command"), "response": theme_color("terminal_response")}
        )
        from basicam import gcode_viewer

        gcode_viewer.apply_theme_colors()

    def _add_origin_axes(self, axis_lengths=None) -> None:
        base = max(self._scene_extent() * 0.4, 25.0)
        lengths = axis_lengths if axis_lengths is not None else (base, base, base)
        # v7 Block 8 halo; v8 Block 1: depth offsets so the colour is never covered by the halo or grid
        zero = self._machine_zero_scene()  # v11 Block 2: the grid and its axes start at machine zero
        draw_axis_lines(self.plotter, lengths, self._axis_colors(), theme_color("axis_outline"),
                        self._axis_line_width(), origin=zero)
        sphere = pv.Sphere(radius=base * 0.0075, center=zero)
        actor = self.plotter.add_mesh(
            sphere, color=theme_color("origin"), smooth_shading=True, name="origin-point", pickable=False
        )
        if actor is not None:
            actor.SetPickable(False)

    @staticmethod
    def _nice_step(span: float) -> float:
        raw = max(span, 1e-6) / 8.0
        magnitude = 10 ** math.floor(math.log10(raw))
        for factor in (1, 2, 5, 10):
            if raw <= factor * magnitude:
                return factor * magnitude
        return 10 * magnitude

    def _grid_bounds_and_labels(self) -> tuple[list[float], list[int]]:
        """Grid bounds (machine coordinates) on round multiples of one step; the grid always contains 0."""
        lows = np.zeros(3)
        highs = np.zeros(3)
        axis_len = max(self._scene_extent() * 0.4, 25.0)
        highs[:] = axis_len
        for part in self.parts:
            if part.mesh is not None and part.mesh.n_cells > 0:
                b = np.asarray(part.mesh.bounds, dtype=float) - np.repeat(self._machine_zero_scene(), 2)
                lows = np.minimum(lows, b[0::2])
                highs = np.maximum(highs, b[1::2])
        step = self._nice_step(float((highs - lows).max()))
        bounds: list[float] = []
        labels: list[int] = []
        for low, high in zip(lows, highs):
            lo = math.floor(low / step) * step
            hi = math.ceil(high / step) * step
            if hi <= lo:
                hi = lo + step
            bounds += [lo, hi]
            labels.append(int(round((hi - lo) / step)) + 1)
        return bounds, labels

    def _grid_wall_lines(self, bounds: list[float], step: float) -> pv.PolyData:
        """Grid lines on the floor, the left wall and the back wall (Y+), behind the part in the front-right view.

        Segments that lie on a positive coloured axis are left out so only the coloured
        axis line exists there; the negative side of an axis keeps its grey grid line.
        """
        lo = np.array(bounds[0::2], dtype=float)
        hi = np.array(bounds[1::2], dtype=float)
        ticks = [np.arange(lo[k], hi[k] + step / 2, step) for k in range(3)]
        wall_at = (lo[0], hi[1], lo[2])
        points: list[np.ndarray] = []
        cells: list[int] = []
        seen: set[tuple] = set()

        def add_segment(a: np.ndarray, b: np.ndarray) -> None:
            on_axis = [abs(a[k]) < 1e-9 and abs(b[k]) < 1e-9 for k in range(3)]
            if sum(on_axis) == 2:
                k = on_axis.index(False)
                low, high = sorted((a[k], b[k]))
                if low >= 0:
                    return  # fully on the coloured axis
                if high > 0:
                    a, b = a.copy(), b.copy()
                    a[k], b[k] = low, 0.0
            key = tuple(np.round(np.concatenate([np.minimum(a, b), np.maximum(a, b)]), 6))
            if key in seen:
                return
            seen.add(key)
            base = len(points)
            points.extend([a, b])
            cells.extend([2, base, base + 1])

        for wall in range(3):
            u, v = [k for k in range(3) if k != wall]
            for t in ticks[u]:
                a, b = np.zeros(3), np.zeros(3)
                a[wall] = b[wall] = wall_at[wall]
                a[u] = b[u] = t
                a[v], b[v] = lo[v], hi[v]
                add_segment(a, b)
            for t in ticks[v]:
                a, b = np.zeros(3), np.zeros(3)
                a[wall] = b[wall] = wall_at[wall]
                a[v] = b[v] = t
                a[u], b[u] = lo[u], hi[u]
                add_segment(a, b)
        mesh = pv.PolyData()
        if points:
            mesh.points = np.array(points)
            mesh.lines = np.array(cells)
        return mesh

    def _add_reference_grid_and_axes(self) -> None:
        if hasattr(self, "grid_toggle") and self.grid_toggle.isChecked():
            bounds, labels = self._grid_bounds_and_labels()
            step = (bounds[1] - bounds[0]) / max(labels[0] - 1, 1)
            self._add_origin_axes((bounds[1], bounds[3], bounds[5]))
            lines = self._grid_wall_lines(bounds, step)
            zero = self._machine_zero_scene()
            if lines.n_cells:
                lines.points = np.asarray(lines.points) + zero
                actor = self.plotter.add_mesh(
                    lines, color=theme_color("grid"), line_width=GRID_LINE_WIDTH, name="reference-grid", pickable=False
                )
                if actor is not None:
                    actor.SetPickable(False)
                    set_line_offset(actor, GRID_OFFSET_UNITS)  # behind the coincident axis lines (v8 Block 1)
            # VTK's cube axes are kept only for the number labels: no grid, axis lines hidden.
            self.plotter.show_grid(
                grid=False, color=theme_color("grid_label"), xtitle="X", ytitle="Y", ztitle="Z",
                bounds=list(np.asarray(bounds) + np.repeat(zero, 2)), axes_ranges=bounds, n_xlabels=labels[0], n_ylabels=labels[1], n_zlabels=labels[2],
                minor_ticks=False, fmt="%g", font_size=self._grid_font_px(),
            )
            cube = self.plotter.renderer.cube_axes_actor
            if cube is not None:
                # Constant on-screen size for grid numbers (Settings > Interface > Font).
                try:
                    cube.SetUseTextActor3D(False)
                    cube.SetScreenSize(float(self._grid_font_px()))
                    for axis in range(3):
                        cube.GetLabelTextProperty(axis).SetFontSize(self._grid_font_px())
                        cube.GetTitleTextProperty(axis).SetFontSize(self._grid_font_px())
                except AttributeError:
                    pass
                for prop in (
                    cube.GetXAxesLinesProperty(), cube.GetYAxesLinesProperty(), cube.GetZAxesLinesProperty()
                ):
                    prop.SetOpacity(0.0)
        else:
            self._add_origin_axes()

    def _grid_font_px(self) -> int:
        try:
            base = max(6, min(48, int(self.settings.value("interface/grid_font_px", 11))))
        except (TypeError, ValueError):
            base = 11
        return font_px(base)  # v7 Block 8: Large text enlarges the grid / axis labels too

    @staticmethod
    def _axis_line_width() -> float:
        """Origin-axis line width: 2 px, scaled by Large text (v7 Block 8)."""
        from basicam.theme import FONT

        return 2.0 * float(FONT["scale"])

    def _toggle_grid(self, _visible: bool) -> None:
        self._refresh_scene(reset_camera=False)
        
    def _extract_non_coplanar_edges(self, mesh: pv.PolyData) -> pv.PolyData | None:
        if mesh is None or mesh.n_cells == 0:
            return None
        try:
            clean = mesh.clean(point_merging=True, tolerance=1e-4, inplace=False)
            with_normals = clean.compute_normals(
                cell_normals=True,
                point_normals=False,
                auto_orient_normals=False,
                inplace=False,
            )
            edges = with_normals.extract_feature_edges(
                boundary_edges=True,
                feature_edges=True,
                manifold_edges=False,
                non_manifold_edges=False,
                feature_angle=35.0,
            )
            if edges is not None and edges.n_cells > 0:
                return edges
        except Exception:
            pass
        return None
    def build_rough_tool_mesh(
        diameter_mm: float = 6.0,
        length_mm: float = 25.0,
        tool_type: str = "Endmill",
    ) -> pv.PolyData:
        radius = max(float(diameter_mm) * 0.5, 0.05)
        height = max(float(length_mm), radius * 2.0)
        # Cylinder in PyVista defaults to axis along X; rotate 90 deg around Y to align with Z
        body = pv.Cylinder(
        center=(0.0, 0.0, height * 0.5),
        direction=(0.0, 0.0, 1.0),
        radius=radius,
        height=height,
        resolution=24,
        capping=True,
        )
        if tool_type.casefold() in {"drill", "center drill", "spot drill"}:
            tip_height = min(radius * 1.2, height * 0.35)
            tip = pv.Cone(
                center=(0.0, 0.0, -tip_height * 0.5),
                direction=(0.0, 0.0, -1.0),
                height=tip_height,
                radius=radius,
                resolution=24,
                capping=True,
            )
            return body.merge(tip)
        return body

    def _orientation_rotation_matrix(self, orientation: str) -> np.ndarray:
        # Maps tool +Z axis to desired setup tool axis
        axis_map = {
            "Top (+Z)": np.array([0.0, 0.0, 1.0]),
            "Bottom (-Z)": np.array([0.0, 0.0, -1.0]),
            "Front (-Y)": np.array([0.0, -1.0, 0.0]),
            "Back (+Y)": np.array([0.0, 1.0, 0.0]),
            "Left (-X)": np.array([-1.0, 0.0, 0.0]),
            "Right (+X)": np.array([1.0, 0.0, 0.0]),
        }
        target = axis_map.get(orientation, np.array([0.0, 0.0, 1.0]))
        z_axis = np.array([0.0, 0.0, 1.0])
        if np.allclose(target, z_axis):
            return np.eye(4)
        if np.allclose(target, -z_axis):
            return np.array(
                [
                    [1.0, 0.0, 0.0, 0.0],
                    [0.0, -1.0, 0.0, 0.0],
                    [0.0, 0.0, -1.0, 0.0],
                    [0.0, 0.0, 0.0, 1.0],
                ]
            )
        rot_axis = np.cross(z_axis, target)
        rot_axis /= np.linalg.norm(rot_axis)
        angle = math.acos(float(np.clip(np.dot(z_axis, target), -1.0, 1.0)))
        c, s = math.cos(angle), math.sin(angle)
        x, y, z = rot_axis
        r3 = np.array(
            [
                [c + x * x * (1 - c), x * y * (1 - c) - z * s, x * z * (1 - c) + y * s],
                [y * x * (1 - c) + z * s, c + y * y * (1 - c), y * z * (1 - c) - x * s],
                [z * x * (1 - c) - y * s, z * y * (1 - c) + x * s, c + z * z * (1 - c)],
            ]
        )
        mat = np.eye(4)
        mat[:3, :3] = r3
        return mat
    
    def _find_tool_definition(self, op: Operation) -> ToolDefinition:
        for tool in self.tools:
            if tool.name == op.tool:
                return tool
        return ToolDefinition(
            name=op.tool or "End mill",
            tool_type="End mill",
            diameter_mm=float(op.tool_diameter_mm or 6.0),
            shank_diameter_mm=float(op.tool_diameter_mm or 6.0),
        )

    def _draw_stock_outline(self, part_index: int, part_model) -> None:
        """Draw a stock/billet as clean outline edges only (no triangle wireframe, no surface)."""
        mesh = part_model.mesh
        self.stock_dataset_keys.add(self._vtk_address(mesh))
        self.dataset_part_indexes[self._vtk_address(mesh)] = part_index
        outline = None
        edge_mesh = getattr(part_model, "edge_mesh", None)
        if edge_mesh is not None and edge_mesh.n_cells > 0:
            outline = edge_mesh
        else:
            try:
                outline = mesh.extract_feature_edges(
                    feature_angle=30.0,
                    boundary_edges=True,
                    feature_edges=True,
                    manifold_edges=False,
                    non_manifold_edges=False,
                )
            except Exception:
                outline = None
        if outline is None or outline.n_cells == 0:
            return
        self.stock_dataset_keys.add(self._vtk_address(outline))
        self.dataset_part_indexes[self._vtk_address(outline)] = part_index
        self.plotter.add_mesh(
            outline,
            color="#8c9a9e",
            opacity=0.6,
            line_width=1.4,
            name=f"stock-outline-{part_index}",
        )

    def _lighting_value(self, key: str) -> int:
        try:
            return int(self.settings.value(f"view/light_{key}", LIGHTING_DEFAULTS[key]))
        except (TypeError, ValueError):
            return LIGHTING_DEFAULTS[key]

    def _current_lighting(self):
        return lighting_params(*(self._lighting_value(k) for k in ("brightness", "contrast", "azimuth", "elevation")))

    def _apply_lighting(self, render: bool = True) -> None:
        """Replace the default lights with an off-screen key light plus fill that follow the camera."""
        params = self._current_lighting()
        self.plotter.remove_all_lights()
        key = pv.Light(position=params.key_position, focal_point=(0, 0, 0), light_type="camera light")
        key.intensity = params.key_intensity
        self.plotter.add_light(key)
        fill_dir = (-params.key_position[0], -0.3 * params.key_position[1], params.key_position[2])
        fill = pv.Light(position=fill_dir, focal_point=(0, 0, 0), light_type="camera light")
        fill.intensity = params.fill_intensity
        self.plotter.add_light(fill)
        for name, actor in self.plotter.renderer.actors.items():
            if str(name).startswith("part-surface-") and actor.prop.lighting:
                actor.prop.ambient = params.ambient
                actor.prop.diffuse = params.diffuse
                actor.prop.specular = params.specular
        if render:
            self.plotter.render()

    def _queue_lighting(self) -> None:
        """Lighting sliders: one update per short pause, never one render per slider step, and none while an
        import is building the scene (the rebuild applies the lighting itself)."""
        timer = getattr(self, "_lighting_timer", None)
        if timer is None:
            timer = self._lighting_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(40)
            timer.timeout.connect(lambda: None if getattr(self, "_scene_hold", 0) else self._apply_lighting())
        if not timer.isActive():
            timer.start()

    def _show_lighting_panel(self) -> None:
        """Non-modal sliders for brightness, contrast and light direction."""
        panel = getattr(self, "_lighting_panel", None)
        if panel is not None:
            panel.show()
            panel.raise_()
            return
        panel = QDialog(self)
        panel.setWindowTitle("Lighting")
        form = QFormLayout(panel)
        specs = (
            ("brightness", "Brightness", 10, 200, " %", "Overall light level."),
            ("contrast", "Contrast", 0, 100, " %", "Higher contrast makes faces at different angles easier to tell apart."),
            ("azimuth", "Direction", -180, 180, "°", "Where the light comes from, around the view."),
            ("elevation", "Height", -80, 80, "°", "Light from above (positive) or below (negative) the view."),
        )
        self._lighting_sliders = {}
        for key, title, lo, hi, suffix, tip in specs:
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(lo, hi)
            slider.setValue(self._lighting_value(key))
            slider.setToolTip(tip)
            readout = QLabel(f"{slider.value()}{suffix}")
            readout.setFixedWidth(48)

            def changed(value, k=key, r=readout, s=suffix):
                r.setText(f"{value}{s}")
                self.settings.setValue(f"view/light_{k}", int(value))
                self._queue_lighting()

            slider.valueChanged.connect(changed)
            row = QHBoxLayout()
            row.addWidget(slider, 1)
            row.addWidget(readout)
            form.addRow(title, row)
            self._lighting_sliders[key] = slider
        reset = QPushButton("Reset lighting")

        def reset_all():
            for key, slider in self._lighting_sliders.items():
                slider.setValue(LIGHTING_DEFAULTS[key])

        reset.clicked.connect(reset_all)
        form.addRow(reset)
        self._lighting_panel = panel
        panel.show()

    def _on_display_mode_changed(self, mode: str) -> None:
        """Through-selection is only offered when hidden geometry can be seen."""
        mode = source_text(mode)
        see_through = not mode_flags(mode).show_surface or mode_flags(mode).opacity < 1.0 or mode_flags(mode).surface_is_mask
        if hasattr(self, "through_toggle"):
            self.through_toggle.setEnabled(see_through)
            if not see_through:
                self.through_toggle.setChecked(False)
        self._refresh_scene(reset_camera=False)

    def _hidden_edge_renderer(self):
        """Overlay renderer (layer 1) that draws dashed hidden edges on top of the scene."""
        renderer = getattr(self, "_hidden_layer", None)
        if renderer is None:
            from vtkmodules.vtkRenderingCore import vtkRenderer

            ren_win = self.plotter.ren_win
            ren_win.SetNumberOfLayers(max(2, ren_win.GetNumberOfLayers()))
            renderer = vtkRenderer()
            renderer.SetLayer(1)
            renderer.InteractiveOff()
            renderer.SetActiveCamera(self.plotter.renderer.GetActiveCamera())
            ren_win.AddRenderer(renderer)
            self._hidden_layer = renderer
        renderer.SetActiveCamera(self.plotter.renderer.GetActiveCamera())
        return renderer

    def _clear_hidden_edge_layer(self) -> None:
        renderer = getattr(self, "_hidden_layer", None)
        if renderer is not None:
            renderer.RemoveAllViewProps()
        self.hidden_edge_meshes: list[pv.PolyData] = []

    def _add_hidden_edges(self, edges: pv.PolyData, part_index: int) -> None:
        bounds = np.asarray(edges.bounds, dtype=float)
        size = float(np.linalg.norm(bounds[1::2] - bounds[0::2])) or 10.0
        dashed = dash_lines(edges, dash=size / 120.0, gap=size / 160.0)
        if dashed.n_cells == 0:
            return
        try:
            from vtkmodules.vtkRenderingCore import vtkActor, vtkPolyDataMapper

            mapper = vtkPolyDataMapper()
            mapper.SetInputData(dashed)
            actor = vtkActor()
            actor.SetMapper(mapper)
            prop = actor.GetProperty()
            prop.SetColor(*[c / 255.0 for c in self._hex_to_rgb(theme_color("edge_hidden"))])
            prop.SetLineWidth(1.0)
            prop.SetOpacity(0.8)
            actor.PickableOff()
            self._hidden_edge_renderer().AddActor(actor)
            self.hidden_edge_meshes.append(dashed)
        except Exception as error:  # rendering helper only; scene still shows visible edges
            self.terminal_core.log("warning", f"Hidden-line overlay unavailable: {error}")

    def _queue_scene_refresh(self) -> None:
        """One scene refresh on the next event-loop pass, however many changes asked for it."""
        if getattr(self, "_scene_refresh_queued", False):
            return
        self._scene_refresh_queued = True

        def run() -> None:
            self._scene_refresh_queued = False
            self._refresh_scene(reset_camera=False)

        QTimer.singleShot(0, self, run)

    @contextmanager
    def _scene_held(self):
        """Scene rebuilds, lighting changes and renders asked for inside are done once, at the end."""
        self._scene_hold = getattr(self, "_scene_hold", 0) + 1
        timer = getattr(self.plotter, "render_timer", None)  # pyvistaqt renders five times a second on its own
        if timer is not None and self._scene_hold == 1:
            timer.stop()
        try:
            yield
        finally:
            self._scene_hold -= 1
            if self._scene_hold == 0:
                if timer is not None:
                    timer.start()
                wanted, self._scene_wanted = getattr(self, "_scene_wanted", None), None
                if wanted is not None:
                    self._refresh_scene(reset_camera=wanted)

    def _refresh_scene(self, reset_camera: bool = True) -> None:
        if getattr(self, "_scene_hold", 0):
            self._scene_wanted = bool(reset_camera or getattr(self, "_scene_wanted", None))
            return
        # every add_mesh would render the whole scene again: draw once, when all actors are in
        self.plotter.suppress_rendering = True
        try:
            self._rebuild_scene()
            if reset_camera:
                self.plotter.reset_camera()
        finally:
            self.plotter.suppress_rendering = False
        self.plotter.render()
        self.refresh_guidance()

    def _rebuild_scene(self) -> None:
        self.plotter.clear()
        self.dataset_part_indexes.clear()
        self.stock_dataset_keys.clear()
        self._add_reference_grid_and_axes()

        mode = normalize_mode(self.display_mode.currentText() if hasattr(self, "display_mode") else "Shaded")
        flags = mode_flags(mode)
        opacity = flags.opacity
        show_surface = flags.show_surface
        show_edges = flags.show_edges
        self._clear_hidden_edge_layer()

        for part_index, part_model in enumerate(self.parts):
            mesh = part_model.mesh
            if mesh is None or mesh.n_cells == 0:
                continue
            if part_model.role is PartRole.STOCK:
                self._draw_stock_outline(part_index, part_model)
                continue

            self.dataset_part_indexes[self._vtk_address(mesh)] = part_index
            has_brep_edges = (
                getattr(part_model, "edge_mesh", None) is not None
                and part_model.edge_mesh.n_cells > 0
            )

            # Default shaded grey part appearance; setup colors only on assigned features
            default_grey = np.array(self._hex_to_rgb(theme_color("face")), dtype=np.uint8)
            cell_colors = np.tile(default_grey, (mesh.n_cells, 1))

            if "feature_id" in mesh.cell_data:
                fids = np.asarray(mesh.cell_data["feature_id"])
                for fid, setup_hex in self._setup_colors_by_feature().items():  # only the faces with operations
                    cell_colors[fids == fid] = np.array(self._hex_to_rgb(setup_hex), dtype=np.uint8)

            chosen = self.selected_cells.get(part_index, set())
            active_cells = np.fromiter(chosen, dtype=np.int64, count=len(chosen))
            if (
                self.selected_feature is not None
                and self.selected_feature[0] == part_index
                and "feature_id" in mesh.cell_data
            ):
                active_cells = np.concatenate(
                    [active_cells, np.flatnonzero(mesh.cell_data["feature_id"] == self.selected_feature[1])])
            if active_cells.size:
                sel_rgb = np.array(
                    self._hex_to_rgb(theme_color("selection")), dtype=np.uint8
                )
                cell_colors[active_cells[(active_cells >= 0) & (active_cells < mesh.n_cells)]] = sel_rgb

            if show_surface:
                display_mesh = self._build_smooth_display_mesh(mesh, smooth=flags.lighting)
                self.dataset_part_indexes[self._vtk_address(display_mesh)] = part_index
                if flags.surface_is_mask:
                    # Hidden lines: opaque background-coloured surface hides edges behind it.
                    self.plotter.add_mesh(
                        display_mesh,
                        color=theme_color("viewport_bg"),
                        lighting=False,
                        show_edges=False,
                        name=f"part-surface-{part_index}",
                    )
                else:
                    display_mesh.cell_data["setup_rgb"] = cell_colors
                    self.plotter.add_mesh(
                        display_mesh,
                        scalars="setup_rgb",
                        rgb=True,
                        opacity=opacity,
                        smooth_shading=flags.lighting,
                        lighting=flags.lighting,
                        show_edges=False,  # never draw triangle edges; only real face boundaries below
                        name=f"part-surface-{part_index}",
                    )

            if show_edges:
                # Real face boundaries: native B-rep edges, else edges between non-coplanar facets.
                edge_source = (
                    part_model.edge_mesh
                    if has_brep_edges
                    else self._cached_mesh("edges", mesh, self._extract_non_coplanar_edges)
                )
                if edge_source is not None and edge_source.n_cells > 0:
                    self.dataset_part_indexes[self._vtk_address(edge_source)] = part_index
                    self.plotter.add_mesh(
                        edge_source,
                        color=theme_color("edge"),
                        opacity=1.0 if flags.surface_is_mask or not show_surface else 0.72,
                        line_width=1.4 if has_brep_edges else 1.1,
                        name=f"part-edges-{part_index}",
                    )
                    if flags.dashed_hidden_edges:
                        self._add_hidden_edges(edge_source, part_index)

        self._draw_sketch_entities()
        self._draw_rotary_device()
        self._draw_turning_side_view()
        self._draw_schematic_path()
        self._draw_ghost_tool()
        self._draw_virtual_machine()
        self._draw_keep_out_fixtures()
        self._draw_machine_table()
        self._draw_zero_markers()
        self._apply_lighting(render=False)
        
    def _prompt_import_metadata(self, default_part_name: str, replace_workspace: bool) -> tuple[str, str, str, bool] | None:
        dialog = QDialog(self)
        dialog.setWindowTitle("Part & Job Setup")
        make_working_window(dialog)
        form = QFormLayout(dialog)

        current = self.project_name_label.text().strip()
        unnamed = current in ("", "Untitled job")
        # a new or unnamed project takes the name of the part being opened
        job_input = QLineEdit(default_part_name if (replace_workspace or unnamed) else current)
        job_input.setToolTip("Name of the overall machining job/project")
        form.addRow("Job name", job_input)

        part_input = QLineEdit(default_part_name)
        part_input.setToolTip("Display name for this imported part")
        form.addRow("Part name", part_input)

        material_combo = QComboBox()
        material_combo.addItems(self.material_store.names())
        make_searchable(material_combo, self.material_store.list())
        current_mat = self.stock_material.currentText()
        if current_mat and material_combo.findText(current_mat) >= 0:
            material_combo.setCurrentText(current_mat)
        material_combo.setToolTip("Stock material used for cutting parameter recommendations")
        form.addRow("Material", material_combo)

        keep_coordinates = QCheckBox("Keep file coordinates")
        keep_coordinates.setChecked(
            bool(self.settings.value("import/keep_file_coordinates", False, type=bool))
        )
        keep_coordinates.setToolTip(
            "Off: the part's bounding-box corner is placed at 0,0,0. "
            "On: the part keeps the coordinates stored in the file."
        )
        form.addRow("", keep_coordinates)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)

        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None

        self.settings.setValue("import/keep_file_coordinates", keep_coordinates.isChecked())
        job_name = job_input.text().strip() or (
            default_part_name if (replace_workspace or unnamed) else current) or "Untitled job"
        part_name = part_input.text().strip() or default_part_name
        material = self.material_store.get(material_combo.currentText())
        return job_name, part_name, material.name if material is not None else "Unspecified", keep_coordinates.isChecked()

    def _draw_schematic_path(self) -> None:
        if not self._has_any_operations() or not self.parts:
            return
        bounds = self.parts[0].mesh.bounds
        xmin, xmax, ymin, ymax, zmin, zmax = bounds
        inset_x = (xmax - xmin) * 0.15
        inset_y = (ymax - ymin) * 0.15
        for s_idx, setup in enumerate(self.setups):
            if not setup.operations:
                continue
            ox, oy, oz = setup.origin_mm
            z = oz + zmax + max((zmax - zmin) * 0.04, 0.5) + s_idx * 0.4
            points = np.array(
                [
                    [ox + xmin + inset_x, oy + ymin + inset_y, z],
                    [ox + xmax - inset_x, oy + ymin + inset_y, z],
                    [ox + xmax - inset_x, oy + ymax - inset_y, z],
                    [ox + xmin + inset_x, oy + ymax - inset_y, z],
                    [ox + xmin + inset_x, oy + ymin + inset_y, z],
                ]
            )
            path = pv.lines_from_points(points)
            self.plotter.add_mesh(
                path,
                color=setup.color,
                line_width=2.0,
                name=f"preview-path-setup-{s_idx}",
            )
            last_op = setup.operations[-1]
            tool_def = self._find_tool_definition(last_op)
            try:
                tool_mesh = create_tool_mesh(tool_def, resolution=24)
                tool_mesh.translate(
                    (ox + xmin + inset_x, oy + ymin + inset_y, z),
                    inplace=True,
                )
                self.plotter.add_mesh(
                    tool_mesh,
                    color=setup.color,
                    opacity=0.65 if s_idx == self.active_setup_index else 0.35,
                    show_edges=False,
                    name=f"preview-tool-setup-{s_idx}",
                )
            except Exception:
                pass

    def add_operation(self) -> None:
        target_feat = next((f for f in self.sketch_workflow.features if f.name == self.operation_target), None)
        if target_feat is not None:
            self._solve_sketches()
            allowed, reason = can_assign_tool(target_feat, self._sketch_problems_for(target_feat))
            if not allowed:  # tools only on fully defined sketch entities
                self.terminal_core.log("warning", f"Operation not added: {reason}")
                QMessageBox.warning(self, "Cannot assign a tool", reason)
                return
        kind = self.operation_kind.currentText()
        if kind in ("Tap", "Ream") and not self.predrilled_box.isChecked():  # v10 Block 8: drill first
            from basicam.drilling import tap_ream_check

            probe = Operation(name="", kind=kind, tool="", rpm=0, feed_mm_min=0.0, stepdown_mm=0.0, depth_mm=0.0,
                              direction="", target=self.operation_target)
            ok, reason = tap_ream_check([op for setup in self.setups for op in setup.operations] + [probe], probe)
            if not ok:
                self.terminal_core.log("warning", f"Operation not added: {reason}")
                self.statusBar().showMessage(reason, 8000)
                QMessageBox.warning(self, "Drill the hole first", reason)
                return
        if self._undercut_refusal(kind):  # v10 Block 9
            return
        self._push_history("Add operation")
        count = len(self.operations) + 1
        operation = Operation(
            name=f"{count:02d} · {kind}",
            kind=kind,
            tool=self.tool_name.currentText(),
            rpm=self.spindle.value(),
            feed_mm_min=self.feed.value(),
            stepdown_mm=self.stepdown.value(),
            depth_mm=self.depth.value(),
            direction=self.direction.currentText().casefold(),
            tool_diameter_mm=self._tool_diameter_mm(),
            target=self.operation_target,
        )
        operation.overlap_pct = float(self.overlap.value())
        operation.finish_quality = self.finish_quality.currentText()
        operation.profile_side = self.profile_side.currentText()
        operation.peck = bool(self.peck_toggle.isChecked()) and kind == "Drill"
        operation.peck_mm = float(self.peck_depth.value()) if operation.peck else 0.0
        operation.hole_predrilled = bool(self.predrilled_box.isChecked()) and kind in ("Tap", "Ream")
        operation.aux = self._default_aux()
        operation.wrap = bool(self.wrap_rotary.isChecked())
        operation.stepover_ratio = max(0.05, 1.0 - float(self.overlap.value()) / 100.0)
        self._read_entry_fields(operation)
        operation.approach_clearance_mm = float(self.approach_clearance.value())
        operation.approach_feed_mm_min = float(self.approach_feed.value())
        operation.overtravel_mm = float(self.overtravel.value())
        if getattr(self._find_tool_definition(operation), "is_undercut", False) and float(operation.overtravel_mm) <= 0.0:
            operation.overtravel_mm = round(float(operation.tool_diameter_mm) / 2.0, 3)  # v10 Block 9: clear the edge
        self.active_setup.operations.append(operation)
        if target_feat is not None:
            self.assignment_ledger.record(target_feat, self.setups)
        self.generate_action.setEnabled(True)
        self.export_button.setEnabled(True)
        self._refresh_operation_stack()
        self._refresh_scene(reset_camera=False)

    ENTRY_WIDGETS = (
        ("first_pass_count", "first_pass_count"), ("first_pass_depth_mm", "first_pass_depth"),
        ("final_pass_depth_mm", "final_pass_depth"), ("ramp_mode", "ramp_mode"), ("ramp_angle_deg", "ramp_angle"),
        ("ramp_length_mm", "ramp_length"), ("lead_in_mm", "lead_in"), ("lead_out_mm", "lead_out"),
    )

    def _read_entry_fields(self, operation) -> None:
        for field_name, attr in self.ENTRY_WIDGETS:
            widget = getattr(self, attr, None)
            if widget is None:
                continue
            value = widget.currentText() if isinstance(widget, QComboBox) else widget.value()
            setattr(operation, field_name, value)

    def _apply_entry_defaults(self) -> None:
        values = default_entry_params(self._stock_material_name(), self.finish_quality.currentText(), self._tool_diameter_mm())
        for field_name, attr in self.ENTRY_WIDGETS:
            widget = getattr(self, attr)
            if isinstance(widget, QComboBox):
                widget.setCurrentText(str(values[field_name]))
            else:
                widget.setValue(values[field_name])

    def trace_curved_face(self) -> None:
        """Older name of Assign tool on a surface (kept for the keybinds and scripts)."""
        self.assign_tool_to_surface()

    def assign_tool_to_surface(self, tool=None, params=None):
        """Assign tool on a face / manifold surface (v2 Block 9): pick a tool from the inventory,
        then a fully defined toolpath sketch (rough layers + 3-axis finish) is generated outside
        the surface and Surface rough / Surface finish operations run from it."""
        from basicam.toolpath_sketch import generate_toolpath_sketch

        if not self.selected_features:
            QMessageBox.information(self, "Assign tool", "Select the face(s) or surface in the viewer first.")
            return None
        part_index = sorted(self.selected_features)[0][0]
        feature_ids = sorted(f for p, f in self.selected_features if p == part_index)
        if tool is None:
            picker = ToolLibraryDialog(self.tools, self, picker=True, inches=self.units.display is LengthUnit.INCHES)
            if picker.exec() != QDialog.DialogCode.Accepted or picker.selected_tool() is None:
                return None
            tool = picker.selected_tool()
        if params is None:
            params = trace_surface_dialog(self, self.tools, float(tool.diameter_mm), fixed_tool=tool.name)
            if params is None:
                return None
        surface = self._surface_mesh_for(part_index, feature_ids)
        if surface is None:
            return None
        target = f"{self.parts[part_index].name} · Surface"
        existing = [op for op in self.operations if (getattr(op, "surface", None) or {}).get("toolpath_sketch") and op.target == target
                    and (op.surface.get("features") == feature_ids)]
        if existing:
            reply = QMessageBox.question(
                self, "Replace toolpath", "This surface already has a toolpath sketch. Replace it with one for the new tool?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return None
        stock_top = float(self.stock_mesh.bounds[5]) if self.stock_mesh is not None and self.stock_mesh.n_points else None
        plan = generate_toolpath_sketch(surface, tool, params, stock_top_z=stock_top, inch=self.units.display is LengthUnit.INCHES)
        if not plan.passes:
            QMessageBox.information(self, "Assign tool", "No toolpath fits this surface with that tool.")
            return None
        self._push_history("Assign tool to surface")
        manager = self.sketch_workflow
        for op in existing:
            old_sketch = op.surface.get("toolpath_sketch")
            manager.features = [f for f in manager.features if f.owner_sketch_id != old_sketch]
            for setup in self.setups:
                setup.operations = [o for o in setup.operations if o is not op]
        previous_owner = manager.active_owner
        sketch_id = manager.begin_sketch("XY plane")
        manager.sketches[sketch_id]["name"] = f"Toolpath · {tool.name}"
        manager.sketches[sketch_id]["part_index"] = part_index
        manager.sketches[sketch_id]["toolpath"] = True
        vertices = np.asarray(self.parts[part_index].mesh.points, dtype=float)
        for index, path in enumerate(plan.passes, start=1):
            feat = manager.create_feature("Toolpath", "XY plane", path.points, parent_feature_id=None, variant=f"Toolpath {path.kind}")
            feat.name = f"Toolpath {index:03d} · {path.kind}" + (f" · layer {path.layer}" if path.layer else "")
            first = np.asarray(path.points[0], dtype=float)
            near = int(np.argmin(np.linalg.norm(vertices - first, axis=1))) if len(vertices) else -1
            if near >= 0 and float(np.linalg.norm(vertices[near] - first)) <= plan.rounding_mm:
                manager.relations.append(Relation("anchor_model", [(feat.feature_id, 0)], vertices[near].tolist(), part_index=part_index))
            else:  # defined by X/Y/Z from the origin
                for axis in "XYZ":
                    value = float(first["XYZ".index(axis)])
                    feat.dimensions.append(SketchDimension(f"{feat.feature_id}_{axis}", axis, axis, value, target_ids=[feat.feature_id]))
        manager.active_owner = previous_owner
        kinds = (["Surface rough"] if "rough" in plan.kinds() else []) + ["Surface finish"]
        for kind in kinds:
            op = Operation(
                name=f"{len(self.operations) + 1:02d} · {kind}", kind=kind, tool=tool.name,
                rpm=self.spindle.value(), feed_mm_min=self.feed.value(), stepdown_mm=params.stepdown_mm,
                depth_mm=max(params.stepdown_mm, 0.1), direction=self.direction.currentText().casefold(),
                tool_diameter_mm=float(tool.effective_diameter_mm), target=target,
            )
            op.surface = {
                "part": part_index, "features": feature_ids, "params": params.to_dict(),
                "finish": kind == "Surface finish", "toolpath_sketch": sketch_id,
            }
            self.active_setup.operations.append(op)
        self.generate_action.setEnabled(True)
        self.export_button.setEnabled(True)
        self._refresh_sketch_tree()
        self._refresh_operation_stack()
        self._refresh_scene(reset_camera=False)
        self.statusBar().showMessage(
            f"Toolpath sketch: {len(plan.passes)} passes, stepover {plan.stepover_mm:.3f} mm, "
            f"rapids {plan.ordered_rapid_mm:.1f} mm.", 6000,
        )
        return sketch_id

    def _toolpath_sketch_passes(self, sketch_id: str, finish: bool) -> list:
        wanted = "Toolpath finish" if finish else "Toolpath rough"
        return [
            [tuple(map(float, p)) for p in np.asarray(f.points, dtype=float)]
            for f in self.sketch_workflow.features
            if f.owner_sketch_id == sketch_id and f.variant == wanted and len(f.points) >= 2
        ]

    def _surface_mesh_for(self, part_index: int, feature_ids) -> pv.PolyData | None:
        if not 0 <= part_index < len(self.parts):
            return None
        mesh = self.parts[part_index].mesh
        if mesh is None or mesh.n_cells == 0:
            return None
        if "feature_id" in mesh.cell_data and feature_ids:
            cells = np.flatnonzero(np.isin(mesh.cell_data["feature_id"], list(feature_ids)))
        else:
            cells = np.asarray(list(feature_ids) or range(mesh.n_cells))
        return mesh.extract_cells(cells).extract_surface() if cells.size else None

    def _selected_operation_ref(self) -> tuple[int, int] | None:
        ref = getattr(self, "selected_operation", None)
        if ref is not None and 0 <= ref[0] < len(self.setups) and 0 <= ref[1] < len(self.setups[ref[0]].operations):
            return ref
        ops = self.active_setup.operations
        return (self.active_setup_index, len(ops) - 1) if ops else None

    def duplicate_operation(self) -> None:
        ref = self._selected_operation_ref()
        if ref is None:
            self.statusBar().showMessage("Add an operation first; there is nothing to duplicate.", 5000)
            return
        self._push_history("Duplicate operation")
        ops = self.setups[ref[0]].operations
        clone = copy.deepcopy(ops[ref[1]])
        ops.insert(ref[1] + 1, clone)
        renumber(ops)
        self.selected_operation = (ref[0], ref[1] + 1)
        self._refresh_operation_stack()
        self._refresh_scene(reset_camera=False)

    def _operation_targets_from_selection(self) -> list[str]:
        targets: list[str] = []
        if hasattr(self, "sketch_tree"):
            for item in self.sketch_tree.selectedItems():
                data = item.data(0, Qt.ItemDataRole.UserRole)
                feat_id = data[1] if isinstance(data, (tuple, list)) and len(data) > 1 else None
                feat = self.sketch_workflow.get_feature(feat_id) if feat_id else None
                if feat is not None:
                    targets.append(feat.name)
        for part_index, feature_id in sorted(self.selected_features):
            if 0 <= part_index < len(self.parts):
                targets.append(f"{self.parts[part_index].name} · Feature {feature_id + 1}")
        return targets

    def assign_operation_to_selection(self) -> None:
        ref = self._selected_operation_ref()
        targets = self._operation_targets_from_selection()
        if ref is None or not targets:
            self.statusBar().showMessage("Select an operation and one or more features or sketches first.", 6000)
            return
        self._push_history("Assign operation to targets")
        ops = self.setups[ref[0]].operations
        source = ops[ref[1]]
        source.target = targets[0]
        for target in targets[1:]:
            clone = copy.deepcopy(source)
            clone.target = target
            ops.append(clone)
        renumber(ops)
        self.terminal_core.log("info", f"Assigned {source.kind} to {len(targets)} target(s).")
        self._refresh_operation_stack()
        self._refresh_scene(reset_camera=False)

    def _remove_operation(self, index: int) -> None:
        ops = self.active_setup.operations
        if not 0 <= index < len(ops):
            return
        self._push_history("Remove operation")
        ops.pop(index)
        has_ops = self._has_any_operations()
        self.generate_action.setEnabled(has_ops)
        self.export_button.setEnabled(has_ops)
        for i, op in enumerate(ops, start=1):
            op.name = f"{i:02d} · {op.kind}"
        self._refresh_operation_stack()
        self._refresh_scene()

    def _run_generation_gate(self, single_operation: bool = False) -> bool:
        """Every sketch must be Construction, Future operation, or have a tool path (unless a single op runs)."""
        self._solve_sketches()
        manual = bool(getattr(self, "manual_control_active", False))
        ok, blocking = generation_gate(self.sketch_workflow.features, self.setups, single_operation=single_operation, manual_control=manual)
        if ok:
            return True
        names = "\n".join(f"• {f.name}" for f in blocking[:12])
        answer = QMessageBox.question(
            self,
            "Untooled sketches",
            f"These sketches have no tool path:\n\n{names}\n\nMark all untooled sketches as Future operation and proceed?",
        )
        if answer != QMessageBox.StandardButton.Yes:
            self.terminal_core.log("warning", "Generation canceled: untooled sketches.")
            return False
        self._push_history("Mark untooled sketches as Future operation")
        mark_future(blocking)
        self._refresh_sketch_tree()
        self.terminal_core.log("info", f"Marked {len(blocking)} sketch(es) as Future operation.")
        return True

    def _prepare_gcode(self, single_op_ref: tuple[int, int] | None = None):
        """All generation checks, then the program. Returns (text, settings) or None."""
        if self.sketch_workflow.has_errors():
            self._critical_box(
                self,
                "Unresolved sketch errors",
                "Fix or revert red sketch errors before exporting G-code:\n\n"
                + "\n".join(self.sketch_workflow.blocking_errors()),
            )
            return None
        undefined = self._underdefined_tooled_sketches()
        if undefined:
            self._critical_box(
                self,
                "Under-defined sketches",
                "No code can be generated from under-defined geometry. Fully define these sketches "
                "(dimensions and relations, anchored to the origin, model or coordinates):\n\n" + "\n".join(undefined),
            )
            return None
        if not self._run_generation_gate(single_operation=single_op_ref is not None):
            return None
        if not self._generation_fit_allowed():
            return None
        if not self.operations:
            QMessageBox.warning(self, "No operations", "Add at least one operation before exporting G-code.")
            return None
        settings = self._gcode_settings()
        try:
            gcode_text = self._build_full_gcode_program(settings, single_op_ref=single_op_ref)
        except Exception as error:
            self._critical_box(self, "G-code generation failed", str(error))
            return None
        scale = 1.0 / 25.4 if settings.units_mode == "G20" else 1.0
        issues = validate_gcode_program(
            gcode_text,
            stock_bounds=tuple(v * scale for v in (settings.x_min_mm, settings.x_max_mm, settings.y_min_mm, settings.y_max_mm, 0.0, settings.stock_top_z_mm)),
            expected_units=settings.units_mode,
        )
        errors = [i for i in issues if i.severity == "error"]
        if errors:
            self._critical_box(
                self,
                "G-code validation failed",
                "\n".join(f"Line {e.line_number}: {e.message}" for e in errors),
            )
            return None
        if issues:
            proceed = QMessageBox.warning(
                self,
                "G-code validation warnings",
                "Warnings detected:\n\n"
                + "\n".join(f"Line {w.line_number}: {w.message}" for w in issues[:8])
                + "\n\nExport G-code anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if proceed != QMessageBox.StandardButton.Yes:
                return None
        return gcode_text, settings

    def _gcode_settings(self) -> GCodeSettings:
        if self.stock_mesh is not None and not self.stock_mesh.is_empty:
            xmin, xmax, ymin, ymax, _, zmax = self.stock_mesh.bounds
        else:
            xmin, ymin, zmax = 0.0, 0.0, 0.0
            xmax = float(self.stock_dimensions["X"].value())
            ymax = float(self.stock_dimensions["Y"].value())
        rec = recommend_cutting_params(
            material=self.stock_material.currentText(),
            diameter_mm=self._tool_diameter_mm(),
            flutes=self._current_flute_count(),
            multiplier=1.0,  # programs are nominal; the multiplier is applied live
            operation_kind=self.operation_kind.currentText(),
        )
        setup = self.active_setup
        return GCodeSettings(
            units_mode="G20" if self.units.display is LengthUnit.INCHES else "G21",
            safe_z_mm=float(zmax) + max(float(getattr(setup, "safe_z_mm", 5.0)), 1.0),
            stock_top_z_mm=float(zmax),
            x_min_mm=float(xmin),
            x_max_mm=float(xmax),
            y_min_mm=float(ymin),
            y_max_mm=float(ymax),
            manual_spindle=self.manual_spindle_box.isChecked(),
            recommended_rpm=rec.rpm,
        )

    def _post_name(self) -> str:
        """The name of the machine's G-code format, for the program and the setup sheet."""
        key = str((getattr(getattr(self, "current_machine", None), "post", None) or {}).get("dialect") or "grbl")
        return DIALECTS.get(key, f"{key} (not installed)")

    def export_gcode(self, single_op_ref: tuple[int, int] | None = None) -> None:
        if isinstance(single_op_ref, bool):  # QAction.triggered(bool)
            single_op_ref = None
        prepared = self._prepare_gcode(single_op_ref)
        if prepared is None:
            return
        gcode_text, _settings = prepared
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export G-code",
            start_dir(self.settings, "gcode"),
            gcode_filter(self.current_machine),
        )
        remember_dir(self.settings, "gcode", path)
        if not path:
            return
        try:
            text = export_program(gcode_text, self.current_machine, Path(path).stem)
        except FormatError as error:
            self._critical_box(self, "G-code is not exported", str(error))
            return
        Path(path).write_text(text, encoding="utf-8")
        self.statusBar().showMessage(f"Exported G-code to {Path(path).name}", 5000)
    def recognize_dynamic_features(self):
        part_meshes = list(getattr(self, "part_meshes", []))
        stock_mesh = getattr(self, "stock_mesh", None)
        sketch_features = list(getattr(self, "sketch_features", []))
        return self.feature_recognizer.analyze(
            part_meshes=part_meshes,
            stock_mesh=stock_mesh,
            sketch_features=sketch_features,
        )

    def _underdefined_tooled_sketches(self) -> list[str]:
        """Non-construction sketch entities that have an operation but are not fully defined (or broken)."""
        self._solve_sketches()
        targets = {op.target for setup in self.setups for op in setup.operations}
        return [
            f"{f.name}: {f.status_label}"
            for f in self.sketch_workflow.features
            if not f.construction and (f.has_error or f.is_underdefined)
            and (f.name in targets or f.feature_id in targets or f.assigned_operation_name)
        ]

    def _operation_path_xy(self, op) -> list[tuple[float, float]] | None:
        """Closed XY contour of the sketch entity an operation targets (None: use the stock bounds)."""
        feat = next((f for f in self.sketch_workflow.features if op.target in (f.name, f.feature_id)), None)
        if feat is None or is_construction_entity(feat) or feat.has_error or feat.state != "defined":
            return None
        pts = np.asarray(feat.active_points, dtype=float)
        if len(pts) < 2:
            return None
        return [(float(x), float(y)) for x, y, _z in pts]

    def _operation_segments(self, op, setup, settings) -> list:
        if str(op.kind) in self.LATHE_KINDS:
            return self._turning_segments(op)
        if str(op.kind) == "Cut":
            return self._cut_operation_segments(op)
        if str(op.kind) in ("Engrave", "Etch") and getattr(setup, "work_type", "") == "surface":
            from basicam.job_type import follow_surface

            height_at = self._surface_height_function(setup)
            flat = self._operation_segments_plain(op, setup, settings)
            if height_at is None:
                return flat
            machine = getattr(self, "current_machine", None)
            laser = machine is not None and machine.process in ("laser", "rotary_laser", "laser_lathe")
            params = self._process_params_for(op) if laser else None
            offset = float(params.focus_offset_mm) if params is not None else -abs(float(op.depth_mm))
            return follow_surface(flat, height_at, offset)
        segments = self._rotary_operation_segments(op, setup, self._operation_segments_plain(op, setup, settings))
        if getattr(setup, "tool_orientation", None):
            segments = self._positional_segments(setup, segments)
        return segments

    def _operation_segments_plain(self, op, setup, settings) -> list:
        bounds_xy = (float(settings.x_min_mm), float(settings.x_max_mm), float(settings.y_min_mm), float(settings.y_max_mm))
        surface = getattr(op, "surface", None)
        passes = None
        if surface and surface.get("toolpath_sketch"):
            passes = self._toolpath_sketch_passes(surface["toolpath_sketch"], bool(surface.get("finish", True))) or None
        elif surface:
            mesh = self._surface_mesh_for(int(surface.get("part", 0)), surface.get("features", []))
            if mesh is not None:
                params = SurfaceParams.from_dict(surface.get("params"))
                finish = bool(surface.get("finish", True))
                params.remove_bulk = not finish
                plan = plan_surface(mesh, params, stock_top_z=float(settings.stock_top_z_mm), finish=finish)
                passes = plan.passes or None
        contour_paths, drill_points = (None, None) if passes else self._operation_contour_inputs(op)
        machine = getattr(self, "current_machine", None)
        if machine is not None:  # v10 Block 9: approach / plunge never faster than the max Z rate
            rates = tuple(getattr(machine, "max_feed_mm_min", ()) or ())
            self.toolpath_dynamics.config.max_z_feed_mm_min = float(rates[2]) if len(rates) > 2 else 0.0
        tool = self._find_tool_definition(op)
        return self.toolpath_dynamics.build_operation_segments(
            op, setup=setup, stock_top_z_mm=float(settings.stock_top_z_mm), bounds_xy=bounds_xy,
            path_xy=self._operation_path_xy(op), surface_passes=passes,
            contour_paths=contour_paths, drill_points=drill_points,
            undercut=bool(getattr(tool, "is_undercut", False)) and not passes,
        )

    def _undercut_refusal(self, kind: str) -> bool:
        """An undercut tool only cuts what it can enter and leave sideways: True (with the reason shown) if not."""
        from basicam.cut_direction import is_undercut_tool, undercut_problem

        name = self.tool_name.currentText()
        tool = next((t for t in getattr(self, "tools", []) or [] if t.name == name), None)
        if not is_undercut_tool(tool):
            return False
        probe = Operation(name="", kind=kind, tool=name, rpm=0, feed_mm_min=0.0, stepdown_mm=0.0, depth_mm=0.0,
                          direction="", target=self.operation_target)
        probe.profile_side = self.profile_side.currentText()
        probe.ramp_mode = self.ramp_mode.currentText()
        reason = undercut_problem(probe)
        if not reason:
            return False
        self.terminal_core.log("warning", f"Operation not added: {reason}")
        self.statusBar().showMessage(reason, 8000)
        QMessageBox.warning(self, "Undercut tool", reason)
        return True

    def _peck_toggled(self, on: bool) -> None:
        """Peck depth only with Peck drilling on; it starts at 1x the drill diameter."""
        self.peck_depth.setEnabled(bool(on))
        if on and float(self.peck_depth.value()) <= 0.0:
            from basicam.drilling import default_peck_mm

            self.peck_depth.setValue(default_peck_mm(self._tool_diameter_mm()))

    def suggest_hole_tools(self, hole_diameter_mm: float, depth_mm: float | None = None) -> list:
        """v10 Block 8: [(role, tool)] for a hole: centre / pilot + drill, else an end mill smaller than the hole
        (circular interpolation), else [] (the tool stays blank). Only tools the machine's holder clamps."""
        from basicam.drilling import hole_tool_plan
        from basicam.tool_holding import shank_fits_system

        holding = self._machine_holding()

        def holder_ok(tool) -> bool:
            if not holding:
                return True
            shank = float(getattr(tool, "shank_diameter_mm", 0.0) or getattr(tool, "diameter_mm", 0.0))
            return shank_fits_system(holding, shank)

        return hole_tool_plan(hole_diameter_mm, getattr(self, "tools", []), holder_ok, depth_mm)

    def _apply_hole_defaults(self, feat) -> None:
        """A circle sketch as the target: pick the hole's default tool and operation kind (blank if none fits)."""
        from basicam.sketch_workflow import is_construction_entity

        if feat is None or feat.kind != "Circle" or is_construction_entity(feat):
            return
        pts = np.asarray(feat.active_points, dtype=float)
        if len(pts) < 3:
            return
        centre = pts.mean(axis=0)
        diameter = 2.0 * float(np.mean(np.linalg.norm(pts - centre, axis=1)))
        plan = self.suggest_hole_tools(diameter, float(self.depth.value()) if hasattr(self, "depth") else None)
        if not plan:
            self.statusBar().showMessage(f"No tool in the inventory fits a {diameter:.2f} mm hole: choose one.", 6000)
            return
        role, tool = plan[0]
        kind = "Drill" if role in ("centre", "pilot", "drill") else "Pocket"
        index = self.tool_name.findText(tool.name)
        if index >= 0:
            self.tool_name.setCurrentIndex(index)
        if self.operation_kind.findText(kind) >= 0:
            self.operation_kind.setCurrentText(kind)
        names = ", then ".join(f"{t.name} ({r})" for r, t in plan)
        self.statusBar().showMessage(f"Hole {diameter:.2f} mm: {names}.", 8000)

    def _update_contour_fields(self, kind: str) -> None:
        if kind in ("Engrave", "Etch") and hasattr(self, "setups"):
            QTimer.singleShot(0, lambda: self._maybe_ask_job_type(kind))
        for widget in (self.profile_side, self.profile_side_label):
            widget.setVisible(kind == "Profile")
        for widget in (self.peck_depth, self.peck_depth_label, self.peck_toggle):
            widget.setVisible(kind == "Drill")
        self.predrilled_box.setVisible(kind in ("Ream", "Tap"))

    def _sketch_problems_for(self, feat) -> list:
        """Check Sketch problems of the sketch an entity belongs to (block tool assignment)."""
        from basicam.contours import check_sketch

        group = [f for f in self.sketch_workflow.features if (f.owner_sketch_id or "_") == (feat.owner_sketch_id or "_")]
        return [p for p in check_sketch(group) if not p.entity_ids or feat.feature_id in p.entity_ids]

    def _operation_contour_inputs(self, op) -> tuple[list | None, list | None]:
        """Pocket / Profile / Trace / Drill: tool-centre paths or drill points from the target's
        sketch contours (v2 Block 8). (None, None) for the other kinds."""
        from basicam.contours import build_contours, pocket_rings, profile_path, region_containing

        kind = str(op.kind)
        if kind not in ("Pocket", "Profile", "Trace", "Drill", "Ream", "Tap", "Engrave"):
            return None, None
        feat = next((f for f in self.sketch_workflow.features if op.target in (f.name, f.feature_id)), None)
        if feat is None or is_construction_entity(feat) or feat.has_error or feat.state != "defined":
            return None, None
        group = [
            f for f in self.sketch_workflow.features
            if (f.owner_sketch_id or "_") == (feat.owner_sketch_id or "_") and not f.has_error
        ]
        contours = build_contours(group)
        radius = float(op.tool_diameter_mm) / 2.0
        if is_text(feat) and kind in ("Pocket", "Profile", "Trace", "Engrave"):  # v12 Block 5
            diameter = float(op.tool_diameter_mm)
            paths = tool_paths(feat, contours.plane, kind, str(op.profile_side), diameter,
                               max(0.05, float(op.stepover_ratio)) * diameter)
            thin = skipped_parts(feat, contours.plane, diameter) if kind == "Pocket" else 0
            if thin:
                self.terminal_core.log("warning", f"{op.name}: {thin} part(s) of the letters are thinner than the "
                                                  f"{diameter:g} mm tool and are left out. Use a smaller tool.")
            return [[(x, y) for x, y, _z in contours.to_world(p)] for p in paths], None

        def xy(uv_path):
            return [(x, y) for x, y, _z in contours.to_world(uv_path)]

        if kind in ("Drill", "Ream", "Tap"):
            points = [(float(p[0]), float(p[1])) for p, _id in contours.points]
            return None, points or None
        if kind == "Trace":
            from shapely.geometry import LineString

            target_line = LineString([tuple(map(float, contours.plane.world_to_uv(p))) for p in feat.points])
            chain = min(contours.chains, key=lambda c: c.distance(target_line), default=None)
            coords = list(chain.coords) if chain is not None and chain.distance(target_line) < 1e-6 else list(target_line.coords)
            return [xy(coords)], None
        region = region_containing(contours, {feat.feature_id})
        if region is None:
            return None, None
        if kind == "Pocket":
            rings = pocket_rings(region, radius, max(0.05, float(op.stepover_ratio)) * float(op.tool_diameter_mm))
        elif kind == "Engrave":
            rings = profile_path(region, "On", radius)  # engraving follows the line itself
        else:
            rings = profile_path(region, str(op.profile_side), radius)
        return ([xy(r) for r in rings] or None), None

    def _build_full_gcode_program(self, settings, single_op_ref: tuple[int, int] | None = None) -> str:
        if self.sketch_workflow.has_errors() or self._underdefined_tooled_sketches():
            raise ValueError("Sketch errors or under-defined tooled sketches; G-code is not generated.")
        manual = bool(getattr(self, "manual_control_active", False))
        ok, blocking = generation_gate(
            self.sketch_workflow.features, self.setups, single_operation=single_op_ref is not None, manual_control=manual
        )
        if not ok:
            raise ValueError("Untooled sketches: " + ", ".join(f.name for f in blocking[:8]))
        setups = list(getattr(self, "setups", []))
        if single_op_ref is not None:
            setup = setups[single_op_ref[0]]
            ops = [setup.operations[single_op_ref[1]]]
        else:
            setup = setups[getattr(self, "active_setup_index", 0)] if setups else None
            ops = list(getattr(self, "operations", []))
        all_segments = []
        for op in ops:
            all_segments.extend(self._operation_segments(op, setup, settings))
        self.toolpath_player.set_segments(all_segments)
        self._segments_key = self._toolpath_state_key() if single_op_ref is None else 0  # one operation is not the whole job
        if self._is_lathe():
            lathe_problems = self.lathe_violations(all_segments)
            if lathe_problems:
                for problem in lathe_problems[:10]:
                    self.terminal_core.log("error", problem.text)
                raise ValueError("Lathe keep-out refused the program:\n" + "\n".join(p.text for p in lathe_problems[:10]))
        if self._is_lathe() and all(str(op.kind) in self.LATHE_KINDS for op in ops if ops):
            program = self._lathe_program(all_segments, ops)
            self._program_aux_kinds = []
            return program
        changer, table = self._tool_changer_and_table()
        machine_for_aux = getattr(self, "current_machine", None)
        outputs = machine_for_aux.aux_output_list() if machine_for_aux is not None else []
        have = {o.kind for o in outputs}
        aux_by_op = {op.name: [k for k in self._operation_aux(op) if k in have] for op in ops}
        for op_name, aux_name in self._missing_operation_aux():
            self.terminal_core.log("warning", f"{op_name}: {aux_name} is not on this machine; left out of the program.")
        missing = tools_not_loaded(changer, table, [op.tool for op in ops])
        if missing:
            self.terminal_core.log(
                "warning",
                "Not in the tool changer: " + ", ".join(missing) + ". Load them in the tool table, or they are changed by hand (M0).",
            )
        inches = str(settings.units_mode).upper() == "G20"
        safe_z = float(getattr(setup, "safe_z_mm", 10.0) or 10.0) + float(settings.stock_top_z_mm)

        def change(tool_name: str, first: bool) -> list[str]:
            if first and not changer.automatic:
                return []  # the first tool is already in the spindle
            indexed = bool(getattr(self.current_machine, "indexed_holders", False)) if self.current_machine else None
            return tool_change_block(changer, table, tool_name, safe_z, inches, indexed=indexed)

        post = getattr(self.current_machine, "post", None)
        spec, offset = self.post_compiler.spec, str(getattr(setup, "work_offset", "G54"))
        spec.name, spec.controller = self._post_name(), ""
        spec.program_header, spec.program_footer = program_lines(post, offset, str(settings.units_mode))
        program = self.post_compiler.compile_segments(
            all_segments,
            units_code=str(settings.units_mode),
            manual_spindle=bool(settings.manual_spindle),
            work_offset=str(getattr(setup, "work_offset", "G54")),
            tool_change_lines=change,
            op_start_lines=lambda name: aux_lines(outputs, aux_by_op.get(name, []), True),
            op_end_lines=lambda name: aux_lines(outputs, aux_by_op.get(name, []), False),
        )
        self._program_aux_kinds = sorted({k for kinds in aux_by_op.values() for k in kinds})
        by_name = {t.name: t for t in getattr(self, "tools", [])}
        by_number = {n: by_name.get(e.tool) for n, e in table.pockets.items() if e.tool in by_name}
        violations = self.motion_guard.check_program_text(program, tools_by_number=by_number, tools_by_name=by_name)
        if violations:
            self.motion_guard.report(violations, "G-code generation", show_dialog=False)
            raise ValueError(
                "Motion guard refused the program:\n" + "\n".join(v.text() for v in violations[:10])
            )
        if not self.motion_guard.work_offset_known():
            self.terminal_core.log(
                "info", "Work offset unknown: machine limits will be checked again before streaming."
            )
        return program

    def _stock_dims_mm(self) -> dict[str, float]:
        """Stock X/Y/Z as numbers (the window stores them as spin boxes)."""
        dims = getattr(self, "stock_dimensions", None) or {"X": 100.0, "Y": 80.0, "Z": 20.0}
        return {axis: float(v.value()) if hasattr(v, "value") else float(v) for axis, v in dims.items()}

    def _stock_material_name(self) -> str:
        material = getattr(self, "stock_material", None)
        if hasattr(material, "currentText"):
            return material.currentText() or "Unspecified"
        return str(material or "Unspecified")

    def export_setup_sheet(self, out_dir):
        summary = build_setup_sheet_summary(
            job_name=getattr(self, "job_name", "Untitled job"),
            job_notes=getattr(self, "job_notes", ""),
            stock_material=self._stock_material_name(),
            stock_dimensions=self._stock_dims_mm(),
            setups=list(getattr(self, "setups", [])),
            dynamics=self.toolpath_dynamics,
            post_name=self._post_name(),
        )
        return write_setup_sheet_files(summary, out_dir)
    def apply_inventory_tool(self, index: int):
        """Tools & Speeds > Load: select an inventory tool for the operation being edited."""
        if not 0 <= index < len(self.tools):
            return None
        tool = self.tools[index]
        if hasattr(self, "tool_name"):
            combo_index = self.tool_name.findData(index)
            if combo_index >= 0:
                self.tool_name.setCurrentIndex(combo_index)
        self._apply_tool_to_operation(index)
        if hasattr(self, "flutes_spin"):
            self.flutes_spin.setValue(max(1, min(int(tool.flute_count or 1), self.flutes_spin.maximum())))
        return tool

    def validate_gcode_and_toolpaths(self, gcode_text: str = "") -> list[GCodeValidationIssue]:
        return self.gcode_validator.validate(
            gcode_text=gcode_text,
            operations=list(getattr(self, "operations", [])),
            setups=list(getattr(self, "setups", [])),
            stock_dimensions=self._stock_dims_mm(),
        )
    def recommend_feeds_and_speeds(self, flutes: int = 2, max_rpm: int = 24000):
        material = self._stock_material_name()
        dia = float(self._tool_diameter_mm()) if hasattr(self, "tool_diameter") else 6.0
        kind = self.operation_kind.currentText() if hasattr(self, "operation_kind") else "Rough"
        rec = self.feeds_speeds_calc.recommend(
            material=material,
            tool_diameter_mm=dia,
            flutes=flutes,
            operation_kind=kind,
            max_rpm=max_rpm,
        )
        if hasattr(self, "spindle"):
            self.spindle.setValue(int(rec.rpm))
        if hasattr(self, "feed"):
            self.feed.setValue(float(rec.feed_mm_min))
        if hasattr(self, "stepdown"):
            self.stepdown.setValue(float(rec.stepdown_mm))
        return rec

    def check_toolpath_collisions(self, segments):
        dia = float(self._tool_diameter_mm()) if hasattr(self, "tool_diameter") else 6.0
        dims = self._stock_dims_mm()
        return self.fixture_manager.check_segments(
            segments=segments,
            tool_diameter_mm=dia,
            stock_dimensions=dims,
        )

    def export_full_cam_package(self, out_dir, gcode_text: str, segments=None):
        summary_paths = self.export_setup_sheet(out_dir)
        md_text = summary_paths["markdown"].read_text(encoding="utf-8")
        json_data = json.loads(summary_paths["json"].read_text(encoding="utf-8"))
        collision_report = self.check_toolpath_collisions(segments) if segments is not None else None
        return export_cam_package(
            out_dir=out_dir,
            job_name=getattr(self, "job_name", "Untitled job"),
            gcode_text=export_program(gcode_text, self.current_machine, getattr(self, "job_name", "")),
            setup_sheet_md=md_text,
            setup_sheet_json=json_data,
            collision_report=collision_report,
        )
    def check_machine_envelope(self, segments):
        return self.envelope_checker.check_segments(segments)

    def estimate_stock_removal(self):
        return self.stock_removal_estimator.estimate(
            stock_dimensions=self._stock_dims_mm(),
            operations=list(getattr(self, "operations", [])),
            setups=list(getattr(self, "setups", [])),
        )
    def _current_flute_count(self) -> int:
        idx = self.tool_name.currentIndex()
        if 0 <= idx < len(self.tools):
            return max(int(self.tools[idx].flute_count), 1)
        return 2

    def _on_manual_spindle_toggled(self, checked: bool) -> None:
        self.recommended_rpm_label.setVisible(checked)
        self._apply_recommended_defaults()

    def _on_speed_slider_changed(self, value: int) -> None:
        """Speed multiplier: confirm once per session above 100%; GRBL overrides up to 200%;
        beyond that only with the gate (F words scaled while streaming, clamped to the machine maximum)."""
        requested = slider_to_multiplier(value)
        if requested > 1.0 and not self.multiplier_state.confirmed_above_100:
            answer = QMessageBox.question(
                self, "Speed above 100%",
                "Run faster than the programmed feeds? This is asked once per session.",
            )
            if answer != QMessageBox.StandardButton.Yes:
                self._set_slider_quietly(1.0)
                requested = 1.0
            else:
                self.multiplier_state.confirmed_above_100 = True
        program_max = max((s.feed_mm_min for s in getattr(self.toolpath_player, "segments", []) if s.kind not in ("rapid", "retract")), default=None)
        effective = clamp_multiplier(
            requested, self.safety.allows("speed_multiplier_over_limit"),
            machine_max_feed(self.grbl_settings, self.current_machine), program_max,
        )
        if effective < requested - 1e-9:
            self.terminal_core.log(
                "warning",
                f"Speed multiplier capped at {effective:.2f}x "
                + ("(GRBL override limit; enable it in Settings > Advanced to go further)." if effective <= 2.0 else "(machine maximum rate)."),
            )
            self._set_slider_quietly(effective)
        self.speed_multiplier = effective
        self.multiplier_state.history.append(effective)
        override, self.stream_feed_scale = split_multiplier(effective)
        self.speed_factor_label.setText(f"{effective:.2f}x")
        self._send_overrides(override)
        self._update_cycle_estimate()

    def _set_slider_quietly(self, multiplier: float) -> None:
        self.speed_slider.blockSignals(True)
        self.speed_slider.setValue(multiplier_to_slider(multiplier))
        self.speed_slider.blockSignals(False)
        self.speed_factor_label.setText(f"{multiplier:.2f}x")

    def _send_overrides(self, override: float) -> None:
        """Feed override (and spindle, unless the spindle speed is manual); rapids stay at 100%."""
        if self.grbl_controller is None or self.grbl_capabilities is None:
            return
        try:
            for byte in override_bytes(override, "feed"):
                self.grbl_controller.send_realtime(byte)
            if not self.manual_spindle_box.isChecked():
                for byte in override_bytes(override, "spindle"):
                    self.grbl_controller.send_realtime(byte)
            self.terminal_core.log("command", f"Overrides: feed {override * 100:.0f}%" + ("" if self.manual_spindle_box.isChecked() else f", spindle {override * 100:.0f}%"))
        except Exception as error:
            self.terminal_core.log("error", f"Override not sent: {error}")

    def _update_cycle_estimate(self) -> None:
        """Current operation (elapsed / remaining) and estimated total, from the run or preview position."""
        if not hasattr(self, "cycle_current_label"):
            return
        segments = list(getattr(self.toolpath_player, "segments", []) or [])
        if not segments:
            self.cycle_current_label.setText("Current operation: -")
            self.cycle_total_label.setText("Estimated total: generate or preview a program")
            return
        if self.cycle_estimator is None or self.cycle_estimator.segments != segments:
            self.cycle_estimator = CycleEstimator(segments, self.current_machine)
        est = self.cycle_estimator
        position = self.stream_index if self._program_running() else int(getattr(self.toolpath_player, "current_index", 0))
        if self._program_running():
            est.tick()
        op, done, left = est.operation_times(position, self.speed_multiplier)
        elapsed = est.elapsed_s if self._program_running() else done
        self.cycle_current_label.setText(f"Current operation: {op or '-'} · {format_duration(elapsed)} / {format_duration(left)} left")
        total = est.elapsed_s + est.remaining(position, self.speed_multiplier) if self._program_running() else est.total(self.speed_multiplier)
        self.cycle_total_label.setText(f"Estimated total: {format_duration(total)} at {self.speed_multiplier:.2f}x")

    def _apply_recommended_defaults(self, *_args) -> None:
        if (
            not hasattr(self, "stock_material")
            or not hasattr(self, "tool_diameter")
            or not hasattr(self, "overlap")
            or not hasattr(self, "manual_spindle_box")
        ):
            return
        material = self.stock_material.currentText()
        rec = recommend_cutting_params(
            material=material,
            diameter_mm=self._tool_diameter_mm(),
            flutes=self._current_flute_count(),
            multiplier=1.0,  # programs are nominal; the multiplier is applied live
            operation_kind=self.operation_kind.currentText(),
        )
        if hasattr(self, "recommended_rpm_label"):
            self.recommended_rpm_label.setText(f"Recommended spindle: {rec.rpm} RPM ({material})")
        if not self.manual_spindle_box.isChecked():
            self.spindle.blockSignals(True)
            self.spindle.setValue(rec.rpm)
            self.spindle.blockSignals(False)
        self.feed.blockSignals(True)
        self.stepdown.blockSignals(True)
        careful = experience.feed_factor(self.safety.mode)  # v12: Beginner starts slower and shallower
        self.feed.setValue(rec.feed_mm_min * careful)
        self.stepdown.setValue(rec.stepdown_mm * careful)
        self.feed.blockSignals(False)
        self.stepdown.blockSignals(False)
        self._apply_default_overlap()

    def _add_new_setup(self) -> None:
        next_num = len(self.setups) + 1
        default_orientations = ["Top (+Z)", "Front (-Y)", "Right (+X)", "Back (+Y)", "Left (-X)", "Bottom (-Z)"]
        orient = default_orientations[(next_num - 1) % len(default_orientations)]
        color = SETUP_PALETTE[(next_num - 1) % len(SETUP_PALETTE)]
        self.setups.append(
            MachiningSetup(
                name=f"Setup {next_num}",
                orientation=orient,
                origin_mm=(0.0, 0.0, 0.0),
                color=color,
            )
        )
        self.active_setup_index = len(self.setups) - 1
        self.setup_orientation_combo.blockSignals(True)
        self.setup_orientation_combo.setCurrentText(orient)
        self.setup_orientation_combo.blockSignals(False)
        self._refresh_operation_stack()
        self._refresh_scene(reset_camera=False)
        self.statusBar().showMessage(f"Created {self.active_setup.name} ({orient})", 4000)

    def _on_setup_orientation_changed(self, orientation: str) -> None:
        self.active_setup.orientation = source_text(orientation)
        self._refresh_operation_stack()

    def _apply_selection_to_active_setup(self) -> None:
        if self.selected_feature is None or not self.parts:
            self.statusBar().showMessage("Pick a face or feature first to set setup orientation/origin.", 4000)
            return
        part_index, feature_id = self.selected_feature
        if not 0 <= part_index < len(self.parts):
            return
        mesh = self.parts[part_index].mesh
        cells = (
            np.flatnonzero(mesh.cell_data["feature_id"] == feature_id)
            if "feature_id" in mesh.cell_data
            else np.asarray(sorted(self.selected_cells.get(part_index, set())), dtype=int)
        )
        if len(cells) == 0:
            return
        points = np.concatenate([mesh.get_cell(int(c)).points for c in cells])
        center = points.mean(axis=0)
        self.active_setup.origin_mm = (float(center[0]), float(center[1]), float(center[2]))
        self.active_setup.orientation = "Custom face"
        self.setup_orientation_combo.blockSignals(True)
        self.setup_orientation_combo.setCurrentText("Custom face")
        self.setup_orientation_combo.blockSignals(False)
        self._refresh_operation_stack()
        self._refresh_scene(reset_camera=False)
        self.statusBar().showMessage(
            f"{self.active_setup.name} origin set to ({center[0]:.2f}, {center[1]:.2f}, {center[2]:.2f})",
            4000,
        )

    def _refresh_operation_stack(self) -> None:
        self._update_operation_form_visibility()
        while self.operation_stack.count():
            item = self.operation_stack.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        if not self._has_any_operations() and len(self.setups) == 1:
            empty = QLabel("No operations yet")
            empty.setObjectName("mutedText")
            self.operation_stack.addWidget(empty)

        self._recolour_setups()
        for s_idx, setup in enumerate(self.setups):
            is_active = s_idx == self.active_setup_index
            header_btn = QPushButton(
                f"{'▸ ' if is_active else '  '}{setup.name} · {setup.orientation} ({len(setup.operations)})"
            )
            header_btn.setStyleSheet(
                f"QPushButton {{ text-align: left; font-weight: 700; border-left: 8px solid {setup.color}; }}"
            )
            header_btn.setToolTip("Make this the active setup: new operations go here.")
            header_btn.clicked.connect(lambda checked=False, idx=s_idx: self._select_setup(idx))
            self.operation_stack.addWidget(header_btn)

            for op_idx, operation in enumerate(setup.operations):
                row = OperationRow(s_idx, op_idx, self._select_operation_row)
                row.setObjectName("operationRow")
                row.base_color = setup.color
                self._style_operation_row(row, getattr(self, "selected_operation", None) == (s_idx, op_idx))
                row.setToolTip("Click to select; drag to reorder.")
                row_layout = QVBoxLayout(row)
                row_layout.setContentsMargins(9, 7, 9, 7)
                row_layout.setSpacing(3)
                title = QLabel(operation.name)
                title.setObjectName("operationTitle")
                row_layout.addWidget(title)
                detail = QLabel(
                    f"{operation.tool} · {getattr(operation, 'kind', '') or 'operation'} · {operation.feed_mm_min:g} mm/min · "
                    f"{operation.depth_mm:g} mm depth · {operation.target}"
                )
                detail.setObjectName("operationDetail")
                detail.setWordWrap(True)
                row_layout.addWidget(detail)
                token, status_text = self._operation_status(operation)
                status = QLabel(status_text)  # v7 Block 9: status at a glance, icon and words
                status.setObjectName("operationStatus")
                status.setStyleSheet(f"color: {theme_color(token)}; font-weight: 700;")
                row_layout.addWidget(status)

                controls = QHBoxLayout()
                controls.addStretch(1)
                run_one = QPushButton("G-code")
                run_one.setToolTip("Generate G-code for this operation only (single-operation run).")
                run_one.clicked.connect(lambda checked=False, si=s_idx, oi=op_idx: self.export_gcode((si, oi)))
                controls.addWidget(run_one)
                up = QPushButton("↑")
                up.setFixedWidth(28)
                up.clicked.connect(
                    lambda checked=False, si=s_idx, oi=op_idx: self._move_setup_operation(si, oi, -1)
                )
                controls.addWidget(up)
                down = QPushButton("↓")
                down.setFixedWidth(28)
                down.clicked.connect(
                    lambda checked=False, si=s_idx, oi=op_idx: self._move_setup_operation(si, oi, 1)
                )
                controls.addWidget(down)
                remove = QPushButton("×")
                remove.setFixedWidth(28)
                remove.clicked.connect(
                    lambda checked=False, si=s_idx, oi=op_idx: self._remove_setup_operation(si, oi)
                )
                controls.addWidget(remove)
                row_layout.addLayout(controls)
                self.operation_stack.addWidget(row)

        warnings = operation_warnings(self.operations)
        from basicam.tooling import stick_out_warning

        by_name = {t.name: t for t in getattr(self, "tools", [])}
        for op in self.operations:  # v10 Block 4: the holder must clear the work
            text = stick_out_warning(by_name.get(op.tool), float(getattr(op, "depth_mm", 0.0) or 0.0))
            if text and text not in warnings:
                warnings.append(f"{op.name}: {text}")
        self.warning_label = QLabel("\n".join(f"⚠ {warning}" for warning in warnings))
        self.warning_label.setObjectName("warningText")
        self.warning_label.setWordWrap(True)
        if warnings:
            self.operation_stack.addWidget(self.warning_label)
        self.operation_stack.addStretch(1)
        if hasattr(self, "sketch_tree"):
            self._refresh_sketch_tree()

    def _select_setup(self, index: int) -> None:
        if 0 <= index < len(self.setups):
            self.active_setup_index = index
            self.setup_orientation_combo.blockSignals(True)
            self.setup_orientation_combo.setCurrentText(self.active_setup.orientation)
            self.setup_orientation_combo.blockSignals(False)
            self._load_setup_fields()
            self._refresh_operation_stack()
            self._refresh_scene(reset_camera=False)

    @staticmethod
    def _style_operation_row(row, selected: bool) -> None:
        """v7 Block 9: a thick bar in the setup colour; the selected row outlined in the accent with a light
        tint of its setup colour; text always in the normal text colour."""
        color = getattr(row, "base_color", "") or theme_color("highlight")
        value = color.lstrip("#")
        r, g, b = (int(value[i:i + 2], 16) for i in (0, 2, 4)) if len(value) == 6 else (90, 140, 220)
        tint = f"background: rgba({r}, {g}, {b}, 0.16);" if selected else ""
        outline = (f"border-top: 2px solid {theme_color('accent_text')}; border-right: 2px solid {theme_color('accent_text')};"
                   f" border-bottom: 2px solid {theme_color('accent_text')};") if selected else ""
        row.setStyleSheet(
            f"QFrame#operationRow {{ margin-left: 14px; border-left: {9 if selected else 7}px solid {color}; {tint} {outline} }}"
        )

    def _recolour_setups(self) -> None:
        """Setups that carry a palette colour take the active theme's colour in the same slot (an own pick stays)."""
        for setup in getattr(self, "setups", []):
            index = setup_palette_index(setup.color)
            if index is not None and SETUP_PALETTE:
                setup.color = SETUP_PALETTE[index % len(SETUP_PALETTE)]

    def _operation_status(self, operation) -> tuple[str, str]:
        """(theme token, text) for the operation row's status line."""
        tools = {t.name for t in getattr(self, "tools", [])}
        if not operation.tool or operation.tool not in tools:
            return "warning", "⚠ No tool assigned"
        target = str(operation.target or "")
        feat = next((f for f in self.sketch_workflow.features if target in (f.name, f.feature_id)), None)
        if feat is not None:
            if getattr(feat, "has_error", False):
                return "error", "✖ Target sketch has an error"
            if getattr(feat, "state", "defined") != "defined" and not feat.construction:
                return "warning", "⚠ Target sketch is under-defined"
        return "ok", "✓ Ready"

    def _select_operation_row(self, setup_idx: int, op_idx: int) -> None:
        self.selected_operation = (setup_idx, op_idx)
        for row in self.operation_stack_area.findChildren(OperationRow):
            self._style_operation_row(row, (row.setup_index, row.op_index) == self.selected_operation)

    def _drop_operation(self, src: tuple[int, int], dst: tuple[int, int]) -> None:
        if src == dst or (src[0] == dst[0] and dst[1] == src[1] + 1):
            return
        self._push_history("Reorder operations")
        if move_operation(self.setups, src, dst):
            self.selected_operation = None
            self._refresh_operation_stack()
            self._refresh_scene(reset_camera=False)

    def _move_setup_operation(self, setup_idx: int, op_idx: int, offset: int) -> None:
        ops = self.setups[setup_idx].operations
        target = op_idx + offset
        if not 0 <= target < len(ops):
            return
        self._push_history("Reorder operations")
        ops[op_idx], ops[target] = ops[target], ops[op_idx]
        for i, op in enumerate(ops, start=1):
            op.name = f"{i:02d} · {op.kind}"
        self._refresh_operation_stack()

    def _remove_setup_operation(self, setup_idx: int, op_idx: int) -> None:
        ops = self.setups[setup_idx].operations
        ops.pop(op_idx)
        for i, op in enumerate(ops, start=1):
            op.name = f"{i:02d} · {op.kind}"
        has_ops = self._has_any_operations()
        self.generate_action.setEnabled(has_ops)
        self.export_button.setEnabled(has_ops)
        self._refresh_operation_stack()
        self._refresh_scene(reset_camera=False)

    def _renumber_operations(self) -> None:
        for index, operation in enumerate(self.operations, start=1):
            operation.name = f"{index:02d} · {operation.kind}"

    def start_measurement(self) -> None:
        if not self.parts:
            self.measure_result.setText("Import a part to measure")
            return
        self.measure_active = True
        self.measure_points.clear()
        self.measure_button.setText("Pick two points…")
        self.measure_result.setText("Click two points on the model")
        self.plotter.enable_point_picking(
            callback=self._on_measure_point,
            show_message=False,
            use_mesh=True,
            show_point=True,
            left_clicking=True,
        )

    def _on_measure_point(self, point: np.ndarray | None) -> None:
        if not self.measure_active or point is None:
            return
        self.measure_points.append(np.asarray(point, dtype=float))
        if len(self.measure_points) == 1:
            self.measure_result.setText("First point set · click the second point")
            return
        first, second = self.measure_points
        deltas = np.abs(second - first)
        distance = math.dist(first, second)
        unit = self.units.display
        scale = 1.0 / 25.4 if unit is LengthUnit.INCHES else 1.0
        formatted = (
            f"Shortest {distance * scale:.3f} {unit.value}   ·   "
            f"ΔX {deltas[0] * scale:.3f}   Y {deltas[1] * scale:.3f}   "
            f"Z {deltas[2] * scale:.3f} {unit.value}"
        )
        self.measure_result.setText(formatted)
        self.measure_button.setText("Measure")
        self.measure_active = False
        self.plotter.disable_picking()

    def _toggle_display_unit(self, checked: bool) -> None:
        previous_mm = self._tool_diameter_mm() if hasattr(self, "tool_diameter") else None
        self.units.display = LengthUnit.INCHES if checked else LengthUnit.MILLIMETERS
        self.display_button.setText(self.units.display.value)
        self._refresh_unit_labels(previous_mm)
        self.measure_result.setText("Display units changed · model size unchanged")

    def _toggle_import_unit(self, checked: bool) -> None:
        new_unit = LengthUnit.INCHES if checked else LengthUnit.MILLIMETERS
        factor = self.units.set_import_unit(new_unit)
        for part in self.parts:
            if part.imported:
                part.mesh.scale((factor,) * 3, inplace=True)
                if part.edge_mesh is not None:
                    part.edge_mesh.scale((factor,) * 3, inplace=True)
                if part.brep_shape is not None:
                    part.brep_shape = scale_solid_shape(part.brep_shape, factor)
                    if part.solid_shape is not None:
                        part.solid_shape = part.brep_shape
        if self.stock_mesh is not None and self.stock_imported:
            self.stock_mesh.scale((factor,) * 3, inplace=True)
        self.import_button.setText(new_unit.value)
        self.measure_result.setText(f"Imported geometry rescaled × {factor:g}")
        self._refresh_scene()

    def start_feature_pick(self, checked: bool = True) -> None:
        self.feature_pick_active = True
        self.pick_feature_button.setChecked(True)
        self.pick_feature_button.setText("Click a sketch feature…")
        self.statusBar().showMessage("Click a sketch feature in the viewer to target it.")

    def _select_feature_at(self, position, additive: bool = False) -> None:
        picked = self._pick_at(position)
        if picked is None:
            self.statusBar().showMessage("No part face was picked. Try clicking the model surface.", 4000)
            return
        data_key, cell_id = picked
        part_index = self.dataset_part_indexes.get(data_key)
        if part_index is None:
            self.statusBar().showMessage("Select a part feature, not the stock outline.", 4000)
            return
        part = self.parts[part_index]
        if cell_id >= part.mesh.n_cells:
            return
        if "feature_id" in part.mesh.cell_data:
            feature_id = int(part.mesh.cell_data["feature_id"][cell_id])
            face_cells = set(
                np.flatnonzero(part.mesh.cell_data["feature_id"] == feature_id).tolist()
            )
        else:
            feature_id = cell_id
            face_cells = {cell_id}

        target_key = (part_index, feature_id)
        already_selected = target_key in self.selected_features

        if not additive and already_selected and len(self.selected_features) == 1:
            self.selected_cells.pop(part_index, None)
            self.selected_features.clear()
            self.selected_feature = None
            self.operation_target = "Whole part"
            self.target_label.setText("Target: Whole part")
            self.statusBar().showMessage("Deselected feature", 3000)
            self._refresh_scene(reset_camera=False)
            return

        if not additive:
            self.selected_cells.clear()
            self.selected_features.clear()

        if additive and already_selected:
            self.selected_features.discard(target_key)
            part_cells = self.selected_cells.get(part_index, set())
            part_cells.difference_update(face_cells)
            if not part_cells:
                self.selected_cells.pop(part_index, None)
        else:
            self.selected_cells.setdefault(part_index, set()).update(face_cells)
            self.selected_features.add(target_key)

        self.selected_feature = (
            next(iter(self.selected_features)) if len(self.selected_features) == 1 else None
        )
        if len(self.selected_features) == 0:
            self.operation_target = "Whole part"
        elif len(self.selected_features) == 1:
            only_part_idx, only_feat_id = next(iter(self.selected_features))
            self.operation_target = f"{self.parts[only_part_idx].name} · Feature {only_feat_id + 1}"
        else:
            self.operation_target = f"{len(self.selected_features)} features selected"
        self.target_label.setText(f"Target: {self.operation_target}")

        if len(self.selected_features) == 1:
            only_part_idx, only_feat_id = next(iter(self.selected_features))
            self.known_feature_targets.add((only_part_idx, only_feat_id))
            target_data = ("feature", only_part_idx, only_feat_id)
            target_index = self.note_target.findData(target_data)
            if target_index < 0:
                self.note_target.addItem(
                    f"Feature {only_feat_id + 1} · {self.parts[only_part_idx].name}", target_data
                )
                target_index = self.note_target.count() - 1
            self.note_target.setCurrentIndex(target_index)

        self.statusBar().showMessage(f"Target: {self.operation_target}", 4000)
        self._refresh_scene(reset_camera=False)

    def _pick_at(self, position) -> tuple[str, int] | None:
        native_hit = self._pick_native_brep_face(position)
        if native_hit is not None:
            part_index, feature_id, exact_distance = native_hit
            native_part = self.parts[part_index]
            face_cells = np.flatnonzero(
                native_part.mesh.cell_data["feature_id"] == feature_id
            )
            if len(face_cells):
                self.cell_picker.Pick(
                    int(round(position.x() * self.plotter.interactor.devicePixelRatioF())),
                    int(
                        self.plotter.render_window.GetSize()[1]
                        - round(position.y() * self.plotter.interactor.devicePixelRatioF())
                    ),
                    0,
                    self.plotter.renderer,
                )
                picked_data = self.cell_picker.GetDataSet()
                picked_cell = self.cell_picker.GetCellId()
                if picked_data is not None and picked_cell >= 0:
                    picked_key = self._vtk_address(picked_data)
                    picked_part_index = self.dataset_part_indexes.get(picked_key)
                    if picked_part_index is not None and not self.parts[picked_part_index].native_brep:
                        picked_point = np.asarray(self.cell_picker.GetPickPosition())
                        ray = self._viewport_ray(position)
                        if ray is not None:
                            near, _ = ray
                            if np.linalg.norm(picked_point - near) < exact_distance:
                                return picked_key, picked_cell
                return self._vtk_address(native_part.mesh), int(face_cells[0])

        scale = self.plotter.interactor.devicePixelRatioF()
        render_height = self.plotter.render_window.GetSize()[1]
        x = int(round(position.x() * scale))
        y = int(round(render_height - position.y() * scale))
        self.cell_picker.Pick(x, y, 0, self.plotter.renderer)
        dataset = self.cell_picker.GetDataSet()
        cell_id = self.cell_picker.GetCellId()
        if dataset is None or cell_id < 0:
            return None
        return self._vtk_address(dataset), cell_id

    def _viewport_ray(self, position: QPoint) -> tuple[np.ndarray, np.ndarray] | None:
        scale = self.plotter.interactor.devicePixelRatioF()
        display_x = float(position.x() * scale)
        display_y = float(self.plotter.render_window.GetSize()[1] - position.y() * scale)
        renderer = self.plotter.renderer
        points = []
        for depth in (0.0, 1.0):
            renderer.SetDisplayPoint(display_x, display_y, depth)
            renderer.DisplayToWorld()
            world = np.asarray(renderer.GetWorldPoint(), dtype=float)
            if abs(world[3]) < 1e-12:
                return None
            points.append(world[:3] / world[3])
        return points[0], points[1]

    def _pick_native_brep_face(self, position: QPoint) -> tuple[int, int, float] | None:
        ray = self._viewport_ray(position)
        if ray is None:
            return None
        near, far = ray
        direction = far - near
        ray_length = float(np.linalg.norm(direction))
        if ray_length <= 1e-12:
            return None
        try:
            from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
            from OCP.TopAbs import TopAbs_FACE
            from OCP.TopExp import TopExp_Explorer
            from OCP.TopoDS import TopoDS
            from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
        except ImportError:
            return None

        line = gp_Lin(
            gp_Pnt(float(near[0]), float(near[1]), float(near[2])),
            gp_Dir(float(direction[0]), float(direction[1]), float(direction[2])),
        )
        best_hit: tuple[int, int, float] | None = None
        for part_index, part in enumerate(self.parts):
            if not part.native_brep or part.brep_shape is None:
                continue
            intersector = IntCurvesFace_ShapeIntersector()
            intersector.Load(part.brep_shape, max(ray_length * 1e-9, 1e-7))
            intersector.Perform(line, 0.0, ray_length)
            if intersector.NbPnt() == 0:
                continue
            hit_index = min(
                range(1, intersector.NbPnt() + 1), key=intersector.WParameter
            )
            distance = intersector.WParameter(hit_index)
            hit_face = intersector.Face(hit_index)
            explorer = TopExp_Explorer(part.brep_shape, TopAbs_FACE)
            feature_id = 0
            while explorer.More():
                if TopoDS.Face(explorer.Current()).IsSame(hit_face):
                    break
                feature_id += 1
                explorer.Next()
            if explorer.More() and (
                best_hit is None or distance < best_hit[2]
            ):
                best_hit = (part_index, feature_id, distance)
        return best_hit

    def _over_orientation_cube(self, position: QPoint) -> bool:
        scale = self.plotter.interactor.devicePixelRatioF()
        render_height = self.plotter.render_window.GetSize()[1]
        x = int(round(position.x() * scale))
        y = int(round(render_height - position.y() * scale))
        representation = self.orientation_widget.GetRepresentation()
        representation.ComputeInteractionState(x, y, 0)
        return (
            representation.GetInteractionStateAsEnum()
            != representation.InteractionStateType.Outside
        )

    @staticmethod
    def _vtk_address(dataset) -> str:
        return dataset.GetAddressAsString("")

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt API)
        super().resizeEvent(event)
        self._request_kill_fit()

    def eventFilter(self, watched, event) -> bool:
        if watched is getattr(self, "terminal", None) and event.type() in (
                QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Hide):
            self._request_kill_fit()
            return False
        if (
            watched is self.parts_list
            and event.type() == QEvent.Type.KeyPress
            and event.key() == Qt.Key.Key_Delete
        ):
            self.delete_layered()
            return True
        machine_widget = getattr(self, "machine_dock", None)
        if (
            event.type() == QEvent.Type.KeyPress
            and self._keyboard_machine_active()
            and hasattr(self, "plotter")
            and (watched is self.plotter.interactor or (machine_widget is not None and watched is machine_widget.widget()))
        ):
            if self._handle_machine_key(event):
                return True
        if hasattr(self, "plotter") and watched is self.plotter.interactor:
            event_type = event.type()
            if event_type == QEvent.Type.Resize:
                self._position_view_overlay()
                self._position_empty_hint()
            if event_type == QEvent.Type.KeyPress and self._handle_sketch_key(event):
                return True
            if event_type == QEvent.Type.KeyPress and event.key() in (
                Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down
            ):
                dx = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1}.get(event.key(), 0)
                dy = {Qt.Key.Key_Up: 1, Qt.Key.Key_Down: -1}.get(event.key(), 0)
                self._jog_selection(dx, dy, self._jog_step_mm(event.modifiers()))
                return True
            if event_type == QEvent.Type.MouseButtonPress:
                self.drag_origin = event.position().toPoint()
                self.drag_current = self.drag_origin
                if event.button() == Qt.MouseButton.LeftButton:
                    self.drag_additive = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
                    if self._over_orientation_cube(self.drag_origin):
                        self.drag_mode = "orientation"
                        return False
                    if self.sketch_mode.isChecked() and getattr(self, "_modify_mode", None):
                        self.drag_mode = "modify"
                        return True
                    if getattr(self, "_pattern_mouse", None) and not self.sketch_mode.isChecked():
                        point = self._ray_point_at_z(self.drag_origin, self._pattern_mouse["z"])
                        if point is not None:
                            self.pattern_mouse_click(point)
                        self.drag_mode = ""
                        return True
                    if getattr(self, "_pattern_focus", None):
                        self.drag_mode = "pattern_box"
                        return True
                    if getattr(self, "_table_placing", None) and not self.sketch_mode.isChecked():
                        point = self._table_point_at(self.drag_origin)
                        if point is not None:
                            self._table_place_at(point)
                        self.drag_mode = ""
                        return True
                    if self.sketch_mode.isChecked() and self._dimension_tool_active():
                        self._dimension_click(self.drag_origin)
                        self.drag_mode = ""
                        return True
                    if self.sketch_mode.isChecked():
                        label_hit = self._hit_test_dimension_label(self.drag_origin)
                        if label_hit is not None:
                            self._push_history("Move dimension label")
                            self.dragging_dimension = label_hit
                            self.drag_mode = "dim_label"
                            return True
                    if self.sketch_mode.isChecked():
                        if self._sketch_tool_active():
                            # v7 Block 4 (SOLIDWORKS): with a drawing tool a press never drags existing
                            # geometry; on a sketch point or model vertex / edge it starts the entity there,
                            # snapped, with the coincident / on-edge relation. Press places a point; a
                            # drag-release places the next (click-drag).
                            self.drag_mode = "sketch_draw"
                            self._suppress_inference = self.drag_additive
                            self._add_sketch_click(self.drag_origin)
                            return True
                        hit_handle = self._hit_test_sketch_handle(self.drag_origin)
                        if hit_handle is not None:  # the select pointer drags sketch points
                            self._push_history("Drag sketch")
                            self.dragging_sketch = hit_handle
                            self.active_sketch_id = hit_handle[0]
                            self.drag_mode = "sketch_drag"
                            self._drag_snap = None
                            self._refresh_sketch_tree()
                            return True
                        if self._start_line_move(self.drag_origin):  # v8 Block 4: a line by its middle
                            self.drag_mode = "sketch_line_move"
                            return True
                    if getattr(self, "drag_move_button", None) is not None and self.drag_move_button.isChecked() \
                            and self._start_part_drag(self.drag_origin):
                        return True
                    self.drag_mode = "select"
                    if self.drag_rubber_band is None:
                        self.drag_rubber_band = QRubberBand(
                            QRubberBand.Shape.Rectangle, self.plotter.interactor
                        )
                    self.drag_rubber_band.setGeometry(QRect(self.drag_origin, self.drag_origin))
                    return False
                if event.button() == Qt.MouseButton.MiddleButton:
                    self.drag_mode = "pan"
                    return True
                if event.button() == Qt.MouseButton.RightButton:
                    self.drag_mode = "orbit"
                    return True
            elif event_type == QEvent.Type.MouseMove:
                position = event.position().toPoint()
                if self.drag_mode == "orientation":
                    return False
                if self.drag_mode == "sketch_drag" and event.buttons() & Qt.MouseButton.LeftButton:
                    if self.dragging_sketch is not None:
                        ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
                        new_pt = self._drag_snap_world(position, self.dragging_sketch[0], ctrl)
                        if new_pt is not None:
                            feat_id, pt_idx = self.dragging_sketch
                            self._drag_sketch_point(feat_id, pt_idx, new_pt)
                            self._refresh_sketch_tree()
                            self._refresh_scene(reset_camera=False)
                    return True
                if self.drag_mode == "sketch_line_move" and event.buttons() & Qt.MouseButton.LeftButton:
                    self._update_line_move(position, bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier))
                    return True
                if self.drag_mode == "sketch_draw" and event.buttons() & Qt.MouseButton.LeftButton:
                    self._update_sketch_preview(position)
                    return True
                if self.drag_mode == "part_move" and event.buttons() & Qt.MouseButton.LeftButton:
                    self._update_part_drag(position)
                    return True
                if self.drag_mode == "dim_label" and event.buttons() & Qt.MouseButton.LeftButton:
                    self._move_dimension_label(self.dragging_dimension, position)
                    return True
                if self.drag_mode == "select" and event.buttons() & Qt.MouseButton.LeftButton:
                    self.drag_current = position
                    if (position - self.drag_origin).manhattanLength() >= self.drag_threshold:
                        self.drag_rubber_band.setGeometry(QRect(self.drag_origin, position).normalized())
                        self.drag_rubber_band.show()
                    return True
                if self.drag_mode == "pan" and event.buttons() & Qt.MouseButton.MiddleButton:
                    delta = position - self.drag_current
                    self.drag_current = position
                    self._pan_camera(delta)
                    return True
                if self.drag_mode == "orbit" and event.buttons() & Qt.MouseButton.RightButton:
                    delta = position - self.drag_current
                    self.drag_current = position
                    self._orbit_camera(delta)
                    return True
                if getattr(self, "_pattern_mouse", None) and not event.buttons() and not self.sketch_mode.isChecked():
                    point = self._ray_point_at_z(position, self._pattern_mouse["z"])
                    if point is not None:
                        self.pattern_mouse_move(point)
                    return True
                if getattr(self, "_table_placing", None) and not event.buttons() and not self.sketch_mode.isChecked():
                    point = self._table_point_at(position)
                    if point is not None:
                        self._table_preview_at(point)
                    return True
                if self.sketch_mode.isChecked() and not event.buttons():
                    if self._dimension_tool_active():
                        self._preview_dimension(position)  # v8 Block 2: live dimension before the lock
                    else:
                        if not self._sketch_tool_active():
                            self._show_dof_hint(position)  # v8 Block 4: what is still free
                        self._update_sketch_preview(position)
                self._show_hover_note(event)
            elif event_type == QEvent.Type.MouseButtonDblClick:
                if event.button() == Qt.MouseButton.LeftButton and self.sketch_mode.isChecked():
                    label_hit = self._hit_test_dimension_label(event.position().toPoint())
                    if label_hit is not None:
                        self._edit_dimension_label(label_hit, event.position().toPoint())
                        self.drag_mode = ""
                        return True
                    if self._end_sketch_chain():
                        self.drag_mode = ""
                        return True
            elif event_type == QEvent.Type.MouseButtonRelease:
                if self.drag_mode == "modify" and event.button() == Qt.MouseButton.LeftButton:
                    self.drag_mode = ""
                    self._modify_click(self.drag_origin, event.position().toPoint())
                    return True
                if self.drag_mode == "pattern_box" and event.button() == Qt.MouseButton.LeftButton:
                    self.drag_mode = ""
                    end = event.position().toPoint()
                    keys = self._pattern_focus_keys_in_rect(self.drag_origin, end)
                    focus = getattr(self, "_pattern_focus", None)
                    if focus and keys:
                        if (end - self.drag_origin).manhattanLength() < self.drag_threshold:
                            key = keys[0]  # a click: toggle that node
                            self.pattern_focus_choose([key], add=key not in focus["chosen"])
                        else:
                            self.pattern_focus_choose(keys)
                    return True
                if self.drag_mode == "dim_label" and event.button() == Qt.MouseButton.LeftButton:
                    self.drag_mode = ""
                    self.dragging_dimension = None
                    self._refresh_scene(reset_camera=False)
                    return True
                if self.drag_mode == "sketch_draw" and event.button() == Qt.MouseButton.LeftButton:
                    end = event.position().toPoint()
                    if (end - self.drag_origin).manhattanLength() >= self.drag_threshold and self.pending_sketch_points:
                        self._add_sketch_click(end)
                        if self.sketch_kind.currentText() == "Line":
                            self._end_sketch_chain()  # click-drag: one line, no chain (SOLIDWORKS)
                    self._suppress_inference = False
                    self.drag_mode = ""
                    return True
                if self.drag_mode == "part_move" and event.button() == Qt.MouseButton.LeftButton:
                    self._finish_part_drag()
                    return True
                if self.drag_mode == "sketch_drag" and event.button() == Qt.MouseButton.LeftButton:
                    self._drop_sketch_point()
                    self.dragging_sketch = None
                    self.drag_mode = ""
                    self._refresh_sketch_tree()
                    self._refresh_scene(reset_camera=False)
                    return True
                if self.drag_mode == "sketch_line_move" and event.button() == Qt.MouseButton.LeftButton:
                    self._finish_line_move()
                    self.drag_mode = ""
                    return True
                if self.drag_mode == "select" and event.button() == Qt.MouseButton.LeftButton:
                    end = event.position().toPoint()
                    moved = (end - self.drag_origin).manhattanLength() >= self.drag_threshold
                    if self.drag_rubber_band is not None:
                        self.drag_rubber_band.hide()
                    if moved:
                        self._select_box(self.drag_origin, end, self.drag_additive)
                    elif getattr(self, "_position_picking", False) and not self.sketch_mode.isChecked():
                        self._position_pick_click(end)
                    elif self.sketch_mode.isChecked():
                        self._add_sketch_click(end)
                    else:
                        self._select_click(end, self.drag_additive)
                    self.drag_mode = ""
                    if self.feature_pick_active:
                        self.feature_pick_active = False
                        self.pick_feature_button.setChecked(False)
                        self.pick_feature_button.setText("Pick sketch feature")
                    return False
                if self.drag_mode == "orientation" and event.button() == Qt.MouseButton.LeftButton:
                    self.drag_mode = ""
                    return False
                if self.drag_mode == "pan" and event.button() == Qt.MouseButton.MiddleButton:
                    self.drag_mode = ""
                    return True
                if self.drag_mode == "orbit" and event.button() == Qt.MouseButton.RightButton:
                    self.drag_mode = ""
                    still = (event.position().toPoint() - self.drag_origin).manhattanLength() < self.drag_threshold
                    label_hit = self._hit_test_dimension_label(self.drag_origin) if still and self.sketch_mode.isChecked() else None
                    if label_hit is not None:
                        self._dimension_context_menu(label_hit, self.drag_origin)
                        return True
                    if still and self.sketch_mode.isChecked() and (self.sketch_chain.active or self.pending_sketch_points):
                        self._end_sketch_chain()  # right-click > End chain
                    return True
            elif event_type == QEvent.Type.Wheel:
                self._zoom_camera(event.angleDelta().y())
                return True
        return super().eventFilter(watched, event)

    def _show_hover_note(self, event) -> None:
        picked = self._pick_at(event.position().toPoint())
        note = ""
        if picked is not None:
            data_key, cell_id = picked
            part_index = self.dataset_part_indexes.get(data_key)
            if part_index is not None:
                part = self.parts[part_index]
                feature_id = cell_id
                if "feature_id" in part.mesh.cell_data and cell_id < part.mesh.n_cells:
                    feature_id = int(part.mesh.cell_data["feature_id"][cell_id])
                note = part.feature_notes.get(feature_id, "") or part.note
            elif data_key in self.stock_dataset_keys:
                note = self.stock_note
        if note != self.last_hover_note:
            self.last_hover_note = note
            if note:
                QToolTip.showText(event.globalPosition().toPoint(), note, self.plotter.interactor)
            else:
                QToolTip.hideText()

    def _refresh_note_targets(self) -> None:
        current = self.note_target.currentData()
        self.note_target.blockSignals(True)
        self.note_target.clear()
        for index, part in enumerate(self.parts):
            self.note_target.addItem(f"Whole part · {part.name}", ("part", index, -1))
        for part_index, feature_id in sorted(self.known_feature_targets):
            if part_index < len(self.parts):
                self.note_target.addItem(
                    f"Feature {feature_id + 1} · {self.parts[part_index].name}",
                    ("feature", part_index, feature_id),
                )
        for feat in self.sketch_workflow.features:
            self.note_target.addItem(f"Sketch · {feat.name}", ("sketch", feat.feature_id, -1))
        selected = self.note_target.findData(current)
        self.note_target.setCurrentIndex(selected if selected >= 0 else 0)
        self.note_target.blockSignals(False)
        self._load_note_target()

    def _load_note_target(self, _index: int = -1) -> None:
        if not hasattr(self, "note_editor"):
            return
        target = self.note_target.currentData()
        if target is None:
            self.note_editor.clear()
            return
        kind, part_index, feature_id = target
        if kind == "sketch":
            note = self.sketch_notes.get(part_index, "")
        elif kind == "part":
            note = self.parts[part_index].note
        else:
            note = self.parts[part_index].feature_notes.get(feature_id, "")
        self.note_editor.setPlainText(note)

    def save_note(self) -> None:
        target = self.note_target.currentData()
        if target is None:
            return
        kind, part_index, feature_id = target
        note = self.note_editor.toPlainText().strip()
        if kind == "sketch":
            self.sketch_notes[part_index] = note
        elif kind == "part":
            self.parts[part_index].note = note
        else:
            self.parts[part_index].feature_notes[feature_id] = note
        self._mark_dirty()
        self._refresh_notes_list()
        self.last_hover_note = ""
        self.statusBar().showMessage("Hover note saved", 3000)

    def show_gcode_readiness(self) -> None:
        items = gcode_readiness(
            self.parts,
            self.stock_mesh is not None,
            self.stock_material.currentText(),
            self.operations,
            work_origin_set=self.work_origin_set,
            machine_profile_set=self.machine_profile_set,
            postprocessor_set=self.postprocessor_set,
            workholding_checked=self.workholding_checked,
            setup=self.active_setup if self.setups else None,
            untooled_sketches=[f.name for f in untooled(self.sketch_workflow.features, self.setups)],
        )
        missing_aux = self._missing_operation_aux()
        if missing_aux:
            from types import SimpleNamespace

            items = list(items) + [SimpleNamespace(
                ready=False, title="Auxiliaries the machine does not have",
                detail="; ".join(f"{op}: {aux}" for op, aux in missing_aux)
                + ". They are left out of the program; tick them in Machine settings > Auxiliaries if the machine has them.")]
        dialog = QDialog(self)
        dialog.setWindowTitle("G-code setup checklist")
        make_working_window(dialog)
        dialog.setMinimumWidth(520)
        layout = QVBoxLayout(dialog)
        heading = QLabel("Information required before a job can be posted")
        heading.setObjectName("panelTitle")
        layout.addWidget(heading)
        for item in items:
            status = "READY" if item.ready else "NEEDED"
            row = QLabel(f"{status}  ·  {item.title}\n{item.detail}")
            row.setObjectName("readinessReady" if item.ready else "readinessMissing")
            row.setWordWrap(True)
            layout.addWidget(row)
        close_button = QPushButton("Close")
        close_button.clicked.connect(dialog.accept)
        layout.addWidget(close_button, alignment=Qt.AlignmentFlag.AlignRight)
        dialog.exec()

    def _show_axes_assignment(self) -> None:
        """Axes button: origin and edge-based work-frame assignment in the Position tab."""
        self._show_tab("Position")
        if hasattr(self, "frame_group"):
            self.frame_group.setFocus()

    def _show_tab(self, title: str) -> None:
        index = next((i for i in range(self.cam_tabs.count()) if self.cam_tabs.tabText(i) == title), -1)
        if index >= 0:
            self.cam_tabs.setCurrentIndex(index)

    def _fit_view(self) -> None:
        self.plotter.reset_camera()
        self.plotter.render()


    def set_standard_view(self, name: str) -> None:
        name = source_text(name)
        directions = {
            "Front": ((0, -1, 0), (0, 0, 1)),
            "Back": ((0, 1, 0), (0, 0, 1)),
            "Left": ((-1, 0, 0), (0, 0, 1)),
            "Right": ((1, 0, 0), (0, 0, 1)),
            "Top": ((0, 0, 1), (0, 1, 0)),
            "Bottom": ((0, 0, -1), (0, 1, 0)),
            "Isometric": (ISOMETRIC_DIRECTION, (0, 0, 1)),
        }
        if name not in directions:
            return
        direction, view_up = directions[name]
        bounds = np.asarray(self.plotter.bounds).reshape(3, 2)
        center = bounds.mean(axis=1)
        diagonal = float(np.linalg.norm(bounds[:, 1] - bounds[:, 0]))
        distance = max(diagonal * 2.2, 10.0)
        direction_vector = np.asarray(direction, dtype=float)
        direction_vector /= np.linalg.norm(direction_vector)
        camera = self.plotter.camera
        camera.SetFocalPoint(*center)
        camera.SetPosition(*(center + direction_vector * distance))
        camera.SetViewUp(*view_up)
        camera.OrthogonalizeViewUp()
        camera.ParallelProjectionOn()
        camera.SetParallelScale(max(diagonal * 0.58, 1.0))
        self.plotter.renderer.ResetCameraClippingRange()
        self.plotter.render()

    def set_work_plane(self, name: str) -> None:
        name = source_text(name)
        origin = (
            np.asarray(self.active_setup.origin_mm, dtype=float)
            if hasattr(self, "active_setup")
            else np.zeros(3, dtype=float)
        )
        self.sketch_workflow.active_plane = build_standard_sketch_plane(name, origin=origin)
        plane_views = {"XY plane": "Top", "XZ plane": "Front", "YZ plane": "Right"}
        view = plane_views.get(name)
        if view:
            self.set_standard_view(view)

    def start_sketch_on_selection(self) -> bool:
        """Creates a sketch plane from the currently selected planar face or 30° manifold curved surface."""
        if self.selected_feature is not None:
            part_idx, fid = self.selected_feature
            if 0 <= part_idx < len(self.parts):
                mesh = self.parts[part_idx].mesh
                if mesh is not None and "feature_id" in mesh.cell_data:
                    fids, cells = flood_select_manifold_features(mesh, int(fid), max_angle_deg=30.0)
                    if len(cells) > 0:
                        self.selected_cells[part_idx] = set(int(c) for c in cells)
                        plane = build_sketch_plane_from_surface(
                            mesh,
                            cells,
                            part_index=part_idx,
                            feature_ids=fids,
                            label=f"Part {part_idx + 1} · Surface ({len(fids)} faces)",
                        )
                        self.sketch_workflow.active_plane = plane
                        return True
        if self.selected_cells:
            part_idx = next(iter(self.selected_cells))
            cells = np.asarray(sorted(self.selected_cells[part_idx]), dtype=int)
            if 0 <= part_idx < len(self.parts) and len(cells) > 0:
                mesh = self.parts[part_idx].mesh
                plane = build_sketch_plane_from_surface(
                    mesh,
                    cells,
                    part_index=part_idx,
                    feature_ids=[],
                    label=f"Part {part_idx + 1} · Selected Faces",
                )
                self.sketch_workflow.active_plane = plane
                return True
        return False

    def _toggle_sketch_mode(self, enabled: bool) -> None:
        self.pending_sketch_points.clear()
        self.sketch_mode.setText("Finish sketch" if enabled else "New sketch")
        if hasattr(self, "clear_sketch_btn"):
            self.clear_sketch_btn.setVisible(enabled)
        if hasattr(self, "sketch_tools_bar"):
            self.sketch_tools_bar.setVisible(enabled)
        if enabled:
            on_face = self.start_sketch_on_selection()
            if not on_face:
                self.set_work_plane(self.work_plane.currentText())
            plane = self.sketch_workflow.active_plane
            sketch_id = self.sketch_workflow.begin_sketch(plane.name if plane else self.work_plane.currentText())
            if plane is not None and plane.source_part_index is not None:
                self.sketch_workflow.sketches[sketch_id]["part_index"] = int(plane.source_part_index)
            mode_note = (
                f"Z-max curved surface plane ({plane.name})"
                if plane and plane.is_curved_surface
                else (plane.name if plane else self.work_plane.currentText())
            )
            self.statusBar().showMessage(
                f"Sketch active on {mode_note}. Click to place points locked to plane.",
                5000,
            )
            self._refresh_scene(reset_camera=False)
        else:
            self.sketch_workflow.end_sketch()
            self.statusBar().showMessage("Sketch mode ended.", 3000)

    def _world_at_work_plane(
        self, position: QPoint, plane_origin: np.ndarray | None = None
    ) -> np.ndarray | None:
        if self.sketch_workflow.active_plane is None:
            self.set_work_plane(self.work_plane.currentText())
        plane = self.sketch_workflow.active_plane
        raw_pt = self._raw_plane_point(position, plane_origin)
        if raw_pt is None:
            return None
        return self._snap_plane_point(raw_pt, plane)

    def _raw_plane_point(self, position: QPoint, plane_origin: np.ndarray | None = None) -> np.ndarray | None:
        """Where the view ray through ``position`` meets the sketch plane (no snapping)."""
        plane = self.sketch_workflow.active_plane
        normal = plane.normal
        origin = np.asarray(plane_origin, dtype=float) if plane_origin is not None else plane.origin

        scale = self.plotter.interactor.devicePixelRatioF()
        render_height = self.plotter.render_window.GetSize()[1]
        display_x = float(position.x() * scale)
        display_y = float(render_height - position.y() * scale)

        renderer = self.plotter.renderer
        ray_points = []
        for depth in (0.0, 1.0):
            renderer.SetDisplayPoint(display_x, display_y, depth)
            renderer.DisplayToWorld()
            world = np.asarray(renderer.GetWorldPoint(), dtype=float)
            if abs(world[3]) < 1e-12:
                return None
            ray_points.append(world[:3] / world[3])
        near, far = ray_points
        ray = far - near
        denominator = float(np.dot(ray, normal))
        if abs(denominator) < 1e-12:
            return None
        distance = float(np.dot(origin - near, normal)) / denominator
        return near + ray * distance

    def _snap_plane_point(self, raw_pt: np.ndarray, plane) -> np.ndarray:
        """Snap a plane point as when drawing (sets ``_last_snap``)."""
        if getattr(self, "_snap_disabled", False):  # v8 Block 4: Ctrl while dragging
            self._last_snap = None
            return plane.project_point_to_plane(raw_pt)
        anchor = self.pending_sketch_points[-1] if self.pending_sketch_points else None
        vertices, edges = self._model_snap_sources()
        snapped_pt, snap, _constraints = self.sketch_workflow.resolve_snap(
            raw_pt,
            anchor_point=anchor,
            tolerance=self._snap_radius_px() * self._mm_per_pixel(raw_pt),
            model_vertices=vertices,
            model_edges=edges,
            exclude_ids=getattr(self, "_snap_exclude", ()) or (),
        )
        self._last_snap = snap
        return plane.project_point_to_plane(snapped_pt)

    def _snap_radius_px(self) -> float:
        try:
            return max(1.0, float(self.settings.value("sketch/snap_radius_px", 10.0)))
        except (TypeError, ValueError):
            return 10.0

    def _mm_per_pixel(self, world_point) -> float:
        """World size of one screen pixel at ``world_point`` (snap radius in pixels, spec B5)."""
        plane = self.sketch_workflow.active_plane
        try:
            point = np.asarray(world_point, dtype=float)
            step = np.asarray(plane.u_axis if plane is not None else (1.0, 0.0, 0.0), dtype=float)
            a = self._project_world_point(point)
            b = self._project_world_point(point + step)
            pixels = math.hypot(b[0] - a[0], b[1] - a[1]) / max(self.plotter.interactor.devicePixelRatioF(), 1e-6)
            if pixels > 1e-9 and math.isfinite(pixels):
                return 1.0 / pixels
        except Exception:
            pass
        return float(self.sketch_workflow.snap_settings.snap_radius_mm) / 10.0

    def _model_snap_sources(self) -> tuple[list, list]:
        """(part index, vertices) and (part index, edge segments) of the model, cached per mesh."""
        vertices, edges = [], []
        for index, part in enumerate(self.parts):
            if part.role is PartRole.STOCK or part.mesh is None or part.mesh.n_points == 0:
                continue
            key = (id(part.mesh), id(getattr(part, "edge_mesh", None)))
            cached = self._model_snap_cache.get(index)
            if cached is None or cached[0] != key:
                cached = (key, *_model_vertices_and_edges(part))
                self._model_snap_cache[index] = cached
            vertices.append((index, cached[1]))
            edges.append((index, cached[2]))
        return vertices, edges

    def _finish_pending_spline(self) -> None:
        if len(self.pending_sketch_points) < 2:
            self.pending_sketch_points.clear()
            return
        plane = self.sketch_workflow.active_plane
        plane_label = plane.name if plane else self.work_plane.currentText()
        is_const = bool(getattr(self, "sketch_construction_toggle", None) and self.sketch_construction_toggle.isChecked())
        ctrl = np.asarray(self.pending_sketch_points, dtype=float)
        sampled = sample_catmull_rom_spline(ctrl) if len(ctrl) >= 3 else ctrl
        self._push_history("Add sketch feature")
        feat = self.sketch_workflow.create_feature(
            "Spline",
            plane_label,
            sampled,
            construction=is_const,
            parent_feature_id=None,
        )
        self.active_sketch_id = feat.feature_id
        self.pending_sketch_points.clear()
        self.sketch_visible.setChecked(True)
        self._refresh_sketch_tree()
        self._refresh_scene(reset_camera=False)

    # ------------------------------------------------------------ drawing interaction (Block 4)
    @staticmethod
    def _ref_index_at(feat, point, tolerance: float = 1e-5) -> int | None:
        """Solver point index of `feat` at `point` (None when no reference point is there)."""
        from basicam.sketch_solver import reference_points

        refs = reference_points(feat)
        if not refs:
            return None
        distances = [float(np.linalg.norm(np.asarray(r) - np.asarray(point))) for r in refs]
        index = int(np.argmin(distances))
        return index if distances[index] <= tolerance else None

    def _relation_from_snap(self, feat, point_index: int, snap) -> Relation | None:
        """The automatic relation for a click that snapped (spec B4); None when not applicable."""
        kind = relation_for_snap(getattr(snap, "kind", None))
        if kind is None or self._suppress_inference:
            return None
        fid = feat.feature_id
        if kind == "anchor_origin":
            return Relation("anchor_origin", [(fid, point_index)])
        if kind == "anchor_model":
            return Relation("anchor_model", [(fid, point_index)], [float(c) for c in snap.point], part_index=snap.part_index)
        if kind == "on_edge":
            segment = np.asarray(snap.segment, dtype=float).reshape(-1).tolist()
            return Relation("on_edge", [(fid, point_index)], segment, part_index=snap.part_index)
        other = self.sketch_workflow.get_feature(snap.entity_id)
        if other is None or other is feat:
            return None
        if kind == "coincident":
            other_index = self._ref_index_at(other, snap.point)
            if other_index is None:
                return None
            relation = "concentric" if (snap.kind == "Center" and feat.kind == "Circle" and point_index == 0) else "coincident"
            return Relation(relation, [(fid, point_index), (other.feature_id, other_index)])
        if kind == "midpoint" and other.kind in ("Line", "Construction line"):
            return Relation("midpoint", [(fid, point_index), (other.feature_id, None)])
        if kind == "on_curve" and other.kind in ("Line", "Construction line", "Circle", "Curve"):
            return Relation("on_curve", [(fid, point_index), (other.feature_id, None)])
        return None

    def _apply_click_snaps(self, feat, clicks: list, snaps: list) -> list:
        """Create the inferred relations of a new entity from the snaps of its clicks."""
        made = []
        snapped_ends = 0
        for click, snap in zip(clicks, snaps):
            if snap is None:
                continue
            index = self._ref_index_at(feat, click)
            if index is None:
                continue
            relation = self._relation_from_snap(feat, index, snap)
            if relation is not None:
                self.sketch_workflow.relations.append(relation)
                made.append(relation)
                snapped_ends += 1
        if not self._suppress_inference and feat.kind == "Line" and len(feat.points) >= 2 and snapped_ends < 2:
            from basicam.sketch_solver import plane_for

            # The solver's own sketch axes decide what horizontal and vertical mean.
            hv = hv_relation(feat.points[0], feat.points[-1], plane_for([feat]))
            if hv is not None:
                relation = Relation(hv, [(feat.feature_id, None)], auto=True)
                self.sketch_workflow.relations.append(relation)
                made.append(relation)
        return made

    def _add_chain_click(self, point, snap, plane, plane_label: str) -> None:
        """Line tool: every click continues the chain from the last end point (spec B4)."""
        chain = self.sketch_chain
        if not self.pending_sketch_points:
            self.pending_sketch_points.append(np.asarray(point, dtype=float))
            self._click_snaps = [snap]
            self.statusBar().showMessage("Line: click the next point (double-click, Esc or right-click ends the chain).", 4000)
            self._update_sketch_preview_world(point)
            return
        start = np.asarray(self.pending_sketch_points[-1], dtype=float)
        point = np.asarray(point, dtype=float)
        if float(np.linalg.norm(point - start)) < 1e-9:
            return
        tolerance = self._snap_radius_px() * self._mm_per_pixel(point)
        closing = chain.closes_at(point, tolerance)
        if closing:
            point = np.asarray(chain.start_point, dtype=float)
        self._push_history("Add sketch feature")
        manager = self.sketch_workflow
        previous = manager.get_feature(chain.last_entity) if chain.active else None
        pts = None
        if chain.tangent_next and previous is not None and len(previous.points) >= 2:
            prev_pts = np.asarray(previous.points, dtype=float)
            pts = tangent_arc_points(start, prev_pts[-1] - prev_pts[-2], point, plane)
        if pts is not None and len(pts) > 2:
            feat = manager.create_feature("Curve", plane_label, pts, parent_feature_id=None, variant="Tangent arc")
        else:
            feat = manager.create_feature("Line", plane_label, np.vstack((start, point)), parent_feature_id=None)
        start_index = self._ref_index_at(feat, start)
        end_index = self._ref_index_at(feat, point)
        if previous is not None:
            previous_end = self._ref_index_at(previous, start)
            if previous_end is not None and start_index is not None:
                manager.relations.append(Relation("coincident", [(previous.feature_id, previous_end), (feat.feature_id, start_index)]))
            if feat.kind == "Curve":
                manager.relations.append(Relation("tangent", [(feat.feature_id, None), (previous.feature_id, None)]))
            first_snaps = [None]
        else:
            first_snaps = [self._click_snaps[0] if self._click_snaps else None]
        if closing:
            first = manager.get_feature(chain.first_entity)
            first_start = self._ref_index_at(first, point) if first is not None else None
            if first_start is not None and end_index is not None:
                manager.relations.append(Relation("coincident", [(feat.feature_id, end_index), (first.feature_id, first_start)]))
            self._apply_click_snaps(feat, [start], first_snaps)
        else:
            self._apply_click_snaps(feat, [start, point], first_snaps + [snap])
        self.active_sketch_id = feat.feature_id
        if closing:
            chain.reset()
            self.pending_sketch_points.clear()
            self._click_snaps.clear()
            self.statusBar().showMessage("Closed the chain.", 3000)
        else:
            chain.add(feat.feature_id, start)
            self.pending_sketch_points = [point]
            self._click_snaps = [snap]
        self.sketch_visible.setChecked(True)
        self._refresh_sketch_tree()
        self._refresh_scene(reset_camera=False)

    def _end_sketch_chain(self) -> bool:
        """Double-click / right-click / Esc: end the line chain (or finish a spline)."""
        if self.sketch_kind.currentText() == "Spline" and len(self.pending_sketch_points) >= 2:
            self._finish_pending_spline()
            return True
        if self.sketch_chain.active or self.pending_sketch_points:
            self.sketch_chain.reset()
            self.pending_sketch_points.clear()
            self._click_snaps.clear()
            self._typed_value = ""
            self._hide_sketch_readout()
            self._refresh_scene(reset_camera=False)
            self.statusBar().showMessage("Chain ended.", 2000)
            return True
        return False

    def _sketch_tool_active(self) -> bool:
        group = getattr(self, "sketch_tool_group", None)
        return bool(self.sketch_mode.isChecked() and group is not None and group.checkedButton() is not None)

    def _hide_sketch_readout(self) -> None:
        label = getattr(self, "_sketch_readout", None)
        if label is not None:
            label.hide()

    def _update_sketch_preview(self, position: QPoint) -> None:
        """Rubber band: the entity in progress follows the cursor; snap marker while hovering."""
        if not self.sketch_mode.isChecked():
            return
        self._last_snap = None
        world = self._world_at_work_plane(position)
        if world is None:
            return
        world = self._apply_inference(world)
        self._update_sketch_preview_world(world, position)
        self._draw_inference_lines(world)

    def _sketch_endpoints(self) -> list:
        points = [np.asarray(p, dtype=float) for p in self.pending_sketch_points]
        for feat in self.sketch_workflow.features:
            pts = np.asarray(feat.points, dtype=float)
            if len(pts):
                points.extend([pts[0], pts[-1]])
        return points

    def _apply_inference(self, world):
        """v7 Block 4: dashed inference from nearby endpoints; the cursor snaps to their X / Y (in the
        sketch plane) unless a vertex / edge snap is active or Ctrl is held."""
        self._inference = []
        plane = self.sketch_workflow.active_plane
        if world is None or plane is None or self._last_snap is not None or getattr(self, "_suppress_inference", False):
            return world
        points = self._sketch_endpoints()
        if not points:
            return world
        tolerance = self._snap_radius_px() * self._mm_per_pixel(np.asarray(world, dtype=float))
        uv = plane.world_to_uv(np.asarray(world, dtype=float))
        points_uv = [plane.world_to_uv(p) for p in points]
        (u, v), sources = inference_snap(uv, points_uv, tolerance)
        if not sources:
            return world
        self._inference = [plane.uv_to_world(su, sv) for su, sv in sources]
        return plane.uv_to_world(u, v)

    def _draw_inference_lines(self, world) -> None:
        """Dashed lines from the endpoints the cursor is aligned with (built from short segments)."""
        try:
            self.plotter.remove_actor("sketch-inference", render=False)
            sources = getattr(self, "_inference", [])
            if sources and world is not None:
                pieces = []
                end_point = np.asarray(world, dtype=float)
                for source in sources:
                    start_point = np.asarray(source, dtype=float)
                    steps = 24
                    for k in range(0, steps, 2):
                        a = start_point + (end_point - start_point) * (k / steps)
                        b = start_point + (end_point - start_point) * ((k + 1) / steps)
                        pieces.append(pv.Line(a, b))
                self.plotter.add_mesh(pv.merge(pieces), name="sketch-inference", color=theme_color("muted"),
                                      line_width=1, pickable=False, render=False)
            self.plotter.render()
        except Exception:
            pass

    def _update_sketch_preview_world(self, world, position: QPoint | None = None) -> None:
        plane = self.sketch_workflow.active_plane
        self._last_cursor_world = np.asarray(world, dtype=float)
        tool = self.sketch_kind.currentText()
        variant = self.sketch_variant.currentText() if hasattr(self, "sketch_variant") else ""
        geometry = None
        if self.pending_sketch_points:
            if tool == "Line" and self.sketch_chain.tangent_next and self.sketch_chain.active:
                previous = self.sketch_workflow.get_feature(self.sketch_chain.last_entity)
                if previous is not None and len(previous.points) >= 2:
                    prev = np.asarray(previous.points, dtype=float)
                    geometry = tangent_arc_points(self.pending_sketch_points[-1], prev[-1] - prev[-2], world, plane)
            if geometry is None:
                geometry = preview_geometry(tool, variant, self.pending_sketch_points, world, plane,
                                            self._slot_corner_mm() if tool == "Slot" else 0.0)
        try:
            if geometry is not None and len(geometry) >= 2:
                self.plotter.add_mesh(
                    pv.lines_from_points(np.asarray(geometry, dtype=float)), name="sketch-preview",
                    color=theme_color("highlight"), line_width=2, pickable=False, render=False,
                )
            else:
                self.plotter.remove_actor("sketch-preview", render=False)
            snap = self._last_snap
            if snap is not None:
                self.plotter.add_points(
                    np.asarray(snap.point, dtype=float).reshape(1, 3), name="sketch-snap-marker",
                    color=theme_color("selection"), point_size=12, render_points_as_spheres=True,
                    pickable=False, render=False,
                )
            else:
                self.plotter.remove_actor("sketch-snap-marker", render=False)
            self.plotter.render()
        except Exception:
            pass
        text = cursor_readout(tool, variant, self.pending_sketch_points, world, plane, self.units.display.value)
        if self._typed_value:
            text = f"{text} · typed {self._typed_value}" if text else f"typed {self._typed_value}"
        if self._last_snap is not None:
            text = f"{text} · {self._last_snap.label}" if text else self._last_snap.label
        self._show_sketch_readout(text, position)

    def _show_sketch_readout(self, text: str, position: QPoint | None) -> None:
        if not text:
            self._hide_sketch_readout()
            return
        label = getattr(self, "_sketch_readout", None)
        if label is None:
            label = QLabel(self.plotter.interactor)
            label.setObjectName("sketchReadout")
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self._sketch_readout = label
        sheet = (f"background: {theme_color('panel')}; color: {theme_color('text')};"  # follows light / dark
                 f" border: 1px solid {theme_color('line')}; padding: 2px 6px; border-radius: 3px; font-weight: 700;")
        if label.styleSheet() != sheet:
            label.setStyleSheet(sheet)
        label.setText(text)
        label.adjustSize()
        if position is not None:
            label.move(position.x() + 16, position.y() + 16)
        label.show()

    def _handle_sketch_key(self, event) -> bool:
        """Typed length / radius while drawing; "A" switches the next chain segment to a tangent arc."""
        if not (self.sketch_mode.isChecked() and self.pending_sketch_points):
            return False
        key, text = event.key(), event.text()
        tool = self.sketch_kind.currentText()
        if key == Qt.Key.Key_A and tool == "Line" and self.sketch_chain.active and not self._typed_value:
            self.sketch_chain.tangent_next = not self.sketch_chain.tangent_next
            self.statusBar().showMessage(
                "Next segment: tangent arc." if self.sketch_chain.tangent_next else "Next segment: line.", 2500
            )
            return True
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self._typed_value:
            self._apply_typed_value()
            return True
        if key == Qt.Key.Key_Backspace and self._typed_value:
            self._typed_value = self._typed_value[:-1]
            return True
        if tool in ("Line", "Circle") and text and (text.isdigit() or text in ".-/ \"'" or text.isalpha()):
            if text.isalpha() and not self._typed_value:
                return False
            self._typed_value += text
            self.statusBar().showMessage(f"Value: {self._typed_value} (Enter applies)", 3000)
            return True
        return False

    def _apply_typed_value(self) -> None:
        tool = self.sketch_kind.currentText()
        value = parse_typed_length(self._typed_value, self.units.display.value)
        self._typed_value = ""
        plane = self.sketch_workflow.active_plane
        if value is None or value <= 0 or plane is None or not self.pending_sketch_points:
            self.statusBar().showMessage("Type a length such as 25, 25mm or 1in, then Enter.", 4000)
            return
        if tool == "Slot" and len(self.pending_sketch_points) == 2:
            self._apply_typed_slot_width(value, plane)
            return
        start = np.asarray(self.pending_sketch_points[-1 if tool == "Line" else 0], dtype=float)
        cursor = self._last_cursor_world
        direction = (cursor - start) if cursor is not None else np.asarray(plane.u_axis, dtype=float)
        norm = float(np.linalg.norm(direction))
        direction = direction / norm if norm > 1e-9 else np.asarray(plane.u_axis, dtype=float)
        end = start + direction * value
        count = len(self.sketch_workflow.features)
        self._add_sketch_click(QPoint(), world=end)
        if len(self.sketch_workflow.features) > count:
            feat = self.sketch_workflow.features[-1]
            self.sketch_workflow.set_entity_dimension(
                feat.feature_id, value * (2.0 if feat.kind == "Circle" else 1.0), self.units.display.value
            )
            self._solve_sketches()
            self._refresh_sketch_tree()
            self._refresh_scene(reset_camera=False)

    def _apply_typed_slot_width(self, width: float, plane) -> None:
        """Typed value + Enter while the slot's width is pending: that exact width, on the cursor's side,
        held by a width dimension."""
        c1, c2 = (np.asarray(p, dtype=float) for p in self.pending_sketch_points[:2])
        u1, u2 = (np.asarray(plane.world_to_uv(p), dtype=float) for p in (c1, c2))
        axis = u2 - u1
        length = float(np.linalg.norm(axis))
        if length < 1e-9:
            return
        normal = np.array([-axis[1], axis[0]]) / length
        cursor = self._last_cursor_world
        side = 1.0
        if cursor is not None:
            side = 1.0 if float(np.dot(np.asarray(plane.world_to_uv(cursor), dtype=float) - u1, normal)) >= 0 else -1.0
        target = u1 + normal * side * (width / 2.0)
        count = len(self.sketch_workflow.features)
        self._add_sketch_click(QPoint(), world=np.asarray(plane.uv_to_world(*target), dtype=float))
        if len(self.sketch_workflow.features) > count and self.sketch_workflow.features[-1].kind == "Slot":
            feat = self.sketch_workflow.features[-1]
            feat.dimensions.append(SketchDimension(f"{feat.feature_id}_slotwidth", "Slot width", "SlotWidth", float(width),
                                                   target_ids=[feat.feature_id]))
            self._refresh_sketch_tree()
            self._refresh_scene(reset_camera=False)

    # ------------------------------------------------------------ Smart Dimension (v2 Block 6)
    def _dimension_tool_active(self) -> bool:
        button = getattr(self, "smart_dimension_btn", None)
        return bool(button is not None and button.isChecked() and self.sketch_mode.isChecked())

    def _toggle_dimension_tool(self, on: bool) -> None:
        self._cancel_dimension()
        if on:
            group = self.sketch_tool_group
            if group.checkedButton() is not None:
                group.setExclusive(False)
                group.checkedButton().setChecked(False)
                group.setExclusive(True)
            self.pending_sketch_points.clear()
            self.sketch_chain.reset()
            self.statusBar().showMessage("Smart Dimension: pick an entity or point (a second for distance or angle).", 5000)

    def _cancel_dimension(self) -> None:
        self._dim_picks = []
        self._dim_plan = None
        self._dim_live = None
        self._dim_shift_clicks = {}
        self._pending_dimension = None
        self._editing_dimension = None
        self._dim_session = None
        editor = getattr(self, "_dimension_editor", None)
        if editor is not None:
            editor.hide()
        if hasattr(self, "plotter"):
            for name in ("dimension-preview", "dimension-preview-label", "dimension-preview-label-labels", "dimension-hover"):
                self.plotter.remove_actor(name, render=False)
        self._dim_hover_key = None

    def _features_by_id(self) -> dict:
        return {f.feature_id: f for f in self.sketch_workflow.features}

    def _sketch_pick_at(self, position: QPoint, tolerance_px: float = 10.0):
        """The sketch point (reference point) or entity under the cursor, as a Pick. Generous tolerance;
        an end point / centre wins over the entity near it (v8 Block 2)."""
        from basicam.sketch_dimensions import Pick
        from basicam.sketch_solver import reference_points

        scale = self.plotter.interactor.devicePixelRatioF()
        height = self.plotter.render_window.GetSize()[1]
        cx, cy = float(position.x() * scale), float(height - position.y() * scale)
        best_point, best_entity = None, None
        for feat in self.sketch_workflow.features:
            if not self.sketch_workflow.can_edit(feat):
                continue
            for index, ref in enumerate(reference_points(feat)):
                dx, dy, _ = self._project_world_point(np.asarray(ref, dtype=float))
                d = math.hypot(dx - cx, dy - cy)
                if d <= tolerance_px * scale and (best_point is None or d < best_point[0]):
                    best_point = (d, Pick(feat.feature_id, feat.kind, index if feat.kind != "Point" else None))
            pts = np.asarray(feat.points, dtype=float)
            if len(pts) >= 2:
                screen = [self._project_world_point(p)[:2] for p in pts]
                for (ax, ay), (bx, by) in zip(screen[:-1], screen[1:]):
                    abx, aby = bx - ax, by - ay
                    denom = abx * abx + aby * aby
                    t = 0.0 if denom < 1e-12 else max(0.0, min(1.0, ((cx - ax) * abx + (cy - ay) * aby) / denom))
                    d = math.hypot(ax + abx * t - cx, ay + aby * t - cy)
                    if d <= tolerance_px * scale and (best_entity is None or d < best_entity[0]):
                        best_entity = (d, Pick(feat.feature_id, feat.kind, None))
        if best_point is not None and (best_entity is None or best_point[0] <= best_entity[0] + 4.0 * scale):
            return best_point[1]
        return best_entity[1] if best_entity is not None else None

    def _model_reference_snap(self, position: QPoint):
        """A model vertex / circle centre / edge midpoint or edge under the cursor (dimension reference)."""
        self._last_snap = None
        if self._world_at_work_plane(position) is None:
            return None
        snap = self._last_snap
        return snap if relation_for_snap(getattr(snap, "kind", None)) in ("anchor_model", "on_edge") else None

    def _model_reference_pick(self, snap):
        """A construction point (vertex) or line (edge) held to the model, so a sketch entity can be
        dimensioned to model geometry (v8 Block 2). Returns the Pick of the new reference."""
        from basicam.sketch_dimensions import Pick

        plane = self.sketch_workflow.active_plane
        plane_label = plane.name if plane else self.work_plane.currentText()
        self._push_history("Add dimension reference")
        if relation_for_snap(snap.kind) == "anchor_model":
            feat = self.sketch_workflow.create_feature("Point", plane_label, np.asarray([snap.point], dtype=float), construction=True)
            self.sketch_workflow.relations.append(
                Relation("anchor_model", [(feat.feature_id, 0)], [float(c) for c in snap.point], part_index=snap.part_index))
            return Pick(feat.feature_id, "Point", None)
        segment = np.asarray(snap.segment, dtype=float).reshape(-1, 3)[:2]
        feat = self.sketch_workflow.create_feature("Construction line", plane_label, segment, construction=True)
        for index in (0, 1):
            self.sketch_workflow.relations.append(
                Relation("anchor_model", [(feat.feature_id, index)], [float(c) for c in segment[index]], part_index=snap.part_index))
        return Pick(feat.feature_id, "Construction line", None)

    def _dimension_click(self, position: QPoint) -> None:
        from basicam.sketch_dimensions import Pick, infer_dimension

        if self._pending_dimension is not None or self._editing_dimension is not None:
            editor = self._dimension_editor
            self._commit_dimension(editor.text() if editor is not None else "")  # a click elsewhere accepts
            return
        if not self._dim_picks:
            label_hit = self._hit_test_dimension_label(position)
            if label_hit is not None:  # the tool active: clicking a dimension edits it
                self._edit_dimension_label(label_hit, position)
                return
        shift = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)
        pick = self._sketch_pick_at(position) if len(self._dim_picks) < 2 else None
        snap = None
        if pick is None and len(self._dim_picks) < 2:
            snap = self._model_reference_snap(position)
            if snap is not None:
                probe = Pick("_probe", "Point" if relation_for_snap(snap.kind) == "anchor_model" else "Construction line")
                if infer_dimension(self._dim_picks + [probe]) is None:
                    snap = None
        if pick is not None or snap is not None:
            if pick is not None and any(p.entity_id == pick.entity_id and p.point_index == pick.point_index for p in self._dim_picks):
                return
            if pick is not None and infer_dimension(self._dim_picks + [pick]) is None:
                pick = None
            if snap is not None:
                pick = self._model_reference_pick(snap)
            if pick is not None:
                if shift:
                    world = self._world_at_work_plane(position)
                    if world is not None:
                        self._dim_shift_clicks[len(self._dim_picks)] = np.asarray(world, dtype=float)
                target = self.sketch_workflow.get_feature(pick.entity_id)
                if target is not None and target.kind == "Polygon" and not getattr(target, "regular", True) \
                        and infer_dimension(self._dim_picks + [pick]).kind in ("Diameter", "Radius"):
                    self.statusBar().showMessage("This polygon is unlocked (its guide circle was deleted): dimension "
                                                 "its points instead.", 5000)
                    return
                self._dim_picks.append(pick)
                self._dim_plan = infer_dimension(self._dim_picks)
                if self._dim_plan.kind == "SlotWidth" and self._near_slot_corner(pick.entity_id, position):
                    self._dim_plan.kind = "CornerRadius"  # v8 Block 3: a square slot's corner
                self._dim_plan.condition = self._shift_condition(self._dim_plan) or self._dim_plan.condition
                self._dim_live = None
                self.statusBar().showMessage(
                    "Move the mouse to choose horizontal / vertical / aligned, then click to place it "
                    "(or pick a second entity). Esc cancels.", 5000)
                self._preview_dimension(position)
                return
        if self._dim_plan is None:
            self.statusBar().showMessage("Pick a line, circle, arc or point to dimension.", 3000)
            return
        world = self._world_at_work_plane(position)
        if world is not None:
            self._place_dimension(world, position)

    def _near_slot_corner(self, slot_id: str, position: QPoint) -> bool:
        """A click on a square slot near one of its corners (the corner radius is dimensioned there)."""
        from basicam.sketch_solver import plane_for, reference_points

        feat = self.sketch_workflow.get_feature(slot_id)
        world = self._world_at_work_plane(position)
        if feat is None or world is None or not slot_is_square(feat):
            return False
        plane = plane_for([feat])
        refs = [np.asarray(plane.world_to_uv(r), dtype=float) for r in reference_points(feat)]
        c1, c2 = refs[0], refs[1]
        d = c2 - c1
        length = float(np.linalg.norm(d)) or 1.0
        d = d / length
        n = np.array([-d[1], d[0]])
        r = float(np.linalg.norm(refs[2] - c1))
        p = np.asarray(plane.world_to_uv(np.asarray(world, dtype=float)), dtype=float) - (c1 + c2) / 2.0
        reach = max(float(getattr(feat, "corner_radius", 0.0) or 0.0), 0.3 * r)
        return abs(float(np.dot(p, d))) > length / 2.0 + r - reach and abs(float(np.dot(p, n))) > r - reach

    def _shift_condition(self, plan) -> str:
        """Shift-click on a circle / arc picked with another entity: the near side (min) or far side (max)."""
        from basicam.sketch_dimensions import ROUND_KINDS
        from basicam.sketch_solver import reference_points

        clicks = getattr(self, "_dim_shift_clicks", {}) or {}
        if not clicks or plan is None or len(plan.targets) != 2 or plan.kind not in ("Distance", "PointLine"):
            return ""
        features = self._features_by_id()
        for index, click in clicks.items():
            pick = self._dim_picks[index] if index < len(self._dim_picks) else None
            feat = features.get(pick.entity_id) if pick is not None else None
            if feat is None or feat.kind not in ROUND_KINDS or pick.point_index is not None:
                continue
            centre = np.asarray(reference_points(feat)[0], dtype=float)
            other_pick = self._dim_picks[1 - index] if len(self._dim_picks) > 1 else None
            other = features.get(other_pick.entity_id) if other_pick is not None else None
            if other is None:
                continue
            refs = reference_points(other)
            toward = np.asarray(refs[other_pick.point_index or 0], dtype=float) if other.kind not in ("Line", "Construction line") \
                else np.asarray(other.points, dtype=float).mean(axis=0)
            return "min" if float(np.dot(click - centre, toward - centre)) >= 0.0 else "max"
        return ""

    def _live_dimension(self, world) -> dict | None:
        """The dimension as it would be placed at ``world``: type from the cursor side (with a dead band
        against flicker), label offset and measured value."""
        from basicam.sketch_dimensions import label_anchor_uv, measure, refine_plan
        from basicam.sketch_solver import plane_for

        if self._dim_plan is None or world is None:
            return None
        features = self._features_by_id()
        group = [features[t] for t in self._dim_plan.targets if t in features]
        if not group:
            return None
        plane = plane_for(group)
        mouse_uv = np.asarray(plane.world_to_uv(np.asarray(world, dtype=float)), dtype=float)
        previous = self._dim_live["plan"].kind if getattr(self, "_dim_live", None) else None
        band = 6.0 * self._mm_per_pixel(np.asarray(world, dtype=float))
        plan = refine_plan(self._dim_plan, features, mouse_uv, previous, band)
        if self._dim_plan.condition in ("min", "max") and plan.kind in ("Distance", "HDistance", "VDistance", "PointLine"):
            plan.condition = self._dim_plan.condition
        anchor = label_anchor_uv(plan.kind, plan.targets, plan.point_refs, features)
        offset = (mouse_uv - anchor).tolist() if anchor is not None else [0.0, 0.0]
        measured = measure(plan.kind, plan.targets, plan.point_refs, features, plan.condition)
        return {"plan": plan, "offset": offset, "measured": measured}

    def _preview_dimension(self, position: QPoint) -> None:
        """Mouse move with Smart Dimension: hover highlight, and after the picks the dimension follows the
        cursor (switching horizontal / vertical / aligned) until the placement click locks it."""
        if not self._dimension_tool_active():
            return
        self._draw_dimension_hover(position)
        if self._dim_plan is None or self._pending_dimension is not None or self._editing_dimension is not None:
            return
        if self._dim_plan.kind in ("X", "Y"):
            return  # a single point waits for its second pick (or a placement click: to the origin)
        live = self._live_dimension(self._world_at_work_plane(position))
        if live is None:
            return
        self._dim_live = live
        self._draw_dimension_preview(live)

    def _dimension_arrow_size(self, world=None) -> float:
        point = np.zeros(3) if world is None else np.asarray(world, dtype=float)
        try:
            return 9.0 * float(self._mm_per_pixel(point))
        except Exception:  # noqa: BLE001 - no camera yet
            return 0.0

    def _draw_dimension_preview(self, live: dict | None) -> None:
        from basicam.sketch_dimensions import label_geometry, label_text

        if not hasattr(self, "plotter"):
            return
        for name in ("dimension-preview", "dimension-preview-label", "dimension-preview-label-labels"):
            self.plotter.remove_actor(name, render=False)
        if not live:
            return
        plan = live["plan"]
        features = self._features_by_id()
        try:
            segments, label = label_geometry(plan.kind, plan.targets, plan.point_refs, live["offset"], features,
                                             plan.condition, self._dimension_arrow_size())
        except (IndexError, ValueError, KeyError):
            return
        segments = [s for s in segments if len(s) == 2]
        if segments:
            lines = pv.PolyData()
            lines.points = np.vstack(segments)
            lines.lines = np.hstack([[2, 2 * i, 2 * i + 1] for i in range(len(segments))])
            self.plotter.add_mesh(lines, color=theme_color("highlight"), line_width=1.6, name="dimension-preview",
                                  pickable=False, render=False)
        if label is not None and live.get("measured") is not None:
            self.plotter.add_point_labels(
                np.asarray([label], dtype=float), [label_text(plan.kind, live["measured"], True, self.units.display.value,
                                                              self._dimension_decimals())],
                name="dimension-preview-label", font_size=font_px(12), text_color=theme_color("highlight"),
                shape_opacity=0.0, show_points=False, always_visible=True, pickable=False, render=False)
        self.plotter.render()

    def _draw_dimension_hover(self, position: QPoint) -> None:
        """Highlight the entity, end point or centre Smart Dimension would pick under the cursor."""
        from basicam.sketch_solver import reference_points

        pick = self._sketch_pick_at(position) if len(self._dim_picks) < 2 else None
        key = None if pick is None else (pick.entity_id, pick.point_index)
        if key == getattr(self, "_dim_hover_key", None):
            return
        self._dim_hover_key = key
        self.plotter.remove_actor("dimension-hover", render=False)
        feat = self.sketch_workflow.get_feature(pick.entity_id) if pick is not None else None
        if feat is not None:
            if pick.point_index is not None or feat.kind == "Point":
                refs = reference_points(feat)
                point = np.asarray(refs[min(pick.point_index or 0, len(refs) - 1)], dtype=float)
                self.plotter.add_points(point.reshape(1, 3), color=theme_color("highlight"), point_size=13,
                                        render_points_as_spheres=True, name="dimension-hover", pickable=False, render=False)
            elif len(feat.points) >= 2:
                self.plotter.add_mesh(self._sketch_polyline(np.asarray(feat.points, dtype=float)),
                                      color=theme_color("highlight"), line_width=4.0, name="dimension-hover",
                                      pickable=False, render=False)
        self.plotter.render()

    def _place_dimension(self, world, position: QPoint | None = None) -> dict | None:
        """Placement click: lock the type and position shown live, then open the Modify box."""
        if self._dim_plan is None:
            return None
        live = self._live_dimension(world)
        if live is None:
            return None
        self._dim_live = live
        self._pending_dimension = live
        self._draw_dimension_preview(live)
        plan = live["plan"]
        self._open_dimension_editor(live["measured"], plan.angular or plan.kind in ("Angle", "LineAngle", "ArcAngle"), position)
        return self._pending_dimension

    # --- the Modify box session: live geometry, Rebuild, Reverse, Esc restores ---------------
    def _capture_sketch_state(self) -> dict:
        import copy

        feats = {}
        for feat in self.sketch_workflow.features:
            control = getattr(feat, "control_points", None)
            feats[feat.feature_id] = (
                np.array(feat.points, dtype=float, copy=True),
                None if control is None else np.array(control, dtype=float, copy=True),
                [copy.copy(d) for d in feat.dimensions],
            )
        return {"features": feats, "relations": list(self.sketch_workflow.relations)}

    def _restore_sketch_state(self, state: dict) -> None:
        import copy

        for feat in self.sketch_workflow.features:
            saved = state["features"].get(feat.feature_id)
            if saved is None:
                continue
            points, control, dims = saved
            feat.points = np.array(points, dtype=float, copy=True)
            if control is not None:
                feat.control_points = np.array(control, dtype=float, copy=True)
            feat.dimensions = [copy.copy(d) for d in dims]
        self.sketch_workflow.relations = list(state["relations"])

    def _dimension_decimals(self) -> int | None:
        value = int(self.settings.value("sketch/dimension_decimals", -1, type=int)) if hasattr(self, "settings") else -1
        return None if value < 0 else value

    def _open_dimension_editor(self, value: float | None, angular: bool, position: QPoint | None) -> None:
        from basicam.dimension_modify import DimensionModifyBox

        editor = self._dimension_editor
        if editor is None:
            editor = DimensionModifyBox(self.plotter.interactor)
            editor.accepted.connect(self._commit_dimension)
            editor.rejected.connect(self._reject_dimension_modify)
            editor.rebuild.connect(self._rebuild_dimension)
            editor.reverse.connect(self._reverse_dimension)
            editor.edited.connect(self._live_dimension_value)
            self._dimension_editor = editor
        inches = self.units.display is LengthUnit.INCHES
        editor.step = 1.0 if angular else (0.1 if inches else 1.0)
        editor.minimum = None
        if value is None:
            editor.setText("")
        elif angular:
            editor.setText(f"{value:.3f}")
        else:
            shown = value / 25.4 if inches else value
            editor.setText(f"{shown:.4f}".rstrip("0").rstrip("."))
        if position is not None:
            editor.move(position.x() + 12, position.y() + 12)
        self._dim_session = {"before": self._capture_sketch_state(), "dim": None}
        editor.adjustSize()
        editor.show()
        editor.raise_()
        editor.selectAll()
        editor.setFocus()

    def _session_dimension(self):
        """The dimension being modified: the edited one, or the new one once a value was applied."""
        if self._editing_dimension is not None:
            feat = self.sketch_workflow.get_feature(self._editing_dimension[0])
            return next((d for d in (feat.dimensions if feat else []) if d.dim_id == self._editing_dimension[1]), None)
        session = getattr(self, "_dim_session", None)
        return session.get("dim") if session else None

    def _parse_dimension_text(self, text: str, kind: str):
        from basicam.sketch_dimensions import ANGULAR_KINDS, parse_dimension_expression

        default_mm = 25.4 if self.units.display is LengthUnit.INCHES else 1.0
        value = parse_dimension_expression(text, default_mm, angular=kind in ANGULAR_KINDS)
        if value is None or (kind not in ANGULAR_KINDS and kind not in ("X", "Y", "Z") and value <= 0):
            return None
        return float(value)

    def _dimension_hold_points(self, dim) -> list[tuple[str, int]]:
        """Reverse direction: the points that stay while ``dim`` changes (default: the first pick stays)."""
        targets, refs = list(dim.target_ids), list(dim.point_refs)
        side = 1 if getattr(dim, "hold", 0) else 0
        kind = dim.kind
        if not targets:
            return []
        if kind in ("Length", "LineAngle"):
            return [(targets[0], side)]
        if kind in ("HDistance", "VDistance", "Distance") and len(targets) == 2:
            index = min(side, len(targets) - 1)
            return [(targets[index], refs[index] if index < len(refs) else 0)]
        if kind == "Angle" and len(targets) == 2:
            return [(targets[side], 0), (targets[side], 1)]
        if kind == "PointLine" and len(targets) == 2:
            return [(targets[1], 0), (targets[1], 1)] if side == 0 else [(targets[0], refs[0] if refs else 0)]
        if kind in ("ArcLength", "ArcAngle"):
            return [(targets[0], 1 + side)]
        return []

    def _apply_dimension_value(self, value: float):
        """Set the value from the geometry as it was when the box opened (live, no history entry)."""
        session = getattr(self, "_dim_session", None)
        if session is None:
            return None
        self._restore_sketch_state(session["before"])
        if self._editing_dimension is not None:
            dim = self._session_dimension()
            if dim is None:
                return None
            dim.value = float(value)
            dim.driving = True
        else:
            pending = self._pending_dimension
            if pending is None:
                return None
            plan = pending["plan"]
            owner = self.sketch_workflow.get_feature(plan.owner)
            if owner is None:
                return None
            dim = session.get("dim")
            if dim is None:
                number = sum(len(f.dimensions) for f in self.sketch_workflow.features) + 1
                dim = SketchDimension(
                    f"{owner.feature_id}_{plan.kind.lower()}_{number}", plan.kind, plan.kind, float(value),
                    target_ids=list(plan.targets), point_refs=list(plan.point_refs),
                    label_offset=[float(c) for c in pending["offset"]], condition=plan.condition,
                )
                session["dim"] = dim
            dim.value = float(value)
            owner.dimensions.append(dim)
        self._dimension_hold = self._dimension_hold_points(dim)
        try:
            self._refresh_sketch_tree()
        finally:
            self._dimension_hold = ()
        self._refresh_scene(reset_camera=False)
        return dim

    def _live_dimension_value(self, text: str) -> None:
        kind = self._modify_kind()
        value = self._parse_dimension_text(text, kind) if kind else None
        if value is not None:
            self._apply_dimension_value(value)

    def _modify_kind(self) -> str:
        if self._editing_dimension is not None:
            dim = self._session_dimension()
            return dim.kind if dim is not None else ""
        pending = self._pending_dimension
        return pending["plan"].kind if pending else ""

    def _rebuild_dimension(self, text: str) -> None:
        kind = self._modify_kind()
        value = self._parse_dimension_text(text, kind) if kind else None
        if value is None:
            self.statusBar().showMessage(f"Could not read '{text}'. Try 25, 25mm, 1/2in*2 or (3 ft)/4.", 5000)
            return
        self._apply_dimension_value(value)
        if self._dimension_editor is not None:
            self._dimension_editor.setFocus()

    def _reverse_dimension(self) -> None:
        """Flip which side moves, and re-apply the value with the other side held."""
        editor = self._dimension_editor
        kind = self._modify_kind()
        value = self._parse_dimension_text(editor.text() if editor is not None else "", kind) if kind else None
        if value is None:
            return
        dim = self._apply_dimension_value(value)
        if dim is None:
            return
        dim.hold = 0 if getattr(dim, "hold", 0) else 1
        session = self._dim_session
        if session is not None and self._editing_dimension is not None:
            # the edited dimension's hold lives in the restored copy: keep the flip across restores
            for saved in session["before"]["features"].get(self._editing_dimension[0], (None, None, []))[2]:
                if saved.dim_id == dim.dim_id:
                    saved.hold = dim.hold
        self._apply_dimension_value(value)
        self.statusBar().showMessage("Reverse direction: the other side moves.", 3000)

    def _reject_dimension_modify(self) -> None:
        """✗ / Esc in the Modify box: restore the geometry as it was and drop the new dimension."""
        session = getattr(self, "_dim_session", None)
        if session is not None:
            self._restore_sketch_state(session["before"])
        self._cancel_dimension()
        self._refresh_sketch_tree()
        self._refresh_scene(reset_camera=False)
        self.plotter.interactor.setFocus()
        self.statusBar().showMessage("Dimension canceled.", 2000)

    def _ask_driven_dimension(self) -> bool:
        """An over-defining dimension: True = make it driven, False = leave it driving (SOLIDWORKS)."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Make dimension driven?")
        box.setText("Adding this dimension will make the sketch over defined or unable to solve.")
        driven = box.addButton("Make this dimension driven", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Leave this dimension driving", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(driven)
        box.exec()
        return box.clickedButton() is driven

    def _commit_dimension(self, text: str):
        """✓ / Enter: apply the value and finish (one undo step); the tool stays active."""
        kind = self._modify_kind()
        if not kind:
            return None
        value = self._parse_dimension_text(text, kind)
        if value is None:
            self.statusBar().showMessage(f"Could not read '{text}'. Try 25, 25mm, 1/2in*2 or (3 ft)/4.", 5000)
            return None
        editing = self._editing_dimension is not None
        if getattr(self, "_dim_session", None) is None:
            # committed without the Modify box (the dimension text field): its caller recorded the undo step
            self._dim_session = {"before": self._capture_sketch_state(), "dim": None, "implicit": True}
        dim = self._apply_dimension_value(value)
        session = self._dim_session
        if dim is None or session is None:
            self._cancel_dimension()
            return None
        unit_text, sig_figs = describe_length_text(text, self.units.display.value)
        if not editing:
            dim.unit_text, dim.sig_figs = unit_text, sig_figs
        if not session.get("implicit"):
            after = self._capture_sketch_state()
            self._restore_sketch_state(session["before"])
            self._push_history("Edit sketch dimension" if editing else "Add dimension")
            self._restore_sketch_state(after)
        owner_id = (self._editing_dimension[0] if editing else self._pending_dimension["plan"].owner)
        dim_id = dim.dim_id
        self._cancel_dimension()
        self._refresh_sketch_tree()
        owner = self.sketch_workflow.get_feature(owner_id)
        dim = next((d for d in (owner.dimensions if owner else []) if d.dim_id == dim_id), dim)
        result = (getattr(self, "_last_solve_results", {}) or {}).get(owner.owner_sketch_id or "_") if owner else None
        if result is not None and result.state == "error" and self._ask_driven_dimension():
            dim.driving = False
            self._refresh_sketch_tree()
        self._refresh_scene(reset_camera=False)
        self.plotter.interactor.setFocus()
        return dim

    def _set_dimension_driving(self, hit: tuple[str, str], driving: bool) -> None:
        """Right-click > Driven / Driving on a dimension."""
        feat = self.sketch_workflow.get_feature(hit[0])
        dim = next((d for d in (feat.dimensions if feat else []) if d.dim_id == hit[1]), None)
        if dim is None or dim.driving == driving:
            return
        self._push_history("Driving dimension" if driving else "Driven dimension")
        dim.driving = driving
        self._refresh_sketch_tree()
        self._refresh_scene(reset_camera=False)

    def _dimension_context_menu(self, hit: tuple[str, str], position: QPoint) -> None:
        feat = self.sketch_workflow.get_feature(hit[0])
        dim = next((d for d in (feat.dimensions if feat else []) if d.dim_id == hit[1]), None)
        if dim is None:
            return
        menu = QMenu(self)
        menu.addAction("Edit value…", lambda: self._edit_dimension_label(hit, position))
        driven = menu.addAction("Driven")
        driven.setCheckable(True)
        driven.setChecked(not dim.driving)
        driven.toggled.connect(lambda on: self._set_dimension_driving(hit, not on))
        menu.exec(self.plotter.interactor.mapToGlobal(position))

    def _update_driven_dimensions(self) -> None:
        from basicam.sketch_dimensions import measure

        features = self._features_by_id()
        for feat in self.sketch_workflow.features:
            for dim in feat.dimensions:
                if not dim.driving and dim.target_ids:
                    value = measure(dim.kind, dim.target_ids, dim.point_refs, features, getattr(dim, "condition", ""))
                    if value is not None:
                        dim.value = float(value)

    def _dimension_labels(self) -> list[tuple[str, str, np.ndarray, list, str]]:
        """(feature id, dim id, label position, segments, text) of every drawable dimension."""
        from basicam.sketch_dimensions import label_geometry, label_text

        features = self._features_by_id()
        unit = self.units.display.value
        arrow = self._dimension_arrow_size()
        decimals = self._dimension_decimals()
        out = []
        for feat in self.sketch_workflow.features:
            for dim in feat.dimensions:
                targets = dim.target_ids or [feat.feature_id]
                try:
                    segments, label = label_geometry(dim.kind, targets, dim.point_refs, dim.label_offset, features,
                                                     getattr(dim, "condition", ""), arrow)
                except (IndexError, ValueError, KeyError):
                    continue
                if label is None:
                    continue
                out.append((feat.feature_id, dim.dim_id, np.asarray(label, dtype=float), segments,
                            label_text(dim.kind, dim.value, dim.driving, unit, decimals)))
        return out

    def _draw_dimensions(self) -> None:
        labels = self._dimension_labels()
        if getattr(self, "_pending_dimension", None) is not None and getattr(self, "_dim_session", None) \
                and self._dim_session.get("dim") is None:
            self._draw_dimension_preview(self._pending_dimension)  # locked, waiting for its value
        if not labels:
            return
        segments = [s for _f, _d, _p, segs, _t in labels for s in segs if len(s) == 2]
        if segments:
            lines = pv.PolyData()
            points = np.vstack(segments)
            lines.points = points
            lines.lines = np.hstack([[2, 2 * i, 2 * i + 1] for i in range(len(segments))])
            self.plotter.add_mesh(lines, color=theme_color("muted"), line_width=1.0, name="sketch-dimension-lines", pickable=False)
        # driving dimensions in the text colour; driven ones grey, in brackets (SOLIDWORKS)
        for name, rows, colour in (
            ("sketch-dimension-labels", [r for r in labels if not r[4].startswith("(")], theme_color("text")),
            ("sketch-dimension-labels-driven", [r for r in labels if r[4].startswith("(")], theme_color("muted")),
        ):
            if not rows:
                for actor_name in (name, f"{name}-labels"):
                    self.plotter.remove_actor(actor_name, render=False)
                continue
            self.plotter.add_point_labels(
                np.vstack([p for _f, _d, p, _s, _t in rows]), [t for *_r, t in rows], name=name,
                font_size=font_px(12), text_color=colour, shape_opacity=0.0, show_points=False,
                always_visible=True, pickable=False,
            )

    def _hit_test_dimension_label(self, position: QPoint, tolerance_px: float = 14.0) -> tuple[str, str] | None:
        if not hasattr(self, "plotter") or self.plotter.render_window.GetSize()[1] == 0:
            return None
        scale = self.plotter.interactor.devicePixelRatioF()
        height = self.plotter.render_window.GetSize()[1]
        cx, cy = float(position.x() * scale), float(height - position.y() * scale)
        best = None
        for feature_id, dim_id, label, _segments, _text in self._dimension_labels():
            dx, dy, _ = self._project_world_point(label)
            d = math.hypot(dx - cx, dy - cy)
            if d <= tolerance_px * scale and (best is None or d < best[0]):
                best = (d, (feature_id, dim_id))
        return best[1] if best else None

    def _move_dimension_label(self, hit: tuple[str, str] | None, position: QPoint) -> None:
        from basicam.sketch_dimensions import label_anchor_uv
        from basicam.sketch_solver import plane_for

        if hit is None:
            return
        feat = self.sketch_workflow.get_feature(hit[0])
        dim = next((d for d in (feat.dimensions if feat else []) if d.dim_id == hit[1]), None)
        world = self._world_at_work_plane(position)
        if dim is None or world is None:
            return
        features = self._features_by_id()
        targets = dim.target_ids or [feat.feature_id]
        anchor = label_anchor_uv(dim.kind, targets, dim.point_refs, features)
        if anchor is None:
            return
        plane = plane_for([features[t] for t in targets if t in features])
        dim.label_offset = (np.asarray(plane.world_to_uv(world), dtype=float) - anchor).tolist()
        self._refresh_scene(reset_camera=False)

    def _edit_dimension_label(self, hit: tuple[str, str], position: QPoint | None = None) -> None:
        feat = self.sketch_workflow.get_feature(hit[0])
        dim = next((d for d in (feat.dimensions if feat else []) if d.dim_id == hit[1]), None)
        if dim is None:
            return
        self._cancel_dimension()
        self._editing_dimension = hit
        self._open_dimension_editor(dim.value, dim.kind in ("Angle", "LineAngle", "ArcAngle"), position)

    def _create_slot(self, c1, c2, width_point, plane, plane_label: str, construction: bool):
        """Straight slot: arc centres c1, c2; the third click sets the half width."""
        u1, u2, uw = (np.asarray(plane.world_to_uv(p), dtype=float) for p in (c1, c2, width_point))
        axis = u2 - u1
        length = float(np.linalg.norm(axis))
        if length < 1e-6:
            self.statusBar().showMessage("The slot's two centers are at the same place.", 4000)
            return None
        normal = np.array([-axis[1], axis[0]]) / length
        half = abs(float(np.dot(uw - u1, normal)))
        if half < 1e-6:
            self.statusBar().showMessage("Move the third click off the slot's center line to set its width.", 4000)
            return None
        square = self.sketch_variant.currentText().startswith("Square") if hasattr(self, "sketch_variant") else False
        corner = 0.0
        if square:
            corner = min(max(self._slot_corner_mm(), 0.0), half)
            if self._slot_corner_mm() > half + 1e-9:
                self.statusBar().showMessage(f"Corner radius limited to half the slot width ({half:.3f} mm).", 4000)
        control, outline = sample_slot(c1, c2, 2.0 * half, plane, "square" if square else "round", corner)
        self._push_history("Add sketch feature")
        feat = self.sketch_workflow.create_feature(
            "Slot", plane_label, outline, construction=construction,
            parent_feature_id=None, variant=SLOT_SQUARE if square else "Straight", control_points=control,
        )
        feat.corner_radius = corner
        line = self.sketch_workflow.get_feature(getattr(self, "_slot_from_line", None) or "")
        if line is not None:
            # v8 Block 3: the line becomes the slot's centre line (construction) and keeps its relations
            line.kind = "Construction line"
            line.construction = True
            for index in (0, 1):
                self.sketch_workflow.relations.append(Relation("coincident", [(feat.feature_id, index), (line.feature_id, index)]))
            self._slot_from_line = None
        return feat

    def _sketch_clicks_needed(self, kind: str) -> int:
        variant = self.sketch_variant.currentText() if hasattr(self, "sketch_variant") else ""
        if kind == "Point":
            return 1
        if kind in ("Curve", "Slot") or (kind in {"Rectangle", "Circle"} and variant == "3 point"):
            return 3
        return 2

    def _add_sketch_click(self, position: QPoint, world: np.ndarray | None = None) -> None:
        if getattr(self, "_repick_relation_id", None):
            self._last_snap = None
            if world is None:
                self._world_at_work_plane(position)
            self._finish_repick(self._last_snap)
            return
        if self.sketch_workflow.has_errors():
            QMessageBox.warning(
                self,
                "Sketch error present",
                "Resolve or revert existing red sketch errors before adding new sketch geometry.",
            )
            return
        self._last_snap = None
        point = np.asarray(world, dtype=float) if world is not None else self._world_at_work_plane(position)
        if point is None:
            self.statusBar().showMessage("The view ray is parallel to the active sketch plane.", 3500)
            return
        if world is None:
            point = self._apply_inference(point)

        kind = self.sketch_kind.currentText()
        plane = self.sketch_workflow.active_plane
        plane_label = plane.name if plane else self.work_plane.currentText()
        is_const = bool(getattr(self, "sketch_construction_toggle", None) and self.sketch_construction_toggle.isChecked())
        snap = self._last_snap
        if kind == "Line" and not is_const:
            self._add_chain_click(point, snap, plane, plane_label)
            return
        clicks_before = list(self.pending_sketch_points)
        count_before = len(self.sketch_workflow.features)
        self._click_snaps.append(snap)

        if kind == "Point":
            self._push_history("Add sketch feature")
            feat = self.sketch_workflow.create_feature(
                "Point",
                plane_label,
                point.reshape(1, 3),
                construction=is_const,
                parent_feature_id=None,
            )
            self.active_sketch_id = feat.feature_id
        elif kind == "Spline":
            self.pending_sketch_points.append(point)
            self.statusBar().showMessage(
                f"Spline point {len(self.pending_sketch_points)} placed — click next point or click 'Finish Spline'.",
                4000,
            )
            return
        elif kind in {"Curve", "Rectangle", "Circle", "Slot"} and self._sketch_clicks_needed(kind) == 3:
            self.pending_sketch_points.append(point)
            variant = self.sketch_variant.currentText()
            if len(self.pending_sketch_points) < 3:
                self.statusBar().showMessage(f"{kind} ({variant}): point {len(self.pending_sketch_points)}/3 set.")
                return
            p1, p2, p3 = self.pending_sketch_points[-3:]
            if kind == "Slot":
                feat = self._create_slot(p1, p2, p3, plane, plane_label, is_const)
                self.pending_sketch_points.clear()
                if feat is not None:
                    self.active_sketch_id = feat.feature_id
                self.sketch_visible.setChecked(True)
                self._refresh_sketch_tree()
                self._refresh_scene(reset_camera=False)
                return
            if kind == "Curve":
                pts = sample_center_arc(p1, p2, p3, plane) if variant == "Center arc" else sample_three_point_arc(p1, p2, p3, plane)
            elif kind == "Rectangle":
                pts = sample_rectangle_three_points(p1, p2, p3, plane)
            else:
                pts = sample_circle_three_points(p1, p2, p3, plane)
                if pts is None:
                    self.pending_sketch_points.clear()
                    self.statusBar().showMessage("The three points are in a line; no circle passes through them.", 4000)
                    return
            self._push_history("Add sketch feature")
            feat = self.sketch_workflow.create_feature(
                kind,
                plane_label,
                pts,
                construction=is_const,
                parent_feature_id=None,
                variant=variant,
            )
            self.active_sketch_id = feat.feature_id
            self.pending_sketch_points.clear()
        else:
            self.pending_sketch_points.append(point)
            if len(self.pending_sketch_points) < 2:
                self.statusBar().showMessage(f"First point set for {kind.lower()}; pick the second point.")
                return
            first, second = self.pending_sketch_points[-2:]
            variant = self.sketch_variant.currentText()
            if kind == "Rectangle":
                rect_pts = sample_rectangle_points(first, second, plane, mode="Center" if variant == "Center" else "Corner")
                self._push_history("Add sketch feature")
                feat = self.sketch_workflow.create_feature(
                    "Rectangle",
                    plane_label,
                    rect_pts,
                    construction=is_const,
                    parent_feature_id=None,
                    variant=variant,
                )
            elif kind == "Circle":
                circ_pts = sample_circle_points(first, second, plane)
                self._push_history("Add sketch feature")
                feat = self.sketch_workflow.create_feature(
                    "Circle",
                    plane_label,
                    circ_pts,
                    construction=is_const,
                    parent_feature_id=None,
                    variant=variant,
                )
            elif kind == "Polygon":
                try:
                    sides = int(variant.split()[0])
                except (ValueError, IndexError):
                    sides = 6
                control, outline = sample_polygon(first, second, sides, plane)
                self._push_history("Add sketch feature")
                feat = self.sketch_workflow.create_feature(
                    "Polygon", plane_label, outline, construction=is_const,
                    parent_feature_id=None, variant=variant, control_points=control,
                )
                # equilateral, guided by a construction circle through the vertices; deleting that circle
                # unlocks the polygon so its points can be dragged on their own
                guide = self.sketch_workflow.create_feature(
                    "Circle", plane_label, sample_circle_points(first, second, plane), construction=True,
                    parent_feature_id=None, variant="Polygon guide",
                )
                feat.guide_id, feat.regular = guide.feature_id, True
            elif kind == "Centerline":
                self._push_history("Add sketch feature")
                feat = self.sketch_workflow.create_feature(
                    "Construction line", plane_label, np.vstack((first, second)),
                    construction=True, parent_feature_id=None, variant="Centerline",
                )
            elif kind == "Construction line" or is_const:
                bounds = np.asarray(self.plotter.bounds).reshape(3, 2)
                extent = max(float(np.linalg.norm(bounds[:, 1] - bounds[:, 0])) * 2, 10.0)
                self._push_history("Add sketch feature")
                feat = self.sketch_workflow.create_feature(
                    "Construction line",
                    plane_label,
                    construction_line(first, second, extent),
                    construction=True,
                    parent_feature_id=None,
                )
            else:
                self._push_history("Add sketch feature")
                feat = self.sketch_workflow.create_feature(
                    "Line",
                    plane_label,
                    np.vstack((first, second)),
                    construction=False,
                    parent_feature_id=None,
                )
            self.active_sketch_id = feat.feature_id
            self.pending_sketch_points.clear()

        if len(self.sketch_workflow.features) > count_before:
            self._apply_click_snaps(self.sketch_workflow.features[-1], clicks_before + [point], list(self._click_snaps))
        if not self.pending_sketch_points:
            self._click_snaps.clear()
        self.sketch_visible.setChecked(True)
        self._refresh_sketch_tree()
        self._refresh_scene(reset_camera=False)

    def _hit_test_sketch_handle(
        self, position: QPoint, tolerance_px: float = 12.0
    ) -> tuple[str, int] | None:
        scale = self.plotter.interactor.devicePixelRatioF()
        render_height = self.plotter.render_window.GetSize()[1]
        click_x = float(position.x() * scale)
        click_y = float(render_height - position.y() * scale)
        best: tuple[float, str, int] | None = None
        for feat in self.sketch_workflow.features:
            for pt_idx, pt in enumerate(feat.points):
                dx, dy, _ = self._project_world_point(pt)
                dist = math.hypot(dx - click_x, dy - click_y)
                if dist <= tolerance_px * scale and (best is None or dist < best[0]):
                    best = (dist, feat.feature_id, pt_idx)
        return (best[1], best[2]) if best is not None else None

    def clear_sketch(self) -> None:
        self._push_history("Clear sketch")
        self.sketch_workflow.clear()
        self.sketch_entities.clear()
        self.pending_sketch_points.clear()
        self.active_sketch_id = None
        self._refresh_sketch_tree()
        self._refresh_scene(reset_camera=False)

    def revert_sketch_change(self) -> None:
        if not self.sketch_workflow.revert_last():
            self.statusBar().showMessage("Nothing to revert in sketch workflow.", 3000)
            return
        if self.active_sketch_id and self.sketch_workflow.get_feature(self.active_sketch_id) is None:
            self.active_sketch_id = (
                self.sketch_workflow.features[-1].feature_id
                if self.sketch_workflow.features
                else None
            )
        self._refresh_sketch_tree()
        self._refresh_scene(reset_camera=False)
        self.statusBar().showMessage("Reverted last sketch modification.", 3500)

    def _refresh_sketch_tree(self) -> None:
        if not hasattr(self, "sketch_tree"):
            return
        if not self.sketch_tree.property("_context_menu_wired"):
            self.sketch_tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            self.sketch_tree.customContextMenuRequested.connect(self._show_sketch_tree_context_menu)
            self.sketch_tree.setProperty("_context_menu_wired", True)

        self.sketch_workflow.sync_tooling_assignments(self.setups)
        self._last_solve_results = self._solve_sketches()
        self._update_driven_dimensions()
        self._check_assignment_memory()
        self.sketch_tree.blockSignals(True)
        self.sketch_tree.clear()
        unit = self.units.display.value
        error_icon = self.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxCritical)
        for feat in self.sketch_workflow.features:
            owner = self.sketch_workflow.sketches.get(feat.owner_sketch_id, {}).get("name", "")
            star = "*" if feat.is_underdefined else ""
            label = f"{owner} › {feat.name}{star}" if owner else f"{feat.name}{star}"
            status = sketch_status(feat, self.setups)
            state_text = feat.status_label if feat.has_error or status is SketchStatus.UNTOOLED else f"{feat.status_label} · {status.value}"
            item = QTreeWidgetItem([label, state_text])
            item.setData(0, Qt.ItemDataRole.UserRole, ("feature", feat.feature_id, ""))
            color = QColor(feat.display_color)
            item.setForeground(0, color)
            item.setForeground(1, color)
            if feat.has_error:
                item.setIcon(0, error_icon)
                tint = QColor(theme_color("error"))
                tint.setAlpha(60)
                item.setBackground(0, tint)
                item.setBackground(1, tint)
            elif feat.is_underdefined and not feat.construction:
                tint = QColor(theme_color("warning"))
                tint.setAlpha(40)
                item.setBackground(0, tint)
                item.setBackground(1, tint)
            tip = f"Entity {feat.entity_id}"
            if feat.is_underdefined and feat.construction:
                tip = "Undefined construction features · " + tip
            if feat.owner_sketch_id:
                tip += f" · sketch {feat.owner_sketch_id}"
            if feat.parent_feature_id:
                tip += f" · driven by {feat.parent_feature_id}"
            item.setToolTip(0, tip)
            for dim in feat.dimensions:
                shown = format_length(dim.value, unit, dim.sig_figs) if dim.kind not in {"X", "Y", "Z"} else format_length(dim.value, unit, 6)
                dim_item = QTreeWidgetItem([f"  ↳ {dim.name}", shown + ("" if dim.driving else " (driven)")])
                dim_item.setData(0, Qt.ItemDataRole.UserRole, ("dim", feat.feature_id, dim.dim_id))
                if not dim.valid:
                    dim_item.setForeground(0, QColor(COLORS["red"]))
                    dim_item.setForeground(1, QColor(COLORS["red"]))
                item.addChild(dim_item)
            self.sketch_tree.addTopLevelItem(item)
            item.setExpanded(True)
            if feat.feature_id == self.active_sketch_id:
                self.sketch_tree.setCurrentItem(item)
        self.sketch_tree.blockSignals(False)

        if hasattr(self, "revert_sketch_btn"):
            self.revert_sketch_btn.setEnabled(self.sketch_workflow.can_revert())
        if hasattr(self, "sketch_error_banner"):
            if self.sketch_workflow.has_errors():
                self.sketch_error_banner.setText(
                    "⚠ Sketch error — fix dimension or click Revert:\n"
                    + "\n".join(self.sketch_workflow.blocking_errors())
                )
                self.sketch_error_banner.show()
            else:
                self.sketch_error_banner.hide()
        self._refresh_relations_panel()

    def _show_sketch_tree_context_menu(self, pos: QPoint) -> None:
        item = self.sketch_tree.itemAt(pos)
        if item is None:
            return
        payload = item.data(0, Qt.ItemDataRole.UserRole)
        if not payload:
            return
        kind, feat_id, dim_id = payload
        self.active_sketch_id = feat_id
        feat = self.sketch_workflow.get_feature(feat_id)
        if feat is None:
            return

        menu = QMenu(self)
        text_act = menu.addAction("Edit text...") if is_text(feat) else None
        assign_act = menu.addAction("Assign Tool Operation to Sketch")
        view_op_act = menu.addAction(
            f"View Assigned Operation ({feat.assigned_operation_name})"
            if feat.assigned_operation_name
            else "View Assigned Operation (None)"
        )
        view_op_act.setEnabled(bool(feat.assigned_operation_name))
        jump_op_act = menu.addAction("Jump to Operation in Stack")
        jump_op_act.setEnabled(bool(self._operation_ref_for_target(feat.name)))
        project_act = menu.addAction("Project onto Active Curved Surface")
        project_act.setEnabled(
            self.sketch_workflow.active_plane is not None
            and self.sketch_workflow.active_plane.surface_mesh is not None
        )
        dim_act = menu.addAction(
            "Edit Dimension…" if kind == "dim" and dim_id else "Define / Edit Dimensions…"
        )
        notes_act = menu.addAction("Open Note…")
        notes_act.setEnabled(hasattr(self, "note_target"))
        relation_menu = menu.addMenu("Add relation")
        relation_actions = {}
        for kind in RELATION_KINDS:
            relation_actions[relation_menu.addAction(kind.replace("_", " ").capitalize())] = kind
        relation_menu.addSeparator()
        clear_rel = relation_menu.addAction("Remove relations on selection")
        future_act = menu.addAction("Clear Future operation" if feat.status == "future" else "Mark as Future operation")

        chosen = menu.exec(self.sketch_tree.viewport().mapToGlobal(pos))
        if chosen is None:
            return
        if chosen == text_act:
            self.open_text_tool(feat)
        elif chosen == assign_act:
            self.assign_selected_sketch_to_target()
        elif chosen == view_op_act and feat.assigned_operation_name:
            self.statusBar().showMessage(
                f"{feat.name} → {feat.assigned_setup_name} / {feat.assigned_operation_name}",
                5000,
            )
        elif chosen == project_act:
            self._push_history("Project sketch to surface")
            if self.sketch_workflow.project_feature_to_active_surface(feat.feature_id):
                self._refresh_sketch_tree()
                self._refresh_scene(reset_camera=False)
        elif chosen == dim_act:
            if kind == "dim" and dim_id:
                self._edit_single_sketch_dimension(feat_id, dim_id)
            else:
                self.edit_selected_sketch_dimensions()
        elif chosen in relation_actions:
            self._add_relation(relation_actions[chosen])
        elif chosen == clear_rel:
            self._remove_relations_on_selection()
        elif chosen == future_act:
            self._set_future_operation(feat.status != "future")
        elif chosen == jump_op_act:
            self._jump_to_operation(self._operation_ref_for_target(feat.name))
        elif chosen == notes_act:
            self._open_note_for(("sketch", feat.feature_id, -1))

    def _selected_entity_ids(self) -> list[str]:
        ids = [
            item.data(0, Qt.ItemDataRole.UserRole)[1]
            for item in self.sketch_tree.selectedItems()
            if item.data(0, Qt.ItemDataRole.UserRole) and item.data(0, Qt.ItemDataRole.UserRole)[0] == "feature"
        ]
        if not ids and self.active_sketch_id:
            ids = [self.active_sketch_id]
        return list(dict.fromkeys(ids))

    def _add_relation(self, kind: str, ids: list[str] | None = None) -> Relation | None:
        """Create a relation from the selected entities (see RELATION_KINDS)."""
        manager = self.sketch_workflow
        ids = ids or self._selected_entity_ids()
        feats = [f for f in (manager.get_feature(i) for i in ids) if f is not None]
        if not feats or not all(manager.can_edit(f) for f in feats):
            self.statusBar().showMessage("Select entities of the sketch being edited.", 4000)
            return None
        refs: list[tuple[str, int | None]] = []
        value = None
        anchor_part: int | None = None
        if kind in {"horizontal", "vertical", "fix"}:
            refs = [(feats[0].feature_id, None)]
        elif kind == "anchor_origin":
            refs = [(feats[0].feature_id, 0)]
        elif kind == "anchor_model":
            point = np.asarray(feats[0].points[0], dtype=float)
            vertices = [np.asarray(p.mesh.points) for p in self.parts if p.mesh is not None and p.mesh.n_points]
            if not vertices:
                self.statusBar().showMessage("No model geometry to anchor to.", 4000)
                return None
            allv = np.vstack(vertices)
            nearest = int(np.argmin(np.linalg.norm(allv - point, axis=1)))
            value = allv[nearest].tolist()
            owners = np.concatenate([
                np.full(p.mesh.n_points, i) for i, p in enumerate(self.parts)
                if p.mesh is not None and p.mesh.n_points
            ])
            anchor_part = int(owners[nearest])
            refs = [(feats[0].feature_id, 0)]
        elif len(feats) >= 2:
            a, b = feats[0], feats[1]
            if kind == "coincident":
                ia, ib = closest_reference_points(a, b)
                refs = [(a.feature_id, ia), (b.feature_id, ib)]
            elif kind == "concentric":
                refs = [(a.feature_id, 0), (b.feature_id, 0)]
            elif kind in ("midpoint", "on_curve"):
                point, line = (a, b) if a.kind == "Point" else (b, a)
                refs = [(point.feature_id, 0), (line.feature_id, None)]
            elif kind == "symmetric":
                centre = next((f for f in feats if f.kind == "Construction line"), None)
                others = [f for f in feats if f is not centre][:2]
                if centre is None or len(others) < 2:
                    self.statusBar().showMessage("Symmetric needs two entities and a centerline.", 4000)
                    return None
                both_points = all(f.kind == "Point" for f in others)
                refs = [(f.feature_id, 0 if both_points else None) for f in others] + [(centre.feature_id, None)]
            elif kind == "on_edge":
                self.statusBar().showMessage("Snap the point onto a model edge to attach it to the edge.", 4000)
                return None
            else:
                refs = [(a.feature_id, None), (b.feature_id, None)]
        else:
            self.statusBar().showMessage(f"'{kind}' needs two selected entities.", 4000)
            return None
        self._push_history(f"Add {kind} relation")
        relation = Relation(kind, refs, value, part_index=anchor_part)
        manager.relations.append(relation)
        self._refresh_sketch_tree()
        self._refresh_scene(reset_camera=False)
        return relation

    def _remove_relations_on_selection(self) -> None:
        ids = set(self._selected_entity_ids())
        keep = [r for r in self.sketch_workflow.relations if not set(r.entity_ids()) & ids]
        if len(keep) == len(self.sketch_workflow.relations):
            return
        self._push_history("Remove relations")
        self.sketch_workflow.relations = keep
        self._refresh_sketch_tree()
        self._refresh_scene(reset_camera=False)

    def _operation_ref_for_target(self, target: str) -> tuple[int, int] | None:
        for s_idx, setup in enumerate(self.setups):
            for o_idx, op in enumerate(setup.operations):
                if op.target == target:
                    return (s_idx, o_idx)
        return None

    def _jump_to_operation(self, ref: tuple[int, int] | None) -> None:
        if ref is None:
            return
        self.selected_operation = ref
        self.active_setup_index = ref[0]
        self._show_tab("Operations")
        self._refresh_operation_stack()
        for row in self.operation_stack_area.findChildren(OperationRow):
            if (row.setup_index, row.op_index) == ref:
                row.setFocus()
        self.statusBar().showMessage(f"Operation: {self.setups[ref[0]].operations[ref[1]].name}", 4000)

    def _on_sketch_tree_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        payload = item.data(0, Qt.ItemDataRole.UserRole)
        if not payload:
            return
        _kind, feat_id, _dim_id = payload
        self.active_sketch_id = feat_id
        feat = self.sketch_workflow.get_feature(feat_id)
        if feat is not None and hasattr(self, "sketch_construction_toggle"):
            self.sketch_construction_toggle.blockSignals(True)
            self.sketch_construction_toggle.setChecked(bool(feat.construction))
            self.sketch_construction_toggle.blockSignals(False)
        self._refresh_scene(reset_camera=False)

    def _on_sketch_tree_double_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        payload = item.data(0, Qt.ItemDataRole.UserRole)
        if not payload:
            return
        kind, feat_id, dim_id = payload
        self.active_sketch_id = feat_id
        if kind == "dim":
            self._edit_single_sketch_dimension(feat_id, dim_id)
        elif is_text(self.sketch_workflow.get_feature(feat_id)):
            self.open_text_tool(self.sketch_workflow.get_feature(feat_id))
        else:
            self.edit_selected_sketch_dimensions()

    def _edit_single_sketch_dimension(self, feat_id: str, dim_id: str) -> None:
        feat = self.sketch_workflow.get_feature(feat_id)
        if feat is None:
            return
        target_dim = next((d for d in feat.dimensions if d.dim_id == dim_id), None)
        if target_dim is None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Edit {target_dim.name}")
        form = QFormLayout(dialog)
        spin = QDoubleSpinBox()
        spin.setRange(-100000.0, 100000.0)
        spin.setDecimals(3)
        spin.setValue(target_dim.value)
        form.addRow(f"{target_dim.name} (mm)", spin)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._push_history("Edit sketch dimension")
            ok = self.sketch_workflow.update_dimension_value(feat_id, dim_id, spin.value())
            self._refresh_sketch_tree()
            self._refresh_scene(reset_camera=False)
            if not ok:
                QMessageBox.warning(
                    self,
                    "Dimension error",
                    "Invalid dimension caused an error (marked in red). Fix the value or click Revert.",
                )

    def edit_selected_sketch_dimensions(self) -> None:
        if not self.active_sketch_id:
            self.statusBar().showMessage("Select a sketch feature in the workflow tree first.", 3500)
            return
        feat = self.sketch_workflow.get_feature(self.active_sketch_id)
        if feat is None:
            return
        if not feat.dimensions:
            self._push_history("Define sketch")
            self.sketch_workflow.define_feature(feat.feature_id)
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Define & Dimension · {feat.name}")
        form = QFormLayout(dialog)
        inputs: list[tuple[SketchDimension, QDoubleSpinBox]] = []
        for dim in feat.dimensions:
            spin = QDoubleSpinBox()
            spin.setRange(-100000.0, 100000.0)
            spin.setDecimals(3)
            spin.setValue(dim.value)
            form.addRow(f"{dim.name} (mm)", spin)
            inputs.append((dim, spin))
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            updated_dims = [
                SketchDimension(
                    dim_id=dim.dim_id,
                    name=dim.name,
                    kind=dim.kind,
                    value=spin.value(),
                )
                for dim, spin in inputs
            ]
            self._push_history("Define sketch")
            ok = self.sketch_workflow.define_feature(feat.feature_id, updated_dims)
            self._refresh_sketch_tree()
            self._refresh_scene(reset_camera=False)
            if not ok:
                QMessageBox.warning(
                    self,
                    "Sketch constraint error",
                    "Invalid dimension caused a sketch error (marked in red). Fix it or click Revert.",
                )

    def assign_selected_sketch_to_target(self) -> None:
        if not self.active_sketch_id:
            self.statusBar().showMessage("Select a sketch feature in the workflow tree first.", 3500)
            return
        feat = self.sketch_workflow.get_feature(self.active_sketch_id)
        if feat is None:
            return
        self._solve_sketches()
        allowed, reason = can_assign_tool(feat, self._sketch_problems_for(feat))
        if not allowed:
            self.terminal_core.log("warning", f"Tool not assigned: {reason}")
            QMessageBox.warning(self, "Cannot assign a tool", reason)
            return
        self.operation_target = feat.name
        self.target_label.setText(f"Target: {self.operation_target}")
        self._update_operation_form_visibility()
        self._apply_hole_defaults(feat)  # v10 Block 8
        self.statusBar().showMessage(
            f"Operation target set to {feat.name}. Click 'Add operation to stack' to assign tooling.",
            5000,
        )

    def export_sketches_dxf_dialog(self) -> None:
        if not self.sketch_workflow.features:
            QMessageBox.information(self, "No sketches", "Create at least one sketch before exporting DXF.")
            return
        if self.sketch_workflow.has_errors():
            self._critical_box(
                self,
                "Unresolved sketch errors",
                "Fix or revert red sketch errors before exporting DXF:\n\n"
                + "\n".join(self.sketch_workflow.blocking_errors()),
            )
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export sketches as DXF",
            start_dir(self.settings, "dxf"),
            "DXF drawing (*.dxf);;All files (*.*)",
        )
        remember_dir(self.settings, "dxf", path)
        if not path:
            return
        if not path.lower().endswith(".dxf"):
            path += ".dxf"
        include_const = (
            self.construction_visible.isChecked()
            if hasattr(self, "construction_visible")
            else False
        )
        count = export_sketches_to_dxf(
            self.sketch_workflow.features,
            path,
            include_construction=include_const,
        )
        self.statusBar().showMessage(f"Exported {count} sketch entity(s) to {Path(path).name}", 5000)

    def view_normal_to_selected(self) -> None:
        if self.selected_feature is None:
            self.statusBar().showMessage("Select a face or curve first.", 4000)
            return
        part_index, feature_id = self.selected_feature
        if not 0 <= part_index < len(self.parts):
            return
        mesh = self.parts[part_index].mesh
        if "feature_id" in mesh.cell_data:
            cells = np.flatnonzero(mesh.cell_data["feature_id"] == feature_id)
        else:
            cells = np.asarray(sorted(self.selected_cells.get(part_index, set())), dtype=int)
        if len(cells) == 0:
            return
        cell_points = [mesh.get_cell(int(cell_id)).points for cell_id in cells]
        points = np.concatenate(cell_points)
        center = points.mean(axis=0)
        first_cell = mesh.get_cell(int(cells[0]))
        if first_cell.type in {pv.CellType.LINE, pv.CellType.POLY_LINE}:
            ordered_points = first_cell.points
            for next_points in cell_points[1:]:
                if len(next_points) and np.linalg.norm(ordered_points[-1] - next_points[0]) < 1e-6:
                    ordered_points = np.vstack((ordered_points, next_points[1:]))
            midpoint = len(ordered_points) // 2
            low = max(midpoint - 1, 0)
            high = min(midpoint + 1, len(ordered_points) - 1)
            direction = ordered_points[high] - ordered_points[low]
        else:
            normals = mesh.compute_normals(
                cell_normals=True, point_normals=False, inplace=False
            ).cell_data["Normals"][cells]
            direction = normals.mean(axis=0)
        magnitude = float(np.linalg.norm(direction))
        if magnitude < 1e-9:
            self.statusBar().showMessage("The selected geometry has no stable view direction.", 4000)
            return
        direction = direction / magnitude
        bounds = np.asarray(mesh.bounds).reshape(3, 2)
        diagonal = float(np.linalg.norm(bounds[:, 1] - bounds[:, 0]))
        camera = self.plotter.camera
        camera.SetFocalPoint(*center)
        camera.SetPosition(*(center + direction * max(diagonal * 2.2, 10.0)))
        view_up = np.array([0.0, 0.0, 1.0])
        if abs(float(np.dot(direction, view_up))) > 0.92:
            view_up = np.array([0.0, 1.0, 0.0])
        camera.SetViewUp(*view_up)
        camera.OrthogonalizeViewUp()
        camera.ParallelProjectionOn()
        camera.SetParallelScale(max(diagonal * 0.65, 1.0))
        self.plotter.renderer.ResetCameraClippingRange()
        self.plotter.render()

    def _pan_camera(self, delta: QPoint) -> None:
        camera = self.plotter.camera
        up = np.asarray(camera.GetViewUp(), dtype=float)
        direction = np.asarray(camera.GetDirectionOfProjection(), dtype=float)
        right = np.cross(direction, up)
        right /= max(float(np.linalg.norm(right)), 1e-12)
        up /= max(float(np.linalg.norm(up)), 1e-12)
        height = max(self.plotter.interactor.height(), 1)
        if camera.GetParallelProjection():
            world_per_pixel = 2 * camera.GetParallelScale() / height
        else:
            distance = camera.GetDistance()
            view_angle = math.radians(camera.GetViewAngle())
            world_per_pixel = 2 * distance * math.tan(view_angle / 2) / height
        shift = (-delta.x() * right + delta.y() * up) * world_per_pixel
        camera.SetFocalPoint(*(np.asarray(camera.GetFocalPoint()) + shift))
        camera.SetPosition(*(np.asarray(camera.GetPosition()) + shift))
        self.plotter.render()

    def _orbit_camera(self, delta: QPoint) -> None:
        camera = self.plotter.camera
        camera.Azimuth(-delta.x() * self.orbit_sensitivity)
        camera.Elevation(delta.y() * self.orbit_sensitivity)
        camera.OrthogonalizeViewUp()
        self.plotter.render()

    def _zoom_camera(self, wheel_delta: int) -> None:
        camera = self.plotter.camera
        factor = 1.15 if wheel_delta > 0 else 1 / 1.15
        if camera.GetParallelProjection():
            camera.SetParallelScale(max(camera.GetParallelScale() / factor, 0.001))
        else:
            camera.Dolly(factor)
        self.plotter.renderer.ResetCameraClippingRange()
        self.plotter.render()

    def _project_world_point(self, point: np.ndarray) -> tuple[float, float, float]:
        renderer = self.plotter.renderer
        renderer.SetWorldPoint(float(point[0]), float(point[1]), float(point[2]), 1.0)
        renderer.WorldToDisplay()
        display = renderer.GetDisplayPoint()
        return float(display[0]), float(display[1]), float(display[2])

    def _project_world_points(self, points: np.ndarray) -> np.ndarray:
        """Vectorised world -> display projection (same result as _project_world_point)."""
        renderer = self.plotter.renderer
        width, height = self.plotter.render_window.GetSize()
        return project_points_to_display(
            points,
            renderer.GetActiveCamera(),
            renderer.GetTiledAspectRatio(),
            renderer.GetViewport(),
            (width, height),
        )

    def _select_box(self, start: QPoint, end: QPoint, additive: bool = False) -> None:
        scale = self.plotter.interactor.devicePixelRatioF()
        start_x = int(round(start.x() * scale))
        end_x = int(round(end.x() * scale))
        start_y = int(round(start.y() * scale))
        end_y = int(round(end.y() * scale))
        left, right = sorted((start_x, end_x))
        top, bottom = sorted((start_y, end_y))
        contained = end.x() >= start.x()
        through = self.through_toggle.isChecked()
        height = self.plotter.render_window.GetSize()[1]
        selected = (
            {part_index: set(cell_ids) for part_index, cell_ids in self.selected_cells.items()}
            if additive
            else {}
        )
        selected_features = set(self.selected_features) if additive else set()
        for part_index, part in enumerate(self.parts):
            hits = box_select_faces(
                part.mesh,
                self._project_world_points,
                (left, right, top, bottom),
                height,
                contained,
                None if through else self.plotter.renderer.GetZ,
                width=self.plotter.render_window.GetSize()[0],
            )
            if hits:
                feature_ids = part.mesh.cell_data.get("feature_id")
                for feature_id, cell_ids in hits.items():
                    selected.setdefault(part_index, set()).update(cell_ids)
                    selected_features.add((part_index, feature_id if feature_ids is not None else cell_ids[0]))
        self.selected_cells = selected
        self.selected_features = selected_features
        self.selected_feature = next(iter(selected_features)) if len(selected_features) == 1 else None
        total = sum(len(cells) for cells in selected.values())
        if total:
            self.operation_target = (
                f"{len(selected_features)} features selected"
                if selected_features
                else f"{total} selected cells"
            )
            self.target_label.setText(f"Target: {self.operation_target}")
            self.statusBar().showMessage(
                f"Selected {total} cells · {'contained' if contained else 'crossing'} · "
                f"{'through all geometry' if through else 'visible geometry'}",
                5000,
            )
        else:
            self.statusBar().showMessage("No geometry matched the selection window.", 3500)
        self._refresh_scene(reset_camera=False)

    def _select_click(self, position: QPoint, additive: bool = False) -> None:
        picked = self._pick_at(position)
        if picked is None:
            if not additive:
                self.selected_cells.clear()
                self.selected_features.clear()
                self.selected_feature = None
                self.operation_target = "Whole part"
                self.target_label.setText("Target: Whole part")
                self._refresh_scene(reset_camera=False)
            return
        data_key, cell_id = picked
        part_index = self.dataset_part_indexes.get(data_key)
        if part_index is None:
            return
        self._select_feature_at(position, additive=additive)

    @staticmethod
    def _panel() -> QFrame:
        panel = QFrame()
        panel.setObjectName("sidePanel")
        return panel

    @staticmethod
    def _section_label(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("sectionLabel")
        return label

    @staticmethod
    def _divider() -> QFrame:
        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.HLine)
        divider.setObjectName("divider")
        return divider

    @staticmethod
    def _double_spin(value: float, minimum: float, maximum: float, decimals: int) -> QDoubleSpinBox:
        field = QDoubleSpinBox()
        field.setRange(minimum, maximum)
        field.setDecimals(decimals)
        field.setValue(value)
        field.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        field.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        return field

    @staticmethod
    def _int_spin(value: int, minimum: int, maximum: int) -> QSpinBox:
        field = QSpinBox()
        field.setRange(minimum, maximum)
        field.setValue(value)
        field.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        return field

    @staticmethod
    def _stylesheet() -> str:
        return f"""
            QWidget {{ background: {COLORS['background']}; color: {COLORS['text']};
                      font-family: 'Segoe UI', sans-serif; font-size: {font_px(13)}px; }}
            QMainWindow, QMenuBar {{ background: {COLORS['background']}; }}
            QMenuBar {{ padding: 4px 12px; }}
            QMenuBar::item {{ padding: 5px 9px; }}
            QMenu {{ background: {COLORS['panel']}; border: 1px solid {COLORS['line']}; }}
            QMenu::item {{ padding: 7px 22px; }}
            QMenu::item:selected {{ background: {COLORS['panel_alt']}; }}
            #header {{ background: {COLORS['header']}; border-bottom: 1px solid {COLORS['line']}; }}
            #brand {{ font-size: {font_px(20)}px; font-weight: 700; }}
            #eyebrow, #sectionLabel {{ color: {COLORS['muted']}; font-size: {font_px(10)}px;
                                       font-weight: 700; letter-spacing: 1px; }}
            #sectionLabel {{ padding-top: 5px; }}
            #safeBadge {{ color: {COLORS['accent_text']}; border: 1px solid {COLORS['badge_line']};
                          padding: 6px 9px; font-size: {font_px(11)}px; font-weight: 700; }}
            #sidePanel {{ background: {COLORS['panel']}; }}
            #subToolbar, #viewFooter {{ background: {COLORS['panel']};
                                       border-bottom: 1px solid {COLORS['line']}; }}
            #viewFooter {{ border-top: 1px solid {COLORS['line']}; border-bottom: 0; }}
            #panelTitle {{ font-size: {font_px(17)}px; font-weight: 650; }}
            #mutedText {{ color: {COLORS['muted']}; font-size: {font_px(11)}px; }}
            #emptyHint {{ color: {COLORS['text']}; background: {COLORS['panel']}; border: 1px solid {COLORS['line']};
                          border-radius: 6px; padding: 8px 12px; font-size: {font_px(13)}px; }}
            #sectionToggle {{ color: {COLORS['muted']}; font-size: {font_px(10)}px; font-weight: 700; border: none;
                              padding: 2px 0; text-align: left; }}
            #stepPanel {{ border: none; }}
            #warningText {{ color: {COLORS['warning']}; font-size: {font_px(11)}px; }}
            #readinessReady {{ color: {COLORS['accent_text']}; padding: 7px 4px;
                               border-bottom: 1px solid {COLORS['line']}; }}
            #readinessMissing {{ color: {COLORS['warning']}; padding: 7px 4px;
                                 border-bottom: 1px solid {COLORS['line']}; }}
            QTextEdit {{ background: {COLORS['input']}; border: 1px solid {COLORS['line']};
                         padding: 6px; }}
            #partRow {{ background: {COLORS['panel_alt']}; padding: 8px; }}
            #operationRow {{ background: {COLORS['panel_alt']};
                             border: 1px solid {COLORS['line']}; }}
            #operationTitle {{ font-weight: 700; color: {COLORS['text']}; }}
            #operationDetail {{ color: {COLORS['text']}; font-size: {font_px(11)}px; font-weight: 400; }}
            #divider {{ color: {COLORS['line']}; max-height: 1px; }}
            QPushButton {{ background: {COLORS['panel_alt']}; border: 1px solid {COLORS['line']};
                           padding: 7px 9px; min-height: 19px; }}
            QPushButton:hover {{ border-color: {COLORS['accent']}; }}
            QPushButton:disabled {{ color: {COLORS['disabled_text']}; border-color: {COLORS['disabled_line']}; }}
            QPushButton#primaryButton {{ background: {COLORS['accent']}; color: {COLORS['on_accent']};
                                         border: 0; font-weight: 700; }}
            QPushButton#primaryButton:hover {{ background: {COLORS['accent_hover']}; }}
            QPushButton:checked {{ background: {COLORS['accent']}; color: {COLORS['on_accent']}; }}
            QComboBox, QDoubleSpinBox, QSpinBox {{ background: {COLORS['input']};
                border: 1px solid {COLORS['line']}; padding: 5px; min-height: 21px; }}
            /* Qt 6.12 leaves a styled spin box without buttons a 1 pixel wide text: take the buttons' width away */
            QAbstractSpinBox[buttonSymbols="2"]::up-button, QAbstractSpinBox[buttonSymbols="2"]::down-button {{
                subcontrol-origin: border; width: 0px; }}
            QComboBox::drop-down {{ border: 0; width: 18px; }}
            #machinePanel QPushButton {{ padding: 3px 6px; min-height: 16px; font-size: {font_px(12)}px; }}
            #machinePanel QComboBox, #machinePanel QDoubleSpinBox, #machinePanel QSpinBox {{
                padding: 2px 3px; min-height: 18px; font-size: {font_px(12)}px; }}
            #machinePanel QLabel, #machinePanel QCheckBox, #machinePanel QGroupBox {{ font-size: {font_px(12)}px; }}
            QSplitter::handle {{ background: {COLORS['background']}; width: 2px; }}
            QScrollArea {{ background: transparent; }}
            QLabel, QPushButton, QToolButton, QCheckBox, QRadioButton, QGroupBox, QTabBar::tab, QDockWidget,
            QMenuBar::item, QMenu::item, QStatusBar, QStatusBar QLabel {{ font-weight: 700; }}
            QLabel, QCheckBox, QRadioButton, #headerControls {{ background: transparent; }}
            QLineEdit {{ background: {COLORS['input']}; border: 1px solid {COLORS['line']}; padding: 4px; }}
            QPlainTextEdit {{ background: {COLORS['input']}; border: 1px solid {COLORS['line']};
                              color: {COLORS['terminal_text']}; }}
            QLineEdit:focus, QAbstractSpinBox:focus, QComboBox:focus {{
                border: 2px solid {COLORS['focus']}; background: {COLORS['focus_bg']}; }}
            QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
                color: {COLORS['disabled_text']}; }}
            QStatusBar {{ background: {COLORS['panel']}; color: {COLORS['muted']};
                          border-top: 1px solid {COLORS['line']}; }}
            QStatusBar::item {{ border: 0; }}
            QDockWidget {{ color: {COLORS['text']}; }}
            QDockWidget::title {{ background: {COLORS['header']}; padding: 5px 8px;
                                  border-bottom: 1px solid {COLORS['line']}; }}
            QMainWindow::separator {{ background: {COLORS['line']}; width: 3px; height: 3px; }}
            QTabWidget::pane {{ border: 1px solid {COLORS['line']}; background: {COLORS['background']}; }}
            QTabBar::tab {{ background: {COLORS['panel_alt']}; color: {COLORS['muted']};
                            border: 1px solid {COLORS['line']}; padding: 6px 10px; }}
            QTabBar::tab:selected {{ background: {COLORS['panel']}; color: {COLORS['text']};
                                     border-bottom: 2px solid {COLORS['accent']}; }}
            QTabBar QToolButton {{ background: {COLORS['panel_alt']}; border: 1px solid {COLORS['line']}; }}
            QGroupBox {{ border: 1px solid {COLORS['line']}; margin-top: 14px; padding-top: 6px; }}
            QGroupBox::title {{ subcontrol-origin: margin; left: 8px; padding: 0 4px; }}
            QTreeView, QListView, QTableView {{ background: {COLORS['input']};
                border: 1px solid {COLORS['line']}; alternate-background-color: {COLORS['panel_alt']};
                selection-background-color: {COLORS['selected_row']}; selection-color: {COLORS['text']}; }}
            QHeaderView::section {{ background: {COLORS['panel_alt']}; color: {COLORS['text']};
                                    border: 0; border-right: 1px solid {COLORS['line']}; padding: 4px;
                                    font-weight: 700; }}
            #previewBanner {{ background: {COLORS['selected_row']}; border-bottom: 1px solid {COLORS['line']}; }}
            QToolTip {{ background: {COLORS['panel']}; color: {COLORS['text']};
                        border: 1px solid {COLORS['line']}; padding: 4px; }}
            QCheckBox::indicator, QRadioButton::indicator {{ width: 14px; height: 14px;
                border: 1px solid {COLORS['muted']}; background: {COLORS['input']}; }}
            QRadioButton::indicator {{ border-radius: 7px; }}
            QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
                background: {COLORS['accent']}; border-color: {COLORS['accent_text']}; }}
            QCheckBox::indicator:disabled {{ border-color: {COLORS['disabled_line']}; }}
            QScrollBar {{ background: {COLORS['panel']}; width: 12px; height: 12px; }}
            QScrollBar::handle {{ background: {COLORS['line']}; min-width: 24px; min-height: 24px; }}
            QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
            QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
        """


def main() -> int:
    pv.set_plot_theme("dark")
    app = QApplication(sys.argv)
    app.setApplicationName("BasiCAM CNC")
    app.setApplicationVersion(APP_VERSION)
    icon_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    icon_path = icon_root / "BCCIcon.ico"
    if icon_path.exists():
        from PySide6.QtGui import QIcon

        app.setWindowIcon(QIcon(str(icon_path)))
    app.setFont(QFont("Segoe UI", 10))
    from basicam import localization

    localization.activate(app, QSettings("BasiCAM", "BasiCAM CNC"))
    from basicam import machine_library

    skipped = machine_library.reload()  # the user's machines and G-code formats (v13)
    window = BasiCAMWindow()
    for problem in skipped:
        window.terminal_core.log("warning", problem)
    window.show_main_window()
    QTimer.singleShot(0, window.run_first_run_if_needed)  # v10 Block 11: the first-run wizard, once
    return app.exec()
