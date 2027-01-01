import inspect
import unittest

from roboarm.sim import TableSim
from roboarm.types import Action
from roboarm.verification import STRICT_PLACEMENT_TOLERANCE_CM, verify_placement


class SafetyVerificationTests(unittest.TestCase):
    def setUp(self):
        self.sim = TableSim()

    def tearDown(self):
        self.sim.close()

    def test_verify_placement_default_tolerance_is_strict_constant(self):
        default = inspect.signature(verify_placement).parameters["tolerance_cm"].default
        self.assertEqual(default, STRICT_PLACEMENT_TOLERANCE_CM)

    def test_move_result_reports_measured_end_effector_error(self):
        result = self.sim.execute(Action("move", 35, 16, 15))
        self.assertTrue(result.accepted, result.detail)
        self.assertIn("position error", result.detail)
        state = self.sim.p.getLinkState(self.sim.robot, self.sim.ee_link,
                                        computeForwardKinematics=True,
                                        physicsClientId=self.sim.client)
        target = (0.15 + .35, -.3 + .16, self.sim.table_z + .15 - .02)
        self.assertLessEqual(sum((a - b) ** 2 for a, b in zip(state[4], target)) ** .5,
                             self.sim.move_tolerance_m)

    def test_empty_grasp_is_reported_as_failure(self):
        result = self.sim.execute(Action("gripper", state="closed"))
        self.assertFalse(result.accepted)
        self.assertIn("grasp failed", result.detail)
        self.assertIsNone(self.sim.held)

    def test_verifier_uses_physics_state_for_release_and_placement(self):
        obj = self.sim.objects[0]
        initial = verify_placement(self.sim, obj.object_id, (obj.spawn_x_cm, obj.spawn_y_cm))
        self.assertTrue(initial.success, initial.detail)
        self.assertTrue(initial.released)
        misplaced = verify_placement(self.sim, obj.object_id, (5, 55))
        self.assertFalse(misplaced.success)
        self.assertFalse(misplaced.at_target)

    def test_verifier_rejects_object_that_is_still_held(self):
        obj = self.sim.objects[0]
        self.sim.held = obj
        outcome = verify_placement(self.sim, obj.object_id, (obj.spawn_x_cm, obj.spawn_y_cm))
        self.assertFalse(outcome.success)
        self.assertFalse(outcome.released)

    def test_verifier_state_across_double_close(self):
        obj = self.sim.objects[0]
        for pose in ((35, 16, 15), (35, 16, 5)):
            result = self.sim.execute(Action("move", *pose))
            self.assertTrue(result.accepted, result.detail)
        result = self.sim.execute(Action("gripper", state="closed"))
        self.assertTrue(result.accepted, result.detail)
        result = self.sim.execute(Action("move", 35, 16, 15))
        self.assertTrue(result.accepted, result.detail)
        rejected = self.sim.execute(Action("gripper", state="closed"))
        self.assertFalse(rejected.accepted)
        self.assertIn("already holding", rejected.detail)
        held_outcome = verify_placement(self.sim, obj.object_id, (35, 16))
        self.assertFalse(held_outcome.released)
        self.assertFalse(held_outcome.success)
        opened = self.sim.execute(Action("gripper", state="open"))
        self.assertTrue(opened.accepted, opened.detail)
        # Retreat straight up first so the open fingers clear the falling cube.
        for pose in ((35, 16, 25), (5, 55, 25)):
            result = self.sim.execute(Action("move", *pose))
            self.assertTrue(result.accepted, result.detail)
        pos, _ = self.sim.p.getBasePositionAndOrientation(obj.body_id, physicsClientId=self.sim.client)
        actual_xy = ((pos[0] - 0.15) * 100, (pos[1] + 0.3) * 100)
        released_outcome = verify_placement(self.sim, obj.object_id, actual_xy)
        self.assertTrue(released_outcome.released)
        dragged = verify_placement(self.sim, obj.object_id, (5, 55))
        self.assertFalse(dragged.success)


if __name__ == "__main__":
    unittest.main()
