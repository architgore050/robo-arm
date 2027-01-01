"""Per-run artifact logging tests (mocked model, temp dirs, no live calls)."""
import io
import json
import struct
import sys
import tempfile
import unittest
from contextlib import contextmanager, redirect_stdout
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from roboarm import cli, harness, run_artifacts
from roboarm.run_artifacts import RunRecorder, capture_diagnostic_ground_truth, sanitize
from roboarm.types import Action, ActionResult, CameraInfo, ObjectEstimate, Observation
from roboarm.verification import PlacementVerification


SECRET = "sk-test-secret-value-98765"


def make_observation(frame_id=1):
    camera = CameraInfo(
        3, 2, 0.01, 2.0, (1.0,) * 16, (2.0,) * 16, (0.45, 0.0, 1.45),
        (0.45, 0.0, 0.625), 60.0, 0.625, (0.15, -0.3),
    )
    wrist_camera = CameraInfo(
        3, 2, 0.015, 0.8, (3.0,) * 16, (4.0,) * 16, (0.35, -0.1, 0.8),
        (0.35, -0.1, 0.7), 75.0, 0.625, (0.15, -0.3),
    )
    auxiliary = SimpleNamespace(
        frame_id=frame_id, captured_at=1.5,
        rgb=np.full((2, 3, 3), 200, dtype=np.uint8),
        depth_m=np.full((2, 3), 0.3, dtype=np.float32),
        segmentation_ids=np.zeros((2, 3), dtype=np.int32),
        camera=wrist_camera,
    )
    frame = SimpleNamespace(
        frame_id=frame_id, captured_at=1.0,
        rgb=np.arange(18, dtype=np.uint8).reshape(2, 3, 3),
        depth_m=np.ones((2, 3), dtype=np.float32),
        segmentation_ids=np.zeros((2, 3), dtype=np.int32),
        camera=camera, auxiliary_frames=(auxiliary,),
    )
    obj = ObjectEstimate("body-5", "blue", 20.0, 20.0, 2.5, 5.0, 0.9, True, 5)
    return Observation(frame, (obj,))


class FakeP:
    """Minimal PyBullet stand-in exposing the poses GT capture reads."""

    def __init__(self, sim):
        self._sim = sim

    def getLinkState(self, robot, link, computeForwardKinematics=True, physicsClientId=None):
        # Link 11 (hand) at workspace (20, 20) cm, 8 cm above the table --
        # exactly the EE target for a commanded move to (20, 20, 10).
        pos = (0.35, -0.1, 0.705) if link == 11 else (0.35, -0.1, 0.675)
        return (None, None, None, None, pos, (0.0, 0.0, 0.0, 1.0))

    def getEulerFromQuaternion(self, orn, physicsClientId=None):
        return (3.141592653589793, 0.0, 0.0)

    def getBasePositionAndOrientation(self, body_id, physicsClientId=None):
        positions = {5: (0.35, -0.1, 0.65), 6: (0.55, 0.1, 0.66)}
        return positions[body_id], (0.0, 0.0, 0.0, 1.0)

    def getContactPoints(self, bodyA=None, physicsClientId=None):
        return [(0, 0, 5, 0)] if self._sim.held is not None else []


class FakeSim:
    def __init__(self):
        self.p = FakeP(self)
        self.robot = 2
        self.client = 0
        self.ee_link = 11
        self.gripper_joints = [9, 10]
        self.table_z = 0.625
        self.objects = [
            SimpleNamespace(object_id="blue-cube", color="blue", body_id=5, height_cm=5.0),
            SimpleNamespace(object_id="red-cube", color="red", body_id=6, height_cm=7.0),
        ]
        self.held = None
        self._grasp_constraint = None
        self.closed = False
        self.execute_results = []
        self.executed = []

    def capture(self):
        return object()

    def execute(self, action):
        self.executed.append(action)
        result = self.execute_results.pop(0) if self.execute_results else ActionResult(True, "accepted")
        if result.accepted and action.kind == "gripper":
            if action.state == "closed":
                self.held = self.objects[0]
                self._grasp_constraint = 1
            elif action.state == "open":
                self.held = None
                self._grasp_constraint = None
        return result

    def close(self):
        self.closed = True


