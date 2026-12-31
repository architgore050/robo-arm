import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from benchmarks.converted.simpler_agentic import (
    SURROGATE_CASES,
    UNSUPPORTED_TASKS,
    get_case,
    golden_answer,
    run_case,
)


class SimplerAgenticAdapterTests(unittest.TestCase):
    def test_surrogate_cases_match_native_scene_goldens(self):
        for task_id, case in SURROGATE_CASES.items():
            with self.subTest(task_id=task_id):
                self.assertEqual(case.source_task_id, task_id)
                self.assertIn(case.scenario, ("two_object_sort", "four_object_clutter"))
                self.assertEqual(case.target_id, "blue-cube")
                self.assertEqual(case.expected_goal_xy_cm, (54.0, 8.0))
                self.assertIn("RoboArm surrogate", case.prompt)

    def test_unsupported_benchmark_tasks_are_rejected_with_reason(self):
        for task_id, reason in UNSUPPORTED_TASKS.items():
            with self.subTest(task_id=task_id):
                with self.assertRaisesRegex(ValueError, reason.split(" ")[0]):
                    get_case(task_id)

    def test_golden_answer_is_the_physics_contract_not_model_claim(self):
        answer = golden_answer("google_robot_pick_coke_can")
        self.assertTrue(answer["surrogate"])
        self.assertEqual(answer["target_id"], "blue-cube")
        self.assertEqual(answer["goal_xy_cm"], [54.0, 8.0])
        self.assertTrue(answer["must_be_released"])
        self.assertTrue(answer["must_be_on_table"])
        self.assertTrue(answer["must_be_stationary"])
        self.assertEqual(answer["max_goal_distance_cm"], 3.0)

    @patch("benchmarks.converted.simpler_agentic.run_live_matrix")
    def test_run_case_routes_prompt_and_case_to_live_harness(self, live_matrix):
        with TemporaryDirectory() as temp_dir:
            live_matrix.return_value = SimpleNamespace(
                episodes=(SimpleNamespace(artifact_dir=temp_dir),)
            )
            result = run_case(
                "google_robot_pick_object",
                model_id="test-model",
                seed=7,
                variation_cm=1.5,
                max_turns=9,
                modality="rgb+sensor_summary",
            )

            self.assertIs(result, live_matrix.return_value)
            kwargs = live_matrix.call_args.kwargs
            self.assertEqual(kwargs["models"], ("test-model",))
            self.assertEqual(kwargs["scenarios"], ("four_object_clutter",))
            self.assertEqual(kwargs["seeds"], (7,))
            self.assertEqual(kwargs["max_turns"], 9)
            self.assertEqual(kwargs["modality_by_model"], {"test-model": "rgb+sensor_summary"})
            self.assertIn("google_robot_pick_object", kwargs["task_factory"]("four_object_clutter", 7))
            golden = json.loads((Path(temp_dir) / "golden.json").read_text())
            self.assertTrue(golden["surrogate"])
            self.assertEqual(golden["target_id"], "blue-cube")
            self.assertEqual(golden["goal_xy_cm"], [54.0, 8.0])


if __name__ == "__main__":
    unittest.main()
