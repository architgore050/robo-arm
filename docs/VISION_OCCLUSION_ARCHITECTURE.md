# Vision Occlusion in RoboArm: Findings and Architecture Options

## What happens in this project

RoboArm currently has one fixed virtual eye-to-hand camera at `(0.45, 0, 1.45)` m, aimed at the middle of the table. The Panda arm is mounted at the near edge and moves between the camera and tabletop. `perceive()` estimates objects only from their pixels in the current RGB-D segmentation; it has no temporal object tracker or visibility state. The harness captures a fresh image after each action, then asks the model to choose the next action.

The supplied run shows this sequence: the blue target was visible on turn 1, absent from the perceived-object list after the arm moved above it, and the model still selected `gripper closed`. The simulator rejected that close because there was no contact. This is a self-occlusion and recovery problem: a fixed camera cannot see through the arm, and the harness currently treats one rejected action as terminal.

## How manipulation systems handle it

These are established approaches in the research literature; they are not claims that every lab uses the same design.

- **Keep the target in view while moving.** The Visibility Maximization Controller represents camera-to-target line of sight as an avoidance constraint and solves it alongside the robot’s motion objective. It reduces self-occlusion, with measured tradeoffs in path length, tracking error, and task success. [He et al., “Visibility Maximization Controller for Robotic Manipulation”](https://arxiv.org/abs/2202.12557).
- **Move the sensor to get another view.** Closed-loop next-best-view grasping updates a 3D scene model, searches for a stable grasp, and either commits or moves to a more informative viewpoint. Its experiments compare this with initial, top, and top-trajectory camera placements. [Breyer et al., “Closed-Loop Next-Best-View Planning for Target-Driven Grasping”](https://arxiv.org/abs/2207.10543).
- **Separate looking from acting.** An active-vision policy can move an independently controlled third-person camera first, then run a manipulation policy from the improved view. [Wang et al., “Observe Then Act”](https://arxiv.org/abs/2409.14891).
- **Use complementary fixed views.** A simulated grasping system uses two RGB-D cameras and fuses features from separate viewpoints to reduce the information lost when one camera is occluded. [Mohammed et al., “Deep Reinforcement Learning-Based Robotic Grasping in Clutter and Occlusion”](https://www.mdpi.com/2071-1050/13/24/13686).

A wrist camera is useful for close views, but it is not a universal fix: it moves with the hand, may itself be blocked by the gripper or object, and needs calibrated camera-to-tool transforms. A fixed overhead camera keeps global context but can be blocked by the arm. Multiple or actively selected views trade more calibration, rendering, and model-input cost for better coverage.

## Options for RoboArm

| Option | Project change | Benefits | Costs and risks |
| --- | --- | --- | --- |
| Visibility-aware motion | Score candidate waypoints by projected arm/link overlap with the target; approach from a side or choose an elbow configuration that leaves the camera ray open. | Addresses the cause without adding sensors; works with the current camera. | Requires robot-link projection and path scoring; preserving visibility can make a path longer or make some targets unreachable. |
| Active re-observation | When the target disappears or confidence falls, pause the grasp sequence, retreat to a known clear pose, capture again, and only then ask for the next action. | Small first step; directly prevents a stale/hidden target from being treated as currently observed. | A retreat does not reveal an object hidden by clutter; repeated view resets need a bounded policy. |
| Temporal target tracking | Keep the last measured world pose, timestamp, and uncertainty; update it from RGB-D observations and arm/object motion. Mark a target as occluded instead of dropping its identity silently. | Lets the harness distinguish “not detected” from “gone” and can support recovery after a temporary block. | Estimates become stale when an object moves independently; never treat a stale pose as a fresh visual measurement. |
| Second fixed camera | Add an oblique side view, calibrate it into the table frame, fuse visible object estimates, and send the model both labeled images. | Robust global coverage and simple synchronization in simulation. | More pixels/tokens and extrinsic calibration; both views can still be blocked in some configurations. |
| Wrist camera | Render a camera rigidly attached to the end effector and update its extrinsics from robot kinematics. | Gives close views during final approach. | Narrow context, gripper self-occlusion, near-field depth limits, and camera/robot calibration complexity. |

## Recommended incremental design

1. **Make visibility explicit.** For each known target track, report `visible`, `occluded_or_not_detected`, last measured pose, measurement age, and confidence. Keep the source camera and pixel count. In the simulator, use segmentation to measure visibility for evaluation, but do not expose hidden Bullet ground truth to the model as if it were a camera observation.
2. **Add a safe observe/recover state.** If the target is absent, the observation is stale, or a grasp/move is rejected, do not issue another blind close. Append the exact failure to model history, move to a validated clear pose if needed, capture a new frame, and allow a small bounded number of replans. Preserve the original rejection in artifacts and keep the final physics verifier authoritative.
3. **Measure occlusion and recovery.** Add target-visible pixel fraction, consecutive hidden frames, time to reacquire, rejected grasp count, recovery attempts, and final task success. Run paired seeds with the old and new policy. This tells whether the architecture improves perception and task completion rather than merely changing prompts.
4. **Add view-aware paths next.** Project the target’s camera ray through the robot link geometry and penalize or reject waypoints that block it, while respecting IK and collision constraints. This follows the visibility-constraint pattern in the VMC paper without copying its full controller.
5. **Add a second view only if the measurements justify it.** A fixed oblique camera is the simplest multi-view experiment. Fuse camera-local estimates in world coordinates and label each image. Add an eye-in-hand camera as a separate track if close-up approach failures remain after the first changes.

For the immediate failure, implement steps 1–3 before adding camera hardware or changing the VLA prompt alone. The model cannot reliably reason about an object it can no longer observe; the harness should detect that condition, restore a useful view, and then request another action.