def make_choose(plans, calls, trace_mutator=None):
    def fake_choose(task, observation, history, **kwargs):
        calls.append(SimpleNamespace(task=task, history=list(history), kwargs=dict(kwargs),
                                     observation=observation))
        plan = plans[len(calls) - 1]
        trace = {
            "model": kwargs.get("model_id"),
            "prompt_version": "bounded-rgbd-next-action-v2",
            "frame_id": observation.frame.frame_id,
            "input_mode": "rgb_multi_view_plus_sensor_summary",
            "view_count": 2,
            "structured_output": kwargs.get("structured_output"),
            "system_prompt": "fake system prompt",
            "user_text": json.dumps({"task": task, "recent_turns": list(history)}),
            "sensor_summary": {"task": task, "recent_turns": list(history),
                               "objects_from_rgbd_segmentation": []},
            "raw_response": json.dumps({"plan": str(plan)}),
            "parsed_actions": [asdict(a) for a in plan] if not isinstance(plan, BaseException) else [],
            "status_code": 200,
            "attempts": 1,
            "attempt_errors": [],
            "retry_count": 0,
            "latency_seconds": 0.01,
            "usage": {"total_tokens": 3},
            "error": None,
        }
        if trace_mutator is not None:
            trace_mutator(trace, len(calls))
        if kwargs.get("on_request") is not None:
            kwargs["on_request"](trace)
        if isinstance(plan, BaseException):
            raise plan
        return tuple(plan)
    return fake_choose


@contextmanager
def fake_episode(plans, execute_results=(), trace_mutator=None):
    sim = FakeSim()
    sim.execute_results = list(execute_results)
    calls = []
    counter = {"n": 0}

    def fake_perceive(frame):
        counter["n"] += 1
        return make_observation(counter["n"])

    with patch.object(harness.TableSim, "from_scenario", return_value=sim), \
            patch.object(harness, "perceive", side_effect=fake_perceive), \
            patch.object(harness, "choose_actions",
                         side_effect=make_choose(plans, calls, trace_mutator)), \
            patch.object(harness, "verify_placement",
                         return_value=PlacementVerification(
                             True, True, True, True, True, 0.0, "placement verified")) as verify:
        yield SimpleNamespace(sim=sim, calls=calls, verify=verify)


def load_events(directory: Path):
    return [json.loads(line) for line in (directory / "events.jsonl").read_text().splitlines() if line]


def png_size(path: Path):
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", path
    return struct.unpack(">II", data[16:24])


DONE = (Action("done", object_id="body-5", goal_xy_cm=(54, 8)),)


