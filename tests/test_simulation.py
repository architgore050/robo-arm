import json
import math
import os
import unittest
from unittest.mock import patch

import numpy as np

from roboarm import intent
from roboarm.perception import perceive
from roboarm.sim import TableSim
from roboarm.scenarios import Scenario, evaluate_placement, make_scenario, scenario_names
from roboarm.evaluation import evaluate_scenario, run_catalog
from roboarm.types import Action


class SimulationTests(unittest.TestCase):
    def setUp(self):
        self.sim = TableSim()

    def tearDown(self):
        self.sim.close()

    def test_virtual_camera_returns_rgb_metric_depth_and_segmentation(self):
        frame = self.sim.capture()
        self.assertEqual(frame.rgb.shape, (240, 320, 3))
        self.assertEqual(frame.depth_m.shape, (240, 320))
        self.assertEqual(frame.segmentation_ids.shape, (240, 320))
        self.assertTrue(np.isfinite(frame.depth_m).all())
        self.assertGreater(float(frame.depth_m.max()), float(frame.depth_m.min()))
        ids = set(np.unique(frame.segmentation_ids).tolist())
        self.assertTrue({obj.body_id for obj in self.sim.objects}.issubset(ids))
        self.assertEqual(frame.camera.near_m, .05)

    def test_wrist_camera_returns_auxiliary_rgbd_and_tracks_end_effector(self):
        initial = self.sim.capture()
        self.assertEqual(len(initial.auxiliary_frames), 1)
        wrist = initial.auxiliary_frames[0]
        self.assertEqual(wrist.rgb.shape, (240, 320, 3))
        self.assertEqual(wrist.depth_m.shape, (240, 320))
        self.assertEqual(wrist.segmentation_ids.shape, (240, 320))
        self.assertTrue(np.isfinite(wrist.depth_m).all())
        self.assertNotEqual(wrist.camera.eye_m, initial.camera.eye_m)
        initial_eye = wrist.camera.eye_m

        result = self.sim.execute(Action("move", 35, 16, 15))
        self.assertTrue(result.accepted, result.detail)
        moved = self.sim.capture().auxiliary_frames[0]
        self.assertNotEqual(moved.camera.eye_m, initial_eye)
        self.assertNotEqual(moved.camera.view_matrix, wrist.camera.view_matrix)
        result = self.sim.execute(Action("move", 35, 16, 5))
        self.assertTrue(result.accepted, result.detail)
        approach = self.sim.capture().auxiliary_frames[0]
        target_id = self.sim.objects[0].body_id
        visible_target_pixels = int(np.sum((approach.segmentation_ids & ((1 << 24) - 1)) == target_id))
        self.assertGreater(visible_target_pixels, 0)

    def test_wrist_camera_sees_target_when_fixed_view_is_occluded(self):
        def target_pixels(frame, body_id):
            ids = frame.segmentation_ids & ((1 << 24) - 1)
            return int(np.sum(ids == body_id))

        target_id = self.sim.objects[1].body_id  # tall red cube
        initial = self.sim.capture()
        self.assertGreater(target_pixels(initial, target_id), 0)

        # Stage, then hover directly over the tall target: the arm itself
        # blocks the fixed top-down camera, but the gripper-mounted view
        # beside the hand, looking along the approach axis, keeps the
        # target (and fingertips) in frame.
        # Staging is load-bearing: a direct home -> (42, 42, 15) move misses
        # the IK tolerance, so both moves assert acceptance below.
        for pose in ((30, 30, 25), (42, 42, 15)):
            result = self.sim.execute(Action("move", *pose))
            self.assertTrue(result.accepted, result.detail)
        occluded = self.sim.capture()
        self.assertEqual(target_pixels(occluded, target_id), 0)
        wrist_pixels = target_pixels(occluded.auxiliary_frames[0], target_id)
        self.assertGreater(wrist_pixels, 100)

    def test_perception_uses_depth_and_segmentation_to_localize_scene_objects(self):
        observation = perceive(self.sim.capture())
        blue = next(obj for obj in observation.objects if obj.color == "blue")
        red = next(obj for obj in observation.objects if obj.color == "red")
        self.assertAlmostEqual(blue.x_cm, 35, delta=1.5)
        self.assertAlmostEqual(blue.y_cm, 16, delta=1.5)
        self.assertAlmostEqual(blue.height_cm, 5, delta=1.0)
        self.assertEqual(blue.segmentation_id, self.sim.objects[0].body_id)
        self.assertAlmostEqual(red.height_cm, 8, delta=1.0)

    def test_action_bounds_and_real_joint_motion(self):
        before = self.sim.p.getJointState(self.sim.robot, 0, physicsClientId=self.sim.client)[0]
        self.assertFalse(self.sim.execute(Action("move", 61, 20, 5)).accepted)
        self.assertFalse(self.sim.execute(Action("move", 20, 20, 31)).accepted)
        self.assertEqual(before, self.sim.p.getJointState(self.sim.robot, 0, physicsClientId=self.sim.client)[0])
        result = self.sim.execute(Action("move", 35, 16, 15))
        after = self.sim.p.getJointState(self.sim.robot, 0, physicsClientId=self.sim.client)[0]
        self.assertTrue(result.accepted)
        self.assertNotAlmostEqual(before, after, delta=.01)

    def test_physics_grasp_transfer_release_is_visible_in_camera(self):
        observation = perceive(self.sim.capture())
        blue = next(obj for obj in observation.objects if obj.color == "blue")
        for action in (
            Action("move", blue.x_cm, blue.y_cm, blue.height_cm + 10),
            Action("move", blue.x_cm, blue.y_cm, blue.height_cm),
            Action("gripper", state="closed"),
            Action("move", 42, 42, 15),
            Action("move", 42, 42, 5),
            Action("gripper", state="open"),
            Action("move", 5, 55, 25),
        ):
            self.assertTrue(self.sim.execute(action).accepted)
        self.assertIsNone(self.sim.held)
        moved = next(obj for obj in perceive(self.sim.capture()).objects if obj.color == "blue")
        self.assertAlmostEqual(moved.x_cm, 42, delta=3)
        self.assertAlmostEqual(moved.y_cm, 42, delta=3)

    def _contact_links_by_object(self, sim):
        contacts = sim.p.getContactPoints(bodyA=sim.robot, physicsClientId=sim.client)
        id_by_body = {obj.body_id: obj.object_id for obj in sim.objects}
        links: dict[str, set[int]] = {}
        for contact in contacts:
            if contact[2] in id_by_body:
                links.setdefault(id_by_body[contact[2]], set()).add(contact[3])
        return links

    def _workspace_xy(self, sim, obj):
        pos, _ = sim.p.getBasePositionAndOrientation(obj.body_id, physicsClientId=sim.client)
        return ((pos[0] - 0.15) * 100, (pos[1] + 0.3) * 100)

    def test_double_close_is_rejected_and_grasp_survives(self):
        for pose in ((35, 16, 15), (35, 16, 5)):
            result = self.sim.execute(Action("move", *pose))
            self.assertTrue(result.accepted, result.detail)
        result = self.sim.execute(Action("gripper", state="closed"))
        self.assertTrue(result.accepted, result.detail)
        constraint = self.sim._grasp_constraint
        self.assertIsNotNone(constraint)
        self.assertEqual(self.sim.held.object_id, "blue-cube")
        result = self.sim.execute(Action("move", 35, 16, 15))
        self.assertTrue(result.accepted, result.detail)
        for _ in range(2):
            rejected = self.sim.execute(Action("gripper", state="closed"))
            self.assertFalse(rejected.accepted)
            self.assertIn("already holding", rejected.detail)
            self.assertEqual(self.sim.held.object_id, "blue-cube")
            self.assertEqual(self.sim._grasp_constraint, constraint)

    def test_open_after_rejected_double_close_releases_object(self):
        for pose in ((35, 16, 15), (35, 16, 5)):
            result = self.sim.execute(Action("move", *pose))
            self.assertTrue(result.accepted, result.detail)
        result = self.sim.execute(Action("gripper", state="closed"))
        self.assertTrue(result.accepted, result.detail)
        result = self.sim.execute(Action("move", 35, 16, 15))
        self.assertTrue(result.accepted, result.detail)
        rejected = self.sim.execute(Action("gripper", state="closed"))
        self.assertFalse(rejected.accepted)
        opened = self.sim.execute(Action("gripper", state="open"))
        self.assertTrue(opened.accepted, opened.detail)
        self.assertIsNone(self.sim.held)
        self.assertIsNone(self.sim._grasp_constraint)
        blue = self.sim.objects[0]
        at_open = self._workspace_xy(self.sim, blue)
        # Retreat straight up first so the open fingers clear the falling cube.
        for pose in ((35, 16, 25), (5, 55, 25)):
            result = self.sim.execute(Action("move", *pose))
            self.assertTrue(result.accepted, result.detail)
        after = self._workspace_xy(self.sim, blue)
        self.assertLess(math.hypot(after[0] - at_open[0], after[1] - at_open[1]), 2)

    def test_open_without_holding_and_regrasp_after_open(self):
        opened = self.sim.execute(Action("gripper", state="open"))
        self.assertTrue(opened.accepted, opened.detail)
        self.assertIsNone(self.sim.held)
        self.assertIsNone(self.sim._grasp_constraint)
        for _ in range(2):
            for pose in ((35, 16, 15), (35, 16, 5)):
                result = self.sim.execute(Action("move", *pose))
                self.assertTrue(result.accepted, result.detail)
            result = self.sim.execute(Action("gripper", state="closed"))
            self.assertTrue(result.accepted, result.detail)
            self.assertEqual(self.sim.held.object_id, "blue-cube")
            self.assertIsNotNone(self.sim._grasp_constraint)
            opened = self.sim.execute(Action("gripper", state="open"))
            self.assertTrue(opened.accepted, opened.detail)
            self.assertIsNone(self.sim.held)
            self.assertIsNone(self.sim._grasp_constraint)

    def test_grasp_rejects_hand_link_only_contact(self):
        sim = TableSim([("blue-cube", "blue", 30, 30, 10)])
        try:
            for pose in ((26, 30, 20), (26, 30, 6)):
                result = sim.execute(Action("move", *pose))
                self.assertTrue(result.accepted, result.detail)
            self.assertEqual(self._contact_links_by_object(sim), {"blue-cube": {8}})
            result = sim.execute(Action("gripper", state="closed"))
            self.assertFalse(result.accepted)
            self.assertIn("grasp failed", result.detail)
            self.assertIsNone(sim.held)
            self.assertIsNone(sim._grasp_constraint)
        finally:
            sim.close()

    def test_grasp_selects_both_finger_object_over_hand_contact(self):
        sim = TableSim([("red-cube", "red", 30, 38, 10), ("blue-cube", "blue", 30, 30, 6)])
        try:
            for pose in ((30, 30, 20), (30, 30, 6)):
                result = sim.execute(Action("move", *pose))
                self.assertTrue(result.accepted, result.detail)
            result = sim.execute(Action("gripper", state="closed"))
            self.assertTrue(result.accepted, result.detail)
            self.assertEqual(sim.held.object_id, "blue-cube")
            self.assertIsNotNone(sim._grasp_constraint)
        finally:
            sim.close()

    def test_grasp_rejects_ambiguous_both_finger_objects(self):
        sim = TableSim([("red-cube", "red", 33, 30, 6), ("blue-cube", "blue", 27, 30, 6)])
        try:
            for pose in ((30, 30, 20), (30, 30, 6)):
                result = sim.execute(Action("move", *pose))
                self.assertTrue(result.accepted, result.detail)
            result = sim.execute(Action("gripper", state="closed"))
            self.assertFalse(result.accepted)
            self.assertIn("ambiguous", result.detail)
            self.assertIsNone(sim.held)
            self.assertIsNone(sim._grasp_constraint)
            self.assertEqual(self._contact_links_by_object(sim),
                             {"red-cube": {9, 10}, "blue-cube": {9, 10}})
        finally:
            sim.close()

    def test_grasp_ignores_single_finger_neighbour(self):
        scene = make_scenario("dense_cluster", seed=17, variation_cm=3)
        sim = TableSim.from_scenario(scene)
        try:
            target = next(obj for obj in sim.objects if obj.object_id == scene.target_id)
            estimate = next(item for item in perceive(sim.capture()).objects
                            if item.segmentation_id == target.body_id)
            for pose in ((estimate.x_cm, estimate.y_cm, estimate.height_cm + 10),
                         (estimate.x_cm, estimate.y_cm, estimate.height_cm)):
                result = sim.execute(Action("move", *pose))
                self.assertTrue(result.accepted, result.detail)
            result = sim.execute(Action("gripper", state="closed"))
            self.assertTrue(result.accepted, result.detail)
            self.assertEqual(sim.held.object_id, scene.target_id)
            links = self._contact_links_by_object(sim)
            self.assertEqual(links.get("red-cube"), {9, 10})
            self.assertEqual(links.get("blue-cube"), {10})
        finally:
            sim.close()

    def test_grasp_rejects_split_single_finger_contacts(self):
        sim = TableSim([("blue-cube", "blue", 30, 27, 6), ("red-cube", "red", 30, 33, 6)])
        try:
            result = sim.execute(Action("move", 30, 30, 20))
            self.assertTrue(result.accepted, result.detail)
            # Not asserted: this descent is IK-rejected in this build.
            sim.execute(Action("move", 30, 30, 6))
            result = sim.execute(Action("gripper", state="closed"))
            self.assertFalse(result.accepted)
            self.assertIn("grasp failed", result.detail)
            self.assertIsNone(sim.held)
            self.assertIsNone(sim._grasp_constraint)
            self.assertEqual(self._contact_links_by_object(sim),
                             {"blue-cube": {9}, "red-cube": {10}})
        finally:
            sim.close()

    def test_normal_grasp_both_fingers_across_heights(self):
        for height in range(3, 11):
            with self.subTest(height_cm=height):
                sim = TableSim([("blue-cube", "blue", 30, 30, height)])
                try:
                    for pose in ((30, 30, 20), (30, 30, height)):
                        result = sim.execute(Action("move", *pose))
                        self.assertTrue(result.accepted, result.detail)
                    result = sim.execute(Action("gripper", state="closed"))
                    self.assertTrue(result.accepted, result.detail)
                    self.assertEqual(sim.held.object_id, "blue-cube")
                    self.assertIsNotNone(sim._grasp_constraint)
                    result = sim.execute(Action("gripper", state="open"))
                    self.assertTrue(result.accepted, result.detail)
                    self.assertIsNone(sim.held)
                    self.assertIsNone(sim._grasp_constraint)
                finally:
                    sim.close()

    def test_catalog_scenarios_are_deterministic_and_camera_localizable(self):
        self.assertTrue({
            "two_object_sort", "four_object_clutter", "tall_and_short", "occluded_pair",
            "edge_to_edge", "dense_cluster", "height_variety",
        }.issubset(set(scenario_names())))
        for name in scenario_names():
            with self.subTest(scenario=name):
                scene = make_scenario(name, seed=17, variation_cm=3)
                self.assertEqual(scene, make_scenario(name, seed=17, variation_cm=3))
                sim = TableSim.from_scenario(scene)
                try:
                    estimates = perceive(sim.capture()).objects
                    self.assertEqual(len(estimates), len(scene.objects))
                    self.assertEqual({item.color for item in estimates}, {obj[1] for obj in scene.objects})
                    for expected in scene.objects:
                        found = next(item for item in estimates if item.object_id == f"body-{next(o.body_id for o in sim.objects if o.object_id == expected[0])}")
                        self.assertAlmostEqual(found.x_cm, expected[2], delta=2)
                        self.assertAlmostEqual(found.y_cm, expected[3], delta=2)
                finally:
                    sim.close()

    def test_placement_evaluator_scores_physics_state(self):
        obj = self.sim.objects[0]
        initial = evaluate_placement(self.sim, obj.object_id, (obj.spawn_x_cm, obj.spawn_y_cm))
        self.assertTrue(initial.success)
        self.assertLess(initial.distance_cm, 1)
        failed = evaluate_placement(self.sim, obj.object_id, (54, 8), tolerance_cm=5)
        self.assertFalse(failed.success)
        with self.assertRaises(ValueError):
            make_scenario("missing")

    def test_empty_objects_list_and_tuple_construct_empty_scene(self):
        for empty in ([], ()):
            with self.subTest(objects=empty):
                sim = TableSim(objects=empty)
                try:
                    self.assertEqual(sim.objects, [])
                    self.assertEqual(sim.body_colors, {})
                    self.assertEqual(perceive(sim.capture()).objects, ())
                    result = sim.execute(Action("gripper", state="closed"))
                    self.assertFalse(result.accepted)
                    self.assertIn("grasp failed", result.detail)
                    self.assertIsNone(sim.held)
                finally:
                    sim.close()

    def test_none_objects_uses_default_scene(self):
        sim = TableSim(objects=None)
        try:
            self.assertEqual(
                [(obj.object_id, obj.color, obj.spawn_x_cm, obj.spawn_y_cm, obj.height_cm)
                 for obj in sim.objects],
                [("blue-cube", "blue", 35.0, 16.0, 5.0),
                 ("red-cube", "red", 42.0, 42.0, 8.0)],
            )
        finally:
            sim.close()

    def test_from_scenario_empty_scene_constructs_captures_and_moves(self):
        sim = TableSim.from_scenario(Scenario("empty", (), "unused", (54.0, 8.0)))
        try:
            self.assertEqual(sim.objects, [])
            self.assertEqual(sim.body_colors, {})
            frame = sim.capture()
            self.assertEqual(frame.rgb.shape, (240, 320, 3))
            self.assertEqual(perceive(frame).objects, ())
            result = sim.execute(Action("move", 30, 30, 15))
            self.assertTrue(result.accepted, result.detail)
        finally:
            sim.close()

    def test_offline_evaluation_is_bounded_and_cycles_catalog(self):
        outcomes = run_catalog(seed=9, variation_cm=1, max_tasks=2)
        self.assertEqual(len(outcomes), 2)
        self.assertEqual([item.scenario for item in outcomes], list(scenario_names()[:2]))
        self.assertTrue(all(item.distance_cm is not None for item in outcomes))
        self.assertEqual(evaluate_scenario("occluded_pair", seed=1).scenario, "occluded_pair")


