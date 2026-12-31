"""Live-loop checks that do not contact the OpenCode endpoint."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from roboarm import cli, harness
from roboarm.types import Action
from roboarm.verification import PlacementVerification
from roboarm.settings import MODEL


class LiveCliTests(unittest.TestCase):
    def setUp(self):
        self.sim = SimpleNamespace(
            objects=(SimpleNamespace(object_id="blue-cube", body_id=5),),
            capture=Mock(return_value=object()), close=Mock(), execute=Mock(),
        )
        self.observation = SimpleNamespace(
            frame=SimpleNamespace(frame_id=4),
            objects=(SimpleNamespace(color="blue", segmentation_id=5, x_cm=20., y_cm=20., height_cm=5.),),
        )

    @patch.object(harness, "verify_placement")
    @patch.object(harness, "choose_action")
    @patch.object(harness, "perceive")
    @patch.object(harness.TableSim, "from_scenario")
    def test_done_uses_body_id_for_target_and_scenario_goal_for_oracle(
        self, from_scenario, perceive, choose_action, verify_placement
    ):
        from_scenario.return_value = self.sim
        perceive.return_value = self.observation
        choose_action.return_value = Action("done", object_id="body-5", goal_xy_cm=(54, 8))
        verify_placement.return_value = PlacementVerification(True, True, True, True, True, 0., "placement verified")

        result = cli.run("place blue at drop zone", model=True)

        self.assertTrue(result.success)
        verify_placement.assert_called_once_with(self.sim, "blue-cube", (54., 8.))
        choose_action.assert_called_once()
        self.assertEqual(choose_action.call_args.kwargs["model_id"], MODEL)
        self.assertTrue(choose_action.call_args.kwargs["include_image"])
        self.sim.close.assert_called_once()

    @patch.object(harness, "verify_placement")
    @patch.object(harness, "choose_action")
    @patch.object(harness, "perceive")
    @patch.object(harness.TableSim, "from_scenario")
    def test_done_cannot_choose_a_false_goal_for_the_oracle(
        self, from_scenario, perceive, choose_action, verify_placement
    ):
        from_scenario.return_value = self.sim
        perceive.return_value = self.observation
        choose_action.return_value = Action("done", object_id="body-5", goal_xy_cm=(20, 20))

        with self.assertRaisesRegex(RuntimeError, "outside the task's 3 cm tolerance"):
            cli.run("place blue at drop zone", model=True)

        verify_placement.assert_not_called()
        self.sim.close.assert_called_once()

    def test_harness_rejects_text_only_candidate_before_opening_simulator(self):
        with patch.object(harness.TableSim, "from_scenario") as from_scenario:
            with self.assertRaisesRegex(ValueError, "RGB image input"):
                harness.run_episode("pick blue", model_supports_image=False)
            from_scenario.assert_not_called()


if __name__ == "__main__":
    unittest.main()
