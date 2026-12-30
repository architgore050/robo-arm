"""Isolated tests for model request history and bounded transport retries."""
import json
import urllib.error
import unittest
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
        action = intent.choose_action("sort", observation(), [f"turn {i}" for i in range(8)])
        self.assertEqual(action.kind, "gripper")
        self.assertEqual(urlopen.call_count, 2)
        self.assertEqual(urlopen.call_args.kwargs["timeout"], intent.REQUEST_TIMEOUT_SECONDS)
        sent = json.loads(urlopen.call_args.args[0].data)
        summary = json.loads(sent["messages"][1]["content"][0]["text"])
        self.assertEqual(summary["recent_turns"], [f"turn {i}" for i in range(2, 8)])
        clock.sleep.assert_called_once_with(.25)


    @patch.dict("os.environ", {"OPENAI_API_KEY": "test"})
    @patch.object(intent, "time")
    @patch.object(intent.urllib.request, "urlopen", side_effect=TimeoutError("slow"))
    def test_transport_failure_is_bounded(self, urlopen, clock):
        with self.assertRaisesRegex(RuntimeError, "after 2 attempts"):
            intent.choose_action("sort", observation())
        self.assertEqual(urlopen.call_count, intent.MAX_REQUEST_ATTEMPTS)
        self.assertEqual(clock.sleep.call_count, 1)

