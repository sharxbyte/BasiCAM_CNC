import unittest

import numpy as np

from basicam.sketch_tools import move_copy
from basicam.sketch_workflow import ParametricSketchFeature
from basicam.sketches import construction_line
from basicam.tooling import ToolDefinition, create_tool_mesh, default_tool_inventory


class ToolingTests(unittest.TestCase):
    def test_default_cutter_families_generate_3d_envelopes(self) -> None:
        tools = default_tool_inventory({"system": "ER11"})
        self.assertGreaterEqual(len(tools), 13)  # v7: the groove cutter became a T-slot cutter
        for tool in tools:
            with self.subTest(tool=tool.tool_type):
                mesh = create_tool_mesh(tool)
                self.assertGreater(mesh.n_cells, 0)
                # the widest part: the cutter, or a shank wider than it (e.g. a 3 mm cutter on a 6 mm shank)
                self.assertAlmostEqual(mesh.bounds[1] - mesh.bounds[0], 2.0 * tool.max_radius_mm())

    def test_custom_profile_round_trips(self) -> None:
        original = ToolDefinition(
            "Custom dovetail",
            "Custom",
            profile_points=[(0, 0), (3, 0), (2, 4), (3, 12)],
        )
        restored = ToolDefinition.from_dict(original.to_dict())
        self.assertEqual(restored.profile_points, original.profile_points)
        self.assertEqual(restored.name, original.name)

    def test_construction_line_is_centered_and_has_requested_extent(self) -> None:
        points = construction_line(np.array([1.0, 0.0, 0.0]), np.array([3.0, 0.0, 0.0]), 20)
        self.assertTrue(np.allclose(points.mean(axis=0), [2.0, 0.0, 0.0]))
        self.assertAlmostEqual(float(np.linalg.norm(points[1] - points[0])), 20.0)

    def test_construction_line_rejects_identical_points(self) -> None:
        with self.assertRaisesRegex(ValueError, "must be distinct"):
            construction_line(np.zeros(3), np.zeros(3), 10)

    def test_polygon_move_and_copy_keep_guide_linked(self) -> None:
        guide = ParametricSketchFeature(
            "sk_001", "Guide", "Circle", "XY plane",
            np.array([[0, 0, 0], [10, 0, 0]], dtype=float), construction=True,
        )
        polygon = ParametricSketchFeature(
            "sk_002", "Polygon", "Polygon", "XY plane",
            np.array([[10, 0, 0], [0, 10, 0], [10, 0, 0]], dtype=float),
            control_points=np.array([[0, 0, 0], [10, 0, 0], [0, 10, 0]], dtype=float),
            guide_id=guide.feature_id,
        )
        delta = np.array([5, 0, 0], dtype=float)

        moved = move_copy([polygon], delta, False, [guide, polygon])
        self.assertIn(guide.feature_id, moved.replace)
        np.testing.assert_allclose(moved.replace[guide.feature_id], guide.points + delta)

        copied = move_copy([polygon, guide], delta, True, [guide, polygon])
        copied_polygon = next(entity for entity in copied.add if entity.kind == "Polygon")
        copied_guide = next(entity for entity in copied.add if entity.kind == "Circle")
        self.assertEqual(len([entity for entity in copied.add if entity.kind == "Circle"]), 1)
        self.assertTrue(copied_polygon.regular)
        self.assertEqual(copied_polygon.guide_id, "new:1")
        np.testing.assert_allclose(copied_guide.points, guide.points + delta)


if __name__ == "__main__":
    unittest.main()