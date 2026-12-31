import unittest
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from benchmarks.converted.libero_agentic import (
    LIBERO_CASES,
    UNSUPPORTED_CASES,
    get_case,
    run_case,
)
from roboarm.scenarios import make_scenario


class ConvertedLiberoTests(unittest.TestCase):
    def test_supported_cases_have_roboarm_prompt_and_oracle_golden(self):
        for case in LIBERO_CASES:
            with self.subTest(case=case.case_id):
                self.assertIn("blue cube", case.adapted_instruction)
                self.assertIn("54", case.adapted_instruction)
                self.assertEqual(case.scenario, "two_object_sort")
                self.assertEqual(case.golden.target_id, "blue-cube")
                self.assertEqual(case.golden.goal_xy_cm, (54.0, 8.0))
                self.assertTrue(case.golden.requires_release)
                self.assertTrue(case.golden.requires_on_table)
                self.assertTrue(case.golden.requires_stationary)
                self.assertEqual(case.golden.tolerance_cm, 3.0)
                native_scene = make_scenario(case.scenario, seed=0, variation_cm=0)
                self.assertEqual(native_scene.target_id, case.golden.target_id)
                self.assertEqual(native_scene.goal_xy_cm, case.golden.goal_xy_cm)

    def test_unsupported_articulated_and_multi_stage_cases_are_explicit(self):
        for case in UNSUPPORTED_CASES:
            with self.subTest(case=case.case_id):
                with self.assertRaisesRegex(ValueError, "unsupported"):
                    get_case(case.case_id)

    def test_adapter_sends_translated_prompt_through_live_harness_contract(self):
        calls = []

        def episode_runner(**kwargs):
            calls.append(kwargs)
            return {"success": True, "oracle": "mocked RoboArm placement"}

        with TemporaryDirectory() as temp_dir:
            report = run_case(
                "object_alphabet_soup_basket", seed=7, max_turns=12,
                model_id="muse-ember-1.1", episode_runner=episode_runner,
                artifact_root=temp_dir,
            )
            golden_path = Path(report.episodes[0].artifact_dir) / "golden.json"
            golden = json.loads(golden_path.read_text())

            self.assertEqual(len(calls), 1)
            self.assertTrue(calls[0]["include_image"])
            self.assertEqual(calls[0]["model_id"], "muse-ember-1.1")
            self.assertEqual(calls[0]["scenario"], "two_object_sort")
            self.assertEqual(calls[0]["seed"], 7)
            self.assertEqual(calls[0]["max_turns"], 12)
            self.assertIn("blue cube", calls[0]["task"])
            self.assertFalse(golden["official_libero_score"])
            self.assertEqual(golden["expected_target_id"], "blue-cube")
            self.assertEqual(golden["expected_goal_xy_cm"], [54.0, 8.0])
            self.assertEqual(report.success_rate_by_model, {"libero-adapted:object_alphabet_soup_basket:muse-ember-1.1": 1.0})


if __name__ == "__main__":
    unittest.main()
