# Benchmark harness references and RoboArm bridges

This area records lightweight integration points for three widely used
manipulation benchmark codebases. It does **not** vendor their code or assets:
an attempt to shallow-clone the public GitHub repositories failed because this
workspace could not resolve `github.com`. No benchmark dataset, checkpoint, or
simulation asset was downloaded. `adapters.py` is local glue only.

| Suite | Upstream code/license | Main interface shape | Practical fit here |
| --- | --- | --- | --- |
| [LIBERO](https://github.com/Lifelong-Robot-Learning/LIBERO) | MIT code; separately published demonstrations are CC BY 4.0 | robosuite/MuJoCo task suites, RGB observations, 7D robot actions | Useful task-language and visual-task reference. The bridge maps RGB-D and segmentation to familiar camera keys; no LIBERO runtime or task assets are included. |
| [CALVIN](https://github.com/mees/calvin) | MIT code | PyBullet scenes, camera streams, language-conditioned long-horizon tasks; absolute xyz/orientation/gripper actions | Closest control-stack match because it uses PyBullet. Its environments and datasets are still distinct from RoboArm. The bridge exports camera channels and maps absolute positions only after caller calibration. |
| [ManiSkill](https://github.com/mani-skill/ManiSkill) | Apache-2.0 | SAPIEN environments with structured sensor observations and controller-specific actions | Useful sensor/action API reference. Its full SAPIEN runtime, robot assets, and task assets are not installed. |

The upstream licenses apply to the upstream repositories and assets under
their own terms. These links and API notes are not bundled copies. The
`adapters.py` module supports image/depth/segmentation handoff and bounded
Cartesian/gripper command conversion. RoboArm currently exposes neither
benchmark-specific proprioception nor arbitrary pose/orientation control, so
these shims do not claim benchmark-native equivalence or official scores.

## Adapter smoke check

From the repository root, run:

```sh
python -m benchmarks.smoke
```

With RoboArm's declared dependencies installed, this captures the actual
PyBullet camera and checks that all three adapters preserve the RGB-D image
and segmentation array shapes. It also checks the pure action mapping helpers.
The smoke check does not load or execute any upstream benchmark package.

For source checkout and execution, use each linked upstream repository and
follow its current installation instructions. This repository deliberately
does not include or initialize their runtimes because they use separate
simulators and/or asset distributions.
