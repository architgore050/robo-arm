# RoboArm simulated workspace

RoboArm is a software-only, closed-loop manipulation harness. A PyBullet 3D scene is the workspace: the standard Franka Panda arm, a rigid tabletop, and dynamic objects live in the same physics world. A virtual camera renders the scene on every turn. RGB, metric depth, segmentation IDs, and camera metadata feed both perception and the OpenCode Go model that selects the next bounded action.

There is no real robot or live-camera control path in this project.

## Setup and run

Use Python 3.12 (PyBullet 3.2.7 currently publishes the most reliable wheel for this project):

```sh
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
# Put your OpenCode Go credential in .env as OPENAI_API_KEY
.venv/bin/python -m roboarm.cli --gui "pick up the blue cube and place it near x=42 cm, y=42 cm"
```

Remove `--gui` for headless PyBullet DIRECT rendering. The default scene starts with a blue and a red cube. Each model turn receives a current RGB image plus a JSON sensor summary and returns one action: a bounded move, a gripper open/close, or completion. The harness captures another frame after every action. The model does not provide raw camera geometry; object coordinates in the prompt are estimated from the simulated sensor buffers.

The model turn uses model `muse-ember-1.1`, endpoint `https://opencode.ai/inference/go/openai/v1`, and credential variable `OPENAI_API_KEY`. A stable `x-opencode-session` is created once per process; set `OPENCODE_SESSION_ID` only to resume a deliberate existing conversation. The request identifies the client as `roboarm-demo/1.0`. Temperature and reasoning effort remain unset so provider/model defaults apply. The pinned model is sent an image with every action turn; if the provider rejects image content, the CLI reports a vision request error instead of silently omitting the camera image.

## Simulation and sensor contract

- `roboarm/sim.py` loads `franka_panda/panda.urdf` from the installed `pybullet_data` package, creates the tabletop and rigid objects, steps the PyBullet physics engine, and exposes bounded joint-space IK motion and gripper control.
- `roboarm/camera.py` is a separate virtual sensor module. It renders the actual current world state with PyBullet TinyRenderer. `CameraFrame` includes RGB `uint8[H,W,3]`, camera-Z depth in metres `float32[H,W]`, segmentation IDs `int32[H,W]`, frame time/ID, near/far planes, view/projection matrices, and camera pose.
- `roboarm/perception.py` groups renderer segmentation IDs, classifies the saturated object materials, and unprojects depth pixels with the camera matrices into workspace coordinates and object height.
- `roboarm/intent.py` sends one camera image and the derived sensor summary in each OpenCode Go action turn. It validates returned action fields and enforces workspace bounds before simulation execution.
- `roboarm/cli.py` connects capture, perception, model action, physics stepping, and a fresh observation in a bounded loop.

The workspace coordinate range is 60 × 60 cm, with command Z from 0 to 30 cm above the table. Depth is metric camera-space Z, not Euclidean ray length. Segmentation values encode PyBullet body and link IDs; perception uses the low 24 bits for the body ID. The Panda is the standard model packaged with PyBullet's `pybullet_data` distribution. Install and retain the model assets according to the upstream [PyBullet project](https://github.com/bulletphysics/bullet3) and package terms.

The simulation has rigid-body gravity, collision geometry, joint position control, and actual finger/object contact. Once finger contact is detected, a fixed grasp constraint stabilizes the grasp against solver jitter; object/table/arm motion still runs in the physics engine. TinyRenderer gives deterministic software-rendered images, not sensor-grade optics: the scene does not model realistic camera noise, lens distortion, exposure, or broad material variation. This is suitable for software harness and perception/action plumbing, not sim-to-real claims.

## Tests

Run the automated suite with the same interpreter used for installation:

```sh
.venv/bin/python -m unittest discover -s tests -v
```

Tests use PyBullet DIRECT and cover rendered RGB/depth/segmentation, depth-based localization, motion bounds and joint motion, contact-conditioned grasp/transfer/release with camera verification, and the image-bearing OpenCode request shape and provider defaults.
