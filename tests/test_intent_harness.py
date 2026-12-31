"""Isolated tests for model request history and bounded transport retries."""
import json
import urllib.error
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from roboarm import intent
from roboarm.types import CameraFrame, CameraInfo, ObjectEstimate, Observation


def observation(objects=()):
    class Row:
        def tobytes(self):
            return b"\x00" * 6
    class RGB:
        shape = (2, 2, 3)
        def __getitem__(self, index):
            return Row()
    camera = CameraInfo(2, 2, .01, 2., (), (), (0., 0., 1.), (0., 0., 0.), 60., 0., (0., 0.))
    frame = CameraFrame(7, 1., RGB(), None, None, camera)
    return Observation(frame, tuple(objects))


def response(action):
    payload = {"choices": [{"message": {"content": json.dumps(action)}}]}
    response_obj = Mock()
    response_obj.__enter__ = Mock(return_value=response_obj)
    response_obj.__exit__ = Mock(return_value=False)
    response_obj.read.return_value = json.dumps(payload).encode()
    return response_obj


class IntentHarnessTests(unittest.TestCase):
    @patch.dict("os.environ", {"OPENAI_API_KEY": "test"})
    @patch.object(intent.urllib.request, "urlopen")
    def test_done_claim_must_name_a_visible_depth_valid_object_and_goal(self, urlopen):
        target = ObjectEstimate("body-5", "blue", 40, 42, 5, 5, .95, True, 5)
        urlopen.return_value = response({"kind": "done", "object_id": "body-5", "goal_xy_cm": [40, 42]})
        action = intent.choose_action("place the blue cube at 40,42", observation((target,)))
        self.assertEqual(action.kind, "done")
        self.assertEqual(action.object_id, "body-5")
        self.assertEqual(action.goal_xy_cm, (40, 42))

        urlopen.return_value = response({"kind": "done", "object_id": "body-9", "goal_xy_cm": [40, 42]})
        with self.assertRaisesRegex(RuntimeError, "currently visible"):
            intent.choose_action("place the blue cube at 40,42", observation((target,)))

    @patch.dict("os.environ", {"OPENAI_API_KEY": "test"})
    @patch.object(intent, "time")
    @patch.object(intent.urllib.request, "urlopen")
    def test_retry_transient_status_and_include_compact_history(self, urlopen, clock):
        urlopen.side_effect = [urllib.error.HTTPError("url", 503, "busy", {}, None), response({"kind": "gripper", "state": "open"})]
        action = intent.choose_action(
            "sort", observation(), [f"turn {i}" for i in range(8)],
            model_id="muse-ember-1.1", include_image=True,
        )
        self.assertEqual(action.kind, "gripper")
        self.assertEqual(urlopen.call_count, 2)
        self.assertEqual(urlopen.call_args.kwargs["timeout"], intent.REQUEST_TIMEOUT_SECONDS)
        sent = json.loads(urlopen.call_args.args[0].data)
        summary = json.loads(sent["messages"][1]["content"][0]["text"])
        self.assertEqual(summary["recent_turns"], [f"turn {i}" for i in range(2, 8)])
        clock.sleep.assert_called_once_with(.5)


    @patch.dict("os.environ", {"OPENAI_API_KEY": "test"})
    @patch.object(intent, "time")
    @patch.object(intent.urllib.request, "urlopen", side_effect=TimeoutError("slow"))
    def test_transport_failure_is_bounded(self, urlopen, clock):
        with self.assertRaisesRegex(RuntimeError, "after 3 attempts"):
            intent.choose_action("sort", observation())
        self.assertEqual(urlopen.call_count, intent.MAX_REQUEST_ATTEMPTS)
        self.assertEqual(clock.sleep.call_count, 2)

    @patch.dict("os.environ", {"OPENAI_API_KEY": "test"})
    @patch.object(intent, "time")
    @patch.object(intent.urllib.request, "urlopen")
    def test_timeout_is_retried_and_recovery_is_reported(self, urlopen, clock):
        urlopen.side_effect = [TimeoutError("slow first response"), response({"kind": "gripper", "state": "open"})]
        events = []
        action = intent.choose_action("sort", observation(), on_request=events.append)
        self.assertEqual(action.kind, "gripper")
        self.assertEqual(urlopen.call_count, 2)
        self.assertEqual(events[0]["attempts"], 2)
        self.assertEqual(events[0]["retry_count"], 1)
        self.assertEqual(events[0]["attempt_errors"], ["TimeoutError: slow first response"])
        clock.sleep.assert_called_once_with(.5)


    @patch.dict("os.environ", {"OPENAI_API_KEY": "test"})
    @patch.object(intent.urllib.request, "urlopen")
    def test_batched_actions_are_parsed_in_order(self, urlopen):
        urlopen.return_value = response({"actions": [
            {"kind": "move", "x_cm": 20, "y_cm": 20, "z_cm": 15},
            {"kind": "gripper", "state": "closed"},
        ]})
        events = []
        actions = intent.choose_actions("pick and grasp", observation(), on_request=events.append)
        self.assertEqual([item.kind for item in actions], ["move", "gripper"])
        self.assertEqual(actions[0].x_cm, 20)
        self.assertEqual(actions[1].state, "closed")
        self.assertEqual(events[0]["parsed_actions"][1]["kind"], "gripper")

    @patch.dict("os.environ", {"OPENAI_API_KEY": "test"})
    @patch.object(intent.urllib.request, "urlopen")
    def test_batch_larger_than_limit_is_rejected(self, urlopen):
        urlopen.return_value = response({"actions": [
            {"kind": "gripper", "state": "open"}
            for _ in range(intent.MAX_BATCH_ACTIONS + 1)
        ]})
        with self.assertRaisesRegex(RuntimeError, "action batch must contain"):
            intent.choose_actions("sort", observation())

    @patch.dict("os.environ", {"OPENAI_API_KEY": "test"})
    @patch.object(intent.urllib.request, "urlopen")
    def test_multiview_payload_sends_primary_and_auxiliary_rgb(self, urlopen):
        urlopen.return_value = response({"kind": "gripper", "state": "open"})
        primary = observation().frame
        auxiliary = SimpleNamespace(
            frame_id=8,
            captured_at=2.,
            rgb=primary.rgb,
            camera=primary.camera,
        )
        frame = SimpleNamespace(
            frame_id=primary.frame_id,
            captured_at=primary.captured_at,
            rgb=primary.rgb,
            camera=primary.camera,
            auxiliary_frames=(auxiliary,),
        )
        events = []
        intent.choose_actions(
            "grasp", SimpleNamespace(frame=frame, objects=()), on_request=events.append
        )
        payload = json.loads(urlopen.call_args.args[0].data)
        content = payload["messages"][1]["content"]
        self.assertEqual(sum(item["type"] == "image_url" for item in content), 2)
        summary = json.loads(content[0]["text"])
        self.assertEqual(summary["image_order"], ["workspace_camera", "auxiliary_camera_0"])
        self.assertIn("fixed workspace camera first", payload["messages"][0]["content"])
        self.assertEqual(len(summary["additional_cameras"]), 1)
        self.assertEqual(events[0]["input_mode"], "rgb_multi_view_plus_sensor_summary")
        self.assertEqual(events[0]["view_count"], 2)

    @patch.dict("os.environ", {"OPENAI_API_KEY": "test"})
    @patch.object(intent.urllib.request, "urlopen")
    def test_recovery_mode_rejects_a_multi_action_response(self, urlopen):
        urlopen.return_value = response({"actions": [
            {"kind": "gripper", "state": "open"},
            {"kind": "move", "x_cm": 20, "y_cm": 20, "z_cm": 15},
        ]})
        with self.assertRaisesRegex(RuntimeError, "recovery mode requires exactly one action"):
            intent.choose_actions("recover", observation(), force_single=True)

    @patch.dict("os.environ", {"OPENAI_API_KEY": "test-secret"})
    @patch.object(intent.urllib.request, "urlopen")
    def test_image_model_gets_rgb_and_sensor_summary_with_sanitized_request_trace(self, urlopen):
        urlopen.return_value = response({"kind": "gripper", "state": "open"})
        events = []
        action = intent.choose_action(
            "sort the blue cube", observation(), model_id="muse-ember-1.1",
            include_image=True, structured_output=False, session_id="episode-session", on_request=events.append,
        )
        sent_request = urlopen.call_args.args[0]
        payload = json.loads(sent_request.data)
        self.assertEqual(payload["model"], "muse-ember-1.1")
        self.assertNotIn("response_format", payload)
        content = payload["messages"][1]["content"]
        self.assertIsInstance(content, list)
        self.assertIn("image_url", content[1])
        self.assertEqual(sent_request.get_header("X-opencode-session"), "episode-session")
        self.assertEqual(action.state, "open")
        self.assertEqual(events[0]["input_mode"], "rgb_plus_sensor_summary")
        self.assertEqual(events[0]["parsed_action"]["state"], "open")
        self.assertIn("recent history can be stale", events[0]["system_prompt"])
        self.assertIn("do not repeat that rejected action or claim unchanged", events[0]["system_prompt"])
        self.assertNotIn("test-secret", json.dumps(events[0]))
        self.assertNotIn("Authorization", events[0])