class RunArtifactsTests(unittest.TestCase):
    def test_sanitize_redacts_keys_env_secrets_and_bearer_tokens(self):
        with patch.dict("os.environ", {"OPENAI_API_KEY": SECRET}):
            cleaned = sanitize({
                "Authorization": "Bearer abc-token",
                "headers": {"x-opencode-session": "sess-1"},
                "nested": {"session_id": "sess-2", "note": f"leaked {SECRET} and Bearer other-token"},
                "fine": [1, "ok"],
            })
        dumped = json.dumps(cleaned)
        self.assertNotIn(SECRET, dumped)
        self.assertNotIn("abc-token", dumped)
        self.assertNotIn("other-token", dumped)
        self.assertNotIn("sess-1", dumped)
        self.assertEqual(cleaned["fine"], [1, "ok"])

    def test_default_run_dir_encodes_timestamp_and_task_slug(self):
        path = run_artifacts.default_run_dir(
            "pick up the BLUE block!! and place it center", base=Path("some/root"))
        self.assertEqual(path.parent, Path("some/root"))
        self.assertRegex(path.name, r"^\d{8}T\d{6}Z-pick-up-the-blue-block-and-place-it-center-[0-9a-f]{6}$")

    def test_recorder_writes_manifest_images_events_and_summary(self):
        sim = FakeSim()
        with tempfile.TemporaryDirectory() as tempdir:
            directory = Path(tempdir) / "run"
            recorder = run_artifacts.create_run_recorder(
                directory, task="pick up the blue block", model_id="muse-ember-1.1",
                image_enabled=True, structured_output=True, scenario="two_object_sort",
                seed=3, variation_cm=1.0, max_turns=4, prompt_version="v-test",
                target_id="blue-cube", goal_xy_cm=(54.0, 8.0))
            action = Action("move", 20, 20, 10)
            recorder.record_observation(
                1, make_observation(1),
                diagnostic=capture_diagnostic_ground_truth(sim, action))
            recorder.record_model_event(1, {
                "model": "muse-ember-1.1", "frame_id": 1, "attempts": 2, "retry_count": 1,
                "latency_seconds": 0.5, "raw_response": "{}", "parsed_actions": [asdict(action)],
                "input_mode": "rgb_multi_view_plus_sensor_summary", "view_count": 2, "error": None})
            recorder.record_action_result(
                1, action, ActionResult(True, "reached"), batch_index=1, batch_size=1,
                diagnostic=capture_diagnostic_ground_truth(sim, action))
            recorder.record_rejection(
                1, action, "example rejection", feedback="turn 1: example feedback",
                diagnostic=capture_diagnostic_ground_truth(sim, action))
            recorder.finish(
                success=True, outcome_kind="verified_success",
                verification=PlacementVerification(True, True, True, True, True, 1.25, "placement verified"),
                wall_seconds=2.5, timings={"perception_s": 0.1})

            manifest = json.loads((directory / "manifest.json").read_text())
            self.assertEqual(manifest["task_prompt"], "pick up the blue block")
            self.assertEqual(manifest["model_id"], "muse-ember-1.1")
            self.assertEqual(manifest["model_modalities"], ["image", "text"])
            self.assertTrue(manifest["structured_output"])
            self.assertIn("git_revision", manifest)
            self.assertEqual(manifest["settings"]["api_key_env"], "OPENAI_API_KEY")

            images = sorted((directory / "images").glob("*.png"))
            self.assertEqual(len(images), 2)
            for image in images:
                self.assertEqual(png_size(image), (3, 2))
            self.assertIn("primary_workspace", images[0].name + images[1].name)
            self.assertIn("wrist_auxiliary_0", images[0].name + images[1].name)

            with np.load(next((directory / "sensors").glob("*.npz"))) as arrays:
                self.assertEqual(arrays["rgb"].shape, (2, 3, 3))
                self.assertEqual(arrays["depth_m"].shape, (2, 3))
                self.assertEqual(arrays["auxiliary_0_rgb"].shape, (2, 3, 3))

            events = load_events(directory)
            self.assertEqual(
                [e["kind"] for e in events],
                ["episode_start", "observation", "model_request", "action_result", "rejection", "episode_end"])
            observation_event = events[1]
            self.assertEqual(observation_event["objects"][0]["object_id"], "body-5")
            self.assertEqual(len(observation_event["images"]), 2)
            self.assertIn("camera", observation_event)
            self.assertEqual(len(observation_event["auxiliary_cameras"]), 1)
            gt = observation_event["diagnostic_ground_truth"]
            self.assertTrue(gt["not_model_visible"])
            self.assertEqual(gt["end_effector"]["workspace_cm"], [20.0, 20.0])
            self.assertEqual(gt["end_effector"]["z_above_table_cm"], 8.0)
            self.assertEqual(gt["end_effector"]["position_error_vs_commanded_cm"], 0.0)
            self.assertEqual(gt["fingertips"][0]["z_above_table_cm"], 5.0)
            true_blue = next(o for o in gt["objects"] if o["body_id"] == 5)
            self.assertEqual(true_blue["workspace_cm"], [20.0, 20.0])

            summary = json.loads((directory / "summary.json").read_text())
            self.assertEqual(summary["outcome"], "verified_success")
            self.assertEqual(summary["final_distance_cm"], 1.25)
            self.assertEqual(summary["counts"]["model_requests"], 1)
            self.assertEqual(summary["counts"]["request_retries"], 1)
            self.assertEqual(summary["counts"]["rejected_decisions"], 1)
            markdown = (directory / "summary.md").read_text()
            self.assertIn("pick up the blue block", markdown)
            self.assertIn("verified_success", markdown)
            self.assertIn("not_model_visible", markdown)

    def test_harness_episode_records_full_timeline_and_gt_stays_out_of_model_history(self):
        plans = [
            (Action("move", 20, 20, 10), Action("gripper", state="closed")),
            DONE,
        ]
        with tempfile.TemporaryDirectory() as tempdir:
            directory = Path(tempdir) / "run"
            with fake_episode(plans) as fake:
                out = io.StringIO()
                with redirect_stdout(out):
                    result = harness.run_episode(
                        "pick up the blue block and place it at x=54 cm, y=8 cm",
                        max_turns=2, artifact_dir=directory)
            self.assertTrue(result.success)
            self.assertIn(f"run_artifacts={directory}", out.getvalue())
            self.assertTrue(fake.sim.closed)

            events = load_events(directory)
            self.assertEqual(
                [e["kind"] for e in events],
                ["episode_start", "observation", "model_request", "action_result", "action_result",
                 "observation", "model_request", "verification", "episode_end"])
            self.assertEqual([e["batch_index"] for e in events if e["kind"] == "action_result"], [1, 2])
            close_event = [e for e in events if e["kind"] == "action_result"][1]
            self.assertEqual(close_event["diagnostic_ground_truth"]["held_object_id"], "blue-cube")
            self.assertEqual(close_event["diagnostic_ground_truth"]["contacting_object_ids"], [5])
            self.assertTrue(all(
                e["diagnostic_ground_truth"]["not_model_visible"]
                for e in events if "diagnostic_ground_truth" in e))

            # The model-visible payload/history must carry no ground truth.
            histories = json.dumps([c.history for c in fake.calls])
            self.assertNotIn("diagnostic_ground_truth", histories)
            self.assertNotIn("not_model_visible", histories)
            self.assertNotIn("world_m", histories)

            summary = json.loads((directory / "summary.json").read_text())
            self.assertEqual(summary["outcome"], "verified_success")
            self.assertEqual(summary["task_prompt"], "pick up the blue block and place it at x=54 cm, y=8 cm")
            self.assertEqual(summary["counts"]["turns"], 2)
            self.assertEqual(summary["counts"]["accepted_actions"], 2)
            self.assertEqual(len(list((directory / "images").glob("turn-001-*.png"))), 2)
            self.assertEqual(len(list((directory / "images").glob("turn-002-*.png"))), 2)

    def test_rejection_feedback_is_logged_verbatim_and_fed_back(self):
        plans = [(Action("gripper", state="closed"),), DONE]
        results = [ActionResult(False, "grasp failed: gripper closed without contacting a scene object")]
        with tempfile.TemporaryDirectory() as tempdir:
            directory = Path(tempdir) / "run"
            with fake_episode(plans, execute_results=results) as fake:
                with redirect_stdout(io.StringIO()):
                    result = harness.run_episode("pick blue", max_turns=2, artifact_dir=directory)
            self.assertTrue(result.success)
            events = load_events(directory)
            rejection = next(e for e in events if e["kind"] == "rejection")
            self.assertIn("grasp failed", rejection["reason"])
            self.assertEqual(rejection["feedback_to_model"], fake.calls[1].history[-1])
            self.assertTrue(rejection["diagnostic_ground_truth"]["not_model_visible"])
            summary = json.loads((directory / "summary.json").read_text())
            self.assertEqual(summary["counts"]["rejected_decisions"], 1)
            self.assertEqual(summary["counts"]["accepted_actions"], 0)

    def test_cli_model_run_uses_override_dir_and_default_dir(self):
        with tempfile.TemporaryDirectory() as tempdir:
            override = Path(tempdir) / "custom-run"
            with fake_episode([DONE]):
                with redirect_stdout(io.StringIO()):
                    result = cli.run(
                        "pick up the blue block", model=True, artifact_dir=override, max_turns=1)
            self.assertTrue(result.success)
            self.assertEqual(json.loads((override / "manifest.json").read_text())["task_prompt"],
                             "pick up the blue block")

            auto = Path(tempdir) / "auto-run"
            with fake_episode([DONE]), patch.object(cli, "default_run_dir", return_value=auto):
                out = io.StringIO()
                with redirect_stdout(out):
                    cli.run("pick up the blue block", model=True, max_turns=1)
            self.assertTrue((auto / "summary.json").is_file())
            self.assertIn(f"run_artifacts={auto}", out.getvalue())

    def test_cli_disable_flag_skips_artifacts(self):
        with tempfile.TemporaryDirectory() as tempdir:
            target = Path(tempdir) / "should-not-exist"
            with fake_episode([DONE]):
                out = io.StringIO()
                with redirect_stdout(out):
                    cli.run("pick blue", model=True, max_turns=1,
                            artifact_dir=target, disable_run_artifacts=True)
            self.assertFalse(target.exists())
            self.assertNotIn("run_artifacts=", out.getvalue())

    def test_cli_parser_passes_artifact_flags(self):
        with tempfile.TemporaryDirectory() as tempdir, patch.object(cli, "run") as run:
            cli_main = ["prog", "--model", "--artifact-dir", str(Path(tempdir) / "x"),
                        "--no-run-logging", "pick blue"]
            with patch.object(sys, "argv", cli_main):
                cli.main()
            self.assertEqual(run.call_args.kwargs["artifact_dir"], Path(tempdir) / "x")
            self.assertTrue(run.call_args.kwargs["disable_run_artifacts"])

            with patch.object(sys, "argv", ["prog", "--model", "pick blue"]):
                cli.main()
            self.assertIsNone(run.call_args.kwargs["artifact_dir"])
            self.assertFalse(run.call_args.kwargs["disable_run_artifacts"])

    def test_terminal_transport_failure_flushes_artifacts_with_error(self):
        def break_trace(trace, call):
            trace.update({"attempts": 3, "retry_count": 2, "raw_response": None,
                          "error": "timed out", "status_code": None})

        plans = [RuntimeError("OpenCode vision action request failed after 3 attempts: timed out")]
        with tempfile.TemporaryDirectory() as tempdir:
            directory = Path(tempdir) / "run"
            with fake_episode(plans, trace_mutator=break_trace):
                with redirect_stdout(io.StringIO()), \
                        self.assertRaisesRegex(RuntimeError, "after 3 attempts"):
                    harness.run_episode("pick blue", max_turns=3, artifact_dir=directory)
            summary = json.loads((directory / "summary.json").read_text())
            self.assertEqual(summary["outcome"], "terminal_error")
            self.assertEqual(summary["error_type"], "RuntimeError")
            self.assertIn("after 3 attempts", summary["error_message"])
            self.assertEqual(summary["counts"]["request_retries"], 2)
            events = load_events(directory)
            self.assertEqual([e["kind"] for e in events],
                             ["episode_start", "observation", "model_request", "episode_end"])
            self.assertIn("after 3 attempts", events[-1]["error"])

    def test_max_turns_exhaustion_is_recorded(self):
        plans = [(Action("gripper", state="closed"),)] * 2
        with tempfile.TemporaryDirectory() as tempdir:
            directory = Path(tempdir) / "run"
            with fake_episode(plans):
                with redirect_stdout(io.StringIO()), \
                        self.assertRaisesRegex(RuntimeError, "did not complete within 2"):
                    harness.run_episode("pick blue", max_turns=2, artifact_dir=directory)
            summary = json.loads((directory / "summary.json").read_text())
            self.assertEqual(summary["outcome"], "max_turns_exhausted")
            self.assertEqual(summary["counts"]["turns"], 2)
            self.assertEqual(summary["counts"]["actions_executed"], 2)

    def test_secret_never_appears_in_any_artifact_file(self):
        def leak(trace, call):
            trace["raw_response"] = f'{{"leaked": "{SECRET}"}}'
            trace["attempt_errors"] = [f"Bearer {SECRET}"]

        with tempfile.TemporaryDirectory() as tempdir:
            directory = Path(tempdir) / "run"
            with patch.dict("os.environ", {"OPENAI_API_KEY": SECRET, "OPENCODE_SESSION_ID": "sess-secret-1"}):
                with fake_episode([DONE], trace_mutator=leak):
                    with redirect_stdout(io.StringIO()):
                        harness.run_episode(
                            f"pick blue {SECRET}", max_turns=1, artifact_dir=directory)
            for path in directory.rglob("*"):
                if path.is_file():
                    text = path.read_bytes().decode("utf-8", errors="ignore")
                    self.assertNotIn(SECRET, text, path)
                    self.assertNotIn("sess-secret-1", text, path)
            self.assertIn("[REDACTED]", (directory / "events.jsonl").read_text())

    def test_logging_failure_does_not_crash_episode(self):
        with tempfile.TemporaryDirectory() as tempdir:
            directory = Path(tempdir) / "run"
            with fake_episode([DONE]):
                out = io.StringIO()
                with redirect_stdout(out), patch.object(
                        RunRecorder, "record_observation",
                        side_effect=RuntimeError("disk full")):
                    result = harness.run_episode("pick blue", max_turns=1, artifact_dir=directory)
            self.assertTrue(result.success)
            self.assertIn("warning: run artifact logging failed", out.getvalue())


if __name__ == "__main__":
    unittest.main()
