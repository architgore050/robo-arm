# Benchmark harness comparison

This review compares RoboArm with public harness documentation/source for LIBERO, CALVIN, and ManiSkill. No upstream repositories or datasets were checked out because both the sandbox network path and its escalated clone attempt failed. Findings about upstream internals are therefore based on the linked public pages, not a local build or execution.

## RoboArm baseline

RoboArm has a compact native contract: one rendered RGB-D/segmentation camera, estimates derived by perception, and bounded absolute Cartesian moves or discrete gripper commands. Its offline catalog evaluator runs a scripted pick/place sequence and scores final placement with the catalog level of the shared placement oracle (5 cm XY tolerance plus released, on-table, and stationary after a settle). It reports grasp state separately, and episode success requires that grasp as well as placement.

The benchmark bridges currently expose familiar-looking image wrappers and map a few Cartesian/gripper commands. They are schema shims, not benchmark compatibility: they omit benchmark-native robot state, controllers, reset/task initialization, action semantics, and task success predicates. Their smoke test checks shape and mapping consistency only; it cannot establish benchmark policy compatibility or reproduce an official score.

## Findings

| Benchmark | Patterns worth learning from | Current RoboArm gap | Assessment |
|---|---|---|---|
| LIBERO | Task definitions, initialized task states, offscreen image observations, bounded evaluation rollouts, and success-rate scoring. | The matching `agentview_image` key is only a naming bridge. RoboArm lacks LIBERO robot state, wrist camera, task setup, controller semantics, 7D action handling, and success predicate. | Useful language/task evaluation reference. Not an executable adapter yet. |
| CALVIN | `reset()` per sequence and `step(obs, goal)` task interface for long-horizon language-conditioned sequences. Static/gripper RGB and depth, proprioception, scene state, and orientation plus gripper actions are part of its protocol. | RoboArm currently has one camera, no proprioception or task oracle, no orientation action, no sequence runner, and only a caller-calibrated XYZ map. The bridge must reject unsupported dimensions rather than silently discard them. | Best first integration candidate because RoboArm also uses PyBullet. This is a development-priority judgment, not compatibility evidence. |
| ManiSkill | Dictionary observations, selectable per-sensor camera data, controller-specific action spaces, task metadata, and explicit success/failure state. | The local `sensor_data.base_camera` wrapper is illustrative, not a guaranteed environment schema. RoboArm lacks controller/action-space compatibility, robot state, and ManiSkill task evaluation. | Strong reference for sensor and controller contracts; integrating its SAPIEN runtime is a larger step. |

## Lessons to apply

1. Label observation channels with their camera frame, units, image convention, timestamp, and source. Keep segmentation IDs distinct from semantic object labels.
2. Include robot/proprioception and controller state when exposing a benchmark-like observation. Mark any omitted benchmark fields explicitly.
3. Make action mappings explicit and reject unsupported orientation or controller fields. Avoid silently dropping dimensions.
4. Keep rollout initialization, seeds, step limits, traces, and scoring predicates explicit. Report placement, grasp, release, and termination as separate outcomes.
5. Call local adapters “schema bridges” until they run an upstream task and match its task protocol. Never present their output as an official benchmark score.

## Suggested order

Start with one CALVIN-style task contract as a design exercise, because its high-level task loop is close to RoboArm's PyBullet setup. An actual CALVIN integration still needs its source and task assets, explicit coordinate/action conversion, reset semantics, relevant observation fields, and a RoboArm-specific score. A result from the local simulator would not count as a CALVIN score unless its official environment and evaluation protocol were executed.

## Public references

- [LIBERO task renderer](https://github.com/Lifelong-Robot-Learning/LIBERO/blob/master/benchmark_scripts/render_single_task.py) and [evaluator](https://github.com/Lifelong-Robot-Learning/LIBERO/blob/master/libero/lifelong/evaluate.py)
- [CALVIN protocol](https://github.com/mees/calvin/blob/main/README.md) and [dataset observation/action schema](https://github.com/mees/calvin/blob/main/dataset/README.md)
- [ManiSkill observation modes](https://github.com/mani-skill/ManiSkill/blob/main/docs/source/user_guide/concepts/observation.md) and [controllers](https://github.com/mani-skill/ManiSkill/blob/main/docs/source/user_guide/concepts/controllers.md)
