# Harness maturity assessment

Assessment of the baseline at commit `661049b`, before adding the expanded scenario suite and benchmark adapters.

## Summary judgment

This is a useful simulator/perception/action plumbing demo. The virtual camera produces RGB, metric depth, and segmentation from a 3D scene, and the model sees a fresh image and sensor summary before choosing a bounded move or gripper action. The evidence does not yet support dependable autonomous manipulation: the only end-to-end task evidence is scripted, and a live model's decision quality has not been measured.

| Area | Rating | Evidence |
|---|---:|---|
| Observation and sensor plumbing | 3/5 | `roboarm/camera.py` renders RGB, depth, and IDs. `roboarm/perception.py` unprojects those buffers. The model request includes an image and derived measurements. |
| Task/action interface | 2/5 | `roboarm/intent.py` accepts one bounded Cartesian move, gripper state, or `done`. There are no explicit recovery, wait, inspect, or task-phase tools. |
| Prompt quality | 2/5 | The prompt is short and clear about one action, sensor-derived coordinates, bounds, and JSON. It does not define sequencing, uncertainty handling, or an enforceable success criterion. |
| Conversation continuity | 1/5 | Each call sends only a system message and the current task/image/summary. There is no local transcript or compaction. A stable Go session header does not itself add previous messages to the request. |
| Execution validation | 2/5 | JSON shape and workspace bounds are checked. The simulator does not reject an unreachable IK result based on measured end-effector error, and the harness does not verify a model-declared completion. |
| Evaluation evidence | 2/5 | Tests exercise real simulated rendering, localization, joint movement, and a scripted contact-conditioned transfer. Model request shape is mocked; live-model task success and generalization are unmeasured. |

## What capability to expect

Expect a good demonstration of the data path and occasional success on a simple task with known objects, fixed camera geometry, and a clear destination. Do not yet expect reliable behavior on arbitrary language, clutter, occlusion, failed grasps, recovery, or long-horizon tasks. A 24-turn cap with a 45-second synchronous model timeout also leaves a large worst-case runtime and no retry policy.

The strongest current evidence is that a scripted action sequence can use the rendered sensor outputs and simulated contact to move an object. It is not evidence that the model will independently choose a successful sequence consistently.

## Highest-value improvements

1. Verify completion in code using object location and gripper/held state. Treat `done` as a claim to check, not proof of success.
2. Validate IK by checking the resulting end-effector pose and report unreachable targets. Add collision/path checks and make empty grasps explicit failures.
3. Keep a compact action/observation transcript in each request, or document and test a persistent conversation protocol. The session header alone is not conversation memory.
4. Add bounded retry/recovery rules for transient API failures, malformed actions, missed grasps, and post-action mismatches.
5. Record structured turn traces and timings for perception, inference, and simulation, then measure success across randomized task suites.
6. Tighten the prompt around safe staging and uncertainty while keeping all actual guards in executable code.

## Evidence locations

- Request construction and output parsing: `roboarm/intent.py`
- Camera buffers and camera metadata: `roboarm/camera.py`
- Perception estimates: `roboarm/perception.py`
- Physics, IK, gripper, and contact: `roboarm/sim.py`
- Turn cap and observation/action loop: `roboarm/cli.py`
- Baseline integration tests: `tests/test_simulation.py`
