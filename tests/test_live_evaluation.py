"""Artifact and matrix tests for live model evaluation (no network calls)."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from dataclasses import dataclass

import numpy as np

from benchmarks.live_evaluation import EpisodeArtifacts, _safe_component, _termination_category, run_live_matrix
from roboarm.types import Action, ActionResult


@dataclass(frozen=True)
class FakeObjectEstimate:
    object_id: str
    color: str
    x_cm: float
    y_cm: float
    height_cm: float
    width_cm: float
    confidence: float
    depth_valid: bool
    segmentation_id: int


def observation(frame_id=1, auxiliary_frames=()):
    camera = SimpleNamespace(
        width=2, height=2, near_m=.01, far_m=2., eye_m=(0., 0., 1.),
        target_m=(0., 0., 0.), view_matrix=(), projection_matrix=(), fov_deg=60.,
        table_z_m=.6, workspace_origin_m=(.15, -.3),
    )
    frame = SimpleNamespace(frame_id=frame_id, captured_at=1.5,
                            rgb=np.zeros((2, 2, 3), dtype=np.uint8),
                            depth_m=np.ones((2, 2), dtype=np.float32),
                            segmentation_ids=np.zeros((2, 2), dtype=np.int32), camera=camera,
                            auxiliary_frames=tuple(auxiliary_frames))
    obj = FakeObjectEstimate("blue-cube", "blue", 10., 20., 5., 5., .9, True, 5)
    return SimpleNamespace(frame=frame, objects=(obj,))


class LiveEvaluationTests(unittest.TestCase):
    def test_artifacts_store_sensor_arrays_and_sanitized_events(self):
        with tempfile.TemporaryDirectory() as tempdir:
            artifacts = EpisodeArtifacts(Path(tempdir) / "episode", {"model_id": "fake"})
            camera = SimpleNamespace(
                width=1, height=1, near_m=.01, far_m=.8, eye_m=(.1, .2, .3),
                target_m=(.1, .2, .2), view_matrix=(1.,), projection_matrix=(2.,),
                fov_deg=78., table_z_m=.6, workspace_origin_m=(.15, -.3),
            )
            wrist = SimpleNamespace(
                frame_id=7, captured_at=1.6, camera=camera,
                rgb=np.full((1, 1, 3), 4, dtype=np.uint8),
                depth_m=np.full((1, 1), .3, dtype=np.float32),
                segmentation_ids=np.full((1, 1), 5, dtype=np.int32),
            )
            saved = artifacts.record_observation(1, observation(auxiliary_frames=(wrist,)))
            artifacts.record_model_event(1, {"latency_s": .1, "raw_response": "{}", "usage": {"total_tokens": 9}})
            with self.assertRaisesRegex(ValueError, "credentials"):
                artifacts.record_model_event(2, {"request": {"headers": {"authorization": "secret"}}})
            artifacts.finish(success=True, outcome={"success": True})

            with np.load(saved) as arrays:
                self.assertEqual(arrays["rgb"].shape, (2, 2, 3))
                self.assertEqual(arrays["depth_m"].shape, (2, 2))
                self.assertEqual(arrays["segmentation_ids"].shape, (2, 2))
                self.assertEqual(arrays["auxiliary_0_rgb"].shape, (1, 1, 3))
                self.assertEqual(arrays["auxiliary_0_depth_m"].shape, (1, 1))
                self.assertEqual(arrays["auxiliary_0_segmentation_ids"].shape, (1, 1))
            summary = json.loads(saved.with_suffix(".json").read_text())
            self.assertEqual(summary["auxiliary_cameras"][0]["frame_id"], 7)
            event_rows = [json.loads(line) for line in (Path(tempdir) / "episode" / "events.jsonl").read_text().splitlines()]
            self.assertEqual([row["kind"] for row in event_rows], ["observation", "model_request", "episode_end"])
            model_row = next(row for row in event_rows if row["kind"] == "model_request")
            self.assertEqual(
                (model_row["reasoning_present"], model_row["reasoning_format"], model_row["reasoning_readable"]),
                (False, None, False),
            )
            self.assertTrue((Path(tempdir) / "episode" / "result.json").is_file())

    def test_model_event_reasoning_labelling(self):
        blob = "x" * 100
        opaque_event = {
            "response_message": {"reasoning_details": [{"type": "reasoning.encrypted", "data": blob}]},
            "reasoning_present": True,
        }
        cases = [
            ("opaque blob", opaque_event, (True, "reasoning_details", False)),
            ("readable bare string",
             {"response_message": {"reasoning_content": "I see the blue cube"}},
             (True, "reasoning_content", True)),
            ("readable nested text",
             {"response_message": {"reasoning_details": [{"text": "because the cube is visible"}]}},
             (True, "reasoning_details", True)),
            ("absent", {"raw_response": "{}"}, (False, None, False)),
            ("trace-flag only present spelling",
             {"reasoning_present": True}, (True, None, False)),
            ("trace-flag only response spelling",
             {"response_reasoning_present": True}, (True, None, False)),
            ("multi-key precedence",
             {"response_message": {
                 "reasoning_details": [{"type": "reasoning.encrypted", "data": blob}],
                 "reasoning_content": "txt",
             }},
             (True, "reasoning_content", True)),
            ("empty values",
             {"response_message": {"reasoning_details": [], "reasoning_content": ""}},
             (False, None, False)),
            ("non-mapping string message",
             {"response_message": "oops"}, (False, None, False)),
            ("non-mapping None message",
             {"response_message": None}, (False, None, False)),
        ]
        with tempfile.TemporaryDirectory() as tempdir:
            artifacts = EpisodeArtifacts(Path(tempdir) / "episode", {"model_id": "fake"})
            for _name, event, _expected in cases:
                artifacts.record_model_event(1, event)
            # Caller dict unmutated: shallow copy, no labels written back.
            self.assertNotIn("reasoning_format", opaque_event)
            self.assertNotIn("reasoning_readable", opaque_event)

            all_rows = [json.loads(line) for line in (Path(tempdir) / "episode" / "events.jsonl").read_text().splitlines()]
            rows = [row for row in all_rows if row["kind"] == "model_request"]
            self.assertEqual(len(rows), len(cases))
            for (name, _event, expected), row in zip(cases, rows):
                with self.subTest(case=name):
                    for key in ("reasoning_present", "reasoning_format", "reasoning_readable"):
                        self.assertIn(key, row)
                    self.assertEqual(
                        (row["reasoning_present"], row["reasoning_format"], row["reasoning_readable"]),
                        expected,
                    )
            # Labelling only: opaque payload still stored verbatim (no dedupe/ref).
            self.assertEqual(
                rows[0]["response_message"]["reasoning_details"][0]["data"], blob)

    def test_artifacts_accept_legacy_frame_without_auxiliary_frames(self):
        legacy = observation()
        del legacy.frame.auxiliary_frames
        with tempfile.TemporaryDirectory() as tempdir:
            artifacts = EpisodeArtifacts(Path(tempdir) / "episode", {"model_id": "fake"})
            saved = artifacts.record_observation(1, legacy)
            with np.load(saved) as arrays:
                self.assertEqual(sorted(arrays.files), ["depth_m", "rgb", "segmentation_ids"])
            summary = json.loads(saved.with_suffix(".json").read_text())
            self.assertEqual(summary["auxiliary_cameras"], [])

    def test_safe_component_rejects_dot_segments(self):
        self.assertEqual(_safe_component(".."), "unnamed")
        self.assertEqual(_safe_component("."), "unnamed")
        self.assertEqual(_safe_component(""), "unnamed")
        self.assertEqual(_safe_component("muse-ember-1.1_rgb"), "muse-ember-1.1_rgb")
        with tempfile.TemporaryDirectory() as tempdir:
            run_dir = Path(tempdir) / "run"
            component = _safe_component("../../x")
            self.assertNotIn("/", component)
            self.assertNotIn("\\", component)
            self.assertNotIn(component, (".", "..", ""))
            self.assertTrue((run_dir / component).resolve().is_relative_to(run_dir.resolve()))

    def test_matrix_pairs_tasks_across_models_and_records_failures(self):
        calls = []

        def episode_runner(**kwargs):
            calls.append(kwargs)
            kwargs["on_observation"](1, observation())
            kwargs["on_request"]({"frame_id": 1, "latency_s": .2, "attempts": 2, "retry_count": 1, "raw_response": "{}"})
            kwargs["on_action_result"](1, Action("gripper", state="closed"), ActionResult(True, "contact"))
            if kwargs["model_id"] == "broken":
                raise RuntimeError("bad model response")
            return {"success": kwargs["seed"] == 4, "distance_cm": 2.}

        with tempfile.TemporaryDirectory() as tempdir:
            report = run_live_matrix(
                models=("vision", "broken"), scenarios=("two_object_sort",), seeds=(4, 5),
                artifact_root=tempdir, episode_runner=episode_runner,
                task_factory=lambda scenario, seed: f"same task for {scenario}",
                modality_by_model={"vision": "rgb+sensor_summary", "broken": "rgb+sensor_summary"},
                model_ids_by_label={"vision": "vision-api-id"},
            )
            self.assertEqual(len(report.episodes), 4)
            self.assertEqual(report.success_rate_by_model, {"broken": 0., "vision": .5})
            metrics = report.metrics_by_model_scenario["vision"]["two_object_sort"]
            self.assertEqual((metrics["episodes"], metrics["successes"]), (2, 1))
            self.assertLess(metrics["wilson_95_low"], .5)
            self.assertGreater(metrics["wilson_95_high"], .5)
            self.assertEqual(metrics["model_requests"], 2)
            self.assertEqual(metrics["request_retries"], 2)
            self.assertEqual(metrics["accepted_actions"], 2)
            self.assertTrue(all(call["include_image"] for call in calls))
            self.assertTrue(all(call["structured_output"] for call in calls))
            self.assertEqual([call["task"] for call in calls], ["same task for two_object_sort"] * 4)
            self.assertEqual([call["model_id"] for call in calls],
                             ["vision-api-id", "vision-api-id", "broken", "broken"])
            self.assertEqual(len({call["session_id"] for call in calls}), 4)
            failed = next(row for row in report.episodes if row.model == "broken" and row.seed == 4)
            self.assertEqual(failed.error, "RuntimeError: bad model response")
            result_path = Path(failed.artifact_dir) / "result.json"
            failed_result = json.loads(result_path.read_text())
            self.assertFalse(failed_result["success"])
            self.assertEqual(failed_result["model_requests"], 1)
            self.assertEqual(failed_result["request_retries"], 1)
            self.assertEqual(failed_result["accepted_actions"], 1)
            manifest = json.loads((Path(report.episodes[0].artifact_dir) / "manifest.json").read_text())
            self.assertEqual(manifest["model_id"], "vision-api-id")
            self.assertEqual(manifest["input_modality"], "rgb+sensor_summary")
            self.assertNotIn("session_id", manifest)

    def test_termination_category_exact_string_fallback_table(self):
        budget = ("(per-attempt timeout 60s, nominal worst-case turn budget 183s; "
                  "per-attempt socket timeouts, not a total deadline)")
        cases = [
            (f"RuntimeError: OpenCode vision action request timed out after 3 attempts {budget}: TimeoutError: timed out",
             "inference_timeout"),
            (f"RuntimeError: OpenCode vision action request failed after 3 attempts {budget}: "
             "<urlopen error [Errno -2] Name or service not known>",
             "provider_transport_error"),
            (f"RuntimeError: OpenCode vision action request failed after 3 attempts {budget}: "
             "[Errno 104] Connection reset by peer",
             "provider_transport_error"),
            (f"RuntimeError: OpenCode Go vision request failed (HTTP 500) after 3 attempts {budget}",
             "provider_transport_error"),
            (f"RuntimeError: OpenCode Go vision request failed (HTTP 400) after 1 attempts {budget}",
             "provider_transport_error"),
            ("RuntimeError: model did not complete within 12 observation/action turns",
             "action_budget_exhausted"),
            ("RuntimeError: model did not complete within 12 observation/action turns; "
             "last rejected decision: move failed: IK error",
             "action_budget_exhausted"),
            ("RuntimeError: model did not complete within 12 observation/action turns; "
             "last rejected decision: completion claim rejected: placement not verified",
             "action_budget_exhausted"),
            ("RuntimeError: model did not complete within 12 observation/action turns; "
             "last rejected decision: model returned an invalid action: bad json",
             "action_budget_exhausted"),
            ("RuntimeError: model did not complete within 12 observation/action turns; "
             "last rejected decision: grasp failed: gripper missed",
             "action_budget_exhausted"),
            (f"RuntimeError: OpenCode vision action request failed after 3 attempts {budget}: "
             "[Errno -2] Name or service not known",
             "provider_transport_error"),
            (f"RuntimeError: OpenCode vision action request timed out after 3 attempts {budget}: "
             "[Errno 110] Connection timed out",
             "inference_timeout"),
            ("RuntimeError: bad model response", "episode_error"),
            ("RuntimeError: model returned an invalid action: bad json", "invalid_model_action"),
            ("RuntimeError: completion claim rejected: placement not verified", "verification_failure"),
            ("RuntimeError: move failed: IK error", "simulator_action_failure"),
        ]
        for error, expected in cases:
            with self.subTest(error=error):
                self.assertEqual(_termination_category(error, False), expected)
        self.assertEqual(_termination_category("RuntimeError: timeout http bad model response", True),
                         "verified_success")

    def test_structured_exception_outcome_kind_wins_over_error_text(self):
        budget = ("(per-attempt timeout 60s, nominal worst-case turn budget 183s; "
                  "per-attempt socket timeouts, not a total deadline)")

        def make_error(text, outcome_kind):
            exc = RuntimeError(text)
            exc.outcome_kind = outcome_kind
            return exc

        failures = {
            "http-model": make_error(
                f"OpenCode Go vision request failed (HTTP 503) after 3 attempts {budget}", "http_error"),
            "timeout-model": make_error(
                f"OpenCode vision action request failed after 3 attempts {budget}: Connection reset by peer",
                "timeout"),
            "transport-model": make_error(
                f"OpenCode vision action request timed out after 3 attempts {budget}: TimeoutError: timed out",
                "transport_error"),
        }

        def episode_runner(**kwargs):
            raise failures[kwargs["model_id"]]

        with tempfile.TemporaryDirectory() as tempdir:
            report = run_live_matrix(
                models=tuple(failures), scenarios=("two_object_sort",), seeds=(0,),
                artifact_root=tempdir, episode_runner=episode_runner,
                task_factory=lambda scenario, seed: "same task",
                modality_by_model={model: "rgb+sensor_summary" for model in failures},
            )
            expected = {"http-model": "provider_transport_error", "timeout-model": "inference_timeout",
                        "transport-model": "provider_transport_error"}
            self.assertEqual({row.model: row.termination for row in report.episodes}, expected)
            for row in report.episodes:
                with self.subTest(model=row.model):
                    self.assertEqual(row.error, f"RuntimeError: {failures[row.model]}")
                    result = json.loads((Path(row.artifact_dir) / "result.json").read_text())
                    self.assertEqual(result["outcome"],
                                     {"outcome_kind": failures[row.model].outcome_kind})

    def test_retained_attempt_outcome_classifies_unannotated_errors(self):
        def episode_runner(**kwargs):
            model = kwargs["model_id"]
            if model == "ok-model":
                kwargs["on_request"]({"frame_id": 1, "attempts": 1, "retry_count": 0,
                                      "attempt_records": [{"outcome": "http_error", "status_code": 503}]})
                kwargs["on_request"]({"frame_id": 1, "attempts": 1, "retry_count": 0,
                                      "attempt_records": [{"outcome": "ok", "status_code": 200}]})
                raise RuntimeError("model did not complete within 12 observation/action turns; "
                                   "last rejected decision: move failed: IK error")
            outcome = {"http-model": "http_error", "timeout-model": "timeout"}[model]
            kwargs["on_request"]({"frame_id": 1, "attempts": 3, "retry_count": 2,
                                  "attempt_records": [{"outcome": outcome,
                                                       "status_code": 503 if outcome == "http_error" else None}]})
            raise RuntimeError("OpenCode vision action request failed after 3 attempts: provider unavailable")

        with tempfile.TemporaryDirectory() as tempdir:
            report = run_live_matrix(
                models=("http-model", "timeout-model", "ok-model"), scenarios=("two_object_sort",), seeds=(0,),
                artifact_root=tempdir, episode_runner=episode_runner,
                task_factory=lambda scenario, seed: "same task",
                modality_by_model={model: "rgb+sensor_summary"
                                   for model in ("http-model", "timeout-model", "ok-model")},
            )
            self.assertEqual({row.model: row.termination for row in report.episodes},
                             {"http-model": "provider_transport_error", "timeout-model": "inference_timeout",
                              "ok-model": "action_budget_exhausted"})

    def test_exception_outcome_kind_beats_retained_attempt_and_string(self):
        def episode_runner(**kwargs):
            if kwargs["model_id"] == "returned-model":
                return {"success": False, "outcome_kind": "timeout"}
            kwargs["on_request"]({"frame_id": 1, "attempts": 3, "retry_count": 2,
                                  "attempt_records": [{"outcome": "http_error", "status_code": 503}]})
            exc = RuntimeError("model did not complete within 12 observation/action turns; "
                               "last rejected decision: move failed: IK error")
            exc.outcome_kind = "max_turns_exhausted"
            raise exc

        with tempfile.TemporaryDirectory() as tempdir:
            report = run_live_matrix(
                models=("precedence-model", "returned-model"), scenarios=("two_object_sort",), seeds=(0,),
                artifact_root=tempdir, episode_runner=episode_runner,
                task_factory=lambda scenario, seed: "same task",
                modality_by_model={"precedence-model": "rgb+sensor_summary",
                                   "returned-model": "rgb+sensor_summary"},
            )
            by_model = {row.model: row for row in report.episodes}
            self.assertEqual(by_model["precedence-model"].termination, "action_budget_exhausted")
            self.assertEqual(by_model["precedence-model"].error,
                             "RuntimeError: model did not complete within 12 observation/action turns; "
                             "last rejected decision: move failed: IK error")
            result = json.loads((Path(by_model["precedence-model"].artifact_dir) / "result.json").read_text())
            self.assertEqual(result["outcome"], {"outcome_kind": "max_turns_exhausted"})
            self.assertEqual(by_model["returned-model"].termination, "inference_timeout")

    def test_rejects_empty_matrix_or_missing_modality(self):
        with tempfile.TemporaryDirectory() as tempdir:
            for kwargs in (
                {"models": (), "scenarios": ("two_object_sort",), "seeds": (0,), "modality_by_model": {}},
                {"models": ("m",), "scenarios": ("two_object_sort",), "seeds": (0,), "modality_by_model": {}},
            ):
                with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                    run_live_matrix(artifact_root=tempdir, episode_runner=lambda **kw: {"success": True},
                                    task_factory=lambda s, seed: "test", **kwargs)

            with self.assertRaisesRegex(ValueError, "RGB image input"):
                run_live_matrix(
                    models=("text-only",), scenarios=("two_object_sort",), seeds=(0,),
                    artifact_root=Path(tempdir) / "text-only", episode_runner=lambda **kw: {"success": True},
                    task_factory=lambda s, seed: "test", modality_by_model={"text-only": "sensor_summary_only"},
                )


if __name__ == "__main__":
    unittest.main()