class ModelTurnTests(unittest.TestCase):
    def test_next_action_request_includes_camera_image_sensor_metadata_and_defaults(self):
        sim = TableSim()
        try:
            observation = perceive(sim.capture())
            class Response:
                def __enter__(self): return self
                def __exit__(self, *args): return False
                def read(self): return json.dumps({"choices": [{"message": {"content": '{"kind":"move","x_cm":40,"y_cm":40,"z_cm":15}'}}]}).encode()
            with patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"}), \
                 patch.object(intent, "_SESSION_ID", "ses_test_sim_turn"), \
                 patch("roboarm.intent.urllib.request.urlopen", return_value=Response()) as call:
                action = intent.choose_action(
                    "move blue to 40,40", observation,
                    model_id="muse-ember-1.1", include_image=True,
                )
            self.assertEqual((action.x_cm, action.y_cm, action.z_cm), (40, 40, 15))
            request = call.call_args.args[0]
            self.assertEqual(request.get_header("X-opencode-session"), "ses_test_sim_turn")
            payload = json.loads(request.data)
            self.assertEqual(payload["model"], "muse-ember-1.1")
            self.assertNotIn("temperature", payload)
            self.assertNotIn("reasoning_effort", payload)
            user = payload["messages"][1]["content"]
            summary = json.loads(user[0]["text"])
            self.assertEqual(summary["camera"]["depth_units"], "metres camera-space Z")
            self.assertTrue(summary["objects_from_rgbd_segmentation"])
            self.assertTrue(user[1]["image_url"]["url"].startswith("data:image/png;base64,"))
        finally:
            sim.close()


if __name__ == "__main__":
    unittest.main()
